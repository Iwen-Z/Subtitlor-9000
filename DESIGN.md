---
version: alpha
name: Subtitlor Workbench
description: Light Apple-inspired local workbench design system for subtitle processing and review.
colors:
  primary: "#0071E3"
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
  success: "#248A3D"
  warning: "#BF5B00"
  danger: "#D70015"
typography:
  body:
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
  heading:
    fontSize: 22px
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.025em"
  section-title:
    fontSize: 17px
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.015em"
  label:
    fontSize: 12px
    fontWeight: 600
    lineHeight: 1.4
rounded:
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
    typography: "{typography.body}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: 38px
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

Use a light neutral page background with white panels. `primary` is reserved for primary actions such as creating a project, starting processing, and saving subtitles. Use semantic colors only for status feedback: saved, unsaved, error, and warning.

Logs remain on a dark console surface to preserve readability. Subtitle source text uses `sourceText`; editable translated text uses primary `text`.

## Typography

Use the browser default font globally. Do not define product-specific font families or separate monospace styles. Headings are compact and workbench-like, not hero-sized. Section titles should remain small and clear. Labels are small and semibold.

## Layout

Use a simple sticky top bar and compact cards. The home page defaults to a workbench view with status, projects, and logs. The new-project form is hidden until the user clicks “新建项目”.

The project page uses a fixed-height two-column workbench layout on wide screens: video and project metadata on the left, subtitles on the right. The page itself should not scroll; the subtitle list owns vertical scrolling so playback synchronization keeps the active subtitle centered within the subtitle panel.

On narrow screens, stack columns into one column and keep controls reachable without horizontal scrolling.

## Elevation & Depth

Use subtle borders and soft shadows only for major panels. Sticky bars may use a translucent light background with blur. Do not add heavy or decorative shadows.

## Shapes

Use rounded panels, cards, and controls to create a calm utility feel. Primary and secondary action buttons use pill radius. Inputs and subtitle textareas use smaller rounded corners for precision.

## Components

Primary buttons are blue pills with white text. Secondary buttons use a subtle gray surface and border.

Inputs use light surfaces, clear borders, and a blue focus ring. Subtitle textareas must stay resizable and readable.

Project cards are compact buttons containing only title and essential metadata. Project metadata on the review page should be dense and property-list-like, with small spacing and minimal padding. Logs use a dark console card.

Subtitle rows support video synchronization. Each subtitle item is a high-density vertical card: small timing first, source text second, styled translated text below, with tight internal spacing so more cues fit on screen. Translated subtitles are read-only by default; each item has its own edit button, and only that item becomes editable. The current cue should be visibly highlighted. During video playback, the subtitle list may auto-scroll to the current cue only when the user is not actively editing a subtitle. Clicking a subtitle item should seek the video to that cue’s start time.

Project page headers should stay toolbar-sized and contain only navigation and save controls. The project title and subtitle count belong above the video in the left panel. Save state must be explicit: unsaved, saved, saving, or error, and remain visible in the top toolbar. Global subtitle styling controls should stay in the left panel and cover only the essentials: size, color, outline, shadow, and bottom margin. Scrollbars should be thin, low-contrast, and unobtrusive, becoming slightly more visible only on hover.

## Do's and Don'ts

Do keep the interface functional and compact.
Do hide project creation fields until the user chooses to create a new project.
Do keep logs readable on a dark console surface.
Do highlight the current subtitle while video plays.
Do protect editing from disruptive auto-scroll.

Don't use oversized marketing headings.
Don't add feature-description sections that do not support the current task.
Don't truncate subtitle text in review views.
Don't use decorative accent colors unrelated to action or state.
Don't add additional UI frameworks or component libraries unless the workbench outgrows the current React and Tailwind setup.
