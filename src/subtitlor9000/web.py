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
FRONTEND_DIST = Path(__file__).with_name("static")
FRONTEND_INDEX = FRONTEND_DIST / "index.html"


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
app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets"), check_dir=False), name="assets")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return frontend_index()


@app.get("/projects/{video_id}", response_class=HTMLResponse)
def project_page(video_id: str) -> str:
    safe_project_dir(video_id)
    return frontend_index()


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


def frontend_index() -> str:
    if FRONTEND_INDEX.exists():
        return FRONTEND_INDEX.read_text(encoding="utf-8")
    return """<!doctype html>
<html lang=\"zh-CN\">
<head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>Subtitlor-9000</title></head>
<body style=\"font-family:-apple-system,BlinkMacSystemFont,system-ui,sans-serif;padding:24px;background:#f5f5f7;color:#1d1d1f\">
<h1>前端资源未构建</h1>
<p>请先运行 <code>npm install</code> 和 <code>npm run build</code>，再启动 <code>subtitlor web</code>。</p>
</body>
</html>"""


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

