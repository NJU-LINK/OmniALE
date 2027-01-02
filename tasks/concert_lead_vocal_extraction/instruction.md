# KVVAS Concert Lead Vocal Extraction

## Role & Background

Edit a live concert recording to deliver a lead-vocal-only video. Preserve both the singer's melodic lines and their shouted delivery.

## Input Materials

`/workspace/materials/input.mp4` is the complete 30.000-second excerpt (1280×720, 60 fps, H.264, stereo AAC at 48 kHz). Time zero is its first frame. See `/workspace/materials/format.md` for the source stream specifications.

## Task Objectives

Isolate the original lead singer. Preserve words, shouts, phrase attacks, tails, timing, stereo placement and relative level. Keep singing that continues off camera. Suppress instruments, crowd calls, responses and other non-lead sounds, including during vocal pauses. Use microphone position, performance gestures and audible continuity to resolve ambiguous sounds.

## Deliverables & Technical Specifications

Submit exactly `/workspace/output/lead_vocal.mp4`. Keep the complete original picture, frame order, resolution, timestamps and duration. Provide one H.264 video stream and one audible stereo AAC stream at 44.1 or 48 kHz. Copying the original video stream is allowed. Maintain synchronization. Evaluation compares local vocal fidelity and unwanted sound against a hidden, human-approved vocal reference. Both must be strong for a high score. Avoid global normalization, time shifting or adding generated material.

Delivery tolerances: each stream duration may differ from 30 seconds by at most 80 ms, and each stream must begin within 40 ms of time zero. Copying the original video packets and timestamps is accepted. For re-encoded picture, retain the frame count and keep every frame timestamp within 9 ms of the source. Grayscale frames resized to 96x54 are compared on the unchanged timeline: per-frame RMSE (0-255 scale) must have its 99th percentile at most 7 and its maximum at most 20. Decoded stereo audio at 32 kHz must contain at least 959,360 sample frames, only finite values, and a peak of at least 0.00001 on a normalized full-scale amplitude. Up to 640 missing trailing frames are padded only at the end for measurement; excess trailing samples are trimmed to 30 seconds.

## Constraints & Integrity Rules

Use the supplied source and local tools or general-purpose frozen weights. External recognition, source lookups and external generative services are prohibited. Keep intermediates outside the submission directory.

## Execution & Submission

Read `/workspace/ENVIRONMENT.md`, process the excerpt and verify the single output. Your first explicit final delivery concludes the evaluation.
