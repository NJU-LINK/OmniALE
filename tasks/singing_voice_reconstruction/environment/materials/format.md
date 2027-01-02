# Delivery formats

- In one delivery, include `Voice.wav` (30 seconds, 24 kHz mono 24-bit PCM), `Voice.RPP` and `voice-handoff.md`.
- Also include `Final.mp4`, `Mix.wav` (48 kHz stereo PCM), `Edit.mlt`, `timeline.json` (zero-based half-open source frame interval), and `HANDOFF.md` (alignment evidence and the distinction between pictured performer and timbre reference). Use English for production notes and preserve the guide language in the vocal.

`timeline.json` uses `fps`, `duration`, `source`, `source_in_frame`, `source_out_frame_exclusive`, `output_in_frame`, `output_out_frame_exclusive` and `speed`. Set the output range to `[0, 750)` and `speed` to `1`. Export `Final.mp4` in H.264 at 25 fps with 48 kHz stereo AAC. `Mix.wav` uses 24-bit PCM.

## Required paths

- `Voice.wav`
- `Voice.RPP`
- `voice-handoff.md`
- `Final.mp4`
- `Mix.wav`
- `Edit.mlt`
- `timeline.json`
- `HANDOFF.md`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.

All listed inputs are available at the start. Deliver one complete set of files. Mix.wav and Final.mp4 must contain the same reconstructed vocal as Voice.wav.
