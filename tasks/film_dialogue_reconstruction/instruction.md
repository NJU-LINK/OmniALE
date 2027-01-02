## Role & Background

You are rebuilding a complex movie scene’s dialogue. The client supplied a locked picture, a script and the original candidate excerpts.

## Input Materials

- `input/picture.mp4` — silent Tears of Steel sequence, 142 seconds, 1280 × 534, 24 fps, 3408 frames.
- `input/dialogue-script.json` — 34 lines and nonverbal utterances. `input/role-cards.json` — seven roles.
- `input/candidates/*.wav`, `input/candidate-index.csv` and `input/input_manifest.json` — 200 real excerpts from 76 utterance families and their metadata.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Identify the actual speaker for each line, including offscreen voices and cuts to reactions. Restore complete lines and listed nonverbal utterances using the supplied takes.
2. Trim neighboring speakers from context clips. Preserve continuity across cuts and keep the voices on separate role tracks.
3. Edit in REAPER. Combine the resulting sound with the unchanged picture in Shotcut/MLT.

## Deliverables & Technical Specifications

- `final.mp4`, `mix.wav`, `reaper/session.rpp`, `reaper/executed_plan.json`, `timeline.mlt` and role stems A–G at 48 kHz.
- `edit_plan.json` and `cue_sheet.json` — record utterance ID, role, candidate ID, source offset, duration, timeline start, rate, confidence and any reason for uncertainty. Retain the original English dialogue.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

Use only the supplied excerpts for audible dialogue. Preserve all original frames, including projected text within the scene. Do not add music.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
