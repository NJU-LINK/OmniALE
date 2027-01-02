## Role & Background

You are the audio engineer taking over a 42-part production session in REAPER on Linux. Some of the commercial instruments and effects used in the original mix cannot load on this workstation. The handoff retains the MIDI performance and routing, with placeholders for the unavailable plug-ins.

## Input Materials

| File | Contents |
| --- | --- |
| `/workspace/materials/handoff.rpp` | REAPER handoff with MIDI parts `Track_01` through `Track_42` and the corresponding `Voice_*` stem taps. |
| `/workspace/materials/reference_mix.flac` | Target stereo mix, 286.954263 seconds including the render tail, 44.1 kHz, 24-bit FLAC. |
| `/workspace/materials/score/fragment-01.png` through `/workspace/materials/score/fragment-08.png` | Eight single-part PNG score fragments. Dimensions in pixels by fragment number are 01 (778 × 276), 02 (778 × 292), 03 (895 × 286), 04 (778 × 264), 05 (1260 × 269), 06 (778 × 289), 07 (778 × 286), 08 (861 × 264). |
| `/workspace/materials/format.md` | Project dependencies, render settings, stem signal path, reproduction limits and score map format. |
| `/workspace/materials/score_map.schema.json` | JSON Schema for the score map. |

## Task Objectives

1. Reconstruct the target mix in an editable REAPER project. Replace every active plug-in placeholder on its original track with a working, enabled and online plug-in. Keep each original bypassed effect on its original track and in bypass, with its original REAPER instance ID.
2. Preserve the original track names, routing (including MIDI sends, discrete rack outputs and stem taps), tempo map, time and key signatures, and MIDI performance (note pitches, start and end times, velocities, pedals, pitch bends and controller events in their original order). Additional sends, auxiliary tracks, controller mappings, articulation controls and automation must preserve the original routing, MIDI performance and stem taps. Any added notes must be articulation keyswitches in a separate MIDI take with a name beginning with `[keyswitch]`.
3. Identify the part and first bar represented by each score fragment. The passage must agree with the notation and its English sound annotation in the target mix. If no passage meets both conditions, mark the fragment as unmatched.

## Deliverables & Technical Specifications

Write all deliverables under `/workspace/output/`. Submit the complete directory, including every project-specific file required for isolated replay. See `/workspace/materials/format.md` for the supported dependency layout and independent render settings.

- `restored.rpp` is the editable project. Use paths relative to the project for its local files. The project must reopen in an isolated directory with those dependencies and reproduce every required WAV without user interaction in the same environment.
- `mix.wav` is the full stereo master rendered from `restored.rpp`.
- `stems/Track_01.wav` through `stems/Track_42.wav` are the individual stereo stems rendered from the corresponding `Voice_*` taps in `restored.rpp`.
- `score_map.json` is a UTF-8 JSON object keyed by the issued PNG filenames. Include every key from `fragment-01.png` through `fragment-08.png` exactly once in ascending order, with no omissions, repetitions or extra keys. For a match, provide the `Track_*` identifier as `track_id` and numeric `start_sec` (the start of the first notated bar in seconds from project zero). For an unmatched fragment, provide only `{"track_id":"unused"}`.

All WAVs must be full-length stereo 44.1 kHz PCM, with audible, unclipped audio. Follow `/workspace/materials/format.md` for the exact render interval, stem signal path, WAV validity and re-render agreement requirements, and `/workspace/materials/score_map.schema.json` for the map fields.

Missing or unreadable required files, invalid RPP or WAV files, or a score map that cannot be parsed as a UTF-8 JSON object result in zero points. A violation of the integrity rules below also results in zero points. The task also receives zero points if the project violates the preservation or MIDI requirements above, leaves an active placeholder unreplaced, cannot reopen in isolation, or fails to reproduce any required WAV within the tolerances in `format.md`. Score map entries are assessed against the issued fragment list and its order. Correct entries that remain in order retain credit. Extra entries with unissued IDs reduce the score-map credit.

Assessment covers project reproducibility, full-length similarity of each stem and the master mix, and score fragment localization.

## Constraints & Integrity Rules

Use native Linux REAPER and open-source replacements for unavailable instruments and effects. Keep the performance MIDI-driven. Do not insert audio takes or substitute pre-rendered parts or mixes. You may write scripts, consult general technical documentation and install open-source software and sound libraries under the rules in `/workspace/ENVIRONMENT.md`.

Do not search for or use source recordings, scores, MIDI, isolated tracks or dataset assets outside the supplied materials. Do not search for or use current or historical task showcases, prior task versions, reference answers, scoring materials, earlier submissions, or agent traces. Do not upload task materials to external services or use external models or APIs to interpret the materials, make decisions or perform the task.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the environment, software, tools and wall-clock budget. Your first explicit final delivery concludes the evaluation.
