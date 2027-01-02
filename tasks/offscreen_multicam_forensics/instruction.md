## Role & Background

You are a forensic analyst reconstructing what happened in a shared kitchen during a 165-second incident window. Three people worked at the same time in three separate work wings (A: sandwich station, B: egg / frying station, C: baking prep station). Each wing has one fixed security camera, but each camera only sees that wing's fridge and the aisle strip in front of it; the counters, sink, stove and cabinets of every wing are outside every camera's view. The only record of what happened in those blind areas is one mono recording from a single ceiling microphone that hears all three wings at once. The three camera clocks were never synchronised with the microphone.

## Input Materials

All inputs are read-only under `/workspace/materials/`:

- `cam_a.mp4`, `cam_b.mp4`, `cam_c.mp4`: silent H.264 clips, `264 x 648`, 30 fps, showing the fridge and aisle of wing A, B and C respectively. Durations differ (`166.0 s`, `160.0 s`, `168.0 s`). Each clip has its own clock `t_cam` starting at 0.
- `room_audio.wav`: 48 kHz mono PCM, exactly `165.0 s`. Its clock is the master clock `t_master` in `[0, 165]`. It contains all three wings simultaneously, plus a continuously running range hood and a fridge compressor that hums during part of the recording (neither is an actor's action).
- `floorplan.png`: layout of the three wings, the zones of each wing, what each camera can see, and the position of the single microphone (wing B is closest and driest, wing C is farthest, most reverberant and dullest).
- `zones.json`: the three actors and their cameras, the 18 zone IDs (6 per wing) with visibility, the closed list of 17 event classes with definitions (`event_classes`), and the definitions of the requested counts (`count_definitions`).
- `questions.json`: eight cross-modal questions (`Q1`, `Q2`, `Q4`, `Q5`, `Q6`, `Q8`, `Q9`, `Q10`), each with its required answer type.

## Task Objectives

1. **Synchronise the cameras.** For each camera find the constant offset such that `t_master = t_cam + offset` (seconds). Every offset satisfies `|offset| <= 10 s`. Fridge-door activity is the only thing the cameras and the microphone have in common.
2. **Detect and attribute events.** Using the audio (and the cameras where they help), list every action of the three actors over the whole 165 s that belongs to one of the 17 event classes in `zones.json`, with its actor, class and master-clock start and end. This includes the visible fridge visits and all actions in the blind zones.
3. **Track locations.** For every second `t = 0..164`, state the zone each of the three actors occupies during `[t, t+1)`.
4. **Count** the acoustic quantities defined in `count_definitions`.
5. **Answer** every question listed in `questions.json` (`Q1`, `Q2`, `Q4`, `Q5`, `Q6`, `Q8`, `Q9`, `Q10`).

## Deliverables & Technical Specifications

Write exactly one UTF-8 JSON file, `/workspace/output/forensic_reconstruction.json`, with this structure (all times in master-clock seconds):

```json
{
  "camera_sync_offsets_s": {"cam_a": 0.0, "cam_b": 0.0, "cam_c": 0.0},
  "events": [
    {"actor_id": "ACTOR_B", "class": "egg_crack", "t_start": 0.0, "t_end": 0.0,
     "zone_id": "B_PREP", "evidence": "short note on the audio/visual cue"}
  ],
  "zone_timeline_1hz": [
    {"t": 0, "ACTOR_A": "A_PREP", "ACTOR_B": "B_CABINET", "ACTOR_C": "C_PREP"}
  ],
  "counts": {"eggs_cracked_ACTOR_B": 0, "eggs_cracked_ACTOR_C": 0,
             "cutlery_drawer_slams_total": 0, "rim_taps_before_pour_ACTOR_B": 0},
  "answers": {
    "Q1": {"answer": 0.0, "evidence": "..."},
    "Q9": {"answer": "between_A_fridge_1_and_2", "evidence": "..."},
    "Q8": {"answer": ["cabinet_access", "egg_crack", "drawer_access"], "evidence": "..."}
  }
}
```

The values above only illustrate the format.

- `camera_sync_offsets_s`: three numbers, convention `t_master = t_cam + offset`.
- `events`: one object per event. `actor_id` is `ACTOR_A`, `ACTOR_B` or `ACTOR_C`; `class` must be one of the 17 keys of `event_classes` (lower case, exactly as written); `t_start < t_end`. Follow the granularity stated in each class definition: one event per fridge visit, cabinet visit, egg, contiguous beating bout, contiguous pour, and so on. Do not split one continuous action into several events and do not merge different classes into one event. Events of different actors may overlap. Incidental sounds that fit no class (footsteps, setting an item down, the hood or compressor) are not events. Events are compared with the reference one-to-one by actor, class and onset time, and second-by-second by actor and class; spurious or fragmented events lower precision.
- `zone_timeline_1hz`: exactly 165 rows, `t = 0..164`; each row gives a zone ID of that actor's own wing (`A_*`, `B_*`, `C_*` from `zones.json`) for all three actors.
- `counts`: integers for every key in `count_definitions`, using the counting unit stated there.
- `answers`: an entry for every question listed in `questions.json` (`Q1`, `Q2`, `Q4`, `Q5`, `Q6`, `Q8`, `Q9`, `Q10`); `answer` must have the exact type stated in `questions.json` (a number of elapsed seconds, a listed choice string, or a list of 3 class keys). `evidence` is a short free-text justification and is not scored.

## Constraints & Integrity Rules

Work from the supplied inputs and the documented public interface. External documentation and ordinary dependencies are allowed unless expressly restricted. Do not search for answers, upstream datasets, source annotations, the original recordings, hidden evaluation files, or other agents' submissions. Do not send task inputs to or delegate perception or decisions to external commercial APIs, remote model services, or general-purpose open-source LLMs, VLMs, Audio-LLMs, or Omni models (such as Qwen2.5-Omni, Qwen3-Omni, or Qwen2-Audio) downloaded or run locally. Do not modify anything under `/workspace/materials/`. Report what the evidence supports; when a cue is ambiguous, still give your best single answer in the required format.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the environment, tools, and wall-clock budget. Use `/workspace/work/` for scratch files. Write the final deliverable to `/workspace/output/forensic_reconstruction.json` and check that it parses as JSON and follows the structure above. After writing all requested deliverables under `/workspace/output/`, your final assistant response concludes the evaluation.
