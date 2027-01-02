## Role & Background

Produce attributed English subtitles for 150.20 seconds of reordered meeting conversation. The editor needs independently timed English captions for four speakers in a moving view.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/README.md
- /workspace/materials/input/edit_boundaries.json
- /workspace/materials/input/original.wav — 150.293333 s, pcm_s16le 48000 Hz, 2 ch
- /workspace/materials/input/source.mp4 — 150.222000 s, h264 1280×652 at 25/1 fps, aac 48000 Hz, 2 ch
- /workspace/materials/input/speaker_A.jpg
- /workspace/materials/input/speaker_B.jpg
- /workspace/materials/input/speaker_C.jpg
- /workspace/materials/input/speaker_D.jpg
- /workspace/materials/input/speakers.json
- /workspace/materials/input/transcript.txt
- /workspace/materials/input_manifest.json
- /workspace/materials/submission_schema.json

Create, validate and rebuild the subtitles using installed local tools or your own scripts. Include every script needed by the delivered rebuild command.

## Task Objectives

1. Align the shuffled transcript to the speech in the full meeting recording.
2. Preserve short responses, repetitions, overlapping turns and edit boundaries.
3. Use the four reference portraits and the A/B/C/D mapping in speakers.json to identify participants in the meeting footage. Use visible speaking turns and the synchronized meeting audio to link identities to voices. Track those voices across cuts and when speakers are offscreen, including the camera wearer.

## Deliverables & Technical Specifications

At 25 fps, preserve all source frames and the source audio. Produce speaker-separated ASS and equivalent nonoverlapping SRT plus a burned preview and offline rebuild script. Keep subtitles in the bottom 32%.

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

In alignment.json, start/end are the utterance's speech interval. ASS times are its display intervals and may include readability lead-in or tail time while obeying the existing timing, duration and edit-boundary rules. Every linked ASS event must overlap the speech interval and use the same speaker. Each linked SRT cue must display that speaker and overlap at least one ASS event linked to the same utterance; an SRT slice may lie wholly within that ASS event's display lead-in or tail. Optional display_start/display_end record the earliest/latest linked ASS display boundaries (within 11 ms for centisecond rounding). Do not use display extensions to change speech timestamps or link unrelated cues. Timing quality is still measured against the source speech.

The evaluator excludes malformed cues, cues outside the permitted edit block, and duplicate or conflicting SRT cues. The affected format receives reduced credit. Invalid alignment entries reduce mapping credit. Each subtitle format earns up to 40 points independently. If neither contains usable cues the submission scores zero. Timed equivalence and valid mapping together earn up to 10 points. Coverage is measured against all 53 utterances; links must identify the right speaker and overlaps, and both speech boundaries must be within 500 ms of the reference. Invalid or absent alignment earns no credit for the affected mapping. The last 10 points cover the preview. To earn them, supply the required README, original picture and audio, matching burned ASS and a successful offline rebuild. A failed preview or rebuild forfeits those 10 points while retaining all earned subtitle and mapping points. The source and edit boundaries have a 1 ms tolerance. The isolated preview check compares decoded mono 8 kHz PCM sample for sample and requires at least 0.99 grayscale picture correlation at 160 by 90 pixels.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
