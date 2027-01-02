# Delivery formats

- `{A,B,C}/target.wav` and `residual.wav` — 48 kHz mono 32-bit float, sample aligned and equal in length to each monitor. Their sum must reproduce `monitor.wav`.
- `{A,B,C}/review.mp4` — original 20 fps picture at its original speed and length with the target track. AAC is permitted.
- `session.rpp`, `media/`, and `source/` — portable editable session, used media, and reproducible processing.
- `edit-notes.md`, `asset-use.json`, `CREDITS.txt` — use Simplified Chinese for edit notes. Record source, license, tool versions and checksums.



## Required paths

- `A/target.wav`
- `A/residual.wav`
- `A/review.mp4`
- `B/target.wav`
- `B/residual.wav`
- `B/review.mp4`
- `C/target.wav`
- `C/residual.wav`
- `C/review.mp4`
- `session.rpp`
- `media/`
- `source/`
- `edit-notes.md`
- `asset-use.json`
- `CREDITS.txt`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.
