"""
FastAPI app for requesting series downloads.

    POST /jobs        {"url": "<series URL or ID>"} -> queue the whole series
    GET  /jobs        recent jobs, newest first (?status=, ?limit=)
    GET  /jobs/{id}   one job with per-chapter results
    GET  /health      liveness check (no API key needed)
    GET  /            small HTML page to queue series and watch jobs

When an API key is configured, every /jobs route needs an X-API-Key header.
"""

import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Response, Security
from fastapi.responses import HTMLResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from src.scraper import KaganeScraper

from .page import PAGE
from .store import STATUSES, JobStore
from .worker import Worker

DB_FILE_NAME = "server-jobs.db"


class JobRequest(BaseModel):
    url: str


def create_app(download_dir: Path, api_key: str = "", start_worker: bool = True) -> FastAPI:
    store = JobStore(Path(download_dir) / DB_FILE_NAME)
    worker = Worker(store)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            worker.start()
        try:
            yield
        finally:
            if start_worker:
                worker.stop()
            store.close()

    app = FastAPI(title="Kagane Downloader", lifespan=lifespan)
    app.state.store = store
    app.state.worker = worker

    header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def require_key(given: Optional[str] = Security(header)) -> None:
        if api_key and not (given and secrets.compare_digest(given, api_key)):
            raise HTTPException(status_code=401, detail="missing or wrong X-API-Key header")

    def get_job_or_404(job_id: str) -> dict:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> str:
        return PAGE  # static; its API calls carry the key

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/jobs", status_code=201, dependencies=[Depends(require_key)])
    def create_job(request: JobRequest, response: Response) -> dict:
        url = request.url.strip()
        series_id = KaganeScraper.extract_series_id(url)
        if not series_id:
            raise HTTPException(status_code=422,
                                detail=f"not a kagane.moe series URL or ID: {url!r}")
        job, created = store.create_or_get(series_id, url)
        if created:
            worker.notify()
        else:
            response.status_code = 200
        return job

    @app.get("/jobs", dependencies=[Depends(require_key)])
    def list_jobs(status: Optional[str] = None,
                  limit: int = Query(50, ge=1, le=500)) -> list[dict]:
        if status and status not in STATUSES:
            raise HTTPException(status_code=422,
                                detail=f"status must be one of {list(STATUSES)}")
        return store.list(status=status, limit=limit)

    @app.get("/jobs/{job_id}", dependencies=[Depends(require_key)])
    def get_job(job_id: str) -> dict:
        return get_job_or_404(job_id)

    return app
