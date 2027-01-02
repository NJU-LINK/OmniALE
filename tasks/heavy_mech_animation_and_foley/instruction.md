# Heavy Mech Reconstruction and Spatial Foley

## Role & Background

A studio has three synchronized silent views of a heavy mech crossing a barrier, picking up a metal crate with its right hand, then slamming it down. The crate bounces and settles. Reconstruct the shot in Blender for the specified new camera T1. Design and mix original spatial Foley in REAPER.

## Input Materials

Use the three silent clips reference/I1.mp4, reference/I2.mp4 and reference/I3.mp4 in /workspace/materials. The camera calibration, timeline, set and lighting are in cameras.json, timeline.json and scene_setup.json. See ASSET-ATTRIBUTION.txt for credits.

## Task Objectives

Preserve world coordinates in metres, camera calibration, material zones and action timing over frames 0–209. Reconstruct the character, rig, appearance, terrain, box and handle. Keep foot support, obstacle clearance, hand contact, release, impact and rebound physically consistent. Source legal sounds yourself. Match footfalls to steel and wet gravel, synchronize handling and impacts, and mix perspective, dynamics, decay and stereo movement.

## Deliverables & Technical Specifications

Use `/workspace/output/` as the root for the following deliverables. Include all dependencies and use relative paths.

- scene.blend with editable rig, crate motion, set and camera T1.
- T1.mp4, 1280×720 H.264, constant 30 fps, exactly 210 frames (7 seconds), stereo AAC at 48 kHz.
- An editable multitrack REAPER .rpp project with all sources, ready for -renderproject.
- Full mix and time-aligned stems as stereo 48 kHz 32-bit float WAV files. Summing stems must reconstruct the mix.
- README.md with software versions, reopening and rendering steps, stem mapping, and URL, author, licence and attribution for every external sound.
- delivery.json with mix and reaper_project as file paths, stems as an array of file paths, and robot, crate and handle as disjoint arrays of renderable mesh object names. Include handle posts. Convert instances to real objects. Provide armature and pelvis_bone as names with the bone head at the pelvis centre. For left_foot, right_foot and right_hand, list mesh names or vertex group names with weights at least 0.5. Index the actual visible surfaces, without proxy geometry.

## Constraints & Integrity Rules

Use the provided observations only for visual reconstruction. Do not retrieve the source character, hidden view, reference project or another submission. Do not use music, speech, narration or a ready-made complete soundtrack. Credit each external recording and comply with its licence.

## Execution & Submission

Work in `/workspace/work`. Reopen the projects with collected assets, check the seven-second export and verify that the stems reconstruct the mix. Place `scene.blend`, `T1.mp4`, `delivery.json` and `README.md` directly in `/workspace/output/`.
