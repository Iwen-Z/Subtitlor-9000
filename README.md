# Subtitlor-9000

A local MVP pipeline for exporting an authorized YouTube video with Chinese subtitles, plus a subtitle-only extractor for TV5MONDE+.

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
3. Read consecutive source cues together, translate by meaning into Simplified Chinese, and generate a separate non-overlapping Chinese timeline. Local French transcription uses ASR word timestamps and short-time audio levels to cut `original.srt` at word boundaries near pauses. Translation reuses the matching `original.words.json`; sources without matching word timing use estimates inside each cue. With a reference track, the batch size accounts for the full prompt, including the reference.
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

## TV5MONDE+ 双语字幕提取

只提取网站已有的两条未加密字幕，不下载电影音视频、不调用翻译服务，也不解密 DRM。默认语言是法语和英语；还可选择影片提供的德语、西班牙语、阿拉伯语或罗马尼亚语。

### 工作台

1. 点击“新建项目”，选择“TV5MONDE+ 双语字幕提取”。
2. 首次使用时，把表单里的“提取 TV5 字幕”链接拖到浏览器书签栏。
3. 在同一个浏览器中打开 TV5MONDE+ 影片的实际播放页，播放几秒，然后点击该书签。
4. 书签会在新标签页打开本地工作台并填入播放清单。选择两种语言，点击“开始”。保持本地工作台服务运行，并在用于创建书签的同一地址/端口访问它。
5. 完成后，首页项目卡片提供单语和合并双语的 `.vtt` / `.srt` 下载。把 `subtitles.fr-en.vtt` 手动加载到 asbplayer，并关闭 TV5 原生字幕即可。

书签仅查看已加载的公开媒体资源地址，不读取 Cookie、登录凭据或音视频内容；链接中的查询参数不会传回工作台。某些网站 CSP 或浏览器设置可能阻止书签脚本，此时可手动粘贴 `https://vod.tv5mondeplus.com/.../.mpd` 播放清单链接。普通影片页面 URL 暂不支持自动解析，`sprites/sprite.vtt` 也不是对白字幕。

### CLI

```bash
subtitlor tv5 'https://vod.tv5mondeplus.com/.../.mpd'
# 指定两种不同的字幕语言和输出根目录
subtitlor tv5 'https://vod.tv5mondeplus.com/.../.mpd' --languages fr,en --out-dir exports
```

每次提取创建独立目录，避免覆盖以前的文件：

```text
exports/tv5-<asset-id>-fr-en-<unique-id>/
  subtitles.fr.vtt
  subtitles.fr.srt
  subtitles.en.vtt
  subtitles.en.srt
  subtitles.fr-en.vtt
  subtitles.fr-en.srt
  metadata.json
```

两条字幕按各自的时间轴合并，而不是按行号强行配对。仅支持 TV5 媒体域名上的无授权参数、单 Period 点播 DASH `wvtt` 分段；语言缺失、字幕加密、清单失效或不支持的封装会报错，不会回退到下载视频或语音识别。音视频可以有 DRM，但字幕轨道本身必须未加密。

从源码更新后，先运行 `uv sync --extra whisper`（保留原有转录能力）；开发模式使用 `up`。通过 `subtitlor web` 使用静态工作台时，需先运行 `npm run build`，并重启后端以加载新接口。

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
