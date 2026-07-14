from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from subtitlor9000.cli import parse_srt

EXPORT_ROOT = Path("exports")


@dataclass
class Job:
    id: str
    url: str
    source_lang: str
    status: str = "queued"
    stage: str = "Queued"
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    output_path: str | None = None
    video_id: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


class JobCreate(BaseModel):
    url: str
    sourceLang: str = "en"


class SubtitleSave(BaseModel):
    translations: list[str]


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()


app = FastAPI(title="Subtitlor-9000 Workbench")
EXPORT_ROOT.mkdir(exist_ok=True)
app.mount("/exports", StaticFiles(directory=str(EXPORT_ROOT)), name="exports")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML


@app.get("/projects/{video_id}", response_class=HTMLResponse)
def project_page(video_id: str) -> str:
    safe_project_dir(video_id)
    return PROJECT_HTML


@app.post("/api/jobs")
def create_job(request: JobCreate) -> dict[str, str]:
    url = request.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")
    job = Job(id=uuid.uuid4().hex[:12], url=url, source_lang=request.sourceLang.strip() or "en")
    with jobs_lock:
        jobs[job.id] = job
    thread = threading.Thread(target=run_job, args=(job.id,), daemon=True)
    thread.start()
    return {"id": job.id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = get_job_or_404(job_id)
    return job_to_dict(job)


@app.get("/api/exports")
def list_exports() -> dict[str, Any]:
    projects = []
    if EXPORT_ROOT.exists():
        for path in sorted(EXPORT_ROOT.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
            if not path.is_dir():
                continue
            metadata = read_metadata(path)
            video_id = path.name
            projects.append(
                {
                    "videoId": video_id,
                    "title": metadata.get("title") or video_id,
                    "uploader": metadata.get("uploader"),
                    "hasVideo": (path / "source.mp4").exists(),
                    "hasOriginal": (path / "original.srt").exists(),
                    "hasTranslation": (path / "zh-CN.srt").exists(),
                    "updatedAt": path.stat().st_mtime,
                }
            )
    return {"projects": projects}


@app.get("/api/exports/{video_id}/subtitles")
def get_subtitles(video_id: str) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    original_path = project_dir / "original.srt"
    if not original_path.exists():
        raise HTTPException(status_code=404, detail="original.srt not found")
    original = parse_srt(original_path.read_text(encoding="utf-8"))
    translated_path = project_dir / "zh-CN.srt"
    translated = parse_srt(translated_path.read_text(encoding="utf-8")) if translated_path.exists() else []
    metadata = read_metadata(project_dir)
    cues = []
    for index, cue in enumerate(original):
        zh_text = translated[index]["text"] if index < len(translated) else ""
        cues.append(
            {
                "index": cue["index"],
                "timing": cue["timing"],
                "source": cue["text"],
                "translation": zh_text,
            }
        )
    return {
        "videoId": video_id,
        "title": metadata.get("title") or video_id,
        "videoUrl": f"/exports/{video_id}/source.mp4",
        "cues": cues,
    }


@app.post("/api/exports/{video_id}/subtitles")
def save_subtitles(video_id: str, request: SubtitleSave) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    original_path = project_dir / "original.srt"
    if not original_path.exists():
        raise HTTPException(status_code=404, detail="original.srt not found")
    original = parse_srt(original_path.read_text(encoding="utf-8"))
    if len(request.translations) != len(original):
        raise HTTPException(
            status_code=400,
            detail=f"Expected {len(original)} translations, got {len(request.translations)}",
        )
    lines: list[str] = []
    for cue, translation in zip(original, request.translations, strict=True):
        lines.extend([cue["index"], cue["timing"], translation.strip(), ""])
    output_path = project_dir / "zh-CN.srt"
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return {"saved": True, "path": str(output_path), "count": len(original)}


def run_job(job_id: str) -> None:
    job = get_job_or_404(job_id)
    update_job(job_id, status="running", stage="Starting")
    command = [
        sys.executable,
        "-m",
        "subtitlor9000.cli",
        "--source-lang",
        job.source_lang,
        job.url,
    ]
    env = os.environ.copy()
    src_path = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = src_path + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
    except OSError as exc:
        update_job(job_id, status="error", stage="Failed to start", error=str(exc), finished_at=time.time())
        return

    assert process.stdout is not None
    for raw_line in process.stdout:
        line = raw_line.rstrip("\n")
        append_log(job_id, line)
        stage = infer_stage(line)
        if stage:
            update_job(job_id, stage=stage)
        if line.startswith("Done: "):
            output_path = line.removeprefix("Done: ").strip()
            update_job(job_id, output_path=output_path, video_id=Path(output_path).name)
        if line.startswith("Error: "):
            update_job(job_id, error=line.removeprefix("Error: ").strip())

    return_code = process.wait()
    job = get_job_or_404(job_id)
    if return_code == 0:
        update_job(job_id, status="done", stage="Done", finished_at=time.time())
    else:
        update_job(
            job_id,
            status="error",
            stage="Error",
            error=job.error or f"Process exited with code {return_code}",
            finished_at=time.time(),
        )


def infer_stage(line: str) -> str | None:
    if "Downloading video" in line or "[download]" in line:
        return "Downloading video"
    if "Downloading subtitles" in line or "Writing video subtitles" in line:
        return "Downloading subtitles"
    if "falling back to transcription" in line:
        return "Subtitle failed; using transcription"
    if "Extracting audio" in line:
        return "Extracting audio"
    if "Loading Whisper" in line:
        return "Loading Whisper model"
    if "Transcribing audio" in line or "Whisper transcription" in line:
        return "Transcribing audio"
    if "Pi translation" in line:
        return "Translating subtitles"
    if line.startswith("Done: "):
        return "Done"
    if line.startswith("Error: "):
        return "Error"
    return None


def get_job_or_404(job_id: str) -> Job:
    with jobs_lock:
        job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def update_job(job_id: str, **changes: Any) -> None:
    with jobs_lock:
        job = jobs[job_id]
        for key, value in changes.items():
            setattr(job, key, value)


def append_log(job_id: str, line: str) -> None:
    with jobs_lock:
        job = jobs[job_id]
        job.logs.append(line)
        if len(job.logs) > 500:
            job.logs = job.logs[-500:]


def job_to_dict(job: Job) -> dict[str, Any]:
    with jobs_lock:
        return {
            "id": job.id,
            "url": job.url,
            "sourceLang": job.source_lang,
            "status": job.status,
            "stage": job.stage,
            "logs": list(job.logs),
            "error": job.error,
            "outputPath": job.output_path,
            "videoId": job.video_id,
            "startedAt": job.started_at,
            "finishedAt": job.finished_at,
        }


def safe_project_dir(video_id: str) -> Path:
    if "/" in video_id or ".." in video_id:
        raise HTTPException(status_code=400, detail="Invalid video id")
    path = EXPORT_ROOT / video_id
    if not path.is_dir():
        raise HTTPException(status_code=404, detail="Export not found")
    return path


def read_metadata(project_dir: Path) -> dict[str, Any]:
    metadata_path = project_dir / "metadata.json"
    if not metadata_path.exists():
        return {}
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def web_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="subtitlor web", description="Run the local Subtitlor-9000 workbench.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    args = parser.parse_args(argv)

    import uvicorn

    url = f"http://{args.host}:{args.port}"
    print(f"Subtitlor-9000 workbench: {url}")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


HTML = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Subtitlor-9000 工作台</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0b1020;
      --panel: #121a2f;
      --panel-2: #18223a;
      --line: #263452;
      --text: #eef4ff;
      --muted: #96a3ba;
      --accent: #7dd3fc;
      --accent-2: #a78bfa;
      --danger: #fb7185;
      --ok: #34d399;
      --warning: #fbbf24;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: radial-gradient(circle at top left, #172554 0, var(--bg) 42%); color: var(--text); }
    header { padding: 24px 28px 12px; border-bottom: 1px solid rgba(255,255,255,.08); }
    h1 { margin: 0; font-size: 24px; letter-spacing: -.02em; }
    header p { margin: 8px 0 0; color: var(--muted); }
    main { display: grid; grid-template-columns: 360px 1fr; gap: 18px; padding: 18px; min-height: calc(100vh - 92px); }
    .panel { background: rgba(18,26,47,.88); border: 1px solid rgba(255,255,255,.09); border-radius: 18px; box-shadow: 0 20px 70px rgba(0,0,0,.24); overflow: hidden; }
    .panel h2 { margin: 0; padding: 18px 18px 10px; font-size: 16px; }
    .panel-body { padding: 16px 18px 18px; }
    label { display: block; margin: 12px 0 6px; color: var(--muted); font-size: 13px; }
    input, textarea, button { font: inherit; }
    input, textarea { width: 100%; border: 1px solid var(--line); background: #0f172a; color: var(--text); border-radius: 12px; padding: 11px 12px; outline: none; }
    input:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(125,211,252,.14); }
    button { border: 0; border-radius: 12px; padding: 11px 14px; cursor: pointer; background: linear-gradient(135deg, var(--accent), var(--accent-2)); color: #06111f; font-weight: 800; }
    button.secondary { background: #24314f; color: var(--text); }
    button:disabled { cursor: not-allowed; opacity: .55; }
    .stack { display: grid; gap: 12px; }
    .row { display: flex; gap: 10px; align-items: center; }
    .status-card { padding: 14px; border: 1px solid var(--line); background: var(--panel-2); border-radius: 14px; }
    .status { display: inline-flex; align-items: center; gap: 8px; color: var(--accent); font-weight: 800; }
    .dot { width: 10px; height: 10px; border-radius: 999px; background: var(--accent); box-shadow: 0 0 16px var(--accent); }
    .dot.done { background: var(--ok); box-shadow: 0 0 16px var(--ok); }
    .dot.error { background: var(--danger); box-shadow: 0 0 16px var(--danger); }
    .muted { color: var(--muted); }
    .projects { display: grid; gap: 8px; max-height: 40vh; overflow: auto; }
    .project { text-align: left; background: #10182c; color: var(--text); border: 1px solid var(--line); padding: 12px; border-radius: 12px; font-weight: 600; }
    .project small { display: block; margin-top: 4px; color: var(--muted); font-weight: 500; }
    .workspace { display: grid; grid-template-rows: auto minmax(240px, 36vh) 1fr; gap: 18px; min-width: 0; }
    .log { height: 220px; overflow: auto; background: #050816; border-top: 1px solid var(--line); padding: 14px; color: #dbeafe; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; white-space: pre-wrap; }
    .error { border: 1px solid rgba(251,113,133,.45); background: rgba(127,29,29,.36); color: #ffe4e6; padding: 12px; border-radius: 12px; }
    .review { display: grid; grid-template-columns: minmax(300px, 42%) 1fr; gap: 18px; min-height: 0; }
    video { width: 100%; border-radius: 14px; background: black; border: 1px solid var(--line); }
    .subtitle-table { overflow: auto; border: 1px solid var(--line); border-radius: 14px; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border-bottom: 1px solid var(--line); padding: 10px; vertical-align: top; }
    th { position: sticky; top: 0; background: #121a2f; z-index: 1; color: var(--muted); text-align: left; font-size: 12px; }
    td.time { width: 170px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    td.source { width: 34%; color: #dbeafe; }
    textarea.translation { min-height: 76px; resize: vertical; }
    .toolbar { display: flex; justify-content: space-between; gap: 12px; align-items: center; padding: 14px 18px; border-bottom: 1px solid var(--line); background: rgba(24,34,58,.76); }
    @media (max-width: 1000px) {
      main { grid-template-columns: 1fr; }
      .workspace { grid-template-rows: auto auto auto; }
      .review { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <h1>Subtitlor-9000 工作台</h1>
    <p>本地下载、转录、翻译和人工校对字幕。任务跑在本机，产物保存在 exports/。</p>
  </header>
  <main>
    <aside class="panel">
      <h2>开始处理</h2>
      <div class="panel-body stack">
        <div>
          <label for="url">YouTube URL</label>
          <input id="url" placeholder="https://www.youtube.com/watch?v=...">
        </div>
        <div>
          <label for="sourceLang">源字幕语言</label>
          <input id="sourceLang" value="en">
        </div>
        <button id="startBtn">开始处理</button>
        <div class="status-card">
          <div class="status"><span id="statusDot" class="dot"></span><span id="stage">等待任务</span></div>
          <p id="statusHelp" class="muted">输入 URL 后开始。已有项目可直接在下面打开校对。</p>
        </div>
      </div>
      <h2>已生成项目</h2>
      <div class="panel-body projects" id="projects"></div>
    </aside>

    <section class="workspace">
      <section class="panel">
        <div class="toolbar">
          <div>
            <strong>任务日志</strong>
            <div class="muted" id="jobSummary">暂无任务</div>
          </div>
          <button class="secondary" id="refreshProjects">刷新项目</button>
        </div>
        <div class="panel-body" id="errorBox" style="display:none"></div>
        <div class="log" id="log"></div>
      </section>

      <section class="panel">
        <div class="panel-body">
          <h2 style="padding:0 0 8px">字幕校对已移到独立页面</h2>
          <p class="muted">点击左侧“已生成项目”会进入专属项目页，那里只显示该视频和字幕表格，适合长时间校对。</p>
        </div>
      </section>
    </section>
  </main>

<script>
let currentJobId = null;
let pollTimer = null;

const $ = (id) => document.getElementById(id);

$('startBtn').addEventListener('click', startJob);
$('refreshProjects').addEventListener('click', loadProjects);
loadProjects();

async function startJob() {
  const url = $('url').value.trim();
  if (!url) return alert('请输入 YouTube URL');
  $('startBtn').disabled = true;
  setStatus('queued', '创建任务中');
  $('log').textContent = '';
  $('errorBox').style.display = 'none';
  const response = await fetch('/api/jobs', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({url, sourceLang: $('sourceLang').value.trim() || 'en'})
  });
  if (!response.ok) {
    $('startBtn').disabled = false;
    return showError(await response.text());
  }
  const data = await response.json();
  currentJobId = data.id;
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(pollJob, 1000);
  pollJob();
}

async function pollJob() {
  if (!currentJobId) return;
  const response = await fetch(`/api/jobs/${currentJobId}`);
  if (!response.ok) return;
  const job = await response.json();
  setStatus(job.status, job.stage);
  $('jobSummary').textContent = `任务 ${job.id} · ${job.status}`;
  $('log').textContent = job.logs.join('\\n');
  $('log').scrollTop = $('log').scrollHeight;
  if (job.error) showError(job.error); else $('errorBox').style.display = 'none';
  if (job.status === 'done' || job.status === 'error') {
    clearInterval(pollTimer);
    pollTimer = null;
    $('startBtn').disabled = false;
    await loadProjects();
    if (job.videoId) window.location.href = `/projects/${encodeURIComponent(job.videoId)}`;
  }
}

function setStatus(status, stage) {
  $('stage').textContent = stage || status;
  $('statusHelp').textContent = status === 'running' ? '任务正在运行，日志会自动刷新。' : status === 'done' ? '任务完成，可以校对字幕。' : status === 'error' ? '任务失败，请查看错误卡片和日志。' : '等待任务。';
  $('statusDot').className = 'dot' + (status === 'done' ? ' done' : status === 'error' ? ' error' : '');
}

function showError(message) {
  $('errorBox').style.display = 'block';
  $('errorBox').innerHTML = `<div class="error"><strong>错误</strong><br>${escapeHtml(message)}</div>`;
}

async function loadProjects() {
  const response = await fetch('/api/exports');
  const data = await response.json();
  const root = $('projects');
  root.innerHTML = '';
  if (!data.projects.length) {
    root.innerHTML = '<p class="muted">还没有生成项目。</p>';
    return;
  }
  for (const project of data.projects) {
    const button = document.createElement('button');
    button.className = 'project';
    button.innerHTML = `${escapeHtml(project.title)}<small>${project.videoId} · ${project.hasTranslation ? '有中文字幕' : '未生成中文字幕'}</small>`;
    button.onclick = () => { window.location.href = `/projects/${encodeURIComponent(project.videoId)}`; };
    root.appendChild(button);
  }
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
}
</script>
</body>
</html>
"""


PROJECT_HTML = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>字幕校对 - Subtitlor-9000</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0b1020;
      --panel: #121a2f;
      --panel-2: #18223a;
      --line: #263452;
      --text: #eef4ff;
      --muted: #96a3ba;
      --accent: #7dd3fc;
      --accent-2: #a78bfa;
      --danger: #fb7185;
      --ok: #34d399;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: radial-gradient(circle at top left, #172554 0, var(--bg) 42%); color: var(--text); }
    header { position: sticky; top: 0; z-index: 10; display: flex; justify-content: space-between; align-items: center; gap: 18px; padding: 16px 22px; border-bottom: 1px solid rgba(255,255,255,.08); background: rgba(11,16,32,.9); backdrop-filter: blur(14px); }
    h1 { margin: 0; font-size: 20px; letter-spacing: -.02em; }
    a, button { font: inherit; }
    a { color: var(--accent); text-decoration: none; font-weight: 800; }
    button { border: 0; border-radius: 12px; padding: 11px 14px; cursor: pointer; background: linear-gradient(135deg, var(--accent), var(--accent-2)); color: #06111f; font-weight: 800; }
    button.secondary { background: #24314f; color: var(--text); }
    button:disabled { cursor: not-allowed; opacity: .55; }
    main { display: grid; gap: 18px; padding: 18px; }
    .panel { background: rgba(18,26,47,.88); border: 1px solid rgba(255,255,255,.09); border-radius: 18px; box-shadow: 0 20px 70px rgba(0,0,0,.24); overflow: hidden; }
    .hero { display: grid; grid-template-columns: minmax(360px, 48vw) 1fr; gap: 18px; padding: 18px; align-items: start; }
    video { width: 100%; max-height: 58vh; border-radius: 14px; background: black; border: 1px solid var(--line); }
    .meta { display: grid; gap: 12px; }
    .meta-card { padding: 14px; border: 1px solid var(--line); background: var(--panel-2); border-radius: 14px; }
    .muted { color: var(--muted); }
    .error { border: 1px solid rgba(251,113,133,.45); background: rgba(127,29,29,.36); color: #ffe4e6; padding: 12px; border-radius: 12px; }
    .toolbar { position: sticky; top: 65px; z-index: 5; display: flex; justify-content: space-between; gap: 12px; align-items: center; padding: 14px 18px; border-bottom: 1px solid var(--line); background: rgba(24,34,58,.92); backdrop-filter: blur(14px); }
    .subtitle-table { height: calc(100vh - 430px); min-height: 420px; overflow: auto; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border-bottom: 1px solid var(--line); padding: 10px; vertical-align: top; }
    th { position: sticky; top: 0; background: #121a2f; z-index: 1; color: var(--muted); text-align: left; font-size: 12px; }
    td.num { width: 64px; color: var(--muted); text-align: right; font-variant-numeric: tabular-nums; }
    td.time { width: 180px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    td.source { width: 36%; color: #dbeafe; line-height: 1.55; }
    textarea { width: 100%; min-height: 92px; resize: vertical; border: 1px solid var(--line); background: #0f172a; color: var(--text); border-radius: 12px; padding: 10px; outline: none; line-height: 1.55; }
    textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(125,211,252,.14); }
    @media (max-width: 1000px) {
      header { align-items: flex-start; flex-direction: column; }
      .hero { grid-template-columns: 1fr; }
      .toolbar { top: 104px; align-items: flex-start; flex-direction: column; }
      .subtitle-table { height: auto; max-height: none; }
      td.source { width: auto; }
    }
  </style>
</head>
<body>
  <header>
    <div>
      <a href="/">← 返回工作台</a>
      <h1 id="title">字幕校对</h1>
      <div class="muted" id="subtitleSummary">加载中...</div>
    </div>
    <button id="saveTop" disabled>保存 zh-CN.srt</button>
  </header>
  <main>
    <section class="panel hero">
      <video id="video" controls></video>
      <div class="meta">
        <div class="meta-card">
          <strong>校对说明</strong>
          <p class="muted">这个页面只显示当前项目。左侧播放视频，下面表格可编辑中文字幕。第一版不编辑时间轴。</p>
        </div>
        <div class="meta-card" id="saveState">尚未保存本次修改。</div>
        <div id="errorBox" style="display:none"></div>
      </div>
    </section>

    <section class="panel">
      <div class="toolbar">
        <div>
          <strong>字幕表格</strong>
          <div class="muted" id="tableHelp">原文和中文字幕并排显示。</div>
        </div>
        <button id="saveBtn" disabled>保存 zh-CN.srt</button>
      </div>
      <div class="subtitle-table">
        <table>
          <thead><tr><th>#</th><th>时间</th><th>原文</th><th>中文字幕（可编辑）</th></tr></thead>
          <tbody id="subtitleRows"></tbody>
        </table>
      </div>
    </section>
  </main>

<script>
const $ = (id) => document.getElementById(id);
const videoId = decodeURIComponent(window.location.pathname.split('/').pop() || '');
let dirty = false;

$('saveBtn').addEventListener('click', saveSubtitles);
$('saveTop').addEventListener('click', saveSubtitles);
window.addEventListener('beforeunload', (event) => {
  if (!dirty) return;
  event.preventDefault();
  event.returnValue = '';
});
loadSubtitles();

async function loadSubtitles() {
  const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitles`);
  if (!response.ok) return showError(await response.text());
  const data = await response.json();
  document.title = `${data.title} - 字幕校对`;
  $('title').textContent = data.title;
  $('subtitleSummary').textContent = `${data.videoId} · ${data.cues.length} 条字幕`;
  $('tableHelp').textContent = `${data.cues.length} 条字幕。编辑中文后点击保存。`;
  $('video').src = data.videoUrl;
  const tbody = $('subtitleRows');
  tbody.innerHTML = '';
  data.cues.forEach((cue, index) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td class="num">${index + 1}</td><td class="time">${escapeHtml(cue.timing)}</td><td class="source">${escapeHtml(cue.source)}</td><td><textarea class="translation" data-index="${index}">${escapeHtml(cue.translation)}</textarea></td>`;
    tbody.appendChild(tr);
  });
  document.querySelectorAll('textarea.translation').forEach((item) => {
    item.addEventListener('input', () => setDirty(true));
  });
  $('saveBtn').disabled = false;
  $('saveTop').disabled = false;
}

async function saveSubtitles() {
  const translations = [...document.querySelectorAll('textarea.translation')].map((item) => item.value);
  $('saveBtn').disabled = true;
  $('saveTop').disabled = true;
  const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitles`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({translations})
  });
  $('saveBtn').disabled = false;
  $('saveTop').disabled = false;
  if (!response.ok) return showError(await response.text());
  setDirty(false);
  $('saveState').textContent = `已保存 ${translations.length} 条到 zh-CN.srt。`;
}

function setDirty(value) {
  dirty = value;
  $('saveState').textContent = value ? '有未保存修改。' : '所有修改已保存。';
}

function showError(message) {
  $('errorBox').style.display = 'block';
  $('errorBox').innerHTML = `<div class="error"><strong>错误</strong><br>${escapeHtml(message)}</div>`;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
}
</script>
</body>
</html>
"""
