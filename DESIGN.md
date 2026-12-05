---
name: Subcarrier
description: Gallery-white broadcast intelligence instrument built on architectural graphite baselines and a single signal-teal waveform accent.
colors:
  accent: "#0b7c76"
  accent-hover: "#086560"
  accent-wash: "#e8f8f7"
  signal-wave: "#12b3aa"
  canvas: "#ffffff"
  surface: "#f6f8f9"
  surface-hover: "#edf1f3"
  ink: "#1b2024"
  ink-body: "#40494f"
  ink-muted: "#59636a"
  hairline: "#e3e8ec"
  border-strong: "#c5ced4"
  data-teal: "#0fa89f"
  data-graphite: "#2a333a"
  data-slate: "#637381"
  data-ochre: "#b45309"
  danger: "#b91c1c"
typography:
  display:
    fontFamily: "\"IBM Plex Sans\", -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: "1.9375rem"
    fontWeight: 600
    lineHeight: 1.16
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "\"IBM Plex Sans\", -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: "1.5625rem"
    fontWeight: 600
    lineHeight: 1.22
    letterSpacing: "-0.02em"
  title:
    fontFamily: "\"IBM Plex Sans\", -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "-0.01em"
  body:
    fontFamily: "\"IBM Plex Sans\", -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0em"
  meta:
    fontFamily: "\"IBM Plex Sans\", -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: "0em"
  mono:
    fontFamily: "\"IBM Plex Mono\", ui-monospace, SFMono-Regular, monospace"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: "0em"
rounded:
  control: "8px"
  surface: "12px"
  pill: "9999px"
spacing:
  xs: "8px"
  sm: "16px"
  md: "24px"
  lg: "32px"
  xl: "48px"
  xxl: "64px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.canvas}"
    typography: "{typography.meta}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
  button-secondary:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.meta}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink-body}"
    typography: "{typography.meta}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
  input-field:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
---

# Design System: Subcarrier

## Overview

**Creative North Star: "The Signal Baseline"**

Subcarrier is designed as a calm, daylight broadcast-telemetry instrument inspired by Swiss editorial layouts and smooth signal waveforms riding over solid architectural graphite baselines. Vast white space (`#ffffff`) replaces dark-mode developer clutter so live speech volume, stance shifts, and playable verbatim quotes command attention effortlessly.

Every screen obeys disciplined restraint: one headline, one filled primary button, doubled whitespace between sections (`48px`–`64px`), and clean 1px horizontal hairlines instead of nested bordered cards. Interactive precision replaces decorative ornament—clicking any chart peak immediately isolates the on-air quotes and audio proof clips from that exact window.

**Key Characteristics:**
- Pure gallery-white canvas paired with cool architectural graphite ink (`≥ 5.8:1` contrast everywhere).
- Single turquoise/signal-teal action accent reserved exclusively for primary CTAs, active navigation, and live waveforms.
- Strict 8-point spatial grid (`8 / 16 / 24 / 32 / 48 / 64px`) and 5-size `1.25` Major Third type scale (`13px` to `31px`, zero micro-text).
- Flat surfaces at rest with crisp monotone-cubic waveforms, inline audio scrubbers, purposeful empty states, and content-shaped skeleton screens.

## Colors

Neutral white and cool architectural graphite carry 95% of every view; a single deep signal-teal hue (`176°`) carries actions and active broadcast waveforms.

### Primary
- **Signal Teal** (`colors.accent`): Filled primary action buttons with pure white labels (`5.14:1` AA), active navigation indicator, and interactive text links.
- **Deep Signal Teal** (`colors.accent-hover`): Hover and active state for primary buttons (`6.78:1` AA).
- **Luminous Signal Wave** (`colors.signal-wave`): Strictly non-text graphical stroke for live waveforms, active sparklines, and active toggle tracks—never used for body text on white.
- **Signal Wash** (`colors.accent-wash`): Subtle focus/selection tint behind active rows, bucket highlights, and active audio players.

### Neutral
- **Gallery Canvas** (`colors.canvas`): Primary page background across `Home`, `Watches`, and `Explore`.
- **Cool Paper** (`colors.surface`): Secondary quiet layer for side panels (`TechnicalInspector`), drawers (`StreamsDrawer`), and table headers.
- **Quiet Hover** (`colors.surface-hover`): Restrained hover surface for neutral rows and ghost controls.
- **Architectural Graphite** (`colors.ink`): Headlines, primary titles, and key numeric readouts (`16.3:1` AAA).
- **Editorial Slate** (`colors.ink-body`): Body copy, verbatim broadcast quotes, and control labels (`9.3:1` AAA).
- **Instrument Gray** (`colors.ink-muted`): Timestamps, table headers, axis labels, and placeholders (`6.2:1` AA+).
- **Structural Hairline** (`colors.hairline`) & **Control Border** (`colors.border-strong`): Clean 1px dividers and interactive field outlines.

### Named Rules
**The One-Action Accent Rule.** Only one primary filled Signal Teal button appears per workspace view; secondary controls, filters, and inactive rows stay strictly neutral graphite so the user’s eye lands on the primary action immediately.

**The Data-vs-Chrome Separation Rule.** Multi-series chart lines (`data-teal`, `data-graphite`, `data-slate`, `data-ochre`) and 3-pole stance bars appear strictly inside data visualizations and never leak into chrome buttons or decorative badges.

**The 5:1 Floor Rule.** Every readable text string—including axis ticks, placeholders, and timestamps—must hold at least `5:1` WCAG AA contrast against its surface. Never use light gray text on white or tinted surfaces.

## Typography

**Display & Body Font:** IBM Plex Sans (self-hosted variable WOFF2, fallback `-apple-system, BlinkMacSystemFont, sans-serif`)
**Data / Telemetry Font:** IBM Plex Mono (self-hosted WOFF2 weights 400/500/600, fallback `ui-monospace, monospace`)

**Character:** Clean neo-grotesque clarity with subtle geometric warmth paired with crisp tabular monospace strictly for numbers, percentages, z-scores, durations, and UTC timestamps.

### Hierarchy
- **Display** (`600`, `31px / 1.9375rem`, `line-height: 1.16`, `-0.025em`): Used exclusively for the `Home` hero headline.
- **Headline** (`600`, `25px / 1.5625rem`, `line-height: 1.22`, `-0.02em`): Single top-level page title on `Watches` and `Explore`.
- **Title** (`600`, `20px / 1.25rem`, `line-height: 1.35`, `-0.01em`): Section headings, slide-over Watch titles, and drawer/modal titles.
- **Body** (`400`, `16px / 1rem`, `line-height: 1.55`): Verbatim quotes, brief prose (`max-width: 68ch`), inputs, and primary table row labels.
- **Meta** (`500`, `13px / 0.8125rem`, `line-height: 1.45`): Control labels, table headers, timestamps, axis ticks, and helper hints.

### Named Rules
**The Five-Size Scale Rule.** Every text element uses one of the five Major Third (`1.25×`) steps (`13 / 16 / 20 / 25 / 31px`). Zero `10px`, `11px`, or `12px` micro-labels anywhere in the app.

**The Tabular Data Rule.** Monospace (`IBM Plex Mono` with `font-variant-numeric: tabular-nums`) is reserved exclusively for numbers, timestamps, code/IDs, and keyboard hints—never as a decorative “technical” costume on headings or prose.

## Layout

All spacing follows a strict **8-point grid** (`8 / 16 / 24 / 32 / 48 / 64px`). Primary workspaces center inside a comfortable reading container (`max-width: 1120px`, `32px` horizontal padding) with **`48px`–`64px` vertical spacing between distinct sections** and `8px`–`16px` inside related groups.

Top navigation sits in a flat `64px` header (`border-bottom: 1px solid hairline`) with left-aligned brand + 3 primary destinations (`Home`, `Watches`, `Explore`) and quiet right-aligned operational controls (`Live/Standby`, `Buckets`, `⌘K`, `⌘I`, `Settings`).

## Elevation & Depth

Surfaces are **flat by default**. Structural hierarchy comes from generous whitespace, crisp 1px horizontal hairlines (`hairline`), and quiet tonal layering (`canvas` vs. `surface`), never from card drop-shadows or decorative glass blur.

Only floating overlays that sit above scrolling content (popovers, command palette, modals, and slide-over drawers) receive a single restrained ambient shadow (`0 12px 32px rgba(27, 32, 36, 0.08)`) paired with a crisp `1px solid hairline` border.

### Named Rules
**The Restraint Rule.** Every component removes decorative effects—no nested bordered cards, no `backdrop-blur` on static headers, no gradient-filled sparklines, and no pulsing status dots.

## Shapes

All interactive controls share a calm, architectural **8px corner radius** (`rounded.control`) so primary buttons, secondary buttons, filter selects, and text fields belong to one cohesive family. Floating panels, drawers, and dialogs use a **12px radius** (`rounded.surface`). Full-pill geometry (`9999px`) is reserved strictly for toggle switches and 8px status indicators—never mixed onto filter dropdowns or buttons.

## Components

### Buttons
- **Shape:** Gently rounded rectangle (`8px` radius), `40px` height for primary toolbar/form actions (`32px` for compact inline controls).
- **Primary:** Solid Signal Teal (`accent`) fill, pure white label, clear hover darken (`accent-hover`), and unified tactile press (`150ms ease-out`, `scale(0.98)`).
- **Secondary:** Gallery White (`canvas`) fill, `1px solid border-strong`, graphite ink, subtle hover (`surface-hover`), same `150ms ease-out` press.
- **Ghost:** Transparent at rest, `ink-body` text, subtle `surface-hover` fill on hover.

### Inputs & Selects
- **Style:** `canvas` background, `1px solid border-strong`, `8px` radius, `40px` height, `16px` horizontal padding.
- **Focus:** `2px` crisp focus outline in `accent` (`2px` offset) with subtle `accent` border—zero heavy colored glow blur.

### Navigation
- Flat `64px` top bar on `canvas` with `1px solid hairline` floor. Active tab uses primary graphite text (`ink`, weight `600`) anchored by a crisp `2px` bottom bar in `accent`.

### Monotone Signal Charts & Audio Proof Player (Signature Components)
- **Charts:** Fritsch–Carlson monotone-cubic curves (`2.5px` stroke) sitting over clean horizontal `hairline` gridlines with zero area gradients and optically baseline-locked left Average bars. Clicking any time bucket locks an interactive hairline scrubber and filters quotes/outlets to that exact window.
- **Audio Proof Player:** Optically centered play triangle (`+1px` X-nudge), hairline playback progress track, tabular duration (`0:13`), and one-click `EN / Original` source-text toggle for non-English broadcasts.
- **Empty States & Skeletons:** Every data region ships a structured empty state (explanation + one clear primary action button) and a content-shaped static/quiet skeleton matching the real layout geometry.

## Do's and Don'ts

### Do:
- **Do** preserve `48px`–`64px` vertical breathing room between sections and keep all padding/margins on multiples of `8px`.
- **Do** reserve Signal Teal fills (`#0b7c76`) strictly for the one primary action per view and active selection indicators.
- **Do** align triangular play icons optically (`+1px` right), right-align numeric table columns with `tabular-nums`, and lock chart Average bars to the exact `y=0` axis baseline.
- **Do** use monotone-cubic SVG interpolation so broadcast attention curves never overshoot `[0, 100]`.
- **Do** provide a structured empty state with one action and a geometry-matched skeleton for every async view.

### Don't:
- **Don't** nest bordered cards inside bordered cards; use whitespace and single 1px horizontal hairlines instead.
- **Don't** use any font size below `13px` (`0.8125rem`) or any text color below `5:1` contrast against its background.
- **Don't** place bright aqua (`#12b3aa`) text directly on white surfaces, or use decorative pulsing dots, bounce easing, gradient sparklines, or `backdrop-blur` on static bars.
- **Don't** add kickers/eyebrow chips above headings or repeat identical Export buttons across the same viewport.
