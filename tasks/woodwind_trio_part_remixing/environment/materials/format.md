# Source format

92.826 seconds, 1920 × 1080, 30000/1001 fps, H264 picture and AAC 48000 Hz 1-channel sound. The video runs for 92.826 seconds and the audio for approximately 92.793 seconds.

Picture verification: copying the original video stream is accepted. Re-encoded video is sampled at 3 fps, resized to 128x72 grayscale, and compared on the same timeline using pixel values from 0 to 255. Per-sample-frame RMSE must have its 99th percentile at most 6 and its maximum at most 18; the sampled frame count must match. Decoded audio length may differ by at most 80 ms and must contain finite samples with total squared energy at least 1e-8. Each MP4 has exactly one video and one audio stream. A failed output receives zero for that output only; the three output scores are averaged.
