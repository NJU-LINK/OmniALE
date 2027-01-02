# Delivery formats

Place these files directly under `/workspace/output/`.

- `final.mp4` — 1280 × 720 at 25 fps, H.264, mono AAC at 48 kHz with an optional Simplified Chinese `mov_text` subtitle track.
- `mix.wav` — mono 48 kHz PCM, −18 LUFS ±2 and ≤ −1 dBTP.
- `edit_map.json` — editable picture and original audio timeline using `schemas/edit_map.schema.json` (version `2.0`).
- `subtitles.srt` — UTF-8 numbered SubRip cues with `HH:MM:SS,mmm` timestamps. Cues must be ordered, non-overlapping and inside the film. Use cues for short editorial titles and speaker labels as needed.
- `claims.json`, `speaker_map.json`, `answers.json`, `README.md` — use the supplied templates and document how to reproduce the export.

Use paths relative to `/workspace/materials/`. Choose camera clips from `media/resolve/` and sound clips from `media/audio/`. Use `[start, end)` intervals in seconds on the 25 fps grid (0.04-second steps). Each clip keeps its source duration. Picture clips must cover the film without gaps or overlaps. Audio clips may overlap for mixing or leave silence. The optional audio fields are `gain_db`, `fade_in` and `fade_out`. Fades are in seconds.

Render from the two timeline files after editing them. The same command builds the WAV, encodes the final MP4 and embeds the SRT as a separate text track.

```sh
python3 /workspace/materials/render_timeline.py \
  --materials /workspace/materials \
  --edit-map /workspace/output/edit_map.json \
  --subtitles /workspace/output/subtitles.srt \
  --out /workspace/output
```

## Evidence identifiers

In the checklist answers, `audio.speaker` accepts `Headset-0` through `Headset-3`, identifying the delivered single-speaker recording. Use that recording to establish the speaker’s identity. `picture.cam` accepts `Closeup1` through `Closeup4`, or `Corner` as shown by the camera filenames. `source` is the offset from that source file’s first sample or frame, `out` is the offset from the start of the final export, and `length` is the duration. Use numeric seconds and a length from 0.15 to 120 seconds. The evidence span must fit within the exported film. The speaker map can use editorial display names.

A render without the embedded subtitle track uses the submitted SRT for scoring after the picture and audio pass independent timeline replay. Any embedded track must match that same SRT.
