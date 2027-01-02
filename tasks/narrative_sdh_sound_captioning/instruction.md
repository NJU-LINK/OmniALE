## Role & Background

Prepare accessible subtitles for two short films for Chinese-reading deaf and hard-of-hearing viewers. Preserve English speech and use Simplified Chinese sound descriptions so viewers can follow the action, identify speakers and understand what happens off screen.

## Input Materials

- `/workspace/materials/reel1.mp4` follows students in the woods. It runs 492.000 seconds, with 1920 × 804 H.264 video at 25 fps and 48 kHz stereo AAC audio.
- `/workspace/materials/reel2.mp4` follows a family at their shop and at home. It runs 540.880 seconds, with 1920 × 1012 H.264 video at 25 fps and 48 kHz stereo AAC audio.
- `/workspace/materials/format.md` defines the caption and manifest fields, episode boundaries, timing tolerances and examples.

## Task Objectives

1. Transcribe all intelligible English dialogue verbatim, including overlapping, distant, off-screen and transmitted speech. Synchronize each phrase with the corresponding speech. Keep one ID per distinguishable voice within each reel, including changes of channel. A short unison response or cheer whose individual voices cannot be reliably separated may use one group ID. Keep separate IDs for distinguishable speakers, including distinguishable overlapping voices. Identify ambiguous speakers in the subtitles and give names established by the film in the manifest.
2. Caption consequential vocal sounds, changes of transmission or perspective, effects and musical changes using the rules in the format guide. Use the image to identify sources and channels. Record independently audible events separately, including events under dialogue or music. Time each episode from its audible start to its audible end.
3. Label each speaker's expressed emotion throughout each English turn. Use both delivery and visible performance. Split a turn at a clear change of emotion.
4. Transcribe each plot-relevant, readable on-screen message in its original language. Mark the first frame on which the complete block is legible and the first subsequent frame on which it is no longer fully legible. Include brief appearances and distinguish separate appearances.

## Deliverables & Technical Specifications

Write three UTF-8 files directly under `/workspace/output/`.

- `reel1.srt` and `reel2.srt` contain English dialogue, speaker labels and bracketed Simplified Chinese sound descriptions. Each cue must have a readable time line and text.
- `sdh_manifest.json` is one JSON object with integer `version` 3. Its `reels` object contains `reel1` and `reel2`, each with the arrays `speakers`, `dialogue`, `sound_events`, `emotions` and `ocr_events`. Use the fields and values defined in the format guide. Emotion and on-screen text belong in the manifest only.

Start each reel at zero. Put each sound's actual onset and end in the manifest. Its subtitle should cover the onset, with up to 0.5 seconds of layout tolerance on either side. Keep the dialogue and sound descriptions consistent across the files.

A missing or unreadable file, an empty or unparseable SRT, or failure of the required JSON structure above gives zero for the task. The assessment considers the coverage, timing and accuracy of sound events, dialogue in both files, speaker identity and names, readability, emotion and on-screen text. Equivalent sound descriptions and different readable cue breaks are accepted. Incorrect additions and omissions, including unused speaker entries and sound rows without corresponding displayed captions, reduce credit. Confirmed violations of the integrity rules also give zero.

## Constraints & Integrity Rules

Use only the supplied reels for scene evidence. You may consult general technical documentation and obtain general-purpose dependencies and tools for local use under the rules in `/workspace/ENVIRONMENT.md`. Do not search for or use source films, scripts, existing subtitles, annotations, current or historical task showcases, prior versions, related benchmark tasks, reference answers, scoring materials, earlier submissions or agent traces. Do not upload task materials or delegate perception, solving or verification to external services, models or agents.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the runtime, available software and models, network rules and time limit. Keep intermediate files under `/workspace/work/` and finish writing all three deliverables before submitting. Your first explicit final delivery concludes the evaluation.
