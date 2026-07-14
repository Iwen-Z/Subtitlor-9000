from __future__ import annotations

import argparse
import json
import os
import shutil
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


class SubtitleStyle(BaseModel):
    fontSize: int = 42
    textColor: str = "#FFFFFF"
    outline: int = 3
    shadow: int = 1
    bottomMargin: int = 70


class StyledVideoRequest(BaseModel):
    translations: list[str]
    style: SubtitleStyle


DEFAULT_SUBTITLE_STYLE = SubtitleStyle()
STYLE_FILENAME = "subtitle-style.json"
ASS_FILENAME = "zh-CN.ass"
STYLED_VIDEO_FILENAME = "zh-CN-styled.mp4"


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
    original = read_original_cues(project_dir)
    write_translated_srt(project_dir, original, request.translations)
    return {"saved": True, "path": str(project_dir / "zh-CN.srt"), "count": len(original)}


@app.get("/api/exports/{video_id}/subtitle-style")
def get_subtitle_style(video_id: str) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    style = read_subtitle_style(project_dir)
    return {
        "style": style.model_dump(),
        "hasAss": (project_dir / ASS_FILENAME).exists(),
        "hasStyledVideo": (project_dir / STYLED_VIDEO_FILENAME).exists(),
        "assUrl": f"/exports/{video_id}/{ASS_FILENAME}",
        "styledVideoUrl": f"/exports/{video_id}/{STYLED_VIDEO_FILENAME}",
    }


@app.post("/api/exports/{video_id}/subtitle-style")
def save_subtitle_style(video_id: str, style: SubtitleStyle) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    style = normalize_subtitle_style(style)
    write_subtitle_style(project_dir, style)
    return {"saved": True, "style": style.model_dump()}


@app.post("/api/exports/{video_id}/styled-video")
def create_styled_video(video_id: str, request: StyledVideoRequest) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    source_video = project_dir / "source.mp4"
    if not source_video.exists():
        raise HTTPException(status_code=404, detail="source.mp4 not found")
    if shutil.which("ffmpeg") is None:
        raise HTTPException(status_code=400, detail="Missing required command: ffmpeg")

    original = read_original_cues(project_dir)
    write_translated_srt(project_dir, original, request.translations)
    style = normalize_subtitle_style(request.style)
    write_subtitle_style(project_dir, style)
    ass_path = write_ass_subtitles(project_dir, original, request.translations, style)
    if not ffmpeg_supports_subtitle_filter():
        raise HTTPException(status_code=400, detail="Created zh-CN.ass, but this ffmpeg build does not include the subtitles filter. Install an ffmpeg build with libass support to export styled video.")
    output_path = project_dir / STYLED_VIDEO_FILENAME
    run_ffmpeg_burn_in(project_dir, source_video.name, ass_path.name, output_path.name)
    return {
        "created": True,
        "hasAss": True,
        "hasStyledVideo": True,
        "assPath": str(ass_path),
        "videoPath": str(output_path),
        "assUrl": f"/exports/{video_id}/{ASS_FILENAME}",
        "styledVideoUrl": f"/exports/{video_id}/{STYLED_VIDEO_FILENAME}",
    }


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


def read_original_cues(project_dir: Path) -> list[dict[str, str]]:
    original_path = project_dir / "original.srt"
    if not original_path.exists():
        raise HTTPException(status_code=404, detail="original.srt not found")
    return parse_srt(original_path.read_text(encoding="utf-8"))


def write_translated_srt(project_dir: Path, original: list[dict[str, str]], translations: list[str]) -> Path:
    if len(translations) != len(original):
        raise HTTPException(status_code=400, detail=f"Expected {len(original)} translations, got {len(translations)}")
    lines: list[str] = []
    for cue, translation in zip(original, translations, strict=True):
        lines.extend([cue["index"], cue["timing"], translation.strip(), ""])
    output_path = project_dir / "zh-CN.srt"
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def read_subtitle_style(project_dir: Path) -> SubtitleStyle:
    style_path = project_dir / STYLE_FILENAME
    if not style_path.exists():
        return DEFAULT_SUBTITLE_STYLE
    try:
        data = json.loads(style_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return DEFAULT_SUBTITLE_STYLE
    try:
        return normalize_subtitle_style(SubtitleStyle(**data))
    except Exception:
        return DEFAULT_SUBTITLE_STYLE


def write_subtitle_style(project_dir: Path, style: SubtitleStyle) -> Path:
    output_path = project_dir / STYLE_FILENAME
    output_path.write_text(json.dumps(style.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output_path


def normalize_subtitle_style(style: SubtitleStyle) -> SubtitleStyle:
    color = style.textColor.strip()
    if not is_hex_color(color):
        raise HTTPException(status_code=400, detail="textColor must be a hex color like #FFFFFF")
    return SubtitleStyle(
        fontSize=max(16, min(96, int(style.fontSize))),
        textColor=color.upper(),
        outline=max(0, min(12, int(style.outline))),
        shadow=max(0, min(12, int(style.shadow))),
        bottomMargin=max(0, min(400, int(style.bottomMargin))),
    )


def is_hex_color(value: str) -> bool:
    if len(value) != 7 or not value.startswith("#"):
        return False
    return all(char in "0123456789abcdefABCDEF" for char in value[1:])


def write_ass_subtitles(
    project_dir: Path,
    original: list[dict[str, str]],
    translations: list[str],
    style: SubtitleStyle,
) -> Path:
    if len(translations) != len(original):
        raise HTTPException(status_code=400, detail=f"Expected {len(original)} translations, got {len(translations)}")
    output_path = project_dir / ASS_FILENAME
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,Arial,{style.fontSize},{ass_color(style.textColor)},{ass_color(style.textColor)},&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,{style.outline},{style.shadow},2,40,40,{style.bottomMargin},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for cue, translation in zip(original, translations, strict=True):
        start, end = cue["timing"].split("-->", maxsplit=1)
        lines.append(
            f"Dialogue: 0,{ass_timestamp(start.strip())},{ass_timestamp(end.strip())},Default,,0,0,0,,{ass_escape(translation.strip())}"
        )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def ass_color(hex_color: str) -> str:
    red = hex_color[1:3]
    green = hex_color[3:5]
    blue = hex_color[5:7]
    return f"&H00{blue}{green}{red}"


def ass_timestamp(value: str) -> str:
    normalized = value.replace(",", ".")
    hours, minutes, seconds = normalized.split(":", maxsplit=2)
    second, _, millis = seconds.partition(".")
    centiseconds = (millis + "00")[:2]
    return f"{int(hours)}:{int(minutes):02d}:{int(second):02d}.{centiseconds}"


def ass_escape(value: str) -> str:
    return value.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def ffmpeg_supports_subtitle_filter() -> bool:
    process = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output = process.stdout + process.stderr
    return " subtitles " in output or " ass " in output


def run_ffmpeg_burn_in(project_dir: Path, input_name: str, ass_name: str, output_name: str) -> None:
    command = [
        "ffmpeg",
        "-y",
        "-i",
        input_name,
        "-vf",
        f"subtitles=filename='{ass_name}'",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-c:a",
        "copy",
        output_name,
    ]
    process = subprocess.run(command, cwd=project_dir, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.returncode != 0:
        detail = (process.stderr or process.stdout or "ffmpeg failed").strip()
        raise HTTPException(status_code=500, detail=detail[-4000:])


def frontend_index() -> str:
    if FRONTEND_INDEX.exists():
        return FRONTEND_INDEX.read_text(encoding="utf-8")
    raise HTTPException(status_code=503, detail="Frontend assets are not built. Run `npm install` and `npm run build`.")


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

