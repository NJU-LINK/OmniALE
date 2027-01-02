# Spring Trio Track Editing

## Role & Background

You are editing an ensemble recording for an audio postproduction handoff. The input contains the combined sound and shows the performers.

## Input Materials

- /workspace/materials/source.mp4. 130.931 seconds, 1920 × 1080, 30000/1001 fps, H264 picture and AAC 48000 Hz 1-channel sound.
- /workspace/materials/format.md. Technical input summary.

## Task Objectives

1. Reduce the center violin by 6 dB.
2. Increase the left violin by 4 dB.
3. Keep only the left violin and right cello at their original mix levels.
4. Start each version independently from the original mixed input. Keep the picture, full timeline, synchronization and levels of all retained or untargeted parts.

## Deliverables & Technical Specifications

Deliver 01_middle_violin_down.mp4, 02_left_violin_up.mp4 and 03_left_violin_right_cello.mp4 in /workspace/output/. Each must be a decodable H.264 MP4 with one picture stream and one non-silent 48 kHz AAC mono or stereo audio stream. Keep each stream duration within 80 ms of the input and audio and picture starts within 40 ms. Copying the original video stream is allowed.

## Constraints & Integrity Rules

Use the supplied mixture and picture. Do not seek the isolated stems, outsource separation, or upload the input.

## Execution & Submission

Read /workspace/ENVIRONMENT.md for the runtime and local tools. Your first explicit final delivery concludes the evaluation.

Picture verification: copying the original video stream is accepted. Re-encoded video is sampled at 3 fps, resized to 128x72 grayscale, and compared on the same timeline using pixel values from 0 to 255. Per-sample-frame RMSE must have its 99th percentile at most 6 and its maximum at most 18; the sampled frame count must match. Decoded audio length may differ by at most 80 ms and must contain finite samples with total squared energy at least 1e-8. Each MP4 has exactly one video and one audio stream. A failed output receives zero for that output only. All three outputs are assessed independently.
