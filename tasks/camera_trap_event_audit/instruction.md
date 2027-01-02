## Role & Background

You are auditing camera trap recordings for a wildlife monitoring station. The station needs a ledger of the animals documented in each event and recording evidence for its retrieval queries.

## Input Materials

| Read-only path | Contents |
| --- | --- |
| `/workspace/materials/events/<event_id>/<clip_id>` | 94 MP4 recordings across 26 events. Each recording lasts 1 to 60.5 seconds, for a total of 22 minutes 41.5 seconds. The video is 1920 × 1080 H.264 at 30 fps. The original audio is 44.1 kHz mono 16-bit PCM. |
| `/workspace/materials/manifest.json` | The `events` array gives the `event_id` and recording list for each event. Each recording has a `clip_id`, camera ID, duration and reported start. Camera IDs are local to each event. `reported_start_sec` is measured from the earliest reported start among the supplied recordings of that event. |
| `/workspace/materials/queries.md` | Eight retrieval queries and their evidence requirements. |
| `/workspace/materials/format.md` | Field definitions, permitted values, time conventions and reporting rules for both deliverables. |
| `/workspace/materials/event_audit.schema.json` | Draft 2020-12 JSON Schema for the event ledger. |
| `/workspace/materials/query_results.schema.json` | Draft 2020-12 JSON Schema for the retrieval results. |

## Task Objectives

1. For each event in the manifest, count the distinct individuals in each animal category across all of its recordings. For each camera in the event, list the recordings in which each individual appears. Include a partially visible animal if its category is identifiable and it can be distinguished as an individual. Record the event observations defined in `format.md`.
2. For each recording, report the maximum number of individuals distinguishable at the same time in each category and the first and last times each individual is distinguishable. Indicate whether the recording’s own picture and sound establish that a deer in view produced a bellow.
3. For each query in `queries.md`, return all and only the events that satisfy its conditions. Include the evidence required for each match and record a no-match result when no event qualifies. For Q1, the submitted intervals must contain overlapping audio from the same selected bellow after the clock correction. Each interval must show the peak deer count reported for that recording while the bellow is audible.

## Deliverables & Technical Specifications

Write both files directly under `/workspace/output/`.

- `event_audit.json` contains exactly one record for each `event_id`, in the order of the `events` array in `manifest.json`. Each event record contains exactly one clip record for each `clip_id` listed for that event.
- `query_results.json` contains exactly one record for each `query_id` in the order given in `queries.md`, from Q1 through Q8.

Use only IDs from the supplied materials. Follow the corresponding JSON Schemas and `format.md`, including the specified English field names and category values.

Each file must be present, readable and valid UTF-8 JSON with an array at the root. The task receives zero points if either file fails to meet these requirements. A violation of the integrity rules below also results in zero points.

The assessment covers individual counts and groupings, event and recording observations, and the accuracy and completeness of retrieval results and their evidence.

A missing, repeated or misplaced ID can reduce credit for its ledger. Correct records that remain in the required order retain credit. Extra records with unissued IDs reduce the score for the file that contains them.

## Constraints & Integrity Rules

Base your findings on the supplied recordings and materials. General technical documentation and dependencies are allowed under the network rules in `/workspace/ENVIRONMENT.md`. Do not search for or use original recordings, the source dataset or its annotations beyond the supplied materials, or other outside sources of answers. Do not search for or use current or historical task showcases, prior task versions, reference answers, scoring materials, earlier submissions, or agent traces. Do not upload any task material to an external service or use an external service, model or agent to solve or review any part of the task.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the runtime, software, available models, network rules and wall-clock budget. This task provides FFmpeg and FFprobe 7.1.1 on PATH for the PCM audio in the recordings. Your first explicit final delivery concludes the evaluation.
