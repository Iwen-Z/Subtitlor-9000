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
from tempfile import TemporaryDirectory
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from subtitlor9000.cli import (
    PipelineError,
    build_translator,
    load_config,
    parse_srt,
    probe_media_duration,
    resolve_model,
    resolve_translator,
    translate_srt,
)

from .segmentation import aligned_rows

EXPORT_ROOT = Path("exports")
FRONTEND_DIST = Path(__file__).with_name("static")
FRONTEND_INDEX = FRONTEND_DIST / "index.html"


@dataclass
class Job:
    id: str
    url: str
    source_lang: str
    kind: str = "youtube"
    languages: list[str] = field(default_factory=lambda: ["fr", "en"])
    status: str = "queued"
    stage: str = "Queued"
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    output_path: str | None = None
    video_id: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


@dataclass
class ExportJob:
    id: str
    video_id: str
    status: str = "queued"
    stage: str = "排队中"
    progress: float = 0.0
    error: str | None = None
    result: dict[str, Any] | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


@dataclass
class TranslationJob:
    id: str
    video_id: str
    status: str = "queued"
    stage: str = "排队中"
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


class JobCreate(BaseModel):
    url: str
    sourceLang: str = "en"
    kind: Literal["youtube", "tv5"] = "youtube"
    languages: list[str] = Field(default_factory=lambda: ["fr", "en"])


class SubtitleSave(BaseModel):
    translations: list[str]
    sources: list[str] | None = None


class SubtitleStyle(BaseModel):
    version: int = 2
    fontSize: int = 42
    translationScale: float = Field(default=1.0, ge=0.5, le=1.0)
    bold: bool = True
    textColor: str = "#FFFFFF"
    outline: int = 8
    shadow: int = 0
    bottomMargin: int = 36


class StyledVideoRequest(SubtitleSave):
    style: SubtitleStyle


DEFAULT_SUBTITLE_STYLE = SubtitleStyle()
SUBTITLE_FONT = "Hiragino Sans GB" if sys.platform == "darwin" else "Noto Sans CJK SC"
SUBTITLE_DESIGN_HEIGHT = 1080
STYLE_FILENAME = "subtitle-style.json"
ASS_FILENAME = "zh-CN.ass"
STYLED_VIDEO_FILENAME = "zh-CN-styled.mp4"


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()
export_jobs: dict[str, ExportJob] = {}
export_jobs_lock = threading.Lock()
translation_jobs: dict[str, TranslationJob] = {}
translation_jobs_lock = threading.Lock()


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
    if request.kind == "tv5":
        from .tv5 import LANGUAGES, TV5Error, validate_url

        try:
            validate_url(url)
        except TV5Error as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not url.endswith(".mpd"):
            raise HTTPException(status_code=400, detail="请提供 TV5MONDE+ .mpd 播放清单链接")
        if len(request.languages) != 2 or len(set(request.languages)) != 2 or any(language not in LANGUAGES for language in request.languages):
            raise HTTPException(status_code=400, detail="请选择两种不同且受支持的字幕语言")
    job = Job(
        id=uuid.uuid4().hex[:12], url=url, source_lang=request.sourceLang.strip() or "en",
        kind=request.kind, languages=request.languages,
    )
    with jobs_lock:
        jobs[job.id] = job
    thread = threading.Thread(target=run_job, args=(job.id,), daemon=True)
    thread.start()
    return {"id": job.id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = get_job_or_404(job_id)
    return job_to_dict(job)


@app.get("/api/tasks")
def list_tasks() -> dict[str, Any]:
    tasks = active_pipeline_tasks() + active_translation_tasks() + active_export_tasks()
    tasks.sort(key=lambda task: task["startedAt"], reverse=True)
    return {"tasks": tasks}


@app.get("/api/export-jobs")
def list_export_jobs() -> dict[str, Any]:
    active_jobs = [task["raw"] for task in active_export_tasks(include_raw=True)]
    return {"jobs": active_jobs}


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
                    "kind": metadata.get("kind", "youtube"),
                    "subtitleFiles": [
                        {"name": subtitle.name, "url": f"/exports/{video_id}/{subtitle.name}"}
                        for subtitle in sorted(path.glob("subtitles.*"))
                        if subtitle.is_file() and subtitle.suffix in {".vtt", ".srt"}
                        and all(char.isalnum() or char in ".-" for char in subtitle.name)
                    ] if metadata.get("kind") == "tv5" else [],
                    "updatedAt": path.stat().st_mtime,
                }
            )
    return {"projects": projects}


@app.delete("/api/exports/{video_id}")
def delete_export(video_id: str) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    if has_active_project_tasks(video_id):
        raise HTTPException(status_code=409, detail="Project has active background tasks")
    try:
        shutil.rmtree(project_dir)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Failed to delete project directory") from exc
    return {"deleted": True, "videoId": video_id}


@app.get("/api/exports/{video_id}/subtitles")
def get_subtitles(video_id: str) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    original = read_original_cues(project_dir)
    translated = translation_template(project_dir, original)
    metadata = read_metadata(project_dir)
    cues = aligned_rows(original, translated)
    return {
        "videoId": video_id,
        "title": metadata.get("title") or video_id,
        "videoUrl": f"/exports/{video_id}/source.mp4",
        "cues": cues,
        "sources": [cue["text"] for cue in original],
        "translations": [cue["text"] for cue in translated],
    }


@app.post("/api/exports/{video_id}/subtitles")
def save_subtitles(video_id: str, request: SubtitleSave) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    original = read_original_cues(project_dir)
    translated = save_tracks(project_dir, original, request)
    return {"saved": True, "path": str(project_dir / "zh-CN.srt"), "count": len(translated)}


@app.post("/api/exports/{video_id}/translation-jobs")
def create_translation_job(video_id: str) -> dict[str, str]:
    project_dir = safe_project_dir(video_id)
    if not (project_dir / "original.srt").exists():
        raise HTTPException(status_code=404, detail="original.srt not found")

    translation_job = TranslationJob(id=uuid.uuid4().hex[:12], video_id=video_id)
    with translation_jobs_lock:
        translation_jobs[translation_job.id] = translation_job
    thread = threading.Thread(target=run_translation_job, args=(translation_job.id, video_id), daemon=True)
    thread.start()
    return {"id": translation_job.id}


@app.get("/api/exports/{video_id}/translation-jobs/{translation_job_id}")
def get_translation_job(video_id: str, translation_job_id: str) -> dict[str, Any]:
    translation_job = get_translation_job_or_404(translation_job_id)
    if translation_job.video_id != video_id:
        raise HTTPException(status_code=404, detail="Translation job not found")
    return translation_job_to_dict(translation_job)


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
    return create_styled_video_artifacts(video_id, request)


@app.post("/api/exports/{video_id}/styled-video-jobs")
def create_styled_video_job(video_id: str, request: StyledVideoRequest) -> dict[str, str]:
    project_dir = safe_project_dir(video_id)
    if not (project_dir / "source.mp4").exists():
        raise HTTPException(status_code=404, detail="source.mp4 not found")
    if shutil.which("ffmpeg") is None:
        raise HTTPException(status_code=400, detail="Missing required command: ffmpeg")

    export_job = ExportJob(id=uuid.uuid4().hex[:12], video_id=video_id)
    with export_jobs_lock:
        export_jobs[export_job.id] = export_job
    thread = threading.Thread(
        target=run_styled_video_job,
        args=(export_job.id, video_id, request.model_dump()),
        daemon=True,
    )
    thread.start()
    return {"id": export_job.id}


@app.get("/api/exports/{video_id}/styled-video-jobs/latest")
def get_latest_styled_video_job(video_id: str) -> dict[str, Any]:
    safe_project_dir(video_id)
    export_job = latest_export_job_for_video(video_id)
    return {"job": export_job_to_dict(export_job) if export_job else None}


@app.get("/api/exports/{video_id}/styled-video-jobs/{export_job_id}")
def get_styled_video_job(video_id: str, export_job_id: str) -> dict[str, Any]:
    export_job = get_export_job_or_404(export_job_id)
    if export_job.video_id != video_id:
        raise HTTPException(status_code=404, detail="Export job not found")
    return export_job_to_dict(export_job)


def create_styled_video_artifacts(
    video_id: str,
    request: StyledVideoRequest,
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    project_dir = safe_project_dir(video_id)
    source_video = project_dir / "source.mp4"
    if not source_video.exists():
        raise HTTPException(status_code=404, detail="source.mp4 not found")
    if shutil.which("ffmpeg") is None:
        raise HTTPException(status_code=400, detail="Missing required command: ffmpeg")

    if progress_callback:
        progress_callback(0.03, "保存字幕")
    original = read_original_cues(project_dir)
    translated = save_tracks(project_dir, original, request)
    style = normalize_subtitle_style(request.style)
    write_subtitle_style(project_dir, style)

    if progress_callback:
        progress_callback(0.08, "生成 ASS 字幕")
    video_width, video_height = probe_video_dimensions(project_dir, source_video.name) or (1920, 1080)
    ass_path = write_ass_subtitles(project_dir, original, translated, style, video_width, video_height)
    if not ffmpeg_supports_subtitle_filter():
        raise HTTPException(status_code=400, detail="Created zh-CN.ass, but this ffmpeg build does not include the subtitles filter. Install an ffmpeg build with libass support to export styled video.")

    if progress_callback:
        progress_callback(0.1, "导出视频")
    output_path = project_dir / STYLED_VIDEO_FILENAME
    with TemporaryDirectory(dir=project_dir) as temp:
        rendered = Path(temp).resolve() / output_path.name
        run_ffmpeg_burn_in(project_dir, source_video.name, ass_path.name, str(rendered), progress_callback)
        rendered.replace(output_path)
    if progress_callback:
        progress_callback(1.0, "导出完成")
    return {
        "created": True,
        "hasAss": True,
        "hasStyledVideo": True,
        "assPath": str(ass_path),
        "videoPath": str(output_path),
        "assUrl": f"/exports/{video_id}/{ASS_FILENAME}",
        "styledVideoUrl": f"/exports/{video_id}/{STYLED_VIDEO_FILENAME}",
    }


def run_styled_video_job(export_job_id: str, video_id: str, request_data: dict[str, Any]) -> None:
    update_export_job(export_job_id, status="running", stage="准备导出", progress=0.01)

    def update_progress(progress: float, stage: str) -> None:
        update_export_job(export_job_id, status="running", stage=stage, progress=progress)

    try:
        result = create_styled_video_artifacts(video_id, StyledVideoRequest(**request_data), update_progress)
    except HTTPException as exc:
        update_export_job(
            export_job_id,
            status="error",
            stage="导出失败",
            error=str(exc.detail),
            finished_at=time.time(),
        )
    except Exception as exc:
        update_export_job(
            export_job_id,
            status="error",
            stage="导出失败",
            error=str(exc),
            finished_at=time.time(),
        )
    else:
        update_export_job(
            export_job_id,
            status="done",
            stage="导出完成",
            progress=1.0,
            result=result,
            finished_at=time.time(),
        )


def run_translation_job(translation_job_id: str, video_id: str) -> None:
    update_translation_job(translation_job_id, status="running", stage="准备翻译")
    project_dir = safe_project_dir(video_id)
    translator = None
    try:
        config = load_config()
        translator_mode = resolve_translator(None, config)
        model = resolve_model(None, translator_mode, config)
        translator = build_translator(translator_mode, model)
        update_translation_job(translation_job_id, stage="翻译字幕")
        translate_srt(project_dir / "original.srt", project_dir / "zh-CN.srt", translator)
    except HTTPException as exc:
        update_translation_job(
            translation_job_id,
            status="error",
            stage="翻译失败",
            error=str(exc.detail),
            finished_at=time.time(),
        )
    except PipelineError as exc:
        update_translation_job(
            translation_job_id,
            status="error",
            stage="翻译失败",
            error=str(exc),
            finished_at=time.time(),
        )
    except Exception as exc:
        update_translation_job(
            translation_job_id,
            status="error",
            stage="翻译失败",
            error=str(exc),
            finished_at=time.time(),
        )
    else:
        update_translation_job(
            translation_job_id,
            status="done",
            stage="翻译完成",
            finished_at=time.time(),
        )
    finally:
        close = getattr(translator, "close", None)
        if close is not None:
            close()


def run_job(job_id: str) -> None:
    job = get_job_or_404(job_id)
    update_job(job_id, status="running", stage="Starting")
    command = [sys.executable, "-m", "subtitlor9000.cli"]
    if job.kind == "tv5":
        command.extend(["tv5", "--languages", ",".join(job.languages), job.url])
    else:
        command.extend(["--source-lang", job.source_lang, job.url])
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
    if line.startswith("TV5: "):
        return line.removeprefix("TV5: ")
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
    if "Pi translation" in line or line.startswith("Translating subtitles"):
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


def active_pipeline_tasks() -> list[dict[str, Any]]:
    with jobs_lock:
        active_jobs = [job for job in jobs.values() if job.status in {"queued", "running"}]
    tasks = []
    for job in active_jobs:
        title = job.video_id or job.url
        tasks.append(
            {
                "id": job.id,
                "type": "pipeline",
                "typeLabel": "提取 TV5 字幕" if job.kind == "tv5" else "新建项目",
                "title": title,
                "status": job.status,
                "stage": job.stage,
                "progress": None,
                "videoId": job.video_id,
                "href": "/" if job.kind == "tv5" else (f"/projects/{job.video_id}" if job.video_id else None),
                "startedAt": job.started_at,
            }
        )
    return tasks


def active_translation_tasks() -> list[dict[str, Any]]:
    with translation_jobs_lock:
        active_jobs = [job for job in translation_jobs.values() if job.status in {"queued", "running"}]
    return [
        {
            "id": job.id,
            "type": "translation",
            "typeLabel": "生成中文字幕",
            "title": job.video_id,
            "status": job.status,
            "stage": job.stage,
            "progress": None,
            "videoId": job.video_id,
            "href": f"/projects/{job.video_id}",
            "startedAt": job.started_at,
        }
        for job in active_jobs
    ]


def active_export_tasks(*, include_raw: bool = False) -> list[dict[str, Any]]:
    with export_jobs_lock:
        active_jobs = [job for job in export_jobs.values() if job.status in {"queued", "running"}]
    tasks = []
    for job in active_jobs:
        raw = export_job_to_dict(job)
        task = {
            "id": job.id,
            "type": "export",
            "typeLabel": "导出视频",
            "title": job.video_id,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "videoId": job.video_id,
            "href": f"/projects/{job.video_id}",
            "startedAt": job.started_at,
        }
        if include_raw:
            task["raw"] = raw
        tasks.append(task)
    return tasks


def job_to_dict(job: Job) -> dict[str, Any]:
    with jobs_lock:
        return {
            "id": job.id,
            "url": job.url,
            "sourceLang": job.source_lang,
            "kind": job.kind,
            "status": job.status,
            "stage": job.stage,
            "logs": list(job.logs),
            "error": job.error,
            "outputPath": job.output_path,
            "videoId": job.video_id,
            "startedAt": job.started_at,
            "finishedAt": job.finished_at,
        }


def get_translation_job_or_404(translation_job_id: str) -> TranslationJob:
    with translation_jobs_lock:
        translation_job = translation_jobs.get(translation_job_id)
    if translation_job is None:
        raise HTTPException(status_code=404, detail="Translation job not found")
    return translation_job


def update_translation_job(translation_job_id: str, **changes: Any) -> None:
    with translation_jobs_lock:
        translation_job = translation_jobs[translation_job_id]
        for key, value in changes.items():
            setattr(translation_job, key, value)


def translation_job_to_dict(translation_job: TranslationJob) -> dict[str, Any]:
    return {
        "id": translation_job.id,
        "videoId": translation_job.video_id,
        "status": translation_job.status,
        "stage": translation_job.stage,
        "error": translation_job.error,
        "startedAt": translation_job.started_at,
        "finishedAt": translation_job.finished_at,
    }


def get_export_job_or_404(export_job_id: str) -> ExportJob:
    with export_jobs_lock:
        export_job = export_jobs.get(export_job_id)
    if export_job is None:
        raise HTTPException(status_code=404, detail="Export job not found")
    return export_job


def latest_export_job_for_video(video_id: str) -> ExportJob | None:
    with export_jobs_lock:
        matches = [export_job for export_job in export_jobs.values() if export_job.video_id == video_id]
    if not matches:
        return None
    return max(matches, key=lambda export_job: export_job.started_at)


def has_active_project_tasks(video_id: str) -> bool:
    with export_jobs_lock:
        if any(job.video_id == video_id and job.status in {"queued", "running"} for job in export_jobs.values()):
            return True
    with translation_jobs_lock:
        if any(job.video_id == video_id and job.status in {"queued", "running"} for job in translation_jobs.values()):
            return True
    return False


def update_export_job(export_job_id: str, **changes: Any) -> None:
    with export_jobs_lock:
        export_job = export_jobs[export_job_id]
        for key, value in changes.items():
            setattr(export_job, key, value)


def export_job_to_dict(export_job: ExportJob) -> dict[str, Any]:
    with export_jobs_lock:
        return {
            "id": export_job.id,
            "videoId": export_job.video_id,
            "status": export_job.status,
            "stage": export_job.stage,
            "progress": export_job.progress,
            "error": export_job.error,
            "result": export_job.result,
            "startedAt": export_job.started_at,
            "finishedAt": export_job.finished_at,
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


def translation_template(project_dir: Path, original: list[dict[str, str]]) -> list[dict[str, str]]:
    path = project_dir / 'zh-CN.srt'
    if path.exists():
        return parse_srt(path.read_text(encoding='utf-8'))
    return [dict(cue, text='') for cue in original]


def save_tracks(project_dir: Path, original: list[dict[str, str]], request: SubtitleSave) -> list[dict[str, str]]:
    translated = translation_template(project_dir, original)
    for label, track, texts in [('sources', original, request.sources), ('translations', translated, request.translations)]:
        if texts is None:
            continue
        if len(texts) != len(track):
            raise HTTPException(status_code=400, detail=f'Expected {len(track)} {label}, got {len(texts)}')
        if any(any(not line.strip() for line in text.strip().splitlines()) for text in texts):
            raise HTTPException(status_code=400, detail=f'Blank lines inside {label} would split an SRT cue')
    if request.sources is not None and request.sources != [c['text'] for c in original]:
        write_original_srt(project_dir, original, request.sources)
        for cue, text in zip(original, request.sources, strict=True):
            cue['text'] = text.strip()
    if request.translations != [c['text'] for c in translated]:
        write_translated_srt(project_dir, translated, request.translations)
        for cue, text in zip(translated, request.translations, strict=True):
            cue['text'] = text.strip()
    return translated


def write_original_srt(project_dir: Path, original: list[dict[str, str]], sources: list[str]) -> Path:
    return write_srt_texts(project_dir / "original.srt", original, sources, "sources")


def write_translated_srt(project_dir: Path, translated: list[dict[str, str]], translations: list[str]) -> Path:
    return write_srt_texts(project_dir / "zh-CN.srt", translated, translations, "translations")


def write_srt_texts(path: Path, original: list[dict[str, str]], texts: list[str], label: str) -> Path:
    if len(texts) != len(original):
        raise HTTPException(status_code=400, detail=f"Expected {len(original)} {label}, got {len(texts)}")
    lines: list[str] = []
    for cue, text in zip(original, texts, strict=True):
        lines.extend([cue["index"], cue["timing"], text.strip(), ""])
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def read_subtitle_style(project_dir: Path) -> SubtitleStyle:
    style_path = project_dir / STYLE_FILENAME
    if not style_path.exists():
        return DEFAULT_SUBTITLE_STYLE
    try:
        data = json.loads(style_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return DEFAULT_SUBTITLE_STYLE
    if not isinstance(data, dict):
        return DEFAULT_SUBTITLE_STYLE
    try:
        if "version" not in data:
            data = migrate_legacy_subtitle_style(data)
        return normalize_subtitle_style(SubtitleStyle(**data))
    except Exception:
        return DEFAULT_SUBTITLE_STYLE


def write_subtitle_style(project_dir: Path, style: SubtitleStyle) -> Path:
    output_path = project_dir / STYLE_FILENAME
    output_path.write_text(json.dumps(style.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output_path


def migrate_legacy_subtitle_style(data: dict[str, Any]) -> dict[str, Any]:
    old_default = {"fontSize": 12, "textColor": "#FFFFFF", "outline": 3, "shadow": 1, "bottomMargin": 24}
    if all(data.get(key) == value for key, value in old_default.items()):
        return DEFAULT_SUBTITLE_STYLE.model_dump()
    migrated = dict(data)
    migrated["version"] = 2
    migrated["fontSize"] = int(round(float(migrated.get("fontSize", 12)) * 2))
    migrated["outline"] = int(round(float(migrated.get("outline", 0)) * 2))
    migrated["shadow"] = int(round(float(migrated.get("shadow", 0)) * 2))
    migrated["bottomMargin"] = int(round(float(migrated.get("bottomMargin", 24)) * 2))
    return migrated


def normalize_subtitle_style(style: SubtitleStyle) -> SubtitleStyle:
    color = style.textColor.strip()
    if not is_hex_color(color):
        raise HTTPException(status_code=400, detail="textColor must be a hex color like #FFFFFF")
    return SubtitleStyle(
        version=2,
        fontSize=max(8, min(96, int(style.fontSize))),
        translationScale=style.translationScale,
        bold=style.bold,
        textColor=color.upper(),
        outline=max(0, min(24, int(style.outline))),
        shadow=max(0, min(24, int(style.shadow))),
        bottomMargin=max(0, min(400, int(style.bottomMargin))),
    )


def is_hex_color(value: str) -> bool:
    if len(value) != 7 or not value.startswith("#"):
        return False
    return all(char in "0123456789abcdefABCDEF" for char in value[1:])


def write_ass_subtitles(
    project_dir: Path,
    original: list[dict[str, str]],
    translated: list[dict[str, str]],
    style: SubtitleStyle,
    video_width: int,
    video_height: int,
) -> Path:
    output_path = project_dir / ASS_FILENAME
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {max(1, round(video_width * SUBTITLE_DESIGN_HEIGHT / video_height))}",
        f"PlayResY: {SUBTITLE_DESIGN_HEIGHT}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{SUBTITLE_FONT},{style.fontSize},{ass_color(style.textColor)},{ass_color(style.textColor)},&H00000000,&H80000000,{-1 if style.bold else 0},0,0,0,100,100,0,0,1,{style.outline},{style.shadow},2,40,40,{style.bottomMargin},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for row in aligned_rows(original, translated):
        start, end = row['timing'].split('-->')
        source = '\n'.join(original[i]['text'] for i in row['sourceIndices'])
        translation = '\n'.join(translated[i]['text'] for i in row['translationIndices'])
        subtitle_text = bilingual_ass_text(source, translation, style)
        lines.append(
            f"Dialogue: 0,{ass_timestamp(start.strip())},{ass_timestamp(end.strip())},Default,,0,0,0,,{subtitle_text}"
        )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def bilingual_ass_text(source: str, translation: str, style: SubtitleStyle) -> str:
    upper, lower = (ass_escape(part.strip()) for part in (source, translation))
    separator = r'\N'
    if lower and style.translationScale != 1:
        scale = style.translationScale
        lower = rf'{{\fs{style.fontSize * scale:.2f}\bord{style.outline * scale:.2f}}}' + lower
        separator = rf'\N{{\fs{style.fontSize * .16:.2f}}}\h\N'
    return separator.join(part for part in (upper, lower) if part)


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
    process = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], text=True, capture_output=True)
    output = process.stdout + process.stderr
    return " subtitles " in output or " ass " in output


def run_ffmpeg_burn_in(
    project_dir: Path,
    input_name: str,
    ass_name: str,
    output_name: str,
    progress_callback: Any | None = None,
) -> None:
    duration = probe_media_duration(project_dir, input_name)
    failures: list[str] = []
    commands = ffmpeg_burn_in_commands(input_name, ass_name, output_name)
    for index, (command, stage) in enumerate(commands):
        if progress_callback:
            progress_callback(0.1, stage)
        detail = run_ffmpeg_command(project_dir, command, duration, stage, progress_callback)
        if detail is None:
            return
        failures.append(detail)
        if index < len(commands) - 1:
            (project_dir / output_name).unlink(missing_ok=True)
            if progress_callback:
                progress_callback(0.1, "硬件编码失败，改用软件导出")

    raise HTTPException(status_code=500, detail=(failures[-1] if failures else "ffmpeg failed")[-4000:])


def ffmpeg_burn_in_commands(input_name: str, ass_name: str, output_name: str) -> list[tuple[list[str], str]]:
    # Rasterize glyphs on the delivery canvas, never on a tiny source before scaling.
    # Fit low-resolution footage inside 1920x1080; do not downscale larger originals.
    height = f"max(ih,min({SUBTITLE_DESIGN_HEIGHT},2*trunc(1920*ih/iw/2)))"
    common = [
        "ffmpeg",
        "-y",
        "-i",
        input_name,
        "-vf",
        f"scale=-2:'{height}':flags=lanczos,subtitles=filename='{ass_name}'",
        "-pix_fmt",
        "yuv420p",
    ]
    tail = [
        "-c:a",
        "copy",
        "-progress",
        "pipe:1",
        "-stats_period",
        "0.5",
        "-nostats",
        output_name,
    ]
    commands: list[tuple[list[str], str]] = []
    if ffmpeg_encoder_available("h264_videotoolbox"):
        commands.append(
            (
                common
                + [
                    "-c:v",
                    "h264_videotoolbox",
                    "-b:v",
                    "8000k",
                    "-profile:v",
                    "high",
                    "-prio_speed",
                    "1",
                ]
                + tail,
                "硬件导出视频",
            )
        )
    commands.append((common + ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast"] + tail, "导出视频"))
    return commands


def ffmpeg_encoder_available(encoder_name: str) -> bool:
    process = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], text=True, capture_output=True)
    return encoder_name in (process.stdout + process.stderr)


def run_ffmpeg_command(
    project_dir: Path,
    command: list[str],
    duration: float | None,
    stage: str,
    progress_callback: Any | None,
) -> str | None:
    process = subprocess.Popen(
        command,
        cwd=project_dir,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=1,
    )
    assert process.stdout is not None
    output_tail: list[str] = []
    missing_glyph = False
    for raw_line in process.stdout:
        line = raw_line.strip()
        if 'failed to find any fallback with glyph' in line:
            missing_glyph = True
        if line:
            output_tail.append(line)
            output_tail = output_tail[-80:]
        if not progress_callback or not duration:
            continue
        seconds = ffmpeg_progress_seconds(line)
        if seconds is not None:
            progress_callback(min(0.99, 0.1 + (seconds / duration * 0.89)), stage)

    return_code = process.wait()
    if missing_glyph:
        raise HTTPException(status_code=400, detail="字幕烧录缺少可用字形；请安装支持字幕文字的字体后重新导出。")
    if return_code == 0:
        return None
    return "\n".join(output_tail).strip() or "ffmpeg failed"


def probe_video_dimensions(project_dir: Path, input_name: str) -> tuple[int, int] | None:
    if shutil.which("ffprobe") is None:
        return None
    process = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            input_name,
        ],
        cwd=project_dir,
        text=True,
        capture_output=True,
    )
    if process.returncode != 0:
        return None
    try:
        width_text, height_text = process.stdout.strip().split("x", maxsplit=1)
        width = int(width_text)
        height = int(height_text)
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def ffmpeg_progress_seconds(line: str) -> float | None:
    key, separator, value = line.partition("=")
    if not separator:
        return None
    if key in {"out_time_ms", "out_time_us"}:
        try:
            return max(0.0, int(value) / 1_000_000)
        except ValueError:
            return None
    if key == "out_time":
        return parse_ffmpeg_time(value)
    return None


def parse_ffmpeg_time(value: str) -> float | None:
    try:
        hours, minutes, seconds = value.split(":", maxsplit=2)
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except ValueError:
        return None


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

