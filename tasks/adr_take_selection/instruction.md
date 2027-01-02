## Role & Background

You are an ADR editor matching alternate takes to a silent performance reel. The candidate library uses a different recording of each performance; the exact audio from the picture take is not included. Deliver one finished ADR edit.

## Input Materials

- `picture_locked.mp4` — 91.5 seconds, 24 shots, 1280 × 720, 30 fps, 2745 frames.
- `calibration/role_A.mp4` through `role_H.mp4` — eight audiovisual identity references.
- `candidates/C001.wav` through `C360.wav`, `voice_groups.json`, `role_voice_roster.json`, `candidate_annotations.json`, `candidate_manifest.json`, `input_manifest.json` — anonymous takes, voice groups, line text and manifests. Emotion and intensity labels are withheld.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Select each take by matching the actor, line, performed emotion and intensity. Preserve the complete utterance.
2. Align audible syllables to visible articulation and preserve shot order. Edit the dialogue in REAPER and bind it to the locked picture in Shotcut/MLT.

## Deliverables & Technical Specifications

- Under `v1/`, deliver `final.mp4`, `mix.wav`, `role_A.wav` through `role_H.wav`, `reaper/session.rpp`, `shotcut/project.mlt`, `audio_plan.json` and `edit_log.json` with a `shots` array.
- Keep locked picture dimensions, frame rate and frame count. Use 48 kHz WAV and a mix at −20 LUFS ±3 with true peak ≤ −1 dBTP. Include all referenced media or portable relative links. Preserve the original English speech.
- Include `reaper/executed_plan.json` under `v1/` for verifier replay. The plan must match the native projects.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

Use the calibration clips only for identification. Use supplied alternate takes for spoken content. Do not change pitch or use gain to substitute for a performed intensity change.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

Submit the completed edit once. All input materials are available at the start. See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
