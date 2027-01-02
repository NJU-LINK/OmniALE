## Role & Background

**16 — Reconstruct the Five-Character Dialogue in Valkaama from 180 Recordings**

You are rebuilding a complex movie scene’s dialogue. The client supplied a locked picture, a script and the original candidate excerpts.

## Input Materials

- `input/picture.mp4` — silent Valkaama three-excerpt locked sequence, 184 seconds, 1280 × 720, 25 fps, 4600 frames.
- `input/dialogue-script.json` — 43 subtitle lines. `input/role-cards.json` — five roles.
- `input/candidates/*.wav`, `input/candidate-index.csv` — 180 real excerpts from 60 utterance families and their metadata.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Identify the actual speaker for each line, including offscreen voices and cuts to reactions. Restore the listed dialogue using the supplied takes.
2. Trim neighboring speakers from context clips. Preserve continuity within each excerpt and keep the voices on separate role tracks. The locked picture contains three standalone excerpts in delivery order.
3. Edit in REAPER. Combine the resulting sound with the unchanged picture in Shotcut/MLT.

Treat the three excerpts as separate scenes on a single continuous timeline. Use the script IDs in their supplied order. The candidates are alternate trims of real recordings; some are incomplete, contain nearby speech, or are irrelevant. Choose the original performance for every line, preserve pauses and overlaps, and keep a voice on the same role track through reaction shots. Do not cut off speech just because the picture cuts. There is no need to add foreground sound during silent gaps.

## Deliverables & Technical Specifications

- `final.mp4`, `mix.wav`, `reaper/session.rpp`, `reaper/executed_plan.json`, `timeline.mlt` and role stems A–E at 48 kHz.
- `edit_plan.json` and `cue_sheet.json` — record utterance ID, role, candidate ID, source offset, duration, timeline start, rate, confidence and any reason for uncertainty. Retain the original English dialogue.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

Use seconds from the start of the locked sequence for output times; use seconds from the start of the individual WAV for source offsets. Keep the full 184 seconds in `mix.wav` and every stem, including silent portions. Place `role_A.wav` through `role_E.wav` beside `mix.wav`. Both plans must describe the edits actually rendered. Label every item with the corresponding script ID. Put all 43 IDs exactly once in the cue sheet; multiple audio pieces may realize one cue. `format.md` specifies the JSON fields and relative path conventions. The native session, executed plan and final soundtrack must reproduce the same edit.

## Constraints & Integrity Rules

Use only the supplied excerpts for audible dialogue. Preserve every original frame. The excerpts come from the film mix. Incidental ambience or music already in them is allowed; do not add a score. Judge line boundaries from speech, not from surrounding ambience. See `CREDITS.md` for reuse terms.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
