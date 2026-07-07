from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal

TranslatorMode = Literal["auto", "mock", "gemini", "openai"]


@dataclass(frozen=True)
class VideoInfo:
    video_id: str
    title: str
    uploader: str | None
    duration: int | None
    webpage_url: str
    description: str | None


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="subtitlor",
        description="Export an authorized YouTube video with Chinese subtitles.",
    )
    parser.add_argument("url", help="YouTube video URL that you have rights to process")
    parser.add_argument("--out-dir", default="exports", help="Export root directory")
    parser.add_argument(
        "--translator",
        choices=["auto", "mock", "gemini", "openai"],
        default="auto",
        help="Translation backend. auto uses Gemini, then OpenAI, then mock based on available API keys.",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("TRANSLATION_MODEL"),
        help="Translation model override. Defaults: Gemini uses GEMINI_MODEL or gemini-1.5-flash; OpenAI uses OPENAI_MODEL or gpt-4o-mini.",
    )
    parser.add_argument(
        "--source-lang",
        default="en",
        help="Preferred source subtitle language for yt-dlp, e.g. en, ja, es",
    )
    args = parser.parse_args()

    try:
        project = Pipeline(
            url=args.url,
            export_root=Path(args.out_dir),
            translator=args.translator,
            model=args.model,
            source_lang=args.source_lang,
        )
        out_path = project.run()
    except PipelineError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Done: {out_path}")
    return 0


class PipelineError(RuntimeError):
    pass


class Pipeline:
    def __init__(
        self,
        *,
        url: str,
        export_root: Path,
        translator: TranslatorMode,
        model: str | None,
        source_lang: str,
    ) -> None:
        self.url = url
        self.export_root = export_root
        self.translator = translator
        self.model = model
        self.source_lang = source_lang

    def run(self) -> Path:
        require_command("yt-dlp")
        require_command("ffmpeg")

        info = fetch_info(self.url)
        out_dir = self.export_root / safe_name(info.video_id)
        out_dir.mkdir(parents=True, exist_ok=True)

        write_json(out_dir / "metadata.json", info.__dict__)
        download_video_and_subtitles(self.url, out_dir, self.source_lang)

        source_subtitle = find_downloaded_subtitle(out_dir)
        original_srt = out_dir / "original.srt"
        if source_subtitle is None:
            transcribe_with_whisper(out_dir / "source.mp4", original_srt, out_dir / "audio.wav")
        else:
            shutil.copyfile(source_subtitle, original_srt)

        translator = build_translator(self.translator, self.model)
        zh_srt = out_dir / "zh-CN.srt"
        translate_srt(original_srt, zh_srt, translator)
        write_upload_draft(out_dir / "upload-draft.md", info, translator)

        return out_dir


def require_command(command: str) -> None:
    if shutil.which(command) is None:
        raise PipelineError(f"Missing required command: {command}")


def run_command(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            cwd=cwd,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip()
        stdout = exc.stdout.strip()
        detail = stderr or stdout or str(exc)
        raise PipelineError(detail) from exc


def fetch_info(url: str) -> VideoInfo:
    result = run_command(["yt-dlp", "--dump-json", "--no-playlist", url])
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise PipelineError("yt-dlp returned invalid metadata JSON") from exc

    video_id = data.get("id")
    title = data.get("title")
    webpage_url = data.get("webpage_url") or url
    if not video_id or not title:
        raise PipelineError("yt-dlp metadata is missing id/title")

    return VideoInfo(
        video_id=video_id,
        title=title,
        uploader=data.get("uploader"),
        duration=data.get("duration"),
        webpage_url=webpage_url,
        description=data.get("description"),
    )


def download_video_and_subtitles(url: str, out_dir: Path, source_lang: str) -> None:
    output_template = str(out_dir / "source.%(ext)s")
    sub_langs = f"{source_lang}.*,{source_lang}"
    run_command(
        [
            "yt-dlp",
            "--no-playlist",
            "-f",
            "bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            sub_langs,
            "--sub-format",
            "srt/vtt/best",
            "--convert-subs",
            "srt",
            "-o",
            output_template,
            url,
        ]
    )


def find_downloaded_subtitle(out_dir: Path) -> Path | None:
    candidates = sorted(out_dir.glob("source*.srt"))
    for path in candidates:
        if path.name not in {"original.srt", "zh-CN.srt"}:
            return path
    return None


def transcribe_with_whisper(video_path: Path, output_srt: Path, audio_path: Path) -> None:
    if not video_path.exists():
        raise PipelineError(f"Expected downloaded video not found: {video_path}")

    run_command(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(audio_path),
        ]
    )

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise PipelineError(
            "No subtitles were found, and faster-whisper is not installed. "
            "Install with: pip install -e '.[whisper]'"
        ) from exc

    model_size = os.environ.get("WHISPER_MODEL", "small")
    model = WhisperModel(model_size, device="auto", compute_type="auto")
    segments, _info = model.transcribe(str(audio_path), vad_filter=True)

    lines: list[str] = []
    for index, segment in enumerate(segments, start=1):
        text = segment.text.strip()
        if not text:
            continue
        lines.extend(
            [
                str(index),
                f"{format_srt_time(segment.start)} --> {format_srt_time(segment.end)}",
                text,
                "",
            ]
        )
    output_srt.write_text("\n".join(lines), encoding="utf-8")


def format_srt_time(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, rem = divmod(millis, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def build_translator(mode: TranslatorMode, model: str | None):
    if mode == "mock":
        return MockTranslator()
    if mode == "gemini" or (mode == "auto" and os.environ.get("GEMINI_API_KEY")):
        return GeminiTranslator(model=model)
    if mode == "openai" or (mode == "auto" and os.environ.get("OPENAI_API_KEY")):
        return OpenAITranslator(model=model)
    if mode == "auto":
        return MockTranslator()
    raise PipelineError(f"Unknown translator mode: {mode}")


class MockTranslator:
    name = "mock"

    def translate_many(self, texts: list[str]) -> list[str]:
        return [f"[待翻译] {text}" for text in texts]


class GeminiTranslator:
    name = "gemini"

    def __init__(self, *, model: str | None) -> None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise PipelineError("GEMINI_API_KEY is required for --translator gemini")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise PipelineError("Missing Python package: google-genai") from exc
        self.client = genai.Client(api_key=api_key)
        self.types = types
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")

    def translate_many(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        results: list[str] = []
        for chunk in chunks(texts, 25):
            results.extend(self._translate_chunk(chunk))
        return results

    def _translate_chunk(self, texts: list[str]) -> list[str]:
        prompt = build_translation_prompt(texts)
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=self.types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
            ),
        )
        return parse_translation_response(response.text or "", len(texts), "Gemini")


class OpenAITranslator:
    name = "openai"

    def __init__(self, *, model: str | None) -> None:
        if not os.environ.get("OPENAI_API_KEY"):
            raise PipelineError("OPENAI_API_KEY is required for --translator openai")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise PipelineError("Missing Python package: openai") from exc
        self.client = OpenAI()
        self.model = model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    def translate_many(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        results: list[str] = []
        for chunk in chunks(texts, 30):
            results.extend(self._translate_chunk(chunk))
        return results

    def _translate_chunk(self, texts: list[str]) -> list[str]:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0,
            messages=[
                {"role": "system", "content": "You are a precise subtitle translator."},
                {"role": "user", "content": build_translation_prompt(texts)},
            ],
        )
        content = response.choices[0].message.content or ""
        return parse_translation_response(content, len(texts), "OpenAI")


def build_translation_prompt(texts: list[str]) -> str:
    return (
        "Translate each subtitle/title string into natural Simplified Chinese. "
        "Preserve names, numbers, punctuation meaning, and line breaks where useful. "
        "Return only a JSON array of strings, with exactly the same length and order.\n\n"
        + json.dumps(texts, ensure_ascii=False)
    )


def parse_translation_response(content: str, expected_len: int, provider: str) -> list[str]:
    cleaned = content.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned.removeprefix("```json").removesuffix("```").strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned.removeprefix("```").removesuffix("```").strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise PipelineError(f"{provider} returned non-JSON translation: {content[:200]}") from exc
    if not isinstance(parsed, list) or len(parsed) != expected_len:
        raise PipelineError(f"{provider} translation length mismatch")
    return [str(item) for item in parsed]


def chunks(items: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def translate_srt(input_path: Path, output_path: Path, translator) -> None:
    cues = parse_srt(input_path.read_text(encoding="utf-8"))
    translated = translator.translate_many([cue["text"] for cue in cues])

    lines: list[str] = []
    for cue, zh_text in zip(cues, translated, strict=True):
        lines.extend([cue["index"], cue["timing"], zh_text, ""])
    output_path.write_text("\n".join(lines), encoding="utf-8")


def parse_srt(content: str) -> list[dict[str, str]]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    blocks = [block.strip() for block in normalized.split("\n\n") if block.strip()]
    cues: list[dict[str, str]] = []
    for block in blocks:
        lines = block.split("\n")
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        cues.append(
            {
                "index": lines[0].strip(),
                "timing": lines[1].strip(),
                "text": "\n".join(line.strip() for line in lines[2:] if line.strip()),
            }
        )
    if not cues:
        raise PipelineError("No valid SRT cues found")
    return cues


def write_upload_draft(path: Path, info: VideoInfo, translator) -> None:
    title_zh = translator.translate_many([info.title])[0]
    description = (info.description or "").strip()
    source_note = f"Source: {info.webpage_url}"
    body = [
        f"# {title_zh}",
        "",
        "## 原始信息",
        "",
        f"- Title: {info.title}",
        f"- Uploader: {info.uploader or 'unknown'}",
        f"- Duration: {info.duration or 'unknown'} seconds",
        f"- {source_note}",
        "",
        "## 中文简介草稿",
        "",
        "请按目标平台规则补充简介、授权说明、标签和分区。",
    ]
    if description:
        body.extend(["", "## 原简介", "", description[:4000]])
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)[:120]


if __name__ == "__main__":
    raise SystemExit(main())
