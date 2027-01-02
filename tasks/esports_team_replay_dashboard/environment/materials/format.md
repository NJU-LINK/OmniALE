# Dashboard delivery format

## Final damage taken

Submit `damage_taken.json` as a UTF-8 JSON object with exactly two keys:

| Field | Value |
| --- | --- |
| `xuanran` | Xuanran’s total match damage taken from opposing heroes |
| `changsheng` | Changsheng’s total match damage taken from opposing heroes |

Use nonnegative integers in damage points. The evaluator compares each submitted total with its official end-of-match value using absolute relative error.

## Dashboard base

Submit `dashboard-base.mp4` with the aligned full views, identification labels and official commentary. Preserve each view’s entire image and original proportions in its declared rectangle, with captions outside the views. Keep labels, captions and highlights readable without obscuring play. The five AG player IDs are xuanran, zhongyi, changsheng, yinuo and dashuai.

## Commentary

Submit `commentary.json` in UTF-8 following [commentary.schema.json](commentary.schema.json). Use `schema_version` equal to `"2.0"` and `task_id` equal to `"esports_team_replay_dashboard"` (legacy alias `"coach-review"` is also accepted). Use the identifiers in [game-vocabulary.json](game-vocabulary.json).

- `view_rects` maps each player ID to the base video rectangle `{x,y,width,height}` in pixels. `caption_rect` specifies the caption area in the same units. Use absolute pixel coordinates.
- `subtitles` is ordered by start time. Each row has `start_s`, `end_s` and an ordered `facts` list. Each fact states the `actor`, `predicate`, `polarity` and `mode`. Identify an entity by its `kind` and `id`. Use optional fields from the schema for the object, means, location, timing or position. Use `when_without` with a counterfactual to state whose absence the commentator is describing.
- `highlights` records `start_s`, `end_s`, the highlighted `players`, and zero-based `subtitle_index`. A subtitle can appear without a highlight. A highlight overlaps the subtitle to which it refers.
- Each highlight also records the `event_view`, `event_start_s` and `visual_facts` of the visible action. Use seconds on the xuanran.mp4 playback clock for both the speech and the visible action. A replay remark and its earlier action can have different timecodes. Describe what was visibly done in `visual_facts`.

Intervals are left-closed and right-open, within the reference video duration. Subtitles must be non-overlapping. The same submitted facts drive the Simplified Chinese captions and code checks. The overlay tool draws the highlight on the actual player window and uses the submitted caption rectangle. Lay out the subtitles and labels so the game HUD stays readable.

For local preview:

```sh
python /workspace/materials/av_overlays.py --base dashboard-base.mp4 \
  --commentary commentary.json --output dashboard.mp4
```

The evaluator generates the canonical `dashboard.mp4` from your submitted base and commentary. Submit the base video, damage totals and commentary files.
