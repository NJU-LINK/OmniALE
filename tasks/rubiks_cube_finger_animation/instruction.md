# Rubik Fingertricks

## Role & Background

Create a 20-second slow close-up tutorial for the 3×3 cube Ga-Perm. Show both hands picking up the cube, completing the algorithm and returning the solved cube to the table.

## Input Materials

- `/workspace/materials/assets/cube.blend`: the pre-scrambled 57 mm cube at the required starting orientation.
- `/workspace/materials/assets/hands.blend`: the supplied two-hand rig.
- `/workspace/materials/assets/table.blend`: the fixed tabletop.
- `/workspace/materials/subtitle_spec.json`: caption labels, layout and timebase. `/workspace/materials/fonts/DejaVuSans.ttf` and `fonts/LICENSE.txt`: the caption font and its license.

## Task Objectives

1. Execute `R2 u R' U R' U' R u' R2 y' R' U R` in order, starting with U yellow +Z, D white −Z, F green −Y, B blue +Y, R red +X and L orange −X. Directions are as viewed facing each turned face. `u` and `u'` move the top two layers together while the bottom stays with the supporting hand. For `y'`, turn the whole cube a quarter turn counterclockwise about the top normal so green faces right and orange faces front. Perform the final `R' U R` using the new right and top faces, and keep that orientation at the solved finish.
2. Start and finish with short static displays. Establish contact before lifting and before releasing after putdown. The driving digit or palm must move the intended layer and the other hand must stabilize the cube. Show both quarter-turns of each double turn and use both hands for `y'`. Use a physically plausible grip, with no teleporting, floating, hand or table penetrations, or resets to a neutral pose at each step.
3. Use a main teaching camera and at least one distinct auxiliary camera. Use a cut or inset to reveal the key wide-layer moves and the whole-cube reorientation. The top 1280×616 of the final picture is the animation, with a 104-pixel black caption panel below it.
4. Synthesize distinct, synchronized sounds for the lift, 12 layer moves, reorientation and putdown. Convey speed, single- and wide-layer movement and both detents in each double turn. Keep the static holds quiet. Use a separate audio track and burn the 13 two-line captions using the editable native Shotcut caption track. Align each caption with its action and avoid overlaps.

## Deliverables & Technical Specifications

Under `/workspace/output/`, submit:

- `scene.blend`: editable Blender scene, frames 1–600 at 30 fps, with the actual named cameras. It must re-render independently with scripts and VSE picture output disabled.
- `post/tutorial.mlt` and `post/media/`: one editable Shotcut 24.08.29 timeline. Include the adopted cameras’ 1280×616, 30 fps uncaptioned renders without redundant audio tracks. Keep Blender time correspondence and portable relative paths.
- `tutorial.mp4`: 1280×720, 30 fps, 600 frames, H.264, 48 kHz stereo AAC, with captions burned in. `soundtrack.wav`: 48 kHz stereo PCM. `subtitles.srt`: UTF-8 native Shotcut export. Include `fonts/DejaVuSans.ttf` and `fonts/LICENSE.txt` and the synthesis script or reproducible instructions.
- `delivery.json`: UTF-8 object. `tools.blender` and `tools.shotcut` each contain `version` and `purpose` strings. `demonstration.start_frame` and `end_frame_exclusive` are zero-based frame boundaries for pickup through putdown. `postproduction.layout` is `cuts` or `pip`, and `postproduction.cameras` lists objects with their `name` and nonempty `media` array of used paths under `post/media/`. `audio_synthesis.method` explains the process and may include a relative `audio_synthesis.script` path. `dependencies` lists the relative paths needed to reopen the projects.

Reload the entire delivery from another directory and verify that both projects open and replay.

## Constraints & Integrity Rules

Full compliance requires all files above. Descriptive metadata and license omissions are reported separately. An unavailable subtitle export or font affects caption credit, and an unavailable soundtrack affects sound credit. Keep camera-to-media bindings unambiguous. Camera pictures must remain verifiable after removing subtitles. Use cuts or axis-aligned rectangles with uniform scaling. The verifier checks the actual decoded frame timeline and compares picture regions against both native projects. Use square pixels. The verifier allows rounding of up to two pixels in the displayed width. Keep the hand scale uniform and nondegenerate throughout the animation.

Keep `cube_core` rigidly aligned with the cube body (the supporting bottom layer or the moving middle layer during a wide turn) at every frame and subframe.

Keep original mesh topology, vertex order and names for `hands_mesh`, `cubie_00` through `cubie_25`, `cube_core`, and `table_surface`. You may uniformly scale or rebind hands, add controls or subdivide the original control cage. Keep the cube’s size, spacing, sticker ownership and rigid cubies and keep the table stationary and visible. Do not substitute meshes, visibility tricks, planes or projected recordings. Do not use pre-made cube sound, mute substitutes, electronic buzz, unshaped white noise or unrelated music. Do not use prebaked captions, link the native project to the final film, download an existing tutorial, animation, recording or answer, or submit assets to external recognition or generation services. General tool documentation and offline tools are allowed.

## Execution & Submission

Use `/workspace/work/` for intermediate files and consult `/workspace/ENVIRONMENT.md` for the available software, hardware, local models and desktop. Your first explicit final delivery concludes the evaluation.
