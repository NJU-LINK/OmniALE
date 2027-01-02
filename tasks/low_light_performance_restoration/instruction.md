## Role & Background

Restore a damaged low-light performance shot and its independently composed stereo score for handoff to a finishing editor. The editor needs separate picture and music masters and a revision layer whose strength can be changed.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/input/damaged.mkv — 26.000000 s, ffv1 640×338 at 24/1 fps
- /workspace/materials/input/damaged_av.mkv — 26.000000 s, ffv1 640×338 at 24/1 fps, pcm_s16le 48000 Hz, 2 ch
- /workspace/materials/input/music_damaged.wav — 26.000000 s, pcm_s16le 48000 Hz, 2 ch
- /workspace/materials/output_schema.json
- /workspace/materials/project_schema.json
- /workspace/materials/report_schema.json
- /workspace/materials/audio_report.schema.json
- /workspace/materials/version.json

The silent damaged.mkv and separate music_damaged.wav are the picture and sound sources for repair. The combined damaged_av.mkv is the synchronized preview. Base the repair on the damaged picture and audio inputs.

## Task Objectives

1. Preserve actual hand motion, intentional lighting, shot order and protected passages.
2. Remove visual degradation and audible noise without erasing musical attacks or stereo detail.
3. The first and last two seconds of audio are protected.
4. Keep the supplied timeline and implement replayable repair strength.

## Deliverables & Technical Specifications

26 s, 624 frames at 24 fps, 640×338. Follow the supplied lossless master, repair-layer and 48 kHz PCM specifications. Deliver an AV preview matching both final masters.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- submission.json
- restored.mkv
- repair.mkv
- preview.mp4
- project.json
- report.json
- restored_audio.wav
- restored_av.mp4
- audio_report.json
- replay.py

Both silent FFV1 RGB8 masters use 624 frames, 640×338/24 fps. repair.mkv encodes neutral 128 and signed corrections 2×(sample−128). project.json follows project_schema.json with strength 1.0 and the full frame map. Write and submit replay.py. The evaluator runs it offline from a fresh working directory using the supplied damaged picture and delivered repair layer, with absolute paths for --input, --repair and --out. Bundle any dependencies needed from your submission. It must run offline with Python 3 and accept --input, --repair, --out and --strength. Read the damaged picture and the repair layer frame by frame. Apply the requested strength to the signed correction before adding it to the damaged picture, then round to nearest even and clip to RGB8. Produce a silent FFV1 RGB8 video with the same timing and dimensions. Strength 0 must reproduce the damaged picture exactly, 0.5 must reproduce the midpoint within one RGB code per sample, and 1 must reproduce restored.mkv within one RGB code per sample. Keep protected frame intervals [0,48), [264,288), [600,624). Preserve intentional warm sweep at 4–10 s and cooler slow change at 17–21 s, with actual hand and motion details.
Use the exact version, case ID and relative file map in output_schema.json for submission.json. Deliver replay.py alongside submission.json. preview.mp4 is the silent H.264 picture preview. restored_audio.wav is 48 kHz stereo PCM16 with exactly 1,248,000 sample frames. restored_av.mp4 must match the master with per-frame MAE ≤0.025 (normalized RGB) and audio SNR ≥25 dB. Report at most six visual self-checks and in audio_report.json give an English UTF-8 report following audio_report.schema.json, with method, limitations and timed observations in seconds from source start. Protect 0–2 s and 24–26 s of the original damaged audio, preserve genuine onsets and stereo content, and avoid replacing the supplied performance.

Audio quality is graded on recovery across damaged blocks, preservation of protected audio, stereo detail and real transients. Decode the AAC preview against the PCM master at 48 kHz stereo. It must have at least the master sample count and at most 1,024 trailing decoded sample frames. Compare the leading master-length samples at SNR ≥25 dB. The AV preview contains one H.264 video stream at the master dimensions and frame rate and one AAC audio stream.

Picture quality is graded on recovery across damaged blocks, preservation of protected frames and intentional lighting, motion continuity and fine detail. The silent H.264 preview must match the picture master at normalized per-frame RGB mean absolute error ≤0.025 and grayscale correlation ≥0.97.

Quality is assessed separately for restored picture and restored sound. Preserve hand motion, fine detail, intentional lighting and stereo music, including real attacks and natural decays. Avoid introducing temporal artifacts, pumping, clipping or damage to originally clean content.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
