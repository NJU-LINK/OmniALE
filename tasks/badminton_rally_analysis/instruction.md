## Role & Background

Prepare a Chinese technical report for the doubles coaching staff from the full supplied doubles final broadcast. The coaching staff needs a searchable rally-by-rally appendix to verify the match analysis.

## Input Materials

Read the complete match and its original audio from /workspace/materials/match.mp4. Preserve the original full-broadcast timeline, including [2520,2580) seconds for the sound annotation. All input is prepared before the session; do not download or search for source recordings.

- /workspace/materials/match.mp4 — complete doubles final; exact media properties are listed in MATERIALS.md.
- /workspace/materials/MATERIALS.md
- /workspace/materials/format.md
- /workspace/materials/audio_events.schema.json

## Task Objectives

1. Recover every official rally and strike in order, excluding replays.
2. Record hitter, type, backhand, start and end frame, original timestamp and rally loss reason.
3. Identify the visually supported contact frame and record ambiguities. Use the original broadcast timeline.
4. Give four player positions in the 61 × 134 court system, with NA where permitted.
5. Summarize both games and cite rallies supporting tactical observations.
6. Annotate every discernible sound event in the original broadcast from 42:00 to 43:00 ([2520, 2580) seconds). Use absolute source seconds. Use one number for a brief discrete sound and an interval with two numbers for a sustained sound. Clip events at the window boundaries. List simultaneous distinguishable sounds separately and group inseparable repeated sounds as a single sustained event. Give each sound's type, audible description, attributed source and evidence for that attribution. Equivalent wording is accepted for the same audible event and source. Event type and time are checked separately. If the source cannot be identified, set both source and certainty to unknown and explain what you heard.

## Deliverables & Technical Specifications

Produce searchable text for every shot, one contact-frame image and one labelled position diagram per shot. Preserve the exact nine-column and POS/COUNT formats in format.md.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- match_report.pdf
- audio_events.json — the one-minute audio event log using audio_events.schema.json.

Use format.md for player identities, shot and loss-reason spellings, court coordinates, POS/COUNT lines, frame convention and searchable appendix layout. Assign official rally IDs continuously across games. A broadcast replay is evidence for the original contact only. Use the same shot sequence in tables, counts and pictures. Write the report in Chinese. In audio_events.json, use the exact event_type and certainty enums in the schema. Write sound, evidence and known sources in Simplified Chinese. Use the literal unknown for an unidentified source.

The evaluator checks the complete ledger, COUNT lines, and visual evidence coverage. Arrange shot blocks vertically in reading order on each appendix page, with the searchable shot row at the start of each block and its screenshot, POS line and diagram in that block. Embed the screenshot as a raster image. Diagrams may use raster images or vector graphics. Use the actual shot image for each distinct contact. The evaluator samples 24 shots across both games for hitter, source image and position checks. Missing evidence receives no credit for its corresponding check, and full report coverage limits the screenshot and diagram scores. The first two tactical observations receive credit when supported by their cited rallies. Cite rallies in searchable text (for example, R12 or 第12回合).

## Constraints & Integrity Rules

Use the supplied broadcast. Preserve source time and identity except for the transformations explicitly requested. Do not look up other recordings, match results, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
