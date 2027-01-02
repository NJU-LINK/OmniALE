## Role & Background

Produce a six-chapter Mandarin field-guide film using the supplied bird observations. Viewers will use both the narration and the original field recordings to follow the observations.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/RESEARCH.md
- /workspace/materials/birds_source.mp4 — 185.504000 s, h264 1280×720 at 42693120/1424453 fps, aac 48000 Hz, 2 ch
- /workspace/materials/chapters.json
- /workspace/materials/segments.schema.json

## Task Objectives

1. Identify the species in spoken Mandarin and report English and scientific names.
2. Support chapter claims with visible morphology or behavior and audible events.
3. Distinguish the focal bird from background animals and sounds.
4. Mark uncertain attribution.
5. Keep each chapter's source sound audible without narration for at least two seconds.

## Deliverables & Technical Specifications

H.264/AAC, at least 1280×720, 30 fps. Preserve six chapters and their timing within 0.5 s overall. Include synchronized burned-in Chinese subtitles matching subtitles.srt (UTF-8). Provide an aligned 48 kHz integer PCM narration.wav covering the full chapter timeline within one output frame with silence between lines and inside every declared original-sound window. Match at least one declared window of two seconds or longer per chapter to the original source audio at zero lag with normalized waveform correlation of at least 0.80. Use chapters.json for chapter boundaries. Use absolute seconds from the start of the supplied film for all JSON intervals and chapter numbers 1–6. In UTF-8 segments.json, follow segments.schema.json and include audio_analysis_method and a segments array. Record segment, start, end, chinese_name, english_name, scientific_name, confidence, timed visual_evidence and audio_evidence, narration text with timing, original_sound_windows and sources (URL plus supported fact, or an empty list). Keep all six chapters in order at original speed, retain authentic calls, and do not add music.

A chapter without a qualifying original-sound window loses its source-audio credit. Every declared window must stay within the chapter and contain digital silence on narration.wav. At least one window must last two seconds or longer, have zero-lag waveform correlation of at least 0.80 to the source and have normalized RMS of at least 0.00001. Keep original_sound_windows in every chapter and use an empty list when no window is available.

Write the following to /workspace/output/. Preserve all required schema fields.

- final.mp4
- segments.json
- narration.wav
- subtitles.srt

For each chapter, the Chinese narration itself must identify the focal species or give one supported tentative identification. Show evidence for observable facts, mark uncertain sound attribution and avoid unsupported claims about the call source. Synonyms and genuine pronunciation/transcription ambiguities may be reviewed against audible narration. Use the file formats and six chapter boundaries given above.

Attribute a sound to the visible individual only when its call is synchronized or the source is otherwise unambiguous. Describe uncertain background sounds as such. A qualified genus or family identification needs supporting evidence when species-level features are unavailable. Correct pronunciation in the spoken guide and correctness of the burned subtitles are evaluated separately.

JSON chapter start/end must match chapters.json within one output frame (1/30 s). Narration and original_sound_windows must stay within their own chapter (1 ms rounding tolerance). For a visible or audible event at a chapter transition, visual_evidence and audio_evidence may extend at most 0.5 s into an adjacent chapter, but must overlap their assigned chapter and remain within the full source timeline. Describe the transition context in the evidence entry. This allowance does not move chapter boundaries, narration or original-sound windows.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. You may consult independent bird references through the supplied gateway when available. Report only actually visited URLs and what they support. Preserve all source-exclusion rules in RESEARCH.md. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
