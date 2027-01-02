# Delivery formats

- Under `v1/` deliver `final.mp4`, `mix.wav` (48 kHz stereo 24-bit PCM), `stems/{AMB,FOLEY_HUMAN,FOLEY_PROPS,CREATURE,SFX}.wav`, `reaper/session.rpp`, `shotcut/project.mlt`, and `media/`.
- The delivery also needs `cue_sheet.json`, `asset_manifest.json`, `processing_manifest.json` and `README.md`. Document production in English and make stems sum to the mix.



## Required paths

- `v1/final.mp4`
- `v1/mix.wav`
- `v1/reaper/session.rpp`
- `v1/shotcut/project.mlt`
- `v1/stems/AMB.wav`
- `v1/stems/FOLEY_HUMAN.wav`
- `v1/stems/FOLEY_PROPS.wav`
- `v1/stems/CREATURE.wav`
- `v1/stems/SFX.wav`
- `v1/media/`
- `v1/cue_sheet.json`
- `v1/asset_manifest.json`
- `v1/processing_manifest.json`
- `v1/README.md`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.

## Delivery records

Write `cue_sheet.json` as an object with `cues`. Each cue identifies the visible event, start and end seconds, the source sound or asset ID, and the output track. Use `asset_manifest.json` with `assets` and include an asset ID, local path, author, license and source per item. `processing_manifest.json` uses `reaper_project`, `shotcut_project`, `mix`, and `stems` paths relative to the `v1/` folder. It may include `bus_processing`, `external_plugins`, and `render_jobs`.

Document the AMB-only −4 dB trim for 30–100 seconds and its 0.5-second boundary fades in `processing_manifest.json`. Include the edit in the submitted project and render one final mix.

Submit `v1/` once at the end of the task.
