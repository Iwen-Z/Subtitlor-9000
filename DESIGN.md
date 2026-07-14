---
version: alpha
name: Subtitlor Workbench
description: Dark local workbench design system for long-running subtitle processing and review.
colors:
  primary: "#7DD3FC"
  background: "#0B1020"
  panel: "#121A2F"
  panelRaised: "#18223A"
  surfaceInput: "#0F172A"
  surfaceLog: "#050816"
  border: "#263452"
  text: "#EEF4FF"
  textMuted: "#96A3BA"
  sourceText: "#DBEAFE"
  accent: "#7DD3FC"
  accentSecondary: "#A78BFA"
  success: "#34D399"
  warning: "#FBBF24"
  danger: "#FB7185"
typography:
  body:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
  heading:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 24px
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  section-title:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 16px
    fontWeight: 700
    lineHeight: 1.3
  label:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 1.4
  mono:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.45
rounded:
  input: 12px
  card: 14px
  panel: 18px
  pill: 999px
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 18px
  xl: 24px
  page: 18px
components:
  panel:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    rounded: "{rounded.panel}"
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "#06111F"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: "11px 14px"
  input:
    backgroundColor: "{colors.surfaceInput}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: "11px 12px"
  subtitle-editor:
    backgroundColor: "{colors.surfaceInput}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: 10px
---

# Subtitlor Workbench Design System

## Overview

Subtitlor-9000 is a local workbench for long-running video subtitle processing and manual subtitle review. The interface should feel like a focused production console rather than a marketing site: dark, dense enough for long text, explicit about state, and calm during failures.

The primary user need is situational awareness: what is running, what failed, where the generated files are, and what subtitle text needs correction. Visual design should prioritize readable logs, large review surfaces, clear save/error states, and low visual noise during long editing sessions.

## Colors

The product uses a dark navy palette. Use `background` for the page, `panel` for major containers, and `panelRaised` for nested status cards, toolbars, and instructional cards. `surfaceInput` is reserved for editable fields and should not be used as a general card color.

Use `primary` for primary actions. Use `accent` for active status, focus rings, and navigation links when the implementation keeps that naming. `accentSecondary` may appear only as a supporting gradient color for primary buttons. Use `success`, `warning`, and `danger` only for semantic state feedback.

Text should use `text` for primary content and `textMuted` for helper copy, labels, metadata, and secondary descriptions. Source subtitle text may use `sourceText` to distinguish it from editable translated text.

Maintain high contrast on all text. Do not place muted text over low-contrast translucent surfaces without checking readability.

## Typography

Use the system sans stack for all UI text. Headings should be compact and slightly tightened with negative letter spacing. Section titles should remain small and strong so the interface stays workbench-like rather than editorial.

Use the mono token only for logs, timestamps, command-like text, and subtitle timing. Do not use monospace for body instructions or translated subtitle text.

Long subtitle text should use comfortable line height and avoid truncation. Prefer wrapping over ellipsis in review contexts because full content is the task.

## Layout

Use a panel-based layout with `page` padding and `lg` gaps between major regions. The home page can use a left control rail plus a main log/status area. Project review pages should dedicate the full page to one video and its subtitle table.

For subtitle review, the video and project metadata sit above the table. The table should receive the largest available vertical space, with sticky controls where useful. Avoid placing project lists, logs, and subtitle editing in the same cramped viewport.

On narrow screens, collapse multi-column layouts into a single column. Do not require horizontal scrolling for primary controls. Subtitle tables may remain vertically long; preserve readable cell widths and wrapping.

## Elevation & Depth

Depth is created with tonal layers, borders, and one soft panel shadow. Use shadows for major panels only. Nested cards should use background contrast and borders rather than additional heavy shadows.

Sticky headers and toolbars may use translucent dark backgrounds with blur to preserve context while scrolling. Do not add decorative shadows that compete with logs or subtitle text.

## Shapes

Use rounded panels and cards to soften the technical workbench feel. Panels use the largest radius, cards and video use medium radius, and inputs/buttons use the input radius.

Pill radius is reserved for small status dots or compact badges. Do not mix sharp rectangular controls with rounded panels unless representing raw data output such as logs.

## Components

Primary buttons use the accent-to-secondary gradient with dark text. They should be reserved for actions that move the workflow forward: start processing or save subtitles. Secondary buttons use a muted raised surface.

Inputs and textareas use `surfaceInput`, `border`, and an accent focus ring. Textareas in the subtitle editor must be resizable vertically and should not hide overflow while editing.

Panels group workflow regions. A panel should have one clear responsibility: task setup, logs, project list, video preview, or subtitle table. If a panel starts serving unrelated tasks, split it into a separate page or panel.

Status cards should combine a short state label with helper text. Error cards must include the immediate failure message and should leave detailed logs available nearby.

Subtitle tables use sticky headers, mono timing cells, wrapped source text, and editable translation textareas. Preserve row order and make the cue number visible on dedicated review pages.

## Do's and Don'ts

Do keep processing state, logs, errors, and review surfaces visually distinct.
Do give subtitle review enough space; long subtitles are the primary content, not a secondary detail.
Do show save state clearly when translated subtitles have unsaved edits.
Do keep semantic colors meaningful and sparse.
Do prefer explicit helper text over ambiguous icons.

Don't cram project navigation, video preview, logs, and subtitle editing into one crowded panel.
Don't truncate subtitle text in review views.
Don't use bright accent colors for decorative emphasis unrelated to action or state.
Don't add architectural notes, API details, or build commands to this design system.
Don't introduce a new visual style without updating this file first.
