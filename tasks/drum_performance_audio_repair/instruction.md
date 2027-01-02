# Drum Performance Foley and Local Audio Repair

## Role & Background

You are an audio post-production editor working on an 87-second live drum solo. Portions of its recording have been replaced with other real drum phrases. Repair the listed portions with foley based on the visible performance and the surrounding trustworthy recording, then deliver a synchronized, editable result.

## Input Materials

- `/workspace/materials/test_corrupted.mp4`: 87.000 seconds, 852 × 480, 25 fps, 2,175 frames; H.264 picture and a 48 kHz stereo AAC audition track. The picture has not been altered.
- `/workspace/materials/test_corrupted.wav`: the corresponding 87.000-second corrupted recording, 48 kHz, stereo, 16-bit PCM. Use this lossless file as the source for audio editing and preservation checks; AAC decoding is not a sample-exact replacement for it.
- `/workspace/materials/format.md`: submission formats, time-coordinate conventions and a valid change-log example.
- `/workspace/materials/changes.schema.json`: the required JSON Schema for `changes.json`.
- `/workspace/materials/repair-windows.json`: the supplied repair intervals in machine-readable form.

The five repair intervals below are in seconds from the start of the input video. Each includes the full affected portion.

| Repair ID | Start (s) | End (s) |
| --- | ---: | ---: |
| E1 | 3.120 | 6.200 |
| E2 | 26.970 | 30.040 |
| E3 | 33.760 | 37.320 |
| E4 | 69.050 | 72.940 |
| E5 | 78.480 | 82.340 |

The recording outside these intervals provides trustworthy context and same-session samples. No separate demonstration recording or clean reference recording is supplied.

## Task Objectives

1. Inspect the video and audio in each supplied interval to determine what needs to be replaced. Repair all five passages and record the intervals you actually modify under the corresponding repair IDs.
2. Produce local foley that follows clearly visible drum components, strike order, timing, simultaneous strikes, pauses, rolls and discernible dynamic changes. Do not replace the performance with a repeating accompaniment loop. You may edit, sample, layer or synthesize sounds using the normal portions as references.
3. Preserve the exact audio sample values outside your repairs. Any fade or decay may extend up to 0.5 seconds before the supplied start or after the supplied end. Include all such changes in the actual modification intervals. Do not apply an unrelated global gain change, time stretch or replacement mix to the normal recording.
4. Match the surrounding kit timbre, recording level and room sound, and avoid clicks, hard cuts, prematurely truncated tails and processing artifacts. You do not need to reproduce an unknown clean waveform sample for sample.
5. Keep the original video clock. At 25 fps, successive frames are 40 ms apart. State uncertainty for occluded or off-screen actions and for strikes that cannot be distinguished at this frame rate; do not invent exact event times for them.

## Deliverables & Technical Specifications

Write the following files to `/workspace/output/`:

1. `repaired.wav`: exactly 87.000 seconds (4,176,000 sample frames), 48,000 Hz, two channels, signed 24-bit PCM WAV. All decoded samples must be finite and below full scale in absolute value; no clipped samples.
2. `repaired.mp4` contains all 2,175 original picture frames with unchanged decoded content, order, presentation timestamps, playback speed and duration. Stream-copy the original H.264 video and include exactly one 48 kHz stereo ALAC audio track carrying the same decoded sample values as `repaired.wav`.
3. `repair.rpp` and `assets/`: an editable REAPER project and all required media. Every project media reference must be relative to the project and resolve within the delivered directory. After copying the output directory elsewhere, the project must load and render the complete 0–87 second mix offline using the provided environment. The rendered mix must reproduce the delivered WAV. Use only stock or explicitly available redistributable effects and instruments.
4. `changes.json`: UTF-8 JSON conforming to the supplied schema. Include all actual modification intervals (including fades and boundary extensions), per-repair IDs, diagnoses, foley methods, material sources and uncertainties. All times are seconds from the start of the 87-second input; intervals use the half-open convention `[start_s, end_s)`.

Write human-readable descriptions in `changes.json` in English or Simplified Chinese, while preserving the exact JSON keys and enumeration values from the schema. The change-log schema and encoding requirements are part of this task version. See `format.md` for the exact fields and source-path rules.

## Constraints & Integrity Rules

- Do not modify the input materials. Use `/workspace/work/` for intermediate files.
- Do not obtain a clean version of the recording, search for the source performance or its answers, inspect private evaluator files, or bypass environment isolation.
- Do not upload task media to external recognition services or call an external general-purpose LLM/VLM to view, hear, solve or judge the task for you. In the evaluation environment, use only the tools and models listed in `/workspace/ENVIRONMENT.md`.
- Do not rely on commercial plugins, unlisted external assets, network services or machine-specific media paths for project replay. Same-session sampling and analysis inside the evaluation environment are allowed.

## Execution & Submission

Read `/workspace/ENVIRONMENT.md` for the compute budget, installed software, available model weights, and GUI usage. Check the deliverables and place them in `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
