# Piano feedback format (`feedback.json`)

```json
{
  "issues": [
    {
      "id": "I1",
      "type": "wrong_pitch",
      "measure": 99,
      "beat": 1.5,
      "hand": "LH",
      "expected_midi": 55,
      "played_midi": 56,
      "time_sec": 41.2,
      "pattern_id": "P99",
      "severity": 2,
      "clip": "clips/I1.wav",
      "comment": "explanation"
    }
  ],
  "patterns": [
    {"pattern_id": "P99", "description": "explanation"}
  ]
}
```

## Field Rules
- **Measure & Beat**: Use measure `0` for the pickup. In 3/4 time, count beats in quarter notes starting at `1`; the pickup begins on beat `3`. Middle C is MIDI `60`. `time_sec` is measured in seconds from the start of `recording.m4a`.
- **`hand`**: Use `"RH"` (upper staff), `"LH"` (lower staff), or `"both"` (for `unsteady_tempo`, `dynamics`, `voicing`, `hesitation`, `restart`).
- **`type`-specific fields**:
  - `wrong_pitch`: fill both `expected_midi` and `played_midi` (octave errors also belong under `wrong_pitch`).
  - `missed_note`: fill `expected_midi` only.
  - `extra_note`: fill `played_midi` only.
  - `rhythm`: locate beat/measure; document timing error in `comment`.
  - `unsteady_tempo`: fill integer `measure_end` (covering only the affected passage) AND required string `direction` (`"rushing"` or `"dragging"`).
  - `dynamics` / `voicing`: fill integer `measure_end` covering only the affected passage.
  - `hesitation`: set `measure`/`beat` to the next intended score note position after the pause.
  - `restart`: set `measure` to the interruption measure where repetition restarts.
- **`pattern_id` & `severity`**: `severity` is integer `1`–`3` (low to urgent). `pattern_id` references an entry in `patterns` (may be omitted or `null` if isolated).
