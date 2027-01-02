## Role & Background

You are the Foley editor for a locked action scene. Deliver a finished Foley mix for the supplied locked picture.

## Input Materials

- `input/picture_v1.mp4` — silent 90-second locked picture, 1920 × 804, 24 fps.
- `input/input_manifest.json` and `templates/*.template.json` — metadata and example delivery objects.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Build audible events for human movement, prop interactions, machinery and effects. Treat the background as a separate layer.
2. Keep event cuts tied to actual visual occurrences. Separate the named stems in REAPER and combine the mix with the supplied picture in Shotcut.

## Deliverables & Technical Specifications

- The single delivery under `v1/` requires `final.mp4` (H.264, locked picture), `mix.wav` (48 kHz stereo 24-bit PCM, −20 LUFS ±2, ≤ −1 dBTP), and `stems/{AMB,FOLEY_HUMAN,FOLEY_PROPS,MECH,SFX}.wav`.
- It also needs `reaper/session.rpp`, `shotcut/project.mlt`, `media/`, `cue_sheet.json`, `asset_manifest.json`, and `processing_manifest.json`. Use English descriptions.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

You may find separate CC0 or CC BY sound effects. Credit each used sound and keep editability. Do not seek the original film mix or upload task materials to an external service.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

Submit the completed original-picture edit once. All input materials are available at the start. See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
