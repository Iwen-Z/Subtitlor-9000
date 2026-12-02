from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from array import array
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from .french_cues import energy_frames, pause_aligned_srt
from .segmentation import SubtitleError, translated_blocks

TranslatorMode = Literal["auto", "mock", "gemini", "openai", "pi"]

CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "subtitlor-9000" / "config.json"
PI_TRANSLATOR_SYSTEM_PROMPT = (
    "You are a subtitle translation engine. Translate strings into natural Simplified Chinese. "
    "Preserve names, numbers, punctuation meaning, and line breaks where useful. "
    "Return only valid JSON. Do not explain your work."
)


@dataclass(frozen=True)
class VideoInfo:
    video_id: str
    title: str
    uploader: str | None
    duration: int | None
    webpage_url: str
    description: str | None
    manual_languages: tuple[str, ...] = ()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv and argv[0] == "config":
            return configure_command(argv[1:])
        if argv and argv[0] == "tv5":
            from .tv5 import tv5_command

            return tv5_command(argv[1:])
        if argv and argv[0] == "web":
            from subtitlor9000.web import web_command

            return web_command(argv[1:])

        config = load_config()
        parser = argparse.ArgumentParser(
            prog="subtitlor",
            description="Export an authorized YouTube video with Chinese subtitles. Use `subtitlor tv5 --help` for TV5MONDE+ subtitle extraction; `subtitlor config` for local defaults.",
        )
        parser.add_argument("url", help="YouTube video URL that you have rights to process")
        parser.add_argument("--out-dir", default="exports", help="Export root directory")
        parser.add_argument(
            "--translator",
            choices=["auto", "mock", "gemini", "openai", "pi"],
            default=None,
            help="Translation backend. Defaults to SUBTITLOR_TRANSLATOR, local config, then auto.",
        )
        parser.add_argument(
            "--model",
            default=None,
            help="Translation model override. Defaults to TRANSLATION_MODEL, matching local config, or provider defaults.",
        )
        parser.add_argument(
            "--source-lang",
            default="en",
            help="Preferred source subtitle language for yt-dlp, e.g. en, ja, es",
        )
        args = parser.parse_args(argv)

        translator = resolve_translator(args.translator, config)
        model = resolve_model(args.model, translator, config)
        project = Pipeline(
            url=args.url,
            export_root=Path(args.out_dir),
            translator=translator,
            model=model,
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


def load_config() -> dict[str, str]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PipelineError(f"Invalid config JSON: {CONFIG_PATH}") from exc
    if not isinstance(data, dict):
        raise PipelineError(f"Config must be a JSON object: {CONFIG_PATH}")
    return {str(key): str(value) for key, value in data.items() if value is not None}


def save_config(config: dict[str, str]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_translator(cli_translator: str | None, config: dict[str, str]) -> TranslatorMode:
    translator = cli_translator or os.environ.get("SUBTITLOR_TRANSLATOR") or config.get("translator") or "auto"
    if translator not in {"auto", "mock", "gemini", "openai", "pi"}:
        raise PipelineError(f"Unknown translator mode in config/env: {translator}")
    return translator  # type: ignore[return-value]


def resolve_model(cli_model: str | None, translator: TranslatorMode, config: dict[str, str]) -> str | None:
    if cli_model:
        return cli_model
    env_model = os.environ.get("TRANSLATION_MODEL")
    if env_model:
        return env_model
    if translator == config.get("translator"):
        return config.get("model")
    return None


def configure_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="subtitlor config",
        description="Configure local Subtitlor-9000 defaults.",
    )
    parser.add_argument("--translator", choices=["auto", "mock", "gemini", "openai", "pi"])
    parser.add_argument("--model", help="Default model for the configured translator")
    args = parser.parse_args(argv)

    config = load_config()
    if args.translator:
        translator = args.translator
    elif sys.stdin.isatty():
        translator = prompt_choice(
            "Default translator",
            ["pi", "auto", "mock", "gemini", "openai"],
            config.get("translator", "pi"),
        )
    else:
        raise PipelineError("Run in an interactive terminal or pass --translator")

    if args.model is not None:
        model = args.model.strip()
    elif sys.stdin.isatty():
        current_model = config.get("model", "")
        model = input(f"Default model for {translator} [{current_model or 'provider default'}]: ").strip() or current_model
    else:
        model = config.get("model", "")

    new_config = {"translator": translator}
    if model:
        new_config["model"] = model
    save_config(new_config)
    print(f"Saved config: {CONFIG_PATH}")
    print(f"Default translator: {translator}")
    if model:
        print(f"Default model: {model}")
    else:
        print("Default model: provider default")
    return 0


def prompt_choice(label: str, choices: list[str], default: str) -> str:
    choices_text = "/".join(choices)
    while True:
        value = input(f"{label} ({choices_text}) [{default}]: ").strip() or default
        if value in choices:
            return value
        print(f"Please choose one of: {choices_text}", file=sys.stderr)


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
        self.translator: TranslatorMode = translator
        self.model = model
        self.source_lang = source_lang

    def run(self) -> Path:
        require_command("yt-dlp")
        require_command("ffmpeg")

        info = fetch_info(self.url)
        out_dir = self.export_root / safe_name(info.video_id)
        out_dir.mkdir(parents=True, exist_ok=True)

        metadata = {**info.__dict__, 'source_lang': self.source_lang, 'subtitle_source': 'pending', 'reference_lang': None}
        write_json(out_dir / "metadata.json", metadata)
        download_video(self.url, out_dir)
        primary, reference = select_manual_tracks(info.manual_languages, self.source_lang)
        original_srt = out_dir / "original.srt"
        has_primary = primary is not None and download_manual_track(self.url, primary, original_srt)
        if not has_primary:
            audio_path = out_dir / "audio.wav"
            extract_audio(out_dir / "source.mp4", audio_path)
            if self.source_lang.lower().split("-")[0] == "fr":
                transcribe_french(audio_path, original_srt)
            else:
                transcribe_with_whisper(audio_path, original_srt)
        metadata['subtitle_source'] = 'youtube-manual' if has_primary else 'local-transcription'
        if reference and download_manual_track(self.url, reference, out_dir / 'reference.srt'):
            metadata['reference_lang'] = reference
        write_json(out_dir / 'metadata.json', metadata)

        translator = build_translator(self.translator, self.model)
        try:
            zh_srt = out_dir / "zh-CN.srt"
            translate_srt(original_srt, zh_srt, translator)
            write_upload_draft(out_dir / "upload-draft.md", info, translator)
        finally:
            close = getattr(translator, "close", None)
            if close is not None:
                close()

        return out_dir


def require_command(command: str) -> None:
    if shutil.which(command) is None:
        raise PipelineError(f"Missing required command: {command}")


def run_command(
    args: list[str],
    *,
    cwd: Path | None = None,
    show_progress: bool = False,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            cwd=cwd,
            check=True,
            text=True,
            stdout=None if show_progress else subprocess.PIPE,
            stderr=None if show_progress else subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        stdout = (exc.stdout or "").strip()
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
        manual_languages=tuple(tag for tag in (data.get('subtitles') or {})
                               if tag != 'live_chat' and re.fullmatch(r'[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*', tag)),
    )


def download_video(url: str, out_dir: Path) -> None:
    output_template = str(out_dir / "source.%(ext)s")
    base_args = yt_dlp_base_args(output_template)

    print("Downloading video with yt-dlp...", file=sys.stderr)
    run_command(
        base_args
        + [
            '--no-write-subs', '--no-write-auto-subs',
            "-f",
            "bv*+ba/b",
            "--merge-output-format",
            "mp4",
            url,
        ],
        show_progress=True,
    )


def select_manual_tracks(languages: tuple[str, ...], selected: str) -> tuple[str | None, str | None]:
    selected = selected.lower()
    root = selected.split('-')[0]
    matching = [tag for tag in languages if tag.lower().split('-')[0] == root]
    primary = min(matching, key=lambda tag: (tag.lower() != selected, tag.lower() != root, tag), default=None)
    others = [tag for tag in languages if tag not in matching]
    reference = min(others, key=lambda tag: (tag.lower().split('-')[0] != 'en', tag), default=None)
    return primary, reference


def download_manual_track(url: str, language: str, destination: Path) -> bool:
    # Never discover tracks by globbing a project containing old automatic subtitles.
    with TemporaryDirectory(dir=destination.parent) as temp:
        try:
            print(f'Downloading subtitles with yt-dlp (manual: {language})...', file=sys.stderr)
            run_command(yt_dlp_base_args(str(Path(temp) / 'track.%(ext)s')) + [
                '--skip-download', '--write-subs', '--no-write-auto-subs', '--sub-langs', language,
                '--sub-format', 'srt/vtt/best', '--convert-subs', 'srt', url,
            ], show_progress=True)
            track = Path(temp) / f'track.{language}.srt'
            if track.is_file():
                parse_srt(track.read_text(encoding='utf-8-sig'))
                track.replace(destination)
                return True
        except PipelineError:
            pass
    print(f'Warning: manual {language} subtitles unavailable; not using this track.', file=sys.stderr)
    return False


def yt_dlp_base_args(output_template: str) -> list[str]:
    args = ["yt-dlp", "--no-playlist", "-o", output_template]
    node_path = shutil.which("node")
    if node_path:
        args.extend(["--js-runtimes", f"node:{node_path}"])
    return args


def extract_audio(video_path: Path, audio_path: Path) -> None:
    if not video_path.exists():
        raise PipelineError(f"Expected downloaded video not found: {video_path}")

    print("Extracting audio with ffmpeg...", file=sys.stderr)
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
        ],
        show_progress=True,
    )



def french_model_path() -> Path:
    override = os.environ.get("SUBTITLOR_PARAKEET_MODEL")
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return path
        raise PipelineError(f"SUBTITLOR_PARAKEET_MODEL file not found: {path}")

    hf_home = Path(os.environ.get("HF_HOME", "~/.cache/huggingface")).expanduser()
    hub = Path(os.environ.get("HF_HUB_CACHE", hf_home / "hub")).expanduser()
    snapshots = hub / "models--handy-computer--parakeet-ultra-gguf" / "snapshots"
    for path in sorted(snapshots.glob("*/parakeet-ultra-Q8_0.gguf"), reverse=True):
        if path.is_file():
            return path
    raise PipelineError("Handy Parakeet Ultra Q8_0 not found; set SUBTITLOR_PARAKEET_MODEL to its local GGUF path.")


def transcribe_french(audio_path: Path, output_srt: Path) -> None:
    model_path = french_model_path()
    try:
        import transcribe_cpp
    except (ImportError, OSError) as exc:
        raise PipelineError("Missing French transcription runtime. Install with: uv sync --extra french --extra whisper") from exc

    print("Transcribing audio with Parakeet Ultra (fr)...", file=sys.stderr)
    try:
        pcm = array("f")
        levels = []
        with wave.open(str(audio_path), "rb") as audio:
            if (audio.getframerate(), audio.getsampwidth(), audio.getnchannels()) != (16000, 2, 1):
                raise PipelineError('Expected 16 kHz mono PCM16 for French transcription')
            while frames := audio.readframes(16000 * 30):
                samples = array("h", frames)
                if sys.byteorder != "little":
                    samples.byteswap()
                levels.extend(energy_frames(samples))
                pcm.extend(sample / 32768.0 for sample in samples)
        with transcribe_cpp.Model(str(model_path)) as model, model.session() as session:
            result = session.run(pcm, timestamps="word", language="fr")
        words = [(w.t0_ms, w.t1_ms, w.text) for w in result.words]
        content = pause_aligned_srt(words, levels)
    except Exception as exc:
        raise PipelineError(f"French transcription failed: {exc}") from exc

    write_word_timed_srt(output_srt, content, words)


def write_word_timed_srt(output_srt, content, words):
    data = content.encode('utf-8')
    with TemporaryDirectory(dir=output_srt.parent) as temp:
        srt = Path(temp) / 'track.srt'
        anchors = Path(temp) / 'track.words.json'
        srt.write_bytes(data)
        write_json(anchors, {'srt_sha256': hashlib.sha256(data).hexdigest(), 'words': words})
        anchors.replace(output_srt.with_suffix('.words.json'))
        srt.replace(output_srt)


def transcribe_with_whisper(audio_path: Path, output_srt: Path) -> None:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise PipelineError(
            "No subtitles were found, and faster-whisper is not installed. "
            "Install with: uv sync --extra whisper"
        ) from exc

    model_size = os.environ.get("WHISPER_MODEL", "small")
    try:
        print(f"Loading Whisper model ({model_size})...", file=sys.stderr)
        model = WhisperModel(model_size, device="auto", compute_type="auto")
        print("Transcribing audio with Whisper...", file=sys.stderr)
        segments, info = model.transcribe(str(audio_path), vad_filter=True)
    except ImportError as exc:
        raise PipelineError(
            "Whisper transcription dependencies are incomplete. "
            "Install with: uv sync --extra whisper"
        ) from exc
    except Exception as exc:
        raise PipelineError(f"Whisper transcription failed: {exc}") from exc

    duration = getattr(info, "duration", 0) or 0
    last_percent = -1
    lines: list[str] = []
    for index, segment in enumerate(segments, start=1):
        if duration:
            percent = min(100, int(segment.end / duration * 100))
            if percent != last_percent:
                print(f"\rWhisper transcription: {percent:3d}%", end="", file=sys.stderr, flush=True)
                last_percent = percent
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
    if duration:
        print("\rWhisper transcription: 100%", file=sys.stderr)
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
    if mode == "pi":
        return PiTranslator(model=model)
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
        api_key = get_gemini_api_key()
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise PipelineError("Missing Python package: google-genai") from exc
        self.client = genai.Client(api_key=api_key)
        self.types = types
        self.model = get_gemini_model(model)

    def translate_many(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        results: list[str] = []
        for chunk in chunks(texts, 25):
            results.extend(self._translate_chunk(chunk))
        return results

    def _translate_chunk(self, texts: list[str]) -> list[str]:
        return parse_translation_response(self.request_json(build_translation_prompt(texts)), len(texts), "Gemini")

    def request_json(self, prompt: str) -> str:
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=self.types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
            ),
        )
        return response.text or ""


def get_gemini_api_key() -> str:
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        return api_key
    if sys.stdin.isatty():
        api_key = getpass.getpass("Gemini API key: ").strip()
        if api_key:
            return api_key
    raise PipelineError("GEMINI_API_KEY is required for --translator gemini")


def get_gemini_model(model: str | None) -> str:
    if model:
        return model
    env_model = os.environ.get("GEMINI_MODEL")
    if env_model:
        return env_model
    default_model = "gemini-1.5-flash"
    if sys.stdin.isatty():
        prompted_model = input(f"Gemini model [{default_model}]: ").strip()
        if prompted_model:
            return prompted_model
    return default_model


class EmptyPiReply(PipelineError):
    """Pi explicitly stopped normally without returning any text."""


def pi_error_summary(detail: object) -> str:
    # Provider errors can echo headers, prompts or signed URLs. Only expose known categories.
    text = str(detail).lower()
    categories = [
        (r'rate.limit|too many requests|\b429\b', 'rate limited'),
        (r'unauthori[sz]ed|authenticat|invalid.api.key|not logged in|\b401\b', 'authentication failed'),
        (r'forbidden|permission.denied|\b403\b', 'permission denied'),
        (r'quota|billing|usage.limit', 'quota or billing limit'),
        (r'context.{0,12}(length|limit|window)|too many tokens', 'context limit exceeded'),
        (r'timeout|timed out', 'request timed out'),
        (r'connection|network|fetch failed|econnreset', 'connection failed'),
        (r'overloaded|unavailable|\b50[0234]\b', 'service unavailable'),
    ]
    for pattern, summary in categories:
        if re.search(pattern, text):
            return summary
    return 'unclassified provider or RPC error (details withheld)'


class PiTranslator:
    name = "pi"

    def __init__(self, *, model: str | None) -> None:
        if shutil.which("pi") is None:
            raise PipelineError("Missing required command: pi")
        args = [
            "pi",
            "--mode",
            "rpc",
            "--no-session",
            "--no-tools",
            "--no-context-files",
            "--no-skills",
            "--no-prompt-templates",
            "--no-extensions",
            "--thinking",
            "off",
            "--system-prompt",
            PI_TRANSLATOR_SYSTEM_PROMPT,
        ]
        if model:
            args.extend(["--model", model])
        self.process = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.request_index = 0

    def translate_many(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        results: list[str] = []
        for chunk in chunks(texts, 10):
            results.extend(self._translate_chunk(chunk))
            print(f"\rPi translation: {len(results)}/{len(texts)}", end="", file=sys.stderr, flush=True)
        print(file=sys.stderr)
        return results

    def _translate_chunk(self, texts: list[str]) -> list[str]:
        prompt = build_translation_prompt(texts)
        content = self.request_json(prompt)
        try:
            return parse_translation_response(content, len(texts), "Pi")
        except PipelineError as exc:
            if len(texts) == 1:
                raise
            print(
                f"\nWarning: Pi returned an invalid translation batch ({exc}); splitting batch and retrying.",
                file=sys.stderr,
            )
            midpoint = len(texts) // 2
            return self._translate_chunk(texts[:midpoint]) + self._translate_chunk(texts[midpoint:])

    def request_json(self, prompt: str) -> str:
        try:
            return self._prompt(prompt)
        except EmptyPiReply:
            print('Pi returned an empty translation; retrying this request once.', file=sys.stderr)
        return self._prompt(prompt)

    def _prompt(self, prompt: str) -> str:
        stdin = self.process.stdin
        stdout = self.process.stdout
        if stdin is None or stdout is None or self.process.poll() is not None:
            raise PipelineError(self._startup_error() or "Pi RPC process is not running")

        # The prompt already contains its own neighbouring dialogue. Keeping earlier
        # batches in the RPC session would defeat the reference-aware prompt budget.
        if self.request_index:
            reset_id = f'reset-{self.request_index}'
            try:
                stdin.write(json.dumps({'id': reset_id, 'type': 'new_session'}) + '\n')
                stdin.flush()
                for line in stdout:
                    reply = json.loads(line)
                    if reply.get('id') == reset_id and reply.get('type') == 'response':
                        if not reply.get('success') or (reply.get('data') or {}).get('cancelled'):
                            raise PipelineError('Pi could not start an independent translation request')
                        break
                else:
                    raise PipelineError('Pi RPC stopped before starting a fresh session')
            except (BrokenPipeError, ValueError) as exc:
                raise PipelineError('Pi RPC session reset failed') from exc
        self.request_index += 1
        request_id = f"translate-{self.request_index}"
        command = {"id": request_id, "type": "prompt", "message": prompt}
        try:
            stdin.write(json.dumps(command, ensure_ascii=False) + "\n")
            stdin.flush()
        except BrokenPipeError as exc:
            raise PipelineError(self._startup_error() or "Pi RPC process stopped") from exc

        parts: list[str] = []
        message: dict = {}
        waits_for_settled = False
        while True:
            line = stdout.readline()
            if not line:
                raise PipelineError(self._startup_error() or "Pi RPC process ended before returning a translation")
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PipelineError('Pi RPC returned non-JSON output') from exc

            kind = event.get('type')
            if kind == 'response' and event.get('id') == request_id:
                if not event.get('success'):
                    raise PipelineError(f"Pi RPC prompt failed: {pi_error_summary(event.get('error'))}")
                disposition = (event.get('data') or {}).get('disposition')
                if disposition == 'handled':
                    raise PipelineError('Pi handled the prompt without starting a translation')
                waits_for_settled = disposition in ('started', 'queued')
            elif kind == 'agent_start' or (kind == 'message_start' and event.get('message', {}).get('role') == 'assistant'):
                parts.clear()
                message = {}
            elif kind == 'message_end' and event.get('message', {}).get('role') == 'assistant':
                message = event['message']
            elif kind == 'message_update':
                delta = event.get("assistantMessageEvent", {})
                if delta.get("type") == "text_delta":
                    parts.append(str(delta.get("delta", "")))
                elif delta.get("type") == "error":
                    message = dict(delta.get('error') or {}, stopReason=delta.get('reason', 'error'))
            elif kind in ('agent_end', 'agent_settled'):
                if kind == 'agent_end':
                    message = next((m for m in reversed(event.get('messages') or [])
                                    if isinstance(m, dict) and m.get('role') == 'assistant'), message)
                    if waits_for_settled or event.get('willRetry'):
                        continue
                if event.get('aborted'):
                    raise PipelineError('Pi translation was aborted')
                reason = message.get('stopReason')
                if reason not in (None, 'stop') or message.get('errorMessage'):
                    label = reason if reason in ('aborted', 'length', 'error', 'toolUse', 'deferred', 'pending') else 'error'
                    raise PipelineError(f"Pi translation failed ({label}): {pi_error_summary(message.get('errorMessage'))}")
                content = pi_message_text(message) or ''.join(parts).strip()
                if content:
                    return content
                if reason == 'stop':
                    raise EmptyPiReply('Pi returned an empty translation')
                raise PipelineError('Pi ended without an assistant translation or normal stop reason')
            elif event.get("type") == "extension_ui_request":
                raise PipelineError("Pi requested interactive extension UI while translating")

    def _startup_error(self) -> str:
        if self.process.poll() is None or self.process.stderr is None:
            return ""
        detail = self.process.stderr.read().strip()
        return pi_error_summary(detail) if detail else ''

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def pi_message_text(message: dict) -> str:
    content = message.get('content')
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return ''.join(item['text'] for item in content if isinstance(item, dict)
                       and item.get('type') == 'text' and isinstance(item.get('text'), str)).strip()
    return ''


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
        return parse_translation_response(self.request_json(build_translation_prompt(texts)), len(texts), "OpenAI")

    def request_json(self, prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0,
            messages=[
                {"role": "system", "content": "You are a precise subtitle translator."},
                {"role": "user", "content": prompt},
            ],
        )
        return response.choices[0].message.content or ""


def build_translation_prompt(texts: list[str]) -> str:
    count = len(texts)
    return (
        "Translate each subtitle/title string into natural Simplified Chinese. "
        "Preserve names, numbers, punctuation meaning, and line breaks where useful. "
        f"The input is a JSON array with exactly {count} items. "
        f"Return only a JSON array of exactly {count} strings, in the same order. "
        "Do not merge, omit, add, number, or explain any item. "
        "If an input item is empty or repeated, still return one corresponding string for it.\n\n"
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
    if not isinstance(parsed, list):
        raise PipelineError(f"{provider} translation was not a JSON array")
    if len(parsed) != expected_len:
        raise PipelineError(f"{provider} translation length mismatch: expected {expected_len}, got {len(parsed)}")
    return [str(item) for item in parsed]


def chunks(items: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def probe_media_duration(project_dir: Path, input_name: str) -> float | None:
    if shutil.which("ffprobe") is None:
        return None
    process = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", input_name],
        cwd=project_dir,
        text=True,
        capture_output=True,
    )
    if process.returncode != 0:
        return None
    try:
        duration = float(process.stdout.strip())
    except ValueError:
        return None
    return duration if duration > 0 else None


def translate_srt(input_path: Path, output_path: Path, translator) -> None:
    project = input_path.parent
    metadata_path = project / 'metadata.json'
    try:
        metadata = json.loads(metadata_path.read_text(encoding='utf-8')) if metadata_path.exists() else {}
    except (OSError, ValueError) as exc:
        raise PipelineError('无法读取项目元数据，不能确认字幕来源。') from exc
    if not isinstance(metadata, dict):
        raise PipelineError('项目元数据格式无效，不能确认字幕来源。')
    reference = None
    if metadata.get('webpage_url') or metadata.get('subtitle_source') or any(project.glob('source.*.srt')):
        if metadata.get('subtitle_source') not in ('youtube-manual', 'local-transcription'):
            raise PipelineError('原字幕来源未经确认。请用视频链接和源语言重新处理，不会使用旧的 YouTube 自动字幕。')
        if language := metadata.get('reference_lang'):
            ref_path = project / 'reference.srt'
            if ref_path.is_file():
                reference = (language, parse_srt(ref_path.read_text(encoding='utf-8-sig')))
            else:
                print('Warning: reference.srt missing; translating the source track alone.', file=sys.stderr)
    source_data = input_path.read_bytes()
    cues = parse_srt(source_data.decode('utf-8-sig'))
    words = None
    anchor_path = input_path.with_suffix('.words.json')
    if metadata.get('subtitle_source') == 'local-transcription' and anchor_path.is_file():
        try:
            anchors = json.loads(anchor_path.read_text(encoding='utf-8'))
            # Never reintroduce pre-edit ASR text after a workbench correction.
            if anchors['srt_sha256'] == hashlib.sha256(source_data).hexdigest():
                words = anchors['words']
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise PipelineError('Invalid ASR word timing file') from exc
    duration = probe_media_duration(input_path.parent, 'source.mp4')
    print("Translating subtitles...", file=sys.stderr)
    try:
        blocks = translated_blocks(cues, translator, round(duration * 1000) if duration else None, reference=reference, words=words)
        content = '\n\n'.join(f'{i}\n{timing}\n{text}' for i, (timing, text) in enumerate(blocks, 1))
    except SubtitleError as exc:
        raise PipelineError(str(exc)) from exc
    output_path.write_text(content + '\n', encoding='utf-8')


def parse_srt(content: str) -> list[dict[str, str]]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    blocks = [block.strip() for block in normalized.split("\n\n") if block.strip()]
    cues: list[dict[str, str]] = []
    for block in blocks:
        lines = block.split("\n")
        if len(lines) < 2 or "-->" not in lines[1]:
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
