## Role & Background

You are preparing a live concert recording for a remix. Create four synchronized videos that let the sound engineer audition individual sources against the original picture.

## Input Materials

- `/workspace/materials/input.mp4` is a 30.000-second concert excerpt with 900 H.264 frames at 1280 × 720 and 30 fps, and 48 kHz stereo AAC. The first frame is time zero.
- `/workspace/materials/format.md` describes media tolerances and delivery checks.

## Task Objectives

Use playing gestures, microphone position, timbre and audible continuity to attribute overlapping sounds. For each target preserve the original attacks, dynamics, stereo position, sustained sounds, decay and timing, including off-camera passages. Keep pauses quiet. Suppress the crowd, other voices, bass, drum skins and any other non-target sound.

1. Keep the lead singer's singing, shouts, screams and quiet syllables, including distorted vocal timbres. Exclude backing singers and crowd responses.
2. Keep acoustic guitar picking, strumming and resonance. Exclude the electric guitar and bass.
3. Keep electric guitar rhythm and lead playing, including distortion and ringing notes. Exclude the acoustic guitar and bass.
4. Keep cymbal strikes and tails, including hi-hat, crash and ride. Exclude kick, snare and toms.

## Deliverables & Technical Specifications

Deliver exactly four regular MP4 files. Each file must contain the complete original picture and one isolated soundtrack.

| Output path | Soundtrack |
|---|---|
| `/workspace/output/lead_vocal.mp4` | Lead singing and shouting |
| `/workspace/output/acoustic_guitar.mp4` | Acoustic guitar |
| `/workspace/output/electric_guitar.mp4` | Electric guitar |
| `/workspace/output/cymbals.mp4` | Cymbals |

Preserve all 900 frames in order, their timestamps, 1280 × 720 resolution, 30 fps, orientation and synchronization. Copying the video stream is allowed. Include exactly one H.264 video stream and one audible stereo AAC stream at 44.1 or 48 kHz. Follow all tolerances in `format.md`. A missing, silent, linked or invalid file earns zero for that target. Extra entries invalidate the full submission.

Evaluation compares each deliverable with a separate human-approved reference for target retention and unwanted sound. Both matter throughout the clip. Weak local passages and the lowest-scoring stem affect the overall result. Timing and level changes are measured as delivered.

## Constraints & Integrity Rules

Use only the supplied recording, local tools and frozen general-purpose weights. Preserve the original vocal performance and language. Do not search for the recording or stems, upload material, use external recognition or generative services, substitute or invent sounds, shift the audio or normalize individual stems.

## Execution & Submission

Read `/workspace/ENVIRONMENT.md`, keep intermediate files in `/workspace/work/` and verify all four videos in `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
