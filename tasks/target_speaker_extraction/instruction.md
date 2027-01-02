## Role & Background

You are a dialogue restoration editor. Recover the original voice of the person marked in each of three independent EasyCom recordings.

## Input Materials

- `input/{A,B,C}/scene.mp4` — three independent clips of about one minute each, 20 fps, silent.
- `input/{A,B,C}/array.wav` and `input/{A,B,C}/monitor.wav` — synchronized 48 kHz six-channel array and channel-five mono copy.
- `input/{A,B,C}/target.png` — one marked identity frame per record.
- `calibration/` and `INPUT-MANIFEST.json` — array/camera calibration and exact clip metadata.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Identify the marked speaker visually in each record and bind their position to the actual recorded voice.
2. Recover complete words, breaths, short responses, and laughter at their original times. Reduce speech from other participants, including during overlap.
3. Create a single REAPER project with separate regions for A, B, and C. In each region provide viewable picture and individually accessible monitor, target and residual tracks. Default to monitoring the target.

## Deliverables & Technical Specifications

- `{A,B,C}/target.wav` and `residual.wav` — 48 kHz mono 32-bit float, sample aligned and equal in length to each monitor. Their sum must reproduce `monitor.wav`.
- `{A,B,C}/review.mp4` — original 20 fps picture at its original speed and length with the target track. AAC is permitted.
- `session.rpp`, `media/`, and `source/` — portable editable session, used media, and reproducible processing.
- `edit-notes.md`, `asset-use.json`, `CREDITS.txt` — use Simplified Chinese for edit notes. Record source, license, tool versions and checksums.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

Use the supplied recordings. Preserve the original tempo and pitch. Do not synthesize a replacement or use independent close-talk recordings.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
