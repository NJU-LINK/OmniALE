# Delivery formats

Place these items directly in `/workspace/output/`.

- `film.mp4`. Preserve all 4,633 frames at 24 fps and mux the submitted music mix. Video stream copy is allowed.
- `film-music.wav`. 48 kHz stereo 24-bit PCM. The first sample aligns with the first frame. Include silence in unscored portions, with a duration error of at most one frame.
- `project/film.RPP`. Use portable relative links to the audio media. Keep the source items, clip edits, fades, and processing editable.
- `assembly.json`, `edit-notes.md`, `CREDITS.txt`, and `story-turns.json`.

`story-turns.json` is an object with one key, `film`, whose value is an array of up to 24 chronological entries. Each entry has `time_s`, `who`, `from`, `to`, and `relation`. Use film seconds for `time_s`.

Use `left` for the woman in yellow who appears first and `right` for the man in black. IDs stay with the characters throughout the film. Use `both` for the two leads together and `third` for the third character. State enum: `setup`, `contest`, `fantasy`, `pause`, `part`, `return`, `intervention`, `reversal`, `end`. Relation enum: `initiates`, `answers`, `escalates`, `imagines`, `returns`, `interrupts`, `resolves`.

`assembly.json` is an array of item objects. Each object has `version` (always `film`), `pool_id`, `pool_sha256`, `source_in`, `source_out`, `target_start`, `playback_rate`, `pitch_semitones`, `gain_db`, `fade_in`, and `fade_out`. All times are seconds. State the source interval as `[source_in, source_out)` and measure `target_start` from the beginning of the film. List any additional processing in an optional explanatory field. Silent portions do not need placeholder items.
