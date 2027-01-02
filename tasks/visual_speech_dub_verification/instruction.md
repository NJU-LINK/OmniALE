## Role & Background

Check ten passages of Mandarin mouth motion against a Mandarin candidate dub. Prepare a Chinese audiovisual quality-control report so a second editor can verify each decision.

## Input Materials

- `/workspace/materials/input/dubbed_review.mp4` is a 69.700-second, 1280×720, 30 fps H.264 video with one 16 kHz mono AAC Mandarin candidate track. The visible original speaker articulates Mandarin. The candidate dub is synthesized offline in Mandarin. Their word boundaries may occur at different moments.
- `/workspace/materials/segments.json` lists the ten editorial passage IDs, with half-open source times in seconds and exact video frame ranges.
- `/workspace/materials/submission.schema.json` defines the deliverable.

## Task Objectives

1. For each passage, infer from the mouth motion and neighboring movements what the visible speaker says. Listen to the dub and independently recover its meaning. Compare the two readings, allowing natural Mandarin paraphrases. Wording, delivery and timing may vary when the meaning is preserved.
2. Assign `match`, `mismatch`, or `uncertain` to all ten passages. For every confirmed meaning change identify the meaning in both streams, the visible source interval, the dub interval, and a short explanation of the change. For a mismatch, report each distinct changed meaning once. Clean or uncertain passages carry an empty changes list.
3. Cite a visual frame range and an audio source interval for each passage and each change. Use global timestamps and zero-based decoded video frame numbers. Intervals are half open. Write a short explanation of what each cited visual sequence and audio moment establishes. Use multi-frame articulation in context and actual audible words. State ambiguity where the available signal does not justify a decision.

## Deliverables & Technical Specifications

Save `answers.json` and `report.md` under `/workspace/output/`. The JSON must conform to the supplied schema. Use UTF-8 Chinese for the Markdown report, one Markdown heading beginning with each passage ID (for example, `## Q01`), and show both independent readings and their evidence references. For an incomplete or uncertain reading explain what is still ambiguous.

Match the meaning of disputed words. Provide separate visual and audio windows and report each meaningful change once. If a word is genuinely unreadable, identify its position, the limited modality and the corresponding source interval. An evidenced equivalent paraphrase is acceptable.

Evidence may include at most 0.5 seconds (15 video frames at 30 fps) before or after its editorial passage. Each visual and audio interval must overlap that passage, remain within the original media, and preserve half-open coordinates. A visual interval contains at least two frames. The published source frame count and duration are in segments.json.

## Constraints & Integrity Rules

Work offline with the provided media and allowed local tools. Use the same source timeline in all evidence. Treat the dubbing performance and the original mouth motion as separate signals. Use neighboring frames to explain a potentially ambiguous shape. Do not retrieve the underlying dataset, original source audio, reference transcript or earlier submissions. Do not upload material or delegate perception to an external model.

Work offline. Do not retrieve original recordings, scores, transcripts, dataset answers or other submissions. Do not upload inputs or delegate perception or reasoning to external services or separate general-purpose multimodal models (excluding the evaluated model itself).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, installed tools, and the work directory. Your first explicit final delivery concludes the evaluation.
