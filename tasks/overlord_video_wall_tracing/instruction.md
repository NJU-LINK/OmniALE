## Role & Background

A video wall is a grid of screens that can show different pictures at the same time. The exhibition team produced a film for the video wall, but the records of where its pictures and sounds came from have been lost. You are the assistant editor responsible for tracing and recording where each picture and sound segment came from.

## Input Materials

- `/workspace/materials/final.mp4`. 5 × 5 video wall edit with 48 kHz stereo AAC audio. H.264, 120.000000 s, 2896 × 2172, 24 fps.
- `/workspace/materials/sources/source-01.mp4`. Source film with no audio track. H.264, 1383.507125 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/sources/source-02.mp4`. Source film with no audio track. H.264, 957.000000 s, 640 × 360, 24 fps.
- `/workspace/materials/sources/source-03.mp4`. Source film with no audio track. H.264, 1442.190750 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/sources/source-04.mp4`. Source film with no audio track. H.264, 1600.015083 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/sources/source-05.mp4`. Source film with no audio track. H.264, 1090.625000 s, 640 × 360, 24 fps.
- `/workspace/materials/sources/source-06.mp4`. Source film with no audio track. H.264, 1012.261250 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/sources/source-07.mp4`. Source film with no audio track. H.264, 976.600625 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/sources/source-08.mp4`. Source film with no audio track. H.264, 1602.058792 s, 640 × 360, 24000/1001 fps.
- `/workspace/materials/submission_video_template.csv`. Blank picture ledger template.
- `/workspace/materials/submission_audio_template.csv`. Blank sound ledger template.
- `/workspace/materials/format.md`. Field definitions, notation, and change labels.
- `/workspace/materials/submission.schema.json`. Schema for the decoded CSV rows.

## Task Objectives

1. Count each continuous appearance of an independent picture as one segment. A segment can span several screens or change position, size, or crop. Keep cuts already present in the source within the same segment. Record different independent pictures separately, even when they appear at the same time. Split a segment when the source changes or playback jumps to another point in the same source.
2. For each picture segment, report its interval in the edit and record, in order, the screens that contain the top-left corner of its display region. If the segment has a source, also report the source filename, the interval in that file, and the applicable English change labels from the format guide.
3. Count each continuous use of a sound excerpt as one segment. Keep its dialogue, music, and effects together. Record independently edited sounds separately, even when they overlap. Split a segment when the source changes or playback jumps to another point in the same source.
4. For each sound segment, report when it is audible in the edit. If the segment has a source, give the supplied silent film's filename, the interval of the sound-producing event in that film, and the ID of the picture row that shows the same sound-producing event from that source. The picture may show just the relevant part of the event. The sound and its linked picture can have different time intervals in the edit.
5. If no supplied film corresponds to the entire segment, enter `no_source` in the source column and leave the related fields empty as specified in the format guide.

## Deliverables & Technical Specifications

Submit both files with one row per segment in the corresponding ledger.

- `/workspace/output/submission_video.csv` for picture segments.
- `/workspace/output/submission_audio.csv` for sound segments.

Save both files as UTF-8 CSV with an optional BOM. Use the exact English column names and column order from the templates. If either file is missing, unreadable, or cannot be parsed as UTF-8 CSV, if either header differs from the template, or if the run violates the integrity rules below, the task receives zero points.

Report times in seconds. Endpoints are rounded to the nearest millisecond, with half milliseconds rounded up. Each interval must end at or before the duration of the corresponding file at millisecond precision. Use unique segment IDs with at least one non-whitespace character and copy linked picture IDs exactly. List each applicable change label once per picture row. See `/workspace/materials/format.md` for field values and CSV quoting. `/workspace/materials/submission.schema.json` specifies the row structure after CSV parsing and JSON decoding.

We recommend sorting data rows in both ledgers by start time in the edit, earliest first. For picture rows with the same start time, use the first coordinate in each position sequence and sort by wall row, then by column, in ascending order.

Evaluation checks segmentation and coverage, source attribution, timing in the edit and source, picture positions and changes, and links between sound and picture segments.

## Constraints & Integrity Rules

Use only the supplied materials as evidence. General technical documentation is allowed under the shared environment rules. Do not search for or use outside copies of the source films, their soundtracks, or their subtitles. Do not search for or use current or historical task showcases, prior task versions, reference answers, scoring materials, earlier submissions, or agent traces. Do not upload task materials to external services or delegate any part of the task to an external service, including language, vision, or audio model APIs.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the wall-clock budget, compute resources, preinstalled models and software, and GUI instructions. Your first explicit final delivery concludes the evaluation.
