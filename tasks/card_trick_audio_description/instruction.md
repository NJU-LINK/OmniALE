## Role & Background

Create switchable Mandarin audio description of the disappearing-card sequence for a viewer who can hear the original dialogue. Your audience can hear the original soundtrack and relies on the description for picture-only information.

## Input Materials

The evaluation host checks the registered cut and read-only materials before the session. Work offline from /workspace/materials/input/source.mp4 and original.wav. Determine dialogue meaning and narration opportunities directly from the source soundtrack and picture. Use clear, consistent visual descriptions when a character name is uncertain.

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/input/SUBTITLE_NOTES.md
- /workspace/materials/input/original.wav — 148.074667 s, pcm_f32le 48000 Hz, 2 ch
- /workspace/materials/input/source.mp4 — 148.065000 s, h264 1280×720 at 24000/1001 fps, aac 48000 Hz, 2 ch
- /workspace/materials/player.html
- /workspace/materials/submission_schema.json

Use the local tools provisioned in the runtime or your own scripts to produce and save the actual Mandarin cue WAVs. Determine narration opportunities from the source picture and soundtrack; use consistent visual descriptions when names are uncertain.

## Task Objectives

1. Explain the visible transfers and changing possessor in reveal order.
2. Choose windows where a natural-speed spoken description fits without covering dialogue or critical effects.
3. Include cue intent, earliest knowable time and visible evidence.
4. Preserve every source frame and the original soundtrack.

## Deliverables & Technical Specifications

Supply actual cue audio, an offline rebuild script and working narration toggle. Apply 6 dB ducking during narration, with smooth edges, and align the VTT to the actual voice recordings.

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

Write all JSON and text as UTF-8. Follow the file schemas in submission_schema.json.

Describe only what is knowable at the time. When hands or cards are obscured, an accurate description of the visible reach or contact is sufficient. Keep foreground dialogue and narrative effects audible. Low-level background speech may coexist with narration while intelligibility is preserved. Submit a project that rebuilds independently and restores the original soundtrack when narration is switched off.

For the four full-length WAV tracks, signed integer PCM at 16, 24 or 32 bits and IEEE floating-point PCM at 32 or 64 bits are accepted. Every track must be 48 kHz stereo, finite, unclipped and aligned to the same timeline. Different accepted bit depths may be used across tracks. Gain, waveform retention and mix-sum error are measured after normalization to full scale; a higher PCM bit depth is not a format failure.

### Audio delivery and zero-score checks

The evaluator assigns 0 for failure of any of the following audio delivery checks. It compares finite stereo samples at 48 kHz with absolute normalized magnitude at most 1.000001, aligned at the decoded start. Waveform comparisons use the common-length prefix. The checker fits one linear gain across both channels and measures the residual relative to the RMS of the compared output. All four tracks must have the same sample count, and the narration track must contain audible narration (the digital silence check requires at least one nonzero sample).

- The RMS error between `mix.wav` and the sum of `ducked_base_track.wav` and `ad_track.wav`, relative to the RMS of `mix.wav`, must be at most 2%.
- Compare `base_track.wav` with the decoded first audio stream of `input/source.mp4`. The absolute decoded duration difference must be less than 80 ms, the fitted gain must be positive, and the relative residual must be less than 2%.
- Convert each cue start and end from seconds to samples at 48 kHz by rounding to the nearest sample. The resulting half-open sample bounds must satisfy `0 <= start < end <= track sample count`, and each cue WAV must exist. To compare `ducked_base_track.wav` against `base_track.wav` outside cues, exclude each cue and the 100 ms before and after it, then use every eighth remaining stereo sample frame. The absolute gain difference from unity and the relative residual must each be less than 2%.
- For each measurable cue, compare the ducked and base tracks after excluding the first and last 100 ms of the cue. A cue is measurable if this interior is nonempty and the L2 norm of its normalized base samples across both channels exceeds `100/32768`. The fitted linear gain must differ from `10**(-6/20)` by less than 0.06.
- Compare the first audio stream decoded from `accessible.mp4` with `mix.wav`. The fitted gain must differ from unity by less than 3%, the relative residual must be at most 15%, and the absolute decoded length difference must be at most 2,048 sample frames per channel.

If the host enables isolated rebuild validation with `OMNIALE_ISOLATED_REBUILD=1`, the offline rebuild is also a zero-score check. After removing the five finished media outputs, the evaluator runs the rebuild and compares the regenerated outputs with the submitted ones. The four WAVs must reproduce the same decoded sample arrays. The video must reproduce the frame count and reach grayscale pixel correlation of at least 0.99 when frames are downsampled to 160 × 90.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
