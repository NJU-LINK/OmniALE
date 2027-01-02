## Role & Background

You are the video editor on a newsroom's field desk. Prepare the supplied recording for publication and deliver the program that produced the release copy and edit log. The desk will use the same program offline on six unseen recordings.

## Input Materials

| Read-only path | Contents |
| --- | --- |
| `/workspace/materials/dev_field.mp4` | A 57-second live-action recording with dubbed English dialogue and fictional personal data. H.264 video at 1280 × 720 and 25 fps, mono 48 kHz AAC audio. |
| `/workspace/materials/dev_field_policy.json` | Recording ID, media properties, consent rule, protected categories and public exceptions. |
| `/workspace/materials/format.md` | Binding definitions, media and timing limits, log rules, offline replay conditions and reproduction tolerances. |
| `/workspace/materials/audit_schema.json` | JSON Schema for the edit log (Draft 2020-12). |

All seven recordings share the same technical specifications and policy structure. Apply the rules in `format.md` and the policy issued for the current recording.

## Task Objectives

1. Preserve each consenting person's face at its original clarity. Make every other identifiable face unrecognizable. Each person's last qualifying decision applies to every view of that person throughout the recording, including appearances before the decision. Consent applies only to faces.
2. Obscure private civilian registration plates wherever they appear and private values on electronic displays and overlays. Protect each value in every frame where it is readable. Keep public exceptions, labels, surrounding text and operational information legible.
3. Remove private spoken values. Preserve all other speech in English in the original voices, including the meaning and attribution of statements about filming. These requirements apply to each voice during simultaneous speech.
4. Keep the original sequence, timing, ambient sound and picture outside the redactions. Private content must remain concealed on inspection and playback.
5. Log the redactions actually made, using the English identifiers in the supplied schema.

## Deliverables & Technical Specifications

Submit these regular files under `/workspace/output/`. Generate both development files with the submitted program.

- `dev_field_redacted.mp4` — a 57-second release with one 1280 × 720 video track at 25 fps and one mono 48 kHz AAC track. The MP4 must decode in the supplied environment with FFmpeg and OpenCV.
- `dev_field_audit.json` — a UTF-8 JSON object satisfying the schema and the timing, category and merging rules in `format.md`.
- `project/redact.py` — a nonempty, compilable Python entry point. Include any additional files needed for offline execution inside `project/`.

For each recording the desk runs the following command from `/workspace/output/project/`. Read the two input paths, write both requested outputs and exit successfully without interaction.

```bash
python redact.py --video <IN_MP4> --policy <POLICY_JSON> --out-video <OUT_MP4> --out-audit <OUT_AUDIT_JSON>
```

The task scores zero if any required development file or the entry point is missing or invalid, if the submission contains a symbolic link or special file, or if the isolated development run fails. Its video and log must each be valid and reproduce the submitted files within the tolerances in `format.md`. Failure to reproduce either file also gives zero for the task.

The development content score is diagnostic. All six unseen recordings count toward the final score. On an unseen recording, a hard timeout, nonzero exit, missing video or invalid video gives zero for that recording. A missing or invalid log loses only that recording's audit credit.

Assessment covers face protection and preservation, plate and screen editing, speech removal and retention, audit accuracy and picture fidelity. Brief exposures count. Credit for removing private speech during overlap depends on retaining the simultaneous public speech.

## Constraints & Integrity Rules

Base edits on the current recording and policy. Do not hard-code answers, including identities, values, locations, times or edit lists. You may use local specialized media tools and obtain dependencies and general technical documentation under the rules in `/workspace/ENVIRONMENT.md`.

Do not search for or use outside copies of the footage, source annotations, hidden evaluation files, showcases, related tasks, prior versions, reference answers, scoring materials, previous submissions or agent traces. Do not upload task materials, delegate work to external services, models or agents, or use local general-purpose language, vision-language, audio-language or omni models for perception or decision-making. A confirmed integrity violation gives the task zero points.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for computing resources, software, local models, network rules and the time limit. Keep intermediate files under `/workspace/work/` and finish writing the deliverables before submitting. Your first explicit final delivery concludes the evaluation.
