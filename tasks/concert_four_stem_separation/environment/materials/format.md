# Media contract

The source is a 30.000 s H.264 video with 900 frames at 1280 × 720 and 30 fps. Its stereo AAC audio is sampled at 48 kHz. Use the first picture as time zero.

- Each output must be a regular MP4 with one H.264 stream and one stereo AAC stream at 44,100 or 48,000 Hz. Preserve the source orientation. Each stream must start within 40 ms of zero and last 30.000 s within 80 ms.
- Copying the original picture packets and timestamps is accepted. Re-encoded video must keep all 900 frames in order at the same resolution and frame rate. Each timestamp may differ by at most 9 ms. For grayscale frames resized to 96 × 54, the 99th percentile of per-frame RMSE on the 0–255 scale must be at most 7 and the maximum at most 20.
- Stereo audio decoded to 32 kHz must contain at least 959,360 sample frames. Every sample must be finite, with an overall absolute peak of at least 0.00001 on a unit full-scale amplitude. The evaluator trims excess samples at the end or pads up to 640 missing trailing sample frames to 30 s.
- Use exactly the four filenames in the task, without additional files, folders or symbolic links.
