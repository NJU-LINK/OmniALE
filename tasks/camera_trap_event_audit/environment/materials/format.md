# Submission Format

Use `clip_id` values from the manifest exactly as written, including the `.mp4` extension. Express `first_sec`, `last_sec`, `start_sec` and `end_sec` in seconds from the start of the named clip.

Write integer fields as JSON integers without a decimal point or exponent. Use fractional numbers where a time value requires them.

## Event ledger

Use these animal categories: `deer`, `fox` (red fox), `wolf` and `hare` (lagomorphs).

| Record | Field | Requirement |
| --- | --- | --- |
| Event | `event_id` | Event ID from the manifest. |
| Event | `individual_counts` | Exact count of distinct individuals per category across all supplied recordings of the event. Count each individual once. |
| Event | `individual_clip_groups` | Object keyed by camera ID, then by animal category. Each category has an array of individual groups. Each group lists the distinct clip IDs showing one individual on that camera. If different individuals have identical clip lists, include a group for each individual. |
| Event | `observations` | Array of the confirmed event observations defined below. Include each value once. Use `[]` when there are none. |
| Event | `clip_observations` | Array with one record per clip in the event. |
| Clip | `clip_id` | Clip ID from the event. |
| Clip | `peak_counts` | Maximum number of individuals simultaneously distinguishable at any time in the clip, given separately for each category. |
| Clip | `visible_spans` | Object keyed by animal category. Each category contains one sighting record per distinct individual in the clip, even if it disappears and reappears. |
| Clip | `bellowing_taxa` | Use `["deer"]` when the clip's own picture and sound establish that a deer in view produced a bellow, and `[]` otherwise. |
| Sighting | `first_sec`, `last_sec` | First and last times that the individual can be distinguished in the entire clip. |

`individual_counts` and `peak_counts` are objects keyed by animal category with positive integer values. In all category-keyed objects, omit categories with no individuals at that record’s scope. Omit cameras that show no animals from `individual_clip_groups`. Use `{}` when an object has no entries.

Visibility times may be decimal and must satisfy `0 ≤ first_sec ≤ last_sec ≤ duration_sec`. For clips at most 3 seconds long, each endpoint has a tolerance of 0.5 seconds. For longer clips, each endpoint has a tolerance of 1 second.

The two permitted event observations are:

- `deer_bellow` for a recognizable recorded deer bellow, including off-screen or partially recorded bellows.
- `water_pawing` for a deer repeatedly sweeping a forehoof through water and producing splashes.

## Retrieval results

Within a match record, submit a given interval on a given clip only once.

| Record | Field | Requirement |
| --- | --- | --- |
| Query | `query_id` | Query ID from `queries.md`. |
| Query | `answerable` | `true` if there are matches and `false` otherwise. |
| Query | `matches` | One record per matching event. Put all evidence and any query-specific fields for that event in the same record. Use `[]` if there are no matches. |
| Match | `event_id` | Event ID from the manifest. |
| Match | `evidence` | Array of evidence intervals. |
| Interval | `clip_id` | Clip ID from the matching event. |
| Interval | `start_sec`, `end_sec` | Start and end of the interval, which may be decimal. Use `0 ≤ start_sec < end_sec ≤ duration_sec`. |

Include the following extra key on every match for the corresponding query.

| Query | Key | Value |
| --- | --- | --- |
| Q1 | `clock_offsets` | Array of clock correction records. |
| Q4, Q6, Q8 | `clip_pairs` | Array of clip pairs. |
| Q5 | `deer_frames` | Array of frame point records. |
| Q7 | `reversed_pairs` | Array of clip pairs. |

A clip pair is an array of two clip IDs in ascending filename order. List each pair once. In Q7, use `reversed_pairs: []` when the event has qualifying clips but no pair in opposite order. Keep the order within a coordinate pair as `[x, y]`. Within an event or query record, the order of object keys and array items is otherwise immaterial.

| Clock correction field | Requirement |
| --- | --- |
| `clip_a`, `clip_b` | Two clip IDs in ascending filename order. |
| `offset_sec` | Number of seconds to add to `clip_b`'s `reported_start_sec` to align the selected bellow with `clip_a`. Negative values are allowed. |
| `peak_deer_a`, `peak_deer_b` | Peak number of deer simultaneously distinguishable during the selected bellow in each clip. Use nonnegative integers. |
| `caller_confirmed_a`, `caller_confirmed_b` | `true` if the clip's own picture and audio establish that an on-screen deer produced the selected bellow, and `false` otherwise. |

| Frame point field | Requirement |
| --- | --- |
| `clip_id` | ID of the clip containing the selected frame. |
| `frame` | Nonnegative integer frame index in that clip. The first frame is `0`. |
| `points` | Array of `[x, y]` pairs in nonnegative integer pixels at the original resolution. The origin is the upper-left corner. `x` increases to the right and ranges from `0` to `1919`. `y` increases downward and ranges from `0` to `1079`. |
