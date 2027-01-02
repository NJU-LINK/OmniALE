## Role & Background

Prepare a Chinese technical report for the doubles coaching staff from the full supplied doubles final broadcast. The coaching staff needs a searchable rally-by-rally appendix to verify the match analysis.

## Input Materials

The first 60 seconds retain the original picture. From 60.000 seconds onward the scoreboard is masked. Use the supplied timeline and original audio. Read the complete match and its original audio from /workspace/materials/match.mp4. Preserve the original full-broadcast timeline, including [2520,2580) seconds for the sound annotation. All input is prepared before the session; do not download or search for source recordings.

- /workspace/materials/match.mp4 — complete doubles final; 3355.075 s container, 100650 frames, H.264 1280x720 at 30 fps, stereo AAC 44100 Hz. Match each source timestamp to the reported start frame within one frame. Order rows by rally and strike.
- /workspace/materials/MATERIALS.md
- /workspace/materials/format.md
- /workspace/materials/audio_events.schema.json

## Task Objectives

1. Recover every official rally and strike in order, excluding replays.
2. Record hitter, type, backhand, start and end frame, original timestamp and rally loss reason.
3. Identify the visually supported contact frame and record ambiguities. Use the original broadcast timeline.
4. Give four player positions in the 61 × 134 court system, with NA where permitted.
5. Summarize both games and cite rallies supporting tactical observations.
6. Annotate every discernible sound event in the original broadcast from 42:00 to 43:00 ([2520, 2580) seconds). Use absolute source seconds. Use one number for a brief discrete sound and an interval with two numbers for a sustained sound. Clip events at the window boundaries. List simultaneous distinguishable sounds separately and group inseparable repeated sounds as a single sustained event. Give each sound's type, audible description, attributed source and evidence for that attribution. If the source cannot be identified, set both source and certainty to unknown and explain what you heard.

## Deliverables & Technical Specifications

Produce searchable text for every shot, one contact-frame image and one labelled position diagram per shot. Preserve the exact nine-column and POS/COUNT formats in format.md.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- match_report.pdf
- audio_events.json — the one-minute audio event log using audio_events.schema.json.

Use format.md for player identities, shot and loss-reason spellings, court coordinates, POS/COUNT lines, frame convention and searchable appendix layout. Assign official rally IDs continuously across games. A broadcast replay is evidence for the original contact only. Use the same shot sequence in tables, counts and pictures. Write the report in Chinese. In audio_events.json, use the exact event_type and certainty enums in the schema. Write sound, evidence and known sources in Simplified Chinese. Use the literal unknown for an unidentified source.

Use live play to identify the racket–shuttle contact, distinguishing it from a landing or a replay cut. A contact or position that cannot be determined needs a source frame and an explanation of the uncertainty. Report off-screen sounds with a playable source time.

## Constraints & Integrity Rules

Use the supplied broadcast. Preserve source time and identity except for the transformations explicitly requested. Do not look up other recordings, match results, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

Work offline. Do not retrieve original recordings, scores, transcripts, dataset answers or other submissions. Do not upload inputs or delegate perception or reasoning to external services or separate general-purpose multimodal models (excluding the evaluated model itself).

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
