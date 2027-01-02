## Role & Background

Make a Mandarin audio-description version of the 81-second Sprite Fright excerpt for a listener following the original soundtrack. A listener must be able to switch narration off and continue with the original soundtrack.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/input/SUBTITLE_NOTES.md
- /workspace/materials/input/source.mp4 — 81.000000 s, h264 1280×536 at 24/1 fps, aac 44100 Hz, 2 ch
- /workspace/materials/input_manifest.json
- /workspace/materials/player.html
- /workspace/materials/submission_schema.json

Use the local tools provisioned in the runtime or your own scripts to produce and save the actual Mandarin cue WAVs. Determine narration opportunities from the source picture and soundtrack; use consistent visual descriptions when names are uncertain.

Use the original audio stream in input/source.mp4 as the sound source. Decode and resample it to 48 kHz stereo PCM16, aligned to source time zero and exactly 81 seconds (3,888,000 sample frames per channel): trim trailing decoded samples, or pad only the end with zeros if needed. Use this full-length audio for base_track.wav, documenting any common headroom gain. The offline rebuild must regenerate all four full-length tracks and the film from that video and the delivered cue WAVs.

## Task Objectives

1. Identify visually important actions, spatial relations and reveals.
2. Place natural-speed narration after the information becomes visible and before it loses its value.
3. Use the actual soundtrack to find room for description. Keep the original dialogue and key sound effects intelligible and audible. Do not cover them with narration.
4. Equivalent descriptions and feasible alternate time windows are acceptable.

## Deliverables & Technical Specifications

Preserve 1944 frames, 1280×536 at 24 fps. Supply rendered cue WAVs, 6 dB ducking in narration windows, a switchable player and an offline reconstruction script.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- accessible.mp4
- base_track.wav
- ducked_base_track.wav
- ad_track.wav
- mix.wav
- ad.vtt
- cues/
- ad_plan.json
- self_check.json
- player_config.json
- player.html
- rebuild.json
- README.md
- an offline rebuild script with its exact command in README.md

The narration toggle must switch between base_track.wav and ducked_base_track.wav + ad_track.wav without moving the playhead. Deliver all four full-length 48 kHz stereo PCM tracks, including mix.wav. Preserve original frame count and speed. The H.264/AAC accessible.mp4 contains the real mixed narration. Keep ad.vtt external. Use 6 dB attenuation during narration, restore original gain afterwards and document any common headroom adjustment. Use 50–100 ms smooth transitions where needed. Derive ad_plan.json from the actual cue WAVs with id, start/end, text, wav, visual_source_interval and knowledge_time. In self_check.json record measured duration, dialogue-overlap risk, redundant narration and unresolved choices. Deliver relative offline playback and reconstruction assets. The rebuild must work after the finished video is removed, without resynthesis. A typical speech rate is 3–4.5 Chinese characters/s. Other natural timings and equivalent descriptions are acceptable.

The relative RMS error between mix.wav and the sum of ducked_base_track.wav and ad_track.wav, measured on normalized PCM samples relative to mix.wav, must be at most 2%.

Write all JSON and text as UTF-8. Follow the file schemas in submission_schema.json.

Keep base_track.wav as signed PCM16. ad_track.wav, ducked_base_track.wav and mix.wav may independently use signed PCM16, PCM24, PCM32, or IEEE float32/64 WAV. Every track is full-length 48 kHz stereo; floating samples are finite and within normalized full scale. Audio comparisons normalize each track by its own encoding.

The source-to-base comparison permits less than 80 ms decoded padding difference, a positive common gain, and less than 2% relative residual error. Outside narration and its 100 ms transition margins, the ducked bed must match the base within 2% gain and residual error. Within steady narration regions, its linear gain must be within 0.06 of 10**(-6/20). The AAC mix must agree with mix.wav within 3% gain, 15% relative residual error and 2,048 decoded samples per channel. AAC encoder padding is compared at the end without shifting the soundtrack.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
