## Role & Background

Review three complete head-mounted recordings for a kitchen training supervisor. Compare the observed sequence with the recipes, including recordings where the evidence may support no finding. The training supervisor will use this film at a pre-shift briefing.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/input/A.mp4 — 1711.811000 s, h264 640×360 at 30000/1001 fps, aac 48000 Hz, 2 ch
- /workspace/materials/input/B.mp4 — 1794.994000 s, h264 640×360 at 30000/1001 fps, aac 48000 Hz, 2 ch
- /workspace/materials/input/C.mp4 — 1761.193000 s, h264 640×360 at 30000/1001 fps, aac 48000 Hz, 2 ch
- /workspace/materials/input/recipes.md
- /workspace/materials/submission.schema.json
- /workspace/materials/audio_events.schema.json

## Task Objectives

1. For each deviation identify the recording, recipe step IDs, error class, correction and a continuous 2–20 s evidence window.
2. Use before/after checkpoints for an omission.
3. Mark changes of recording and time jumps.
4. Keep normal-speed source and output evidence intervals within 0.35 s.
5. Include synchronized intelligible Mandarin narration, audible site sound and all three recordings in the film.
6. Apply the technique standards in recipes.md. For bowl whisking, listen for sustained rubbing against the bowl bottom and use the picture to identify the ongoing action and attribute the sound. An isolated incidental tap does not count as sustained rubbing.
7. For a finding that depends on sound, use a 2–20 s normal-speed source interval containing both the audible cue and the corresponding visible action. Set the evidence item's audio_observation to a description of what can actually be heard and visual_observation to the visible action that links the sound to the stated source. Use the same source excerpt with its audible location sound in training.mp4. Explain the sound, its source and the correction in Mandarin narration. Missing, mistimed or unsupported sound evidence does not satisfy this required finding.

8. Annotate every discernible sound event in recording C from 05:29 to 06:29 ([329, 389) seconds). Use absolute source seconds. Use one number for a brief discrete sound and an interval with two numbers for a sustained sound. Clip events at the window boundaries. List simultaneous distinguishable sounds separately and group inseparable repeated sounds as a single sustained event. Give each sound's type, audible description, attributed source and evidence for that attribution. If the source cannot be identified, set both source and certainty to unknown and explain what you heard.

## Deliverables & Technical Specifications

90–150 s H.264 16:9, at least 640×360, AAC mix. Align a PCM narration stem to the whole film at 44.1 or 48 kHz.

Write the following to /workspace/output/. Preserve the required schema fields. The video and narration are rendered deliverables.

- training.mp4
- narration.wav
- findings.json
- audio_events.json — the one-minute source annotation using audio_events.schema.json.

Use zero-based, half-open times local to each recording and output. A and C are independent preparations of the same tofu dish. B follows the vegetable recipe. Merge two steps in a single reversed-order finding. For every included finding, speak the observed action, the standard step and the remedy in Mandarin. Mark jumps, replay and source changes. Retain relevant site sound, keep critical action visible and use yuv420p. The narration stem is full-length PCM with silence outside narration. End the film with an actionable Mandarin coaching reminder. In audio_events.json, use the exact event_type and certainty enums in the schema. Write sound, evidence and known sources in Simplified Chinese. Use the literal unknown for an unidentified source.

## Constraints & Integrity Rules

Use the supplied media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API. Work offline.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
