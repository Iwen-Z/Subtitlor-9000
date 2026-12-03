# Changelog

All notable changes to Subtitlor-9000 will be documented in this file.

## [0.2.0] - 2026-12-03

### Added

- Export two existing, unencrypted TV5MONDE+ subtitle tracks as individual and bilingual SRT/VTT files from the CLI or workbench, without downloading audio or video.
- Transcribe French audio locally with Handy Parakeet Ultra when no manual French track exists. Word timestamps and measured pauses determine where the French subtitles break.

### Changed

- Use only manual YouTube captions as subtitle sources or translation references. A reference track can clarify meaning but never supplies the Chinese timing.
- Generate Chinese subtitles on their own timeline. The workbench previews, edits and exports both tracks without forcing a one-to-one cue match. Existing projects do not require migration.

### Fixed

- Account for reference text when sizing Pi translation requests and start a fresh session between batches.
- Draw subtitles after enlarging low-resolution video, so small Chinese characters stay legible. Bilingual preview and export respect the project's font weight and translation size. A render with missing glyphs no longer replaces a previous export.

## [0.1.0] - 2026-07-15

### Added

- Initial `subtitlor` CLI for authorized YouTube video processing, subtitle extraction or Whisper fallback, Simplified Chinese translation, and local export files.
- Translator configuration for Pi, Gemini, OpenAI, and mock translation modes.
- Local FastAPI workbench for starting jobs, viewing progress/logs, browsing exported projects, and reviewing generated subtitles.
- React/Tailwind browser UI with dedicated project review pages, source video preview, subtitle synchronization, and per-cue editing.
- Styled subtitle controls, ASS generation, live bilingual subtitle overlay, and background styled-video export progress.
- Global workbench header with active background task list for project creation, missing-translation generation, and styled-video exports.
- Project management actions for deleting local exports and generating missing Chinese subtitles from existing `original.srt` files.
- Design system documentation and project map for the local MVP architecture.

### Changed

- Reworked the workbench into separate frontend pages and shared API helpers.
- Improved project page layout, subtitle density, save/export controls, and neutral visual states.
- Updated subtitle style defaults for larger video-oriented rendering and migrated legacy style values.

### Fixed

- Tightened subtitle style normalization and font-size ranges.
- Preserved export results across page refresh by reconnecting project pages to the latest styled-video job.
