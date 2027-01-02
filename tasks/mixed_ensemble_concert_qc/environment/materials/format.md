# Chamber Concert Quality-Control Report Format

Use the field names and allowed values listed below. Each member name in a JSON object must be unique.

## Performer roster (`players.json`)

Include exactly one entry for every performer ID used in a `players` array in `forensics.json`. Use the fixed IDs and ordering given in the task instructions. An empty roster is `{}`. See [players.schema.json](players.schema.json) for the object structure.

| Field | Value |
| --- | --- |
| `piece_id` | `piece_1` for the string quartet or `piece_2` for the string quintet. |
| `instrument` | `violin`, `viola`, or `cello`. |
| `stage_pos` | The integer seat number in the first full-stage shot of that performance, counted from the viewer's left. Use `1`–`4` for `piece_1` and `1`–`5` for `piece_2`. |

## Anomaly report (`forensics.json`)

See [forensics.schema.json](forensics.schema.json) for the record structure.

| Field | Value |
| --- | --- |
| `piece_id` | Use `piece_1` or `piece_2` as defined for the roster. |
| `type` | One of the labels in the table below. |
| `players` | An array of distinct performer IDs from `players.json` for the reported performance. Use the number of IDs and any role order specified in the type table. Use `[]` where specified. |
| `start_sec`, `end_sec` | JSON numbers in seconds from the beginning of the full edit. The interval includes its start and excludes its end. Use `0 ≤ start_sec < end_sec ≤ 128.194733` for `piece_1` and `128.194733 ≤ start_sec < end_sec ≤ 353.419733` for `piece_2`. |
| `params` | An object containing exactly the fields specified for that type. Use `{}` when the type has no parameters. |

## Anomaly types

| `type` | Definition | `players` | `params` |
| --- | --- | --- | --- |
| `audio_click` | A brief click in the mix that is not part of an instrumental attack. | `[]` | `{}` |
| `audio_clipping` | The peaks of the mix are cut flat, causing distortion. | `[]` | `channels` is `left`, `right`, or `both`. |
| `audio_phrase_repeat` | The full mix repeats the preceding passage while the pictured performance moves on. | `[]` | `{}` |
| `gain_pumping` | Several otherwise independent sounds and the background repeatedly rise and fall in level together. | `[]` | `{}` |
| `global_tempo_drift` | The sound of the entire ensemble increasingly leads or lags the picture. | `[]` | `direction` is `lead` when the sound grows earlier or `lag` when it grows later. |
| `local_video_freeze` | The image of one performer freezes while the rest of the picture continues to move. | The performer whose image freezes. | `{}` |
| `melody_sub` | A passage in one part changes melody across several notes while keeping its original attack rhythm. | The performer whose melody is replaced. | `{}` |
| `micro_desync` | One part briefly sounds ahead of or behind the performer's actions, then returns to sync. | The performer whose sound shifts. | `direction` is `lead` when sound comes before the action or `lag` when it comes after. |
| `micro_ghost` | Additional notes are audible in a part while its performer is visibly at rest. | The performer whose part sounds during the rest. | `{}` |
| `micro_mute` | A part briefly disappears from the mix without a replacement while the performer continues playing. | The performer whose sound is missing. | `{}` |
| `micro_pan_swap` | Two parts briefly trade their stereo positions while retaining what each performer plays. | The two performers whose positions are swapped. | `{}` |
| `noise_floor_jump` | The level of sustained background noise changes abruptly while the performance level remains continuous. | `[]` | `direction` is `louder` or `quieter`. |
| `pitch_glide` | The central pitch of a sustained note slides steadily upward or downward while the performer's left-hand fingering position remains fixed. | The performer whose note slides. | `direction` is `up` or `down`. |
| `room_reverb_mismatch` | Reverb tails change how they decay across multiple parts at once. | `[]` | `tail_change` is `longer`, `shorter`, or `shape_only` when the duration is similar but the decay shape changes. |
| `shadow_doubling` | A performer's original part disappears and the melody and rhythm another performer is playing at the same time occupy both stereo positions. | The performer whose part is copied, followed by the performer whose sound is replaced. | `{}` |
| `stereo_collapse_mono` | The left and right channels briefly carry the same mix, so their distinct positions disappear. | `[]` | `{}` |
| `stereo_phase_cancellation` | A sustained sound shared by both stereo channels has opposite polarity between them, reducing its contribution to their sum. | `[]` | `{}` |
| `timbre_sub` | A part still follows the performer's attack rhythm, but its sound briefly takes on the timbre of another instrument. | The performer whose timbre is replaced. | `{}` |
| `video_mirror_flip` | The full picture is flipped horizontally. | `[]` | `{}` |
| `video_motion_jump` | Within a shot, the movements of the active performers jump at the same frame boundary. The interval runs from the start of the last frame before the jump to the start of the first frame after it. | `[]` | `{}` |
