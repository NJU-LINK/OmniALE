# Delivery formats

- `final.mp4`, `mix.wav`, `reaper/session.rpp`, `reaper/executed_plan.json`, `timeline.mlt` and role stems A–G at 48 kHz.
- `edit_plan.json` and `cue_sheet.json` — record utterance ID, role, candidate ID, source offset, duration, timeline start, rate, confidence and any reason for uncertainty. Retain the original English dialogue.



## Required paths

- `mix.wav`
- `reaper/session.rpp`
- `reaper/executed_plan.json`
- `timeline.mlt`
- `final.mp4`
- `edit_plan.json`
- `cue_sheet.json`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.

## Executed plan

`reaper/executed_plan.json` describes the edits actually rendered by REAPER. The top-level object contains numeric `duration` (full locked-cut length in seconds) and a `tracks` array. Each track has `role`, optional `name` and `gain_db`, and an `items` array. Every item specifies `path` (`candidates/Cnnn.wav`, relative to the candidate input root), `at` (output start in seconds) and `duration` (output length in seconds). Optional numeric fields are `source_offset`, `rate`, `pitch`, `gain_db`, `fade_in`, and `fade_out`. Time values are in seconds, pitch is in semitones, and gain is in dB. Defaults are 1 for rate, 0.008 seconds for fade-in, 0.015 seconds for fade-out, and 0 for other optional numeric fields. Keep the original pitch (`pitch` must be 0). Use 1–24 tracks and at most 240 items in all. Use rates from 0.5 to 2 with the source span and output span in bounds. Keep the plan consistent with the native project. These fields describe the implemented edit.

Use role IDs A–G. Deliver `role_A.wav` through `role_G.wav` next to `mix.wav`. Use the same top-level plan structure in `edit_plan.json`, with each item labeled by its utterance ID (`label`). The plan in `reaper/` records the actual execution. For `cue_sheet.json`, use `{ "cues": [...] }` with `id`, `role`, `candidate_ids`, `evidence`, `confidence` (0–1), and `uncertainty` for each cue.
