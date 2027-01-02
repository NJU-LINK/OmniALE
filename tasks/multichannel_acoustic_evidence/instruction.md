## Role & Background

Investigate phone ringtone, music and dragging sound in a four-channel incident recording. The reviewer will open the report offline and replay your evidence in its original coordinate frame.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/INPUT_CONVENTIONS.md
- /workspace/materials/MATERIALS.md
- /workspace/materials/coverage_manifest.json
- /workspace/materials/evidence_manifest.template.json
- /workspace/materials/evidence_manifest.schema.json
- /workspace/materials/findings.schema.json
- /workspace/materials/findings.template.json
- /workspace/materials/incident.mp4 — 45.034000 s, mpeg4 1920×1080 at 30/1 fps, aac 48000 Hz, 4 ch
- /workspace/materials/render_report.py

## Task Objectives

1. Address each record in coverage_manifest.json using the supplied coordinate frames.
2. Link sound-source identity, position and motion to time-localized acoustic and visual evidence.
3. State uncertainty explicitly.
4. Do not turn uncalibrated image distance or loudness into a metric distance.
5. For camera rotation, use the specified direction and a turn-angle error of at most 15 degrees. For metric localization, give the required direction and a distance error of at most 1 metre. Both error limits include their endpoints. Score direction categories and yes/no fields by exact match. Explicit unknown is available where evidence is insufficient.

For camera records, report actual rotation over the interval. For a source at an instant, turn fields describe the rotation needed to centre that source. World motion uses the initial heading.

## Deliverables & Technical Specifications

Write the human-readable report in English or Chinese. Document the analysis steps, tool versions, parameters and channel conventions needed to reproduce your findings, including any scripts you rely on. Use relative media links and evidence windows on the original timeline. Preserve four-channel evidence, provide a playable report and keep displayed claims consistent with the JSON.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- findings.json
- evidence_manifest.json
- report.html
- evidence/

Keep every record ID, source ID and coordinate frame from coverage_manifest.json. For an instant include 0.25 s before and after, or cover the entire requested interval. Give evidence_focus, observation, source_association and limitations for each record. Link offline previews with relative href plus #t=start,end in clip time and data-record/data-evidence attributes. Keep the total duration of evidence focus for each record at or below the greater of 3 seconds and the required interval plus 2 seconds. Display the same findings in the report and in an embedded JSON script with id structured-findings. Follow evidence_manifest.schema.json. Evidence paths are relative to /workspace/output/ and lie under evidence/. Times in the manifest use the source clock, with start inclusive and end exclusive. Supply SHA-256 digests of the source file and of each delivered clip and preview. Provide original four-channel evidence and identify stereo browser previews. The structured-findings values and displayed report must match.

Original four-channel evidence may be an audio-only WAV (integer PCM or IEEE float) or an audiovisual container with one four-channel audio stream. It need not contain video. Each stereo browser preview must contain one video stream and one stereo audio stream. Preserve the original channel order and samples; evidence is compared with the source separately by channel. The existing manifest, source-clock intervals and SHA-256 requirements apply to both kinds of evidence.

## Constraints & Integrity Rules

Use the supplied media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

Work offline. Do not retrieve original recordings, scores, transcripts, dataset answers or other submissions. Do not upload inputs or delegate perception or reasoning to external services or separate general-purpose multimodal models (excluding the evaluated model itself).

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
