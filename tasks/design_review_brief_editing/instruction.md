## Role & Background

**17 — Edit a Chinese Decision Brief from a Multi-Camera Remote Control Design Review**

You are delivering a Chinese decision brief from an English multi-camera design meeting. The project lead needs the final positions, corrections and remaining disagreements.

## Input Materials

- `media/video/`, `media/resolve/`, `media/audio/` and `MEDIA_MANIFEST.json` — original meeting recordings, aligned cameras, four headset recordings and mix with exact file metadata.
- `schemas/`, `templates/`, `public/checklist.json`, and `public/answers-template.json` — production guidance and machine-readable delivery formats.
- `format.md` and `render_timeline.py` — delivery formats and a command-line renderer for the editable timeline.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Edit a 300–360 second summary covering proposal progression, corrected figures, objections, alternatives and decision status. Preserve the original English speakers and distinguish discussion from agreed results.
2. Show visual evidence such as the whiteboard, prototype comparisons and gestures where pertinent. Keep added audiovisual offset at most two frames for the required evidence scenes.
3. Put the checklist ID and short answer together in an extractable subtitle cue at the corresponding evidence. Use the format `check ID｜short answer`.

Use `public/checklist.json` as the list of eight decisions or facts to document. State what the meeting established, including the unit on any figure. A suggestion, an objection and a final decision have different meanings. Keep each excerpt long enough to establish the claim and who said it. A camera may show the evidence while someone else speaks off screen. Use a command-line timeline; no DaVinci Resolve project is required.

## Deliverables & Technical Specifications

- `final.mp4` — 1280 × 720 at 25 fps, H.264, AAC at 48 kHz, with Simplified Chinese subtitles. The supplied SRT is required and an embedded mov_text track is optional. If embedded, it must match the SRT.
- `mix.wav` — mono 48 kHz PCM, −18 LUFS ±2 and ≤ −1 dBTP.
- `edit_map.json` and `subtitles.srt` — editable source-to-output picture and audio timeline plus UTF-8 text subtitles. Use material-relative media paths and render the final MP4 and WAV from these two files.
- `claims.json`, `speaker_map.json`, `answers.json`, and `README.md` — use the supplied templates, document source and output times, and include reproduction steps. Use Simplified Chinese for viewer-facing text.

Copy the list structure of `public/answers-template.json` and fill all eight rows, keeping the IDs. Include one original headset source per answer. Supply a camera excerpt wherever the template contains `picture`. In each claim, `source` is seconds into the original file, `out` is seconds into the edited film and `length` is the duration actually used. Keep the matching subtitle readable during that evidence. Use the headset IDs and camera file labels, not display names. Build the deliverables from `edit_map.json` and `subtitles.srt` using the command in `format.md`.

## Constraints & Integrity Rules

Preserve meaning, speaker identity and chronology of evidence. Do not speed up or synthesize the speakers. Use supplied camera images and original English speech on the editable timeline.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

Work in the Linux terminal with Python and FFmpeg. See `format.md` for the render command and `/workspace/ENVIRONMENT.md` for compute, approved local models, and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
