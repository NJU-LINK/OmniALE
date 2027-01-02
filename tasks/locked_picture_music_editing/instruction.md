## Role & Background

You are the music editor for a short visual comedy set in a gallery. Score the complete locked picture in one editable project.

## Input Materials

- `input/film-lock.mp4` — the complete picture at 24 fps, 4,633 frames (about 3 min 13 sec), with no audio.
- `input/audio-pool/*.wav`, `input/pool-index.json`, and `input/POOL-CREDITS.txt` — 160 anonymous licensed music excerpts, metadata, and credits.
- `format.md` — delivery paths and technical formats.

Input paths are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Identify how the characters' actions change the story. Record up to 24 chronological turns in `story-turns.json`.
2. Use the supplied music to support important changes in action, emotion, and pace. Adjust entrances, exits, and phrasing to the picture.
3. You may leave transitions, reactions, and other passages unscored when silence serves the scene. Leave those passages silent in the music mix and use the surrounding entrances or exits to make the choice clear. Continuous music coverage is optional.

## Deliverables & Technical Specifications

- `film.mp4` — complete locked picture with your music mix.
- `film-music.wav` — the same mix at 48 kHz, stereo, 24-bit PCM. Use silence for unscored portions and retain the full timeline.
- `project/film.RPP`, `assembly.json`, `edit-notes.md`, `CREDITS.txt`, and `story-turns.json`. Document the source excerpts and processing in English. In `edit-notes.md`, briefly explain key music choices, including any major stretches you intentionally left silent.

Preserve every video frame, the frame order, and playback speed. Use portable relative project media links and verify that the relocated project independently renders the submitted result.

## Constraints & Integrity Rules

Use the supplied music pool only. Do not add speech, Foley, ambience, or the released film soundtrack. Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up the source film, original score, answers, or evaluator files. Do not use remote solvers, general-purpose external vision/audio APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved models, installed software, GUI access, and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
