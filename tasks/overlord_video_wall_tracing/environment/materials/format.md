# Source Ledger CSV Format

Use one row per segment. Preserve the template headers and column order. A filename cell contains a single supplied basename, such as `source-01.mp4`. Segment IDs are plain text, chosen by you. Use a unique ID within each table that contains at least one non-whitespace character. Copy the video ID exactly into its audio links, including capitalization and any leading or trailing spaces. IDs are local to the submitted ledgers.

We recommend sorting the data rows in each CSV by start time in the edit, earliest first. For picture rows with the same start time, use the first position in the sequence and sort by wall row and then by column, both in ascending order.

[`submission.schema.json`](submission.schema.json) describes the rows after CSV parsing. Read each CSV as an array of objects keyed by the exact column names. Decode interval, label and position cells as JSON and keep empty cells as empty strings. Submit the two CSV files. Use the templates for column order and the rules below for interval endpoints, position order and audio links.

## Video ledger

```csv
video_segment_id,edit_interval,source_file,source_interval,change_labels,position_sequence
```

| Column | Value |
| --- | --- |
| `video_segment_id` | Video segment ID. |
| `edit_interval` | Segment interval in `final.mp4`. |
| `source_file` | Supplied source filename, or `no_source` if the complete picture segment has no corresponding source. |
| `source_interval` | Interval in that supplied source film, or an empty cell for a no-source row. Always give the earlier endpoint first, including for reverse playback. |
| `change_labels` | JSON array of English labels for changes relative to the source. Use `["none"]` by itself if there is no listed change. Leave the cell empty for a no-source row. |
| `position_sequence` | Nonempty JSON array of `[row,column]` pairs. Each coordinate is a JSON number with an integer value from 1 to 5, counting from the top and left. Record the top-left screen of the display region on first appearance and then each time that coordinate changes. Record a return after leaving the position. Consecutive entries must be different. A picture that stays in one position has a sequence with one pair. |

Record positions for no-source video rows as well.

| Label | Change |
| --- | --- |
| `none` | No listed change. |
| `rotation` | Image rotated relative to its orientation in the source. |
| `nonuniform_scale` | Horizontal and vertical scaling differ, stretching or compressing the image. |
| `horizontal_flip` | Left-right mirroring. |
| `vertical_flip` | Top-bottom mirroring. |
| `speed_change` | Playback speed differs from the source, whether constant or varying. |
| `reverse` | The segment plays backward. |
| `window_translation` | The crop window moves across the source image over time. |

List each applicable label once. If the same geometric effect can be described by equivalent combinations, use the fewest labels. Cropping, proportional display fit, screen position and size changes, and skipped source time do not count as labels.

## Audio ledger

```csv
audio_segment_id,edit_interval,source_file,source_interval,linked_video_segment_id
```

| Column | Value |
| --- | --- |
| `audio_segment_id` | Audio segment ID. |
| `edit_interval` | Audible segment interval in `final.mp4`. |
| `source_file` | Supplied source filename for the sound-producing event, or `no_source` if the complete sound segment has no corresponding source. |
| `source_interval` | The sound-producing interval on the supplied silent film's timeline. Leave empty for a no-source row. |
| `linked_video_segment_id` | ID from `video_segment_id` for the submitted video row that shows the same sound-producing event in the same source film. The picture may show just the relevant part of the event. Its timing in the edit can differ from the audible segment. Leave empty for a no-source audio row. |

## Time and CSV notation

Use seconds from the beginning of the corresponding file. Write intervals as JSON arrays of two finite numbers, for example `[12.345,18.625]`. Endpoints are rounded to the nearest millisecond, with half milliseconds rounded up. Include the start and exclude the end. Both values must be nonnegative, and at millisecond precision the end must be greater than the start and at or before the duration of the corresponding file.

Encode the CSV as UTF-8 with an optional BOM. Use CSV quoting for cells containing commas or quotation marks. The interval above is stored as `"[12.345,18.625]"` and the label list `["none"]` as `"[""none""]"`. A required empty cell contains no text, brackets, or `null`.

## Example rows

These are fictional intervals and positions. In this example `a1` links to `v1`.

```csv
video_segment_id,edit_interval,source_file,source_interval,change_labels,position_sequence
v1,"[1.000,6.000]",source-01.mp4,"[100.000,105.000]","[""none""]","[[1,2],[2,2],[1,2]]"
v2,"[8.000,13.000]",no_source,,,"[[3,4]]"
```

```csv
audio_segment_id,edit_interval,source_file,source_interval,linked_video_segment_id
a1,"[2.000,4.000]",source-01.mp4,"[101.000,103.000]",v1
a2,"[9.000,11.000]",no_source,,
```
