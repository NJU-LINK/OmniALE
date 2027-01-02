# Delivery formats

- `tutorial.pdf` with selectable Simplified Chinese text and printable figures, `evidence_map.json`. Optionally provide `answers.json` using the supplied template. Preserve source credit and inspect every rendered page.

`evidence_map.json` follows `EVIDENCE_FORMAT.md`. Give 1-based PDF page numbers and source-local intervals. Put the same checklist ID and short answer in the visible PDF text on each cited page.

## Required paths

- `tutorial.pdf`
- `evidence_map.json`

## Numbered PDF evidence

Include each checkpoint as selectable text tagged `ID｜answer` (minimum 4 pt). Tags may appear in a table row or alongside short explanatory text; long answers may wrap on the same page. Keep the concise answer easy to identify, and ensure the optional sidecar answer is visibly present next to its ID. Optional `answers.json` must be a list of unique matching IDs, pages and answers. See `EVIDENCE_FORMAT.md`; use intervals in seconds, for example `12.5-15`. Each continuation card must reference a visible image or vector diagram, at least 24 pt in each dimension, on one of its cited pages. An isolated line or empty border does not count.
