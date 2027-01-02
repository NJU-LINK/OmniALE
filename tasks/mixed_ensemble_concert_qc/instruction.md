## Role & Background

The production team has edited two chamber music performances into a single video. You are responsible for audiovisual quality control before release. The post-production team will use your performer roster and time-coded anomaly report to review each finding and identify any performers involved.

## Input Materials

- `/workspace/materials/concert_cut.mp4` shows a string quartet performance followed by a string quintet performance. The H.264 video track is 353.419733 seconds long at 1920 × 1080 and 30000/1001 fps (10592 frames). The AAC audio track is 48 kHz stereo.
- `/workspace/materials/format.md` defines the 20 candidate anomaly types and the reporting conventions.
- `/workspace/materials/players.schema.json` defines the performer roster schema.
- `/workspace/materials/forensics.schema.json` defines the anomaly report schema.

## Task Objectives

1. Identify the instrument and seat of each performer named in your anomaly report. Count seats from the viewer’s left in the first full-stage shot of each performance, starting at 1.
2. Review the full edit using its picture and stereo sound. Identify anomalies that fit the supplied definitions and distinguish them from normal performance and editing.
3. Record each anomaly once. Use separate records for different anomalies that overlap. Split an anomaly that crosses the boundary between performances into one record per performance. Use the full edit’s timeline and the performance bounds given in `format.md`.

## Deliverables & Technical Specifications

Write both files under `/workspace/output/` as UTF-8 JSON. Use the English field names and values specified in `format.md` and the corresponding JSON Schemas (Draft 2020-12).

- `players.json` is an object keyed by performer ID. Use `P1`–`P4` for `piece_1` and `P5`–`P9` for `piece_2`, assigning IDs in seat order within each performance. Include only the IDs used in `forensics.json`, each exactly once, in ascending numerical order. Keep the assigned IDs if the list has gaps. Use `{}` if no anomalies name a performer. Each entry contains `piece_id`, `stage_pos` and `instrument`.
- `forensics.json` is an array of anomaly records. Each record contains `piece_id`, `type`, `players`, `start_sec`, `end_sec` and `params`.

The task receives zero points if either required file is missing, is invalid UTF-8 JSON, or has the wrong root type. A violation of the integrity rules also results in zero points.

The anomaly report is assessed for detection, classification, performer attribution, type-specific parameters and temporal localization. Each anomaly that identifies a performer needs a correct roster entry. Missing, repeated or misplaced roster entries can invalidate the anomalies that cite them. Additional roster entries that no anomaly cites reduce performer-dependent credit.

## Constraints & Integrity Rules

You may consult general technical documentation and obtain ordinary dependencies for local use under the rules in `/workspace/ENVIRONMENT.md`. Do not search for or use source performances, related recordings or videos, musical scores, isolated tracks or source datasets outside the task package. Do not search for or use current or historical task showcases, prior task versions, reference answers, scoring materials, earlier submissions or agent traces. Do not upload task materials to external services or delegate any part of the task to external models, APIs or agents.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute resources, preinstalled models and software, GUI instructions and the wall-clock budget. Your first explicit final delivery concludes the evaluation.
