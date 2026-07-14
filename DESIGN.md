---
version: alpha
name: Subtitlor Workbench
description: Light Apple-inspired local workbench design system for subtitle processing and review.
colors:
  primary: "#1D1D1F"
  background: "#F5F5F7"
  panel: "#FFFFFF"
  panelSubtle: "#F5F5F7"
  surfaceInput: "#FBFBFD"
  surfaceLog: "#111318"
  border: "rgba(0, 0, 0, 0.10)"
  borderSubtle: "rgba(0, 0, 0, 0.07)"
  text: "#1D1D1F"
  textMuted: "#6E6E73"
  sourceText: "#424245"
  logText: "#D7E1F5"
  danger: "#D70015"
typography:
  body:
    fontSize: 1rem
    fontWeight: 400
    lineHeight: 1.5
  heading:
    fontSize: 1.5rem
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  section-title:
    fontSize: 1.25rem
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.015em"
  label:
    fontSize: 1rem
    fontWeight: 600
    lineHeight: 1.4
rounded:
  button: 6px
  input: 12px
  card: 16px
  panel: 22px
  pill: 999px
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 20px
  page: 20px
components:
  panel:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    rounded: "{rounded.panel}"
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "#FFFFFF"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
    padding: "6px 12px"
  button-secondary:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
    padding: "6px 12px"
  input:
    backgroundColor: "{colors.surfaceInput}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: "0 12px"
    height: 42px
  subtitle-editor:
    backgroundColor: "{colors.surfaceInput}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: "10px 11px"
---

# Subtitlor Workbench Design System

## Overview

Subtitlor-9000 is a local subtitle processing and review workbench. The interface should be simple, light, and functional: closer to a calm macOS utility than a marketing page.

The UI should show only task-relevant content: create a project, see status, inspect logs, open generated projects, preview video, edit subtitles, and save. Avoid large promotional headings, feature explainers, decorative copy, and non-functional modules.

## Colors

Use a light neutral page background with white panels. `primary` is a dark neutral action color reserved for primary buttons such as creating a project, starting processing, and saving subtitles. Do not introduce chromatic accent colors for ordinary links, active rows, focus rings, progress bars, hover states, or passive status indicators.

Use neutral surfaces, borders, and text for saved, unsaved, running, queued, selected, and progress states. `danger` is the only chromatic semantic color and is reserved for errors or destructive feedback. Logs remain on a dark console surface to preserve readability. Subtitle source text uses `sourceText`; editable translated text uses primary `text`.

## Typography

Use the browser default font globally with a 12px root base size. Typography tokens should be expressed relative to that base, so headings, section titles, labels, and utility text scale from the same baseline instead of hard-coding independent pixel sizes. Headings are compact and workbench-like, not hero-sized. Section titles should remain small and clear. Labels are small and semibold.

## Layout

Use a simple sticky global top bar and compact cards. The same header appears across pages: the left side shows the Subtitlor-9000 brand as the home link, while the right side exposes a task-list icon for all active background work. The task popover should read as a compact status list with smaller text than page content and may include project creation, missing-subtitle translation, and video export tasks. The home page defaults to a workbench view with status, projects, and logs. The new-project form opens in a centered modal dialog when the user clicks “新建项目”; the modal state is represented in the URL as `?new=1` so refresh preserves it.

The project page uses a YouTube-like watch layout on wide screens: the video, title, save/export controls, and export results live in the main left column; the subtitle list replaces the recommendation rail in a narrower right column. The video should not sit inside an extra white panel; use the video frame's own black rounded container as the visual boundary. Keep the page container wide and the right subtitle rail narrow enough that the video remains the dominant region. The page may scroll vertically, while the right subtitle rail should stay visible with sticky positioning on desktop so playback synchronization remains useful.

On narrow screens, stack the video/details column and subtitle rail into one column. Keep the subtitle list scrollable within a bounded height so editing remains reachable without horizontal scrolling.

## Elevation & Depth

Use subtle borders and soft shadows only for major panels. Sticky bars may use a translucent light background with blur. Do not add heavy or decorative shadows.

## Shapes

Use rounded panels, cards, and controls to create a calm utility feel. Buttons use a small radius and should stay lighter than panels; avoid pill buttons unless a future workflow specifically needs stronger emphasis. Inputs and subtitle textareas use smaller rounded corners for precision.

## Components

Use shared project-level button classes for consistency. Primary buttons use the dark neutral action color with white text. Secondary buttons use a white surface, neutral border, and dark text. Text links should stay neutral by default and rely on placement, weight, or underline instead of accent color.

Inputs use light surfaces, clear borders, and a neutral focus ring. Subtitle textareas must stay resizable and readable.

Project cards are compact controls containing title and essential metadata. They may expose a low-emphasis delete action that opens a confirmation dialog showing the project title and ID before deleting local files. If a project has original subtitles but no Chinese subtitles, the card may expose a compact “生成中文字幕” action with inline task status. Project metadata on the review page should be dense and property-list-like, with small spacing and minimal padding. Logs use a dark console card.

Subtitle rows support video synchronization. Each subtitle item is a high-density vertical card: small timing first, source text second, normal translated text below, with tight internal spacing so more cues fit on screen. The right subtitle rail should use regular reading typography; subtitle styling controls affect the video overlay, ASS export, and explicit style preview, not the list text. Subtitle text is read-only by default; each item has its own low-emphasis borderless text edit action inline with the timing row rather than occupying a separate action row. When a row is editing, both original and translated text become editable, and the page-level save action writes the original text back to `original.srt` and translated text back to `zh-CN.srt`. The current cue should be visibly highlighted with a neutral left rail, stronger border, and subtle background rather than relying on chromatic color. During video playback, the subtitle list may auto-scroll to the current cue only when the user is not actively editing a subtitle. Clicking a subtitle item should seek the video to that cue’s start time.

Project page headers should stay toolbar-sized and contain only navigation. The project title belongs directly below the video. The line under the title should place metadata, save state, and the project info button on the left, with save/export controls grouped on the right in the same video information panel. Export progress belongs in the global header download popover, not inline in the project information panel. If the browser page refreshes while the backend process is still running, the project page should reconnect to the latest export job for that video so result links can appear when it completes. Global subtitle styling controls belong in the right subtitle rail behind a compact brush button that opens a small popover. Styled subtitle defaults are 42px size, 8px opaque black outline, and 36px bottom margin. Shadow may remain translucent. When both original and translated subtitles are shown over the video, they should use the same size. The right rail is reserved for subtitles only: small timing first, source text second, normal translated text below, and per-row edit controls. Save state must be explicit: unsaved, saved, saving, or error. Scrollbars should be thin, low-contrast, and unobtrusive, becoming slightly more visible only on hover.

## Do's and Don'ts

Do keep the interface functional and compact.
Do hide project creation fields until the user chooses to create a new project.
Do keep logs readable on a dark console surface.
Do highlight the current subtitle while video plays.
Do protect editing from disruptive auto-scroll.

Don't use oversized marketing headings.
Don't add feature-description sections that do not support the current task.
Don't truncate subtitle text in review views.
Don't use decorative accent colors. Primary actions should use the dark neutral action color; errors may use `danger`.
Don't introduce green or orange status colors for routine saved, unsaved, running, or progress states.
Don't add additional UI frameworks or component libraries unless the workbench outgrows the current React and Tailwind setup.
