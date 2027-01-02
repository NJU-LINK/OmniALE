## Role & Background

You are a 3D animator preparing a short editable reconstruction from separate picture and sound references. Rebuild the visible performance, then locate and synchronize the corresponding excerpt from the longer original soundtrack.

## Input Materials

- `/workspace/materials/media/reference_silent.mp4` is a silent 7.5-second reference at 640 × 360 and 24 fps.
- `/workspace/materials/media/source_recording.wav` is the 150.14-second original mix (rounded to hundredths), in stereo 48 kHz PCM.
- `/workspace/materials/assets/characters.blend` contains simplified static meshes for the two characters, with base colors, distinct eye meshes, and pre-existing part and vertex-group names.

## Task Objectives

1. Reconstruct the visible actions, cuts, timing, framing, and occlusion at the original playback speed. Rig, skin, and animate the provided characters. Keep both characters recognizable with continuous surfaces and plausible volume. Convey body, head and neck, and wing movement through actual surface deformation. Show eyelid and gaze changes in the rendered picture. Animate eyelids using the supplied eyelid mesh objects rather than replacing them with body-only deformations. Keep the supplied mesh object names and vertex-group names on their corresponding rendered surfaces. You may add controls, shape keys, subdivision, or auxiliary meshes. Hair, background, and fine textures may be simplified. Reconstruct unseen surfaces and depth as needed to support the visible views.
2. Identify the continuous original audio excerpt that corresponds to the silent picture. Preserve the mix, including music, character sounds, effects, overlaps, and timing, with at most one constant gain in the range 1/4–4 applied equally to both channels, without clipping. Start that excerpt at the beginning of the film. The Blender sound timeline may use a portable trimmed clip or trim a portable copy of the supplied recording directly.
3. Make the scene independently reopenable and renderable, with matching picture and sound in the editable project and the finished film.

## Deliverables & Technical Specifications

Write these files under `/workspace/output/`.

- `scene.blend` contains the editable 3D performance, cameras, and replayable sound timeline. Use frames 1–180 at 24 fps and 640 × 360. The scene must evaluate and render with automatic script execution disabled. Pack dependencies or keep them inside the delivery with relative paths, so the folder can be moved and reopened.
- `film.mp4` is the 7.5-second render from the scene at 640 × 360 and 24 fps. Use H.264 with `yuv420p` video and stereo AAC sound. Include the synchronized continuous excerpt of the original mix.
- `notes.md` describes tools, rigging and animation, audio placement, steps for reopening and rerendering, and known limitations.

Preserve the supplied body vertex groups named `probe_*` so that landmarks can be measured on the evaluated meshes. Missing landmarks receive zero for the affected samples. Missing notes are reported separately. Unusable stereo audio receives no soundtrack credit. A readable 3D scene with the original volumetric bodies, a camera and a film on the required picture timeline is essential for scoring.

## Constraints & Integrity Rules

Use editable 3D geometry for the finished picture. Do not include reference frames, footage, image-plane stand-ins, or video textures in the finished picture. Local scripts, automatic rigging, signal analysis, and editing tools are allowed. You may consult general documentation or obtain general-purpose tools and open weights for local use. Do not search for the source film, soundtrack, known clip timing, shot files, or existing solutions. Do not use reverse search, work identification, or audio/video fingerprint searches. Do not send the supplied material or its derivatives to external services. Do not use external inference services or delegate the task to another external agent (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for tools and execution settings. Put intermediate files in `/workspace/work` and final files in `/workspace/output`. Your first explicit final delivery concludes the evaluation.
