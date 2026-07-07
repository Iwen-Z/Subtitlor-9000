# Subtitlor-9000

A local MVP pipeline for exporting an authorized YouTube video with Chinese subtitles.

> Use this only for videos you own, are authorized to reuse, or that have compatible licenses.

## What it does

Given a YouTube URL, it creates:

```text
exports/<video-id>/
  source.mp4
  original.srt
  zh-CN.srt
  metadata.json
  upload-draft.md
```

Flow:

1. Download video and available subtitles with `yt-dlp`.
2. If no subtitle is available, transcribe audio with `faster-whisper`.
3. Translate subtitle cues into Simplified Chinese.
4. Write a local upload draft.

## First-time setup

This project uses `uv` for Python environment and dependency management.

Install system tools:

```bash
brew install yt-dlp ffmpeg
```

Install Python dependencies and activate the project environment:

```bash
cd ~/DevLab/Subtitlor-9000
uv sync
source .venv/bin/activate
```

After activation, use `subtitlor` directly. If you open a new terminal, run `source .venv/bin/activate` again from the project directory.

If you want Whisper transcription fallback for videos without downloadable subtitles:

```bash
uv sync --extra whisper
source .venv/bin/activate
```

Set a Gemini API key for translation:

```bash
export GEMINI_API_KEY="..."
```

Run the pipeline:

```bash
subtitlor --translator gemini "https://www.youtube.com/watch?v=VIDEO_ID"
```

For a dependency-only smoke test:

```bash
subtitlor --help
```

## Gemini translation

For the no-paid-API MVP, use a Gemini API key from Google AI Studio:

```bash
export GEMINI_API_KEY="..."
```

Optional model override:

```bash
export GEMINI_MODEL="gemini-1.5-flash"
```

The default `--translator auto` mode uses Gemini when `GEMINI_API_KEY` exists, then OpenAI when `OPENAI_API_KEY` exists, otherwise mock translation.

## OpenAI translation

A ChatGPT subscription is not enough by itself. This CLI needs an OpenAI API key:

```bash
export OPENAI_API_KEY="sk-..."
```

Optional model override:

```bash
export OPENAI_MODEL="gpt-4o-mini"
```

## Usage

```bash
subtitlor "https://www.youtube.com/watch?v=VIDEO_ID"
```

Force mock translation:

```bash
subtitlor --translator mock "https://www.youtube.com/watch?v=VIDEO_ID"
```

Force Gemini translation:

```bash
subtitlor --translator gemini "https://www.youtube.com/watch?v=VIDEO_ID"
```

Force OpenAI translation:

```bash
subtitlor --translator openai "https://www.youtube.com/watch?v=VIDEO_ID"
```

Use a preferred source subtitle language:

```bash
subtitlor --source-lang en "https://www.youtube.com/watch?v=VIDEO_ID"
```

## Notes

- The MVP handles one URL at a time.
- It does not upload to any platform yet.
- It records task output through files, not a database.
- If a video has no downloadable subtitles, install the `whisper` extra or the run will stop with a clear message.
