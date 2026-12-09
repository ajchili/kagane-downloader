"""Single-page HTML UI served at / : a URL box and a live job list."""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kagane Downloader</title>
<style>
  :root { color-scheme: light dark; --muted: #888; }
  body { font: 15px/1.4 system-ui, sans-serif; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }
  form { display: flex; gap: .5rem; }
  input[type=url] { flex: 1; padding: .5rem; font: inherit; }
  button { padding: .5rem 1rem; font: inherit; cursor: pointer; }
  #notice { min-height: 1.4em; margin: .5rem 0 1rem; }
  .err { color: #d33; }
  .job { border: 1px solid #8884; border-radius: 6px; padding: .6rem .8rem; margin-bottom: .5rem; }
  .job .top { display: flex; justify-content: space-between; gap: 1rem; }
  .title { font-weight: 600; overflow-wrap: anywhere; }
  .status { font-size: .8rem; padding: .1rem .5rem; border-radius: 99px; white-space: nowrap; height: fit-content; }
  .queued { background: #8883; } .running { background: #36c4; } .done { background: #3a64; }
  .partial { background: #d904; } .failed { background: #d334; }
  .meta { color: var(--muted); font-size: .85rem; margin-top: .25rem; overflow-wrap: anywhere; }
  .small { color: var(--muted); font-size: .8rem; }
</style>
</head>
<body>
<h1>Kagane Downloader</h1>
<form id="form">
  <input id="url" type="url" required placeholder="https://kagane.moe/series/...">
  <button>Download</button>
</form>
<div id="notice"></div>
<div id="jobs"></div>
<p class="small"><a href="#" id="setkey">Set API key</a> &middot; <a href="docs">API docs</a></p>
<script>
const $ = id => document.getElementById(id);
const key = () => localStorage.getItem("kaganeApiKey") || "";

function notice(text, isError) {
  $("notice").textContent = text;
  $("notice").className = isError ? "err" : "";
}

async function api(path, options = {}) {
  const res = await fetch(path, {...options, headers: {
    "Content-Type": "application/json", "X-API-Key": key(), ...(options.headers || {})}});
  if (res.status === 401) {
    const k = prompt("API key for this server:");
    if (k !== null) { localStorage.setItem("kaganeApiKey", k); return api(path, options); }
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : res.statusText);
  return {status: res.status, body};
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function describe(job) {
  const parts = [];
  if (job.total_chapters) {
    parts.push(`${job.ok}/${job.to_download} new chapters`);
    if (job.failed) parts.push(`${job.failed} failed`);
    if (job.already_downloaded) parts.push(`${job.already_downloaded} already downloaded`);
  }
  if (job.reason) parts.push(`[${job.reason}]`);
  if (job.message) parts.push(job.message);
  return parts.join(" \\u00b7 ");
}

function render(jobs) {
  const list = $("jobs");
  list.replaceChildren();
  if (!jobs.length) list.append(el("p", "small", "No jobs yet."));
  for (const job of jobs) {
    const card = el("div", "job");
    const top = el("div", "top");
    top.append(el("div", "title", job.title || job.url), el("span", "status " + job.status, job.status));
    card.append(top, el("div", "meta", describe(job)),
                el("div", "small", `${job.created_at.replace("T", " ")} \\u00b7 ${job.id}`));
    list.append(card);
  }
}

async function refresh() {
  try { render((await api("jobs?limit=30")).body); }
  catch (e) { notice("Could not load jobs: " + e.message, true); }
}

$("form").addEventListener("submit", async ev => {
  ev.preventDefault();
  try {
    const {status, body} = await api("jobs", {method: "POST", body: JSON.stringify({url: $("url").value})});
    notice(status === 201 ? "Queued." : `Already ${body.status}.`);
    $("url").value = "";
    refresh();
  } catch (e) { notice(e.message, true); }
});

$("setkey").addEventListener("click", ev => {
  ev.preventDefault();
  const k = prompt("API key for this server:", key());
  if (k !== null) { localStorage.setItem("kaganeApiKey", k); refresh(); }
});

refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>
"""
