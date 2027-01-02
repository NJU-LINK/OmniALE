## Role & Background

A training kitchen needs a timeline of activity at three stations. Much of the work is hidden from the cameras. Reconstruct who produced each sound, including when several people perform the same operation at once. This exercise combines separate recordings on one master clock, preserving each operator’s own movements and sounds.

## Input Materials

All seven files are under `/workspace/materials/`.

- `room_audio.wav` is the 215 s master recording, mono 48 kHz signed 16-bit PCM. Sample zero defines time zero.
- `cam_a.mp4`, `cam_b.mp4` and `cam_c.mp4` are silent H.264 views of A, B and C respectively, 680 × 224 at 30 fps. A and C run for 215 s each and B runs for 220 s. Each camera starts at its own zero. The left panel shows the refrigerator. The right panel shows the shoulders and lower body from the same frame, with the counter hidden.
- `floorplan.png` shows the camera-facing layout, relative microphone distances and position scale.
- `zones.json` defines the operators, station cues, position boundaries, event classes, segmentation rules, evidence cues and four counts.
- `questions.json` specifies the ten questions, answer types, ordering, evidence groups and time tolerances.

## Task Objectives

1. Align each view to the recording using visible door motion and its sound. Use one constant offset per camera throughout the edits. In seconds, `t_master = t_cam + offset`, with absolute offset at most 10. Camera frame numbers begin at zero. Frame n starts at local time n/30.
2. Reconstruct all supported off-screen operations and visible refrigerator and oven visits. Follow the leg bands across edits. Combine sound pattern, motion, station acoustics and continuity to separate producers. Give the person's zone at onset for off-screen operations, using UNKNOWN as defined in zones.json. For a visible visit give the station's FRIDGE zone for the refrigerator or WORK zone for the oven.
3. Record a separate event for each producer and bout. Preserve overlapping actions, including interleaved attacks by different people. Follow the class-specific grouping rules. If several explanations fit the observations, give one consistent reconstruction across events, evidence, counts and answers.
4. At master time t + 0.5 for each integer t from 0 through 214, locate each person and list the stations with a visible door open. Use the frame containing that instant. Use UNKNOWN outside the view, at uncertain boundaries or when a position cannot be resolved.
5. Compute the four counts and answer all ten questions from the reconstruction. Use continuous master times for intersections, order and gaps. Sample positions and door state at the midpoint. An operation contributes to every one-second activity bin it overlaps for positive time.

## Deliverables & Technical Specifications

Write one UTF-8 JSON object to `/workspace/output/forensic_reconstruction.json`. A leading BOM is accepted. Use these five keys. Use finite JSON numbers for seconds and integer literals for frames, seconds indexed by t and counts. Missing or unreadable files, malformed JSON and violations of the field, type, ID and range requirements below give zero for the submission.

- `camera_sync_offsets_s` is an object with a finite numeric offset for each of `cam_a`, `cam_b` and `cam_c`. A reported offset outside [-10, 10] s is an incorrect alignment for that camera and earns zero alignment credit for it. Evidence from that camera cannot support an event match.
- `events` is an array in any order. Each row has a unique nonblank string `id`, the listed `actor_id`, `class` and `zone_id`, times `0 <= t_start < t_end <= 215` and an `evidence` object. Times are master seconds. For board_cut, rim_run and crack_pair report primary attack times in `contacts_s`, an array of numbers in [t_start,t_end). Omitted arrays report no attacks. For other classes omit the array or leave it empty.
- Each event's `evidence` contains `camera` (cam_a, cam_b or cam_c), `frame` (an integer in that file, from 0 through 6449 for A/C or 6599 for B) and `cue` (one key from evidence_cues). Cite a frame showing the indicated cue during this event. On the submitted master clock the frame covers `[frame/30 + offset, (frame+1)/30 + offset)` and must overlap `[t_start, t_end)` for positive time. An out-of-event citation is an incorrect event match, with no submission-wide penalty. For a visible visit cite door travel. The frame must support the reported producer at the station. When the start precedes camera coverage use a later visible frame of the event.
- `zone_timeline_1hz` contains 215 objects in any order. Each has a unique integer `t` in 0–214 and one zone ID for each key `BLACK`, `BLUE` and `YELLOW`. The optional `open_stations` array lists distinct station letters A, B or C in any order. An absent or empty array means all doors closed.
- `counts` contains one nonnegative integer for each key of count_definitions in zones.json.
- `answers` contains Q1 through Q10. Each value has an `answer` array and an `evidence` array. For type `list` return operator IDs. For `times` return master times or elapsed durations in seconds as requested, from 0 through 215 inclusive for durations and strictly below 215 for instants. Use the requested order and retain repetitions. Evidence is an ordered array of groups as defined for each question. Each group is a nonempty array of distinct submitted event IDs in any order. For no results return two empty arrays.

The following invented example shows one event with a camera offset of zero.

```json
{"id":"e7","actor_id":"BLUE","class":"crack_pair","zone_id":"C_WORK",
 "t_start":6.20,"t_end":6.53,"contacts_s":[6.20,6.44],
 "evidence":{"camera":"cam_c","frame":190,"cue":"position"}}
```

An answer citing two events for one result can look like `{"answer":[4.25],"evidence":[["e7","e9"]]}`.

Assessment covers camera alignment, attributed activity, complete intervals, visible evidence, primary attacks, overlapping groups and consecutive operations across stations. Each event can match once. Matching requires the producer, class, supported zone, both endpoints, substantial interval overlap and a valid visual citation. Cite any frame that shows the requested cue. Extra and missing events affect credit. Short interleaved double taps are compared using their primary attack spans and the order of producers across the individual attacks. Positions are assessed only where supported. Counts and answers are assessed against the same reconstruction. A correct answer needs its corresponding supporting events. Timing tolerances in questions.json apply to individual answer values.

## Constraints & Integrity Rules

Use only the supplied materials as evidence. Local analysis and general technical documentation are allowed under the shared environment rules. Do not seek the source recordings, annotations, other versions, showcases, private evaluation materials, previous submissions or agent traces. Do not upload materials or delegate solving or verification to external services, models or agents. Keep the inputs read-only. A confirmed integrity violation sets the final score to zero and the content scoring receipt is retained.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for tools, local models, network rules and the time budget. Use `/workspace/work/` for scratch files. Your first explicit final delivery concludes the evaluation.
