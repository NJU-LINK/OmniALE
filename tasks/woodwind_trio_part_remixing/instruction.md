## Role & Background

You are editing an ensemble recording for an audio postproduction handoff. The input contains the combined sound and shows the performers.

## Input Materials

- /workspace/materials/source.mp4. 92.826 seconds, 1920 × 1080, 30000/1001 fps, H264 picture and AAC 48000 Hz 1-channel sound. The video runs for 92.826 seconds and the audio for approximately 92.793 seconds.
- /workspace/materials/format.md. Technical input summary.

## Task Objectives

Use the viewer's left, center and right throughout.

1. Reduce the center flute by 6 dB.
2. Increase the left flute by 4 dB.
3. Keep only the left flute and right clarinet at their original mix levels.
4. Start each version independently from the original mixed input. Keep the picture, full timeline, synchronization and levels of all retained or untargeted parts.

## Deliverables & Technical Specifications

Deliver 01_middle_flute_down.mp4, 02_left_flute_up.mp4 and 03_left_flute_right_clarinet.mp4 in /workspace/output/. Each must be a decodable H.264 MP4 with one picture stream and one non-silent 48 kHz AAC mono or stereo audio stream. Keep each stream duration within 80 ms of the input and audio and picture starts within 40 ms. Copying the original video stream is allowed.

Picture verification: copying the original video stream is accepted. Re-encoded video is sampled at 3 fps, resized to 128x72 grayscale, and compared on the same timeline using pixel values from 0 to 255. Per-sample-frame RMSE must have its 99th percentile at most 6 and its maximum at most 18; the sampled frame count must match. Decoded audio length may differ by at most 80 ms and must contain finite samples with total squared energy at least 1e-8. Each MP4 has exactly one video and one audio stream. A failed output receives zero for that output only. All three outputs are assessed independently.
No text deliverable is required.

## Constraints & Integrity Rules

Use the supplied mixture and picture. Do not seek the isolated stems, outsource separation, or upload the input.

Work offline. Do not retrieve original recordings, scores, transcripts, dataset answers or other submissions. Do not upload inputs or delegate perception or reasoning to external services or separate general-purpose multimodal models (excluding the evaluated model itself).

## Execution & Submission

Read /workspace/ENVIRONMENT.md for the runtime and local tools. Your first explicit final delivery concludes the evaluation.
