# Sprite Dialogue

## Role & Background

Reconstruct a dialogue scene from the supplied silent picture using editable 3D animation. Locate its contiguous original soundtrack in the longer recording and finish the synchronized scene with English captions in Shotcut.

## Input Materials

- `/workspace/materials/media/reference_silent.mp4`: 1280×536, 253 frames at 24 fps (10.541667 s), silent.
- `/workspace/materials/media/long_audio.wav`: 120 s of stereo source mix, 48000 Hz PCM.
- Character rigs: `/workspace/materials/assets/ellie.blend`, `/workspace/materials/assets/jay.blend`, `/workspace/materials/assets/phil.blend`, `/workspace/materials/assets/rex.blend`, `/workspace/materials/assets/victoria.blend`.
- `/workspace/materials/subtitle_spec.json` for timing, formatting and layout. `/workspace/materials/fonts/DejaVuSans.ttf` and `fonts/LICENSE.txt` for the font and its license.

## Task Objectives

1. Rebuild the full performance and camera in Blender, matching the reference’s visible characters, positions, gaze, body and hand motion, expression, mouth motion, framing, occlusion and props. A simplified non-subject background is allowed. Use editable 3D geometry, rigs, cameras and animation throughout. Map film frame 0 to Blender frame 1. Render 1280×536 at 24 fps for exactly 253 frames.
2. Select the matching continuous source excerpt by comparing picture and sound. Preserve the original speed and stereo mix. A single gain shared by both channels in the range 1/4–4 is allowed. Do not splice, dub, swap, sum or locally mute channels. The Blender project must independently mix the same audio and render the camera picture with VSE picture output and embedded scripts disabled.
3. Transcribe the complete in-window utterances verbatim in English. Use one cue per independently complete utterance, retaining linked interjections, repeated words and contractions. Exclude boundary-truncated speech, labels and non-dialogue sounds. Normalize NFKC, uppercase the text, use straight internal apostrophes, separate other punctuation with spaces, spell numbers as words, and remove periods within initialisms. Use greedy whole-word wrapping at up to 42 characters and two lines per cue.
4. Make an editable native Shotcut subtitle track with consecutive indices from 1 in display order. Use 28 px regular white DejaVu Sans with a black background, no effects or resizing, centered in `(0, 536, 1280, 104)`. Start times are the first visible frame and SRT ends are the last visible frame, both floored to whole milliseconds at 24 fps. A single-frame cue has equal start and end timestamps under this convention. Do not overlap cues or alter the underlying image geometry or timing. The SRT, native track and burned-in picture must agree.

## Deliverables & Technical Specifications

Under `/workspace/output/`, submit:

- `scene.blend`: native editable Blender scene, frames 1–253, actual animation, camera and portable original-sound edit. It must open and re-render in Blender 5.2.2.
- `post/film.mlt`: one native editable Shotcut 24.08.29 project at 1280×640, 24 fps, 253 frames, progressive, square pixels. Preserve the 1280×536 render at the top and add a 104-pixel black caption panel. Include its actual uncaptioned render and separate audio under `post/media/`. The soundtrack, picture and captions must be independently editable. Use local media and font dependencies, with no nested MLT, external HTML, scripts or embedded output consumers.
- `film.mp4`: Shotcut export at 1280×640, 24 fps, exactly 253 frames, H.264 with 48 kHz stereo AAC and burned-in captions. `subtitles.srt`: UTF-8 with `HH:MM:SS,mmm` times, exported from the native track. The given format sheet defines the timing arithmetic.
- Submit the supplied caption font as `fonts/DejaVuSans.ttf` and its license as `fonts/LICENSE.txt`. Place the `fonts/` directory directly under `/workspace/output/`.
- `notes.md`: name both tool versions, entry points, the Blender-to-Shotcut correspondence, audio arrangement, font and re-open and export procedure. Include all other dependencies.

Use relative paths and verify independent reopen and export after relocating the whole delivery. Keep the Blender re-render consistent with the uncaptioned postproduction material and Shotcut playback consistent with the film, apart from ordinary encoding differences.

## Constraints & Integrity Rules

Use Blender and Shotcut for their separate production stages. Do not embed or project the silent reference or use frames, cards or textured planes to impersonate the recreated scene. Do not use pre-burned captions or a timeline that only references the final film. You may use local tools and general documentation. Do not look up the original media, captions, transcripts or an existing solution and do not use remote inference services on any input or derivative.

The complete delivery above is required for compliance. Scoring can continue when an independent component is missing. Missing notes or a license are reported separately. Unverifiable native captions, font or SRT affect caption credit, and missing audio affects soundtrack credit. The film and a usable, authentic animated 3D scene must still support the picture and timeline checks.

## Execution & Submission

Use `/workspace/work/` for intermediate files and consult `/workspace/ENVIRONMENT.md` for the available software, hardware, local models and desktop. Your first explicit final delivery concludes the evaluation.
