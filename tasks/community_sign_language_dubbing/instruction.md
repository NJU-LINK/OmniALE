## Role & Background

Prepare twenty stand-alone Mandarin accessibility dubs of paired spoken scene labels and Chinese Sign Language turns. A listener opening any single turn needs to understand the setting and the signed message.

## Input Materials


- /workspace/materials/input/source.mkv contains 4731 frames of signing at 1280×720, 30 fps with mono 48 kHz audio. Listen to the short scene label before each signing window.
- /workspace/materials/segments.json lists the IDs and signing and reply windows. The right boundaries are exclusive. Each frame corresponds to 1,600 audio samples.
- /workspace/materials/output_schema.json defines the JSON deliverable.

## Task Objectives

1. In each reply, state the setting, object or event heard in the scene label, then render the visible signing in natural Mandarin. An introductory label or a fluent integration is acceptable. Preserve entities, action, time, negation and question form where present.
2. Deliver the isolated Mandarin replies on the original picture timeline. Keep the reply audio silent outside the published reply windows. Do not mix the source scene labels into the finished audio. Each listener must hear both pieces of information inside the reply.
3. Each reply must faithfully convey the visible signed facts and the heard context in intelligible Mandarin, with valid timing. Equivalent wording is accepted.

## Deliverables & Technical Specifications

Write the following files to /workspace/output/.

- dubbed.mkv with the original video bitstream and timestamps and one mono 48 kHz lossless FLAC or PCM16 track. Its decoded PCM16 audio must match reply.wav sample for sample.
- reply.wav with the Mandarin reply stem only, mono 48 kHz PCM16. Both audio outputs must contain exactly 7569600 samples. Samples outside reply windows must stay at or below −55 dBFS.
- segments.json with 20 IDs in input order and the fields start_sample, end_sample and spoken_zh. The evaluator detects active samples at amplitude 328 or above on a signed 16-bit scale and accepts up to 150 ms endpoint deviation. Per reply window it requires 120 ms of active samples, peak at least −32 dBFS, standard deviation at least −45 dBFS and at most 0.1% samples at clipping level.

The dubbed audio starts on the unchanged picture timeline and continues without gaps or shifts. The reply contains audible speech in at least one designated reply window.

## Constraints & Integrity Rules

Use only the supplied offline media. Preserve the original signing and timestamps. Derive each context from the preceding sound and each translation from the signing. Outside sources, dataset transcripts, external APIs and media uploads are prohibited.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the tools and offline rules. Your first explicit final delivery concludes the evaluation.
