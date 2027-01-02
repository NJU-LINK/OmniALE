# Delivery formats

- Under `v1/`, deliver `final.mp4`, `mix.wav`, `role_A.wav` through `role_H.wav`, `reaper/session.rpp`, `shotcut/project.mlt`, `audio_plan.json` and `edit_log.json` with a `shots` array.
- Keep locked picture dimensions, frame rate and frame count. Use 48 kHz WAV and a mix at −20 LUFS ±3 with true peak ≤ −1 dBTP. Include all referenced media or portable relative links. Preserve the original English speech.
- Include `reaper/executed_plan.json` under `v1/` for verifier replay. The plan must match the native projects.



## Required paths

- `v1/final.mp4`
- `v1/mix.wav`
- `v1/reaper/session.rpp`
- `v1/shotcut/project.mlt`
- `v1/audio_plan.json`
- `v1/edit_log.json`
- `v1/role_A.wav`
- `v1/role_B.wav`
- `v1/role_C.wav`
- `v1/role_D.wav`
- `v1/role_E.wav`
- `v1/role_F.wav`
- `v1/role_G.wav`
- `v1/role_H.wav`
- `v1/reaper/executed_plan.json`

Open native projects from a relocated directory before submission. Package editable tracks and all required media links using portable relative paths. Verify that a native render matches the submitted picture and sound.

## Executed plan

`reaper/executed_plan.json` describes the edits actually rendered by REAPER. The top-level object contains numeric `duration` (full locked-cut length in seconds) and a `tracks` array. Each track has `role`, optional `name` and `gain_db`, and an `items` array. Every item specifies `path` (`candidates/Cnnn.wav`, relative to the candidate input root), `at` (output start in seconds) and `duration` (output length in seconds). Optional numeric fields are `source_offset`, `rate`, `pitch`, `gain_db`, `fade_in`, and `fade_out`. Time values are in seconds, pitch is in semitones, and gain is in dB. Defaults are 1 for rate, 0.008 seconds for fade-in, 0.015 seconds for fade-out, and 0 for other optional numeric fields. Keep the original pitch (`pitch` must be 0). Use 1–24 tracks and at most 240 items in all. Use rates from 0.5 to 2 with the source span and output span in bounds. Keep the plan consistent with the native project. These fields describe the implemented edit.

`edit_log.json` uses `{ "shots": [...] }`. Use `shot`, `role`, `candidate_ids`, `sync_evidence` and `processing` to document each shot. Use role IDs A–H. The shot table is the source for the shot IDs.

Submit `v1/` once at the end of the task.
