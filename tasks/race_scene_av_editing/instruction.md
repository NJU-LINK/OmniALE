# Wheel Dodge

## Role & Background

You are reconstructing an audiovisual production from a finished reference. Deliver the complete running sequence with all requested revisions.

## Input Materials

- /workspace/materials/source.mp4. 199.076 seconds, 640 × 272, 24000/1001 fps, H264 picture and VORBIS 48000 Hz 2-channel sound.
- /workspace/materials/format.md. Technical input summary.

## Task Objectives

1. During the pep talk in the pit lane from 00:57 to 01:04, rewrite Whiplash's lines so he asks "Are you a machine?" twice instead of "Are you a car?", and then shouts "Then stop racing like one!" in the same gravelly, intense voice.
2. Change the lap number text on the large stadium screen at 01:59–02:00 from "LAP 106" to "LAP 150", and on the overhead concourse monitors at 02:11–02:12 from "LAP 133" to "LAP 175", keeping the white "LAP" header and bold red numbers.
3. In the airborne loose-wheel scene from 03:04 to 03:11, restore normal real-time speed (1.0x) to the slow-motion sequence where the Firestone wheel bounces over Turbo and he flies through its center hub, replacing the slowed-down bass-drop effect with real-time rubber tire bounce impacts and a fast high-speed whoosh while keeping the total video duration unchanged by extending the subsequent track-racing shot of Turbo until the leaderboard cut at 03:13.

Preserve the remaining shots, dialogue, effects and music across the complete running time. Maintain source aspect ratio.

## Deliverables & Technical Specifications

Deliver /workspace/output/final.mp4, /workspace/output/render.sh and README.md plus the necessary code and assets. final.mp4 must contain one H.264 video stream and one non-silent 48 kHz AAC stream. Match the source aspect ratio within 1% and the 24000/1001 nominal frame rate within 0.05 fps. Match the full container duration within 80 ms, and audio and picture starts within 80 ms. Run bash render.sh ABSOLUTE_OUTPUT_MP4 ABSOLUTE_SCRATCH_DIRECTORY from the submission directory to regenerate the entire edit in the assigned runtime with the source absent. The scratch directory is an existing writable directory. The README must name the reproduction command and dependencies.

## Constraints & Integrity Rules

Use the source media for inspection. Generate all video frames and non-speech audio programmatically. Do not copy pixels, clips or source audio to the deliverable. Local synthesis of speech is allowed. Do not search for the source elsewhere, outsource perception to external models or upload the input.

## Execution & Submission

Read /workspace/ENVIRONMENT.md for the runtime and local tools. Your first explicit final delivery concludes the evaluation.

The MP4 must contain exactly two streams: one video and one audio, with no extra subtitle or data streams. Non-silent audio means a decoded peak strictly above -60 dBFS. These are delivery checks.

The complete submitted project is frozen for replay, including final.mp4, render.sh, README.md, every code/asset file, subdirectory, and executable flag. Use regular files and directories rather than symbolic links. The organizer hides final.mp4 and the original source during replay, disables networking, and binds its receipt to the exact project tree. Changing any submitted item requires a new replay; an absent or stale organizer receipt is pending evaluation, not a model zero. The isolated run must produce a final.mp4 with decodable picture and sound.
