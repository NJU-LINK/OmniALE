# File and timeline contract

All output belongs in `/workspace/output/`:

```text
output/
├── repaired.wav
├── repaired.mp4
├── repair.rpp
├── changes.json
└── assets/
    └── ...all media needed by repair.rpp...
```

## Audio and picture

- Edit from `test_corrupted.wav` (48 kHz stereo 16-bit PCM). Its AAC counterpart is for watching/listening and is not sample-identical to the WAV. Preserve the sample values in normal regions when widening 16-bit to 24-bit. `repair-windows.json` gives the five affected portions. Local fades and decays may extend up to 0.5 seconds before or after the corresponding interval.
- Deliver 48 kHz stereo 24-bit PCM in `repaired.wav`: 87.000 seconds, 4,176,000 sample frames. Avoid clipping and non-finite samples.
- Stream-copy the input H.264 picture into `repaired.mp4`; use one stereo 48 kHz ALAC audio track containing the delivered mix, with no second corrupted track. ALAC is the lossless delivery codec; browser AAC previews are not the submission master.
- Preserve all 2,175 frames and their original timing. Do not change the video clock to fit replacement audio.
- `repair.rpp` must use relative media references contained in the output directory. Copy samples from the input into `assets/` when they are needed for replay. Replay must not depend on `/workspace/materials/`, an absolute host path, or a live network service.

## changes.json

The normative structural schema is `changes.schema.json`. Use UTF-8 JSON, finite numeric seconds and half-open intervals `[start_s, end_s)` on the 87-second test timeline.

- `actual_modified_intervals`: the sorted, non-overlapping union of all time intervals you actually changed, including fades and boundary extensions. Interval descriptions are editing regions, not one interval for each isolated changed sample.
- `repairs`: one record per repaired portion, using the supplied `id` (`E1` through `E5`) once. Include its `modified_intervals`, diagnosis, foley method, sources and uncertainties. The modification intervals must stay within the corresponding supplied window plus the 0.5-second allowance on each side. The union of all per-repair intervals must match the top-level actual modification list.
- `sources`: source excerpts used in the repair. Paths are relative to `/workspace` and use forward slashes, e.g. `materials/test_corrupted.wav` or `output/assets/snare.wav`. No `..` path components. Source intervals refer to the named source file, not the test timeline unless that source is the input recording. For fully synthesized sounds, an empty source list is allowed; describe synthesis in `foley_method`.
- `uncertainties`: strings describing what cannot be confidently determined. Use an empty list when there are none.

For every interval, `end_s` must exceed `start_s`. Test-timeline intervals must lie inside `[0, 87]`. Source intervals must fit within their named file. These relational checks supplement the JSON Schema.

This example shows one repair entry. Its source interval and editing choices illustrate the format.

```json
{
  "schema_version": "2.0",
  "time_reference": "test_video_seconds",
  "actual_modified_intervals": [{"start_s": 3.1, "end_s": 6.22}],
  "repairs": [
    {
      "id": "E1",
      "modified_intervals": [{"start_s": 3.1, "end_s": 6.22}],
      "diagnosis": "Example only: an audible phrase does not follow visible strikes.",
      "foley_method": "Example only: edit same-session samples and preserve local tails.",
      "sources": [{"path": "materials/test_corrupted.wav", "start_s": 12.0, "end_s": 12.2}],
      "uncertainties": ["Example only: the pedal is outside the shot."]
    }
  ],
  "uncertainties": []
}
```
