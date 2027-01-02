# Delivery formats

- The single delivery under `v1/` requires `final.mp4` (H.264, locked picture), `mix.wav` (48 kHz stereo 24-bit PCM, −20 LUFS ±2, ≤ −1 dBTP), and `stems/{AMB,FOLEY_HUMAN,FOLEY_PROPS,MECH,SFX}.wav`.
- It also needs `reaper/session.rpp`, `shotcut/project.mlt`, `media/`, `cue_sheet.json`, `asset_manifest.json`, and `processing_manifest.json`. Use English descriptions.



## Required paths

- `v1/final.mp4`
- `v1/mix.wav`
- `v1/reaper/session.rpp`
- `v1/shotcut/project.mlt`
- `v1/stems/AMB.wav`
- `v1/stems/FOLEY_HUMAN.wav`
- `v1/stems/FOLEY_PROPS.wav`
- `v1/stems/MECH.wav`
- `v1/stems/SFX.wav`
- `v1/media/`
- `v1/cue_sheet.json`
- `v1/asset_manifest.json`
- `v1/processing_manifest.json`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.

## Delivery records

Write `cue_sheet.json` as an object with `cues`. Each cue identifies the visible event, start and end seconds, the source sound or asset ID, and the output track. Use `asset_manifest.json` with `assets` and include an asset ID, local path, author, license and source per item. `processing_manifest.json` uses `reaper_project`, `shotcut_project`, `mix`, and `stems` paths relative to the `v1/` folder. It may include `bus_processing`, `external_plugins`, and `render_jobs`.

Submit `v1/` once at the end of the task.
