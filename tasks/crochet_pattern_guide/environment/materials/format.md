# Delivery formats

- `tutorial.pdf` with selectable Simplified Chinese text and searchable round headings, `evidence.json` with 1-based page numbers and episode-local times. Optionally provide `answers.json` using the supplied template. Include creator attribution in the PDF.

Use 1-based PDF pages and episode-local seconds. Follow `evidence.schema.json` and put the same checklist identifier and short answer on the cited page.

## Required paths

- `tutorial.pdf`
- `evidence.json`

## Numbered PDF evidence

Start each selectable answer on its own line as `ID｜answer` (minimum 4 pt). Long answers may wrap on the same page. Optional `answers.json` must be a list of unique matching IDs, pages and answers. List each round or card once, with all corresponding pages. Both use `part`, `start_sec` and `end_sec` relative to that episode. Each continuation answer page must include a visible image or vector diagram, at least 24 pt in each dimension. An isolated line or empty border does not count.
