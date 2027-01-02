## Role & Background

Create readable, speaker-labelled English subtitles for a reordered four-person meeting. The editor needs an editable subtitle handoff for overlapping English speech.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/README.md
- /workspace/materials/input/edit_boundaries.json
- /workspace/materials/input/original.wav — 259.498667 s, pcm_s16le 48000 Hz, 2 ch
- /workspace/materials/input/source.mp4 — 259.480000 s, h264 704×576 at 25/1 fps, aac 48000 Hz, 2 ch
- /workspace/materials/input/speaker_A.jpg
- /workspace/materials/input/speaker_B.jpg
- /workspace/materials/input/speaker_C.jpg
- /workspace/materials/input/speaker_D.jpg
- /workspace/materials/input/speakers.json
- /workspace/materials/input/transcript.txt
- /workspace/materials/input_manifest.json
- /workspace/materials/submission_schema.json
- /workspace/materials/tools/media.py

## Task Objectives

1. Reconstruct utterance and word timing from speech and the unordered transcript.
2. Preserve overlap, short replies, repetitions, self-corrections and negation.
3. Use the four reference portraits and the A/B/C/D mapping in speakers.json to identify participants in the meeting footage. Use visible speaking turns to associate each identity with the voice heard in the meeting, then track the speakers across camera cuts and offscreen turns.
4. During attribution check whether a shot shows the speaker or a listener.
5. Treat visible speaker evidence as uncertain where appropriate.

## Deliverables & Technical Specifications

Use distinct ASS speaker slots in the bottom 32%, split SRT on active-speaker boundaries and retain genuine repeated events. Supply an offline rebuild script and preserve the source picture and audio.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- interview.ass
- interview.srt
- preview.mp4
- alignment.json
- rebuild.json
- README.md

Submit an actual offline rebuild script pointed to by rebuild.json.argv and relinking instructions. Place English captions in four independent speaker slots. Set ASS Name and visible labels to A/B/C/D and prefix each SRT line with the speaker. Preserve independent repeated identical utterances as new ASS events and distinct SRT cues, including repeated short acknowledgements. SRT numeric IDs must be unique. Keep cues within edit_boundaries.json; split SRT into nonoverlapping active-speaker intervals. Use at most 42 characters/line, two lines per speaker and 24 characters/s. Ordinary cues last 0.4–6 s. Allow shorter natural responses. Keep the top 68% of the frame clear. Preserve 48 kHz source sound, all original pictures, order and speed.
Map every U ID in alignment.json.events with utterance_ids, speaker_id, start/end, ass_event_ids (one-based strings) and srt_cue_ids (actual ID strings). Both formats are evaluated for token coverage, precision, speaker assignment, overlap, readability, timed equivalence and mapping quality. Match source audio with normalized correlation ≥0.98. Align word-group boundaries to source speech (full timing credit at ≤150 ms, no credit beyond 500 ms). Equivalent segmentation is allowed.

Write text files as UTF-8 (an optional UTF-8 BOM is accepted). Deliver preview.mp4 as H.264 with yuv420p and 48 kHz AAC stereo, at the source resolution, frame rate and frame count. Burn the delivered ASS subtitles into the preview. The evaluator removes the original preview before replaying rebuild.json.argv offline. Placeholders {python}, {input}, {submission} and {output} resolve to Python 3, the read-only materials root, the relocated submission directory and a fresh output directory. The working directory is the relocated submission directory. Rebuild the preview from the source and editable subtitles.

Speaker identity in the burned preview, legible simultaneous captions, and an unobstructed head/shoulder and lip area are scored in the preview readability review. Two bottom lines over the table are acceptable. Adjacent same-speaker subtitles may split or merge a turn. You may remove empty fillers and stutters while preserving the final corrected meaning, quantities, polarity and speaker. Aim for agreement in visible text, speakers and timing across both formats for at least 98% of captioned time after removing style tags and standardizing speaker prefixes. The measured agreement contributes to the score.

In alignment.json, start/end describe speech. A linked same-speaker ASS event must overlap that speech. Each linked SRT slice must overlap a linked ASS display and contain the speaker label; a slice may lie entirely in its lead-in or tail. Optional display_start/display_end describe the earliest/latest linked ASS boundary, within 11 ms. Cue intervals must remain within the source and edit block.

The evaluator excludes malformed cues, cues outside the permitted edit block, and duplicate or conflicting SRT cues. The affected format receives reduced credit. Invalid alignment entries reduce mapping credit. Each subtitle file must contain usable cues, and alignment.json must contain a nonempty events array. The source and edit boundaries have a 1 ms tolerance. The isolated preview check compares decoded mono 8 kHz PCM sample for sample and requires at least 0.99 grayscale picture correlation at 160 by 90 pixels.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
