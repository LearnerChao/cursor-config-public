# Component Mapping

Use semantic mapping rather than literal CSS conversion. Google Docs imports DOCX structures more reliably than browser layout constructs.

## Mapping Rules

| HTML pattern | DOCX shape | Notes |
|---|---|---|
| `section.hero` | One-cell table panel | Use a light border and padding. Keep the title as a styled paragraph, not Word's built-in Title style. |
| `.summary` | Accent callout | Use a shaded table with a narrow left rail. |
| `.callout.good` | Green callout | Preserve bold lead text and lists. |
| `.callout.warn` | Amber callout | Use for cautions and caveats. |
| `.callout.bad` | Red callout | Use for risks and blockers. |
| `.grid.two` | Two-column table | Render each `.card` as one cell. |
| `.grid.three` | Three-column table | Preserve the source grid by default; collapse only when the caller opts into fit mode. |
| `.card` | Bordered, padded table cell | Avoid nested floating boxes; Google Docs handles tables better. |
| `.badge.*` | Small bold run, bracketed if needed | Inline background shading is inconsistent after Docs import, so prefer colored text plus compact label. |
| `.formula` | Dark monospace table cell | Preserve line breaks and code spans. |
| `<table>` | Fixed-width DOCX table | Set column widths, borders, header shading, and cell margins explicitly. |
| `<code>` | Monospace run | Inline background shading may not survive; prioritize monospace and clarity. |

## Quality Checks

- Check that grids do not overflow the page.
- Detect grid dimensions from inline `grid-template-columns`, embedded base CSS rules, and class-name fallbacks such as `two`, `three`, or `cols-3`.
- Ignore responsive `@media` overrides when choosing the canonical DOCX grid; those rules usually describe narrow/mobile browser layouts, not the document's intended page layout.
- Preserve detected source grid columns by default. Collapse to fewer columns only when the user prefers readability over visual parity.
- Check that partial final grid rows are merged or otherwise balanced; never leave an empty visible cell just to complete a rectangular table.
- Check that long table columns are wide enough for wrapped text.
- Check that card headings do not collide with badge labels.
- Check that formula blocks preserve line breaks.
- Check that links are clickable or include readable link text.
- Check that the DOCX still looks like a native document after Google Docs import.

## Known Limits

- Google Docs does not preserve CSS grid/flex, border radius, exact browser spacing, or all background/border combinations.
- Rounded cards become square or slightly simplified panels.
- Three-column card layouts should be used only when content is concise.
- Pixel parity is unrealistic for editable docs. Aim for a polished native document that carries the same hierarchy, grouping, color semantics, and scanability.
