## Role & Background

You are a vocal production editor. Reconstruct the target singer’s timbre and edit the matching filmed performance to the reconstructed vocal.

## Input Materials

- `stage1/guide.wav` — 30-second singing guide.
- `stage1/references/target_01.wav` through `target_03.wav` — timbre references.
- `stage2/Footage.mp4` — approximately 148 seconds of silent footage at 25 fps. All listed materials are available at the start.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Preserve guide lyrics, melody, timing, and phrasing while reconstructing the timbre heard in the target references.
2. Find the continuous sequence of exactly 750 source frames corresponding to the guide performance.
3. Use those frames in source order at 25 fps and center the square image intact on a 1280 × 720 canvas. Attach the reconstructed vocal and document at least three observable audio/picture alignment points.

## Deliverables & Technical Specifications

- In one delivery, include `Voice.wav` (30 seconds, 24 kHz mono 24-bit PCM), `Voice.RPP` and `voice-handoff.md`.
- Also include `Final.mp4`, `Mix.wav` (48 kHz stereo PCM), `Edit.mlt`, `timeline.json` (zero-based half-open source frame interval), and `HANDOFF.md` (alignment evidence and the distinction between pictured performer and timbre reference). Use English for production notes and preserve the guide language in the vocal.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

Use the same reconstructed vocal in Voice.wav, Mix.wav and Final.mp4, allowing normal gain, resampling, channel conversion and encoding. An unchanged guide, including a gain-only version, earns zero. Use the supplied references and permitted local tools.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

Submit the vocal and completed audiovisual edit together once. See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
