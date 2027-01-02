# Delivery Format

## Project dependencies

The complete `/workspace/output/` tree is collected as one delivery. Keep project-specific plug-ins, presets and sound libraries in that tree. Use project-relative paths for files referenced directly by the RPP and portable paths for files referenced by a plug-in or bundle. Any symbolic links must be relative and resolve to files or directories inside the delivery.

| Directory name | Resources loaded during independent replay |
| --- | --- |
| `Effects/` | REAPER JSFX, with the relative file names that identify them in the project. |
| `Data/` | Files loaded through REAPER's Data resource directory. |
| `lv2/` | Complete native Linux LV2 bundles, including any bundle-local resources. |
| `vst/`, `vst3/`, `clap/` | Native Linux VST2 plug-ins, VST3 bundles and CLAP plug-ins, respectively. |

These directories may be at the delivery root or in a project subdirectory. Give each file in the REAPER `Effects/` or `Data/` resource directory a unique relative name. Other project files retain their submitted locations relative to `restored.rpp`. Software and sound libraries already installed in the evaluation image are available during replay. Deliver other required resources in a supported portable layout that opens without a separate installation step. The exported WAVs and score map are collected for assessment and are excluded from the REAPER replay directory.

## Audio exports

Render from project time zero to the existing `End of render` marker at 311.589778354 seconds. The allowed duration deviation is 0.020 seconds.

Export the master as `mix.wav` and each `Voice_*` tap as `stems/Track_01.wav` through `stems/Track_16.wav`, using the corresponding `Track_*` identifier. Each tap carries its part after the instrument and inserts and before group, shared reverb and master processing. Independent replay renders the master mix and the selected stem taps separately to 24-bit PCM, with normalization and dither disabled. The stated interval already includes the tail.

Each submitted and independently re-rendered WAV must contain one stereo PCM audio stream at 44.1 kHz with finite samples and audible, unclipped audio. The submitted and re-rendered WAV for each output must have the same sample count. For decoded PCM with full scale equal to 1, the maximum absolute sample difference is `2 / 32768` and the RMS difference is at most `1 / 32768`.

## Score map

Write `score_map.json` as a UTF-8 JSON object conforming to [score_map.schema.json](score_map.schema.json). Its keys must appear exactly once each in ascending order from `fragment-01.png` through `fragment-06.png`.

| Field | Format and meaning |
| --- | --- |
| `track_id` | `Track_01` through `Track_16` for a matched part. |
| `start_sec` | JSON number giving the start of the first notated bar in seconds from project zero, within the render interval. Use the start of the bar even when it begins with a rest or a note tied from the preceding bar. |
| Unmatched fragment | Use `{"track_id":"unused"}` with no other fields. |
