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

1. Download the video and select only tracks that YouTube lists as non-automatic. Never use YouTube’s auto-generated or auto-translated captions.
2. Use a matching manual track as `original.srt`, or transcribe the audio locally (Handy Parakeet Ultra for French, `faster-whisper` otherwise). If another language has a manual track, keep one as `reference.srt` (prefer English) and pass only time-overlapping reference cues to the translator. The reference never supplies the Chinese timing.
3. Read consecutive source cues together, translate by meaning into Simplified Chinese, and generate a separate non-overlapping Chinese timeline. Word positions inside a source cue are estimated, not audio-aligned.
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

For French YouTube videos, select **Français (fr)** in the workbench or pass `--source-lang fr`. Install the French runtime alongside the existing Whisper fallback:

```bash
uv sync --extra french --extra whisper
```

Manual French subtitles are downloaded first. Only when they are unavailable does the pipeline look for Handy's `parakeet-ultra-Q8_0.gguf` in the local Hugging Face cache. If it is stored elsewhere, set `SUBTITLOR_PARAKEET_MODEL` to the GGUF file path. No model weights are downloaded by this fallback. Chinese translation and bilingual burn-in via the workbench's **导出视频** action are unchanged.

Configure your default translator once. To use your local Pi agent login/model setup:

```bash
subtitlor config
# Default translator: pi
# Default model: enter a Pi model name, or press Enter to use Pi's provider default
```

Run the pipeline:

```bash
subtitlor "https://www.youtube.com/watch?v=VIDEO_ID"
```

For a dependency-only smoke test:

```bash
subtitlor --help
```

Build the local graphical workbench assets once after checkout:

```bash
npm install
npm run build
```

Open the local graphical workbench:

```bash
subtitlor web
```

For development, start the FastAPI backend and Vite frontend together with `up`:

```bash
up
```

## Pi translation

Pi translation lets Subtitlor-9000 use your existing local Pi authentication and model configuration instead of managing a separate API key in this project.

Configure it once:

```bash
subtitlor config
```

The config is stored at:

```text
~/.config/subtitlor-9000/config.json
```

After that, the short command uses the configured translator/model:

```bash
subtitlor "https://www.youtube.com/watch?v=VIDEO_ID"
```

You can still override it for one run:

```bash
subtitlor --translator pi --model "google/gemini-1.5-flash" "https://www.youtube.com/watch?v=VIDEO_ID"
```

Internally, the Pi backend runs Pi in RPC mode with tools and project context disabled. Subtitle batches return Chinese text and source-word boundaries; the program validates coverage and uses the source timing anchors to write `zh-CN.srt`.

## Gemini translation

For the no-paid-API MVP, use a Gemini API key from Google AI Studio. You can export it ahead of time or enter it interactively when running `--translator gemini`:

```bash
export GEMINI_API_KEY="..."
```

Optional model override. If neither `--model` nor `GEMINI_MODEL` is set, the CLI prompts for a model in interactive terminals; press Enter to use `gemini-1.5-flash`.

```bash
export GEMINI_MODEL="gemini-1.5-flash"
```

The default `--translator auto` mode uses Gemini when `GEMINI_API_KEY` exists, then OpenAI when `OPENAI_API_KEY` exists, otherwise mock translation. If you save a local default with `subtitlor config`, that configured translator is used before `auto`.

## OpenAI translation

A ChatGPT subscription is not enough by itself. This CLI needs an OpenAI API key:

```bash
export OPENAI_API_KEY="sk-..."
```

Optional model override:

```bash
export OPENAI_MODEL="gpt-4o-mini"
```

## Graphical workbench

Run a local browser UI for clearer progress, errors, logs, and subtitle review. If you are working from source, build the frontend first with `npm install` and `npm run build`.

```bash
uv run subtitlor web
```

The workbench lets you:

- Start a YouTube processing job from a URL.
- See the current stage and recent logs.
- Open generated projects from `exports/`.
- Enter a dedicated project review page for one video.
- Preview `source.mp4` in the browser.
- Generate missing Chinese subtitles from a verified original. Older YouTube projects without recorded subtitle provenance can still be viewed; to generate a missing translation, process the URL again with the intended source language.
- Review original subtitles next to Chinese subtitles.
- Edit original and Chinese subtitle lines and save edits back to `original.srt` and `zh-CN.srt`.
- Configure a global styled-subtitle preset for size, color, outline, shadow, and bottom position.
- Generate `zh-CN.ass` and, when ffmpeg has libass/subtitles filter support, export `zh-CN-styled.mp4` with burned-in styled subtitles.

The workbench edits subtitle text and global subtitle style. It aligns the original and Chinese tracks by time for preview and bilingual burn-in; saving an edit preserves each track’s own cue boundaries. Existing one-to-one subtitle files do not require migration. Timing is not manually editable.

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

Force Pi translation:

```bash
subtitlor --translator pi "https://www.youtube.com/watch?v=VIDEO_ID"
```

Use a preferred source subtitle language:

```bash
subtitlor --source-lang en "https://www.youtube.com/watch?v=VIDEO_ID"
```

## Notes

- The MVP handles one URL at a time.
- It does not upload to any platform yet.
- It records task output through files, not a database.
- If a video has no downloadable subtitles or subtitle download is rate-limited, install the `whisper` extra with `uv sync --extra whisper` or the run will stop with a clear message.
