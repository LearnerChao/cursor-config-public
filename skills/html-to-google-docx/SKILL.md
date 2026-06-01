---
name: html-to-google-docx
description: Convert document-shaped HTML reports, one-pagers, specs, and writeups into Google Docs-ready DOCX files with better visual parity than generic HTML-to-DOCX converters. Use when the user has an .html file or HTML string that should become an editable Google Doc, especially when the HTML uses cards, callouts, badges, grids, formulas, or styled tables and TurboDocx/Pandoc output looks poor.
---

# HTML To Google DOCX

## Overview

Use this skill to turn document-like HTML into an editable DOCX that imports cleanly into Google Docs. Prefer semantic component mapping over literal CSS conversion: Google Docs is not a browser, so cards, grids, callouts, and badges should become Word/Docs-native tables, shaded cells, styled paragraphs, and runs.

This skill is for document-shaped HTML, not arbitrary web apps. It works best for one-pagers, design docs, generated reports, experiment readouts, strategy memos, and similar artifacts.

## Workflow

1. Inspect the source HTML before converting.
   - Identify whether it is document-shaped: headings, paragraphs, tables, cards, callouts, formulas, small grids.
   - If it is a full web app, dashboard, canvas, or heavily JS-rendered UI, tell the user editable Google Docs parity will be limited.

2. Use the bundled renderer first:

   ```bash
   python scripts/html_to_google_docx.py input.html output.docx
   ```

   In Codex desktop, call `load_workspace_dependencies` first and use the returned Python runtime if system Python lacks `python-docx` or `lxml`. By default, the renderer preserves detected source grid dimensions from inline/base CSS or semantic class names, ignoring narrow-screen `@media` overrides.

3. Review the generated DOCX.
   - If the Documents skill is available, render the DOCX to PNGs and visually inspect it.
   - If LibreOffice is unavailable, still inspect the DOCX structurally and tell the user visual render QA was skipped.

4. Import to Google Docs if a Drive import tool is available.
   - Preferred: upload/import the generated DOCX as native Google Docs.
   - Fallback: save the DOCX into a Google Drive-synced folder and tell the user it is ready to open/import.

5. If the output looks wrong, do not rerun a generic converter. Patch the component mapper or post-process the DOCX:
   - Grid/card spacing usually needs table width or cell padding changes.
   - Badges usually need run styling changes.
   - Callouts usually need shaded cell and left-rail changes.
   - Long tables usually need explicit column width changes.

## Renderer

The primary script is:

```text
scripts/html_to_google_docx.py
```

It maps common HTML components into DOCX-native structures:

- `section.hero` -> bordered title panel
- `.summary` -> accent callout
- `.callout.good|warn|bad` -> shaded callout table with colored left rail
- `.grid.two|.grid.three` -> fixed-width DOCX table of card cells
- `.card` -> padded bordered panel
- `.badge.good|warn|bad|neutral` -> colored inline label
- `.formula` -> dark monospace block
- `<table>` -> explicit DOCX table with header shading, borders, and cell padding
- `<code>` -> monospace inline run

Read `references/component-mapping.md` before changing the renderer or when diagnosing poor output.

## Commands

Basic, preserving source grid dimensions:

```bash
python scripts/html_to_google_docx.py report.html report.docx
```

Preserve source grids explicitly:

```bash
python scripts/html_to_google_docx.py report.html report.docx --grid-mode preserve
```

Collapse wide grids to two columns only when the user prefers readability over visual parity:

```bash
python scripts/html_to_google_docx.py report.html report.docx --grid-mode fit --max-grid-columns 2
```

Use a custom title:

```bash
python scripts/html_to_google_docx.py report.html report.docx --title "Quarterly Report"
```

## Conversion Judgment

Prefer this skill over TurboDocx/Pandoc when:

- The HTML is already a report or one-pager.
- Visual parity matters more than preserving arbitrary CSS.
- The source uses component classes such as `hero`, `summary`, `grid`, `card`, `badge`, `callout`, or `formula`.
- The Google Doc must remain editable.

Use TurboDocx or Pandoc instead when:

- The HTML is simple prose and tables with little custom styling.
- The user needs a quick baseline conversion.
- The source has no meaningful component structure to map.

Use PDF or screenshots only when:

- The user needs visual fidelity more than editability.
- The HTML depends on browser-only layout, canvas, complex SVG, or JavaScript-rendered UI.
