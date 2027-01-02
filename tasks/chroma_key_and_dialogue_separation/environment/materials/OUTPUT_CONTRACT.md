Write to /workspace/output/.

- output_1.mp4 and output_2.mp4, silent H.264, 512×288 at constant 25 fps, exactly 100 frames each.
- voice_A.wav, voice_B.wav and voice_C.wav, mono PCM16 WAV at 48,000 Hz, exactly 1,152,000 samples each, beginning at source sample zero.
- dialogue_review.mp4, 512×288 at 25 fps for 600 frames, H.264 with mono 48 kHz AAC. Keep the visible guide and the correctly routed source audio.
- foreground_1/ and foreground_2/, each with exactly 0000.png through 0099.png. Use straight (unassociated) RGBA PNG with 8-bit or 16-bit channels at 512x288. The alpha channel is editable coverage, and RGB may include local edge decontamination.
- route.json, an object with a cues array. Each cue has integer first_frame (inclusive), integer end_frame (exclusive), and role (A, B or C). Cover frames [0,600) exactly, using contiguous intervals corresponding to the visible SOLO cards.
- README.md with method, libraries, color and alpha conventions, routing and limitations.

The supplied renderer rebuilds all three MP4s offline from the RGBA PNGs, green input plate, isolated WAVs, cue picture and route.json. Use it from any working directory:
python3 /workspace/materials/rebuild.py --input /workspace/materials/input --submission /workspace/output --output /workspace/output
The evaluator invokes the supplied renderer independently on your submitted layers and routing. The submitted output_1.mp4 and output_2.mp4 must match the independent reconstruction within a mean absolute decoded RGB-channel error of 3 levels per frame on the 0–255 scale. Submit independent straight-alpha foregrounds suitable for compositing over a different background. At least 0.2% of pixels in each frame must have alpha at or below 5% of full opacity.

The review checks the visible cue cards against the guide (up to 4 gray levels of mean per-frame error on a 0–255 scale). For each cue, the decoded audio must reach at least 16 dB SNR against the matching submitted stem at the unchanged sample positions. Two frames on either side of each cue interval are excluded from the SNR check for AAC transitions.
