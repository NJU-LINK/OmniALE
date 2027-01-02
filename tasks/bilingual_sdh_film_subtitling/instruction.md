## Role & Background

You are the SDH (subtitles for the deaf and hard of hearing) captioner for two short-film reels. The house style serves a Chinese-reading deaf and hard-of-hearing audience: spoken dialogue stays verbatim in English, while every sound caption is written in Simplified Chinese inside square brackets. A deaf viewer must be able to follow who is speaking, through what channel a voice arrives, and every sound that carries story information, without hearing the soundtrack.

## Input Materials

All inputs are read-only under `/workspace/materials/`:

- `/workspace/materials/reel1.mp4` — 371.04 s, H.264 1280×720 25 fps, AAC 48 kHz stereo. An outdoor reel: two armed security guards flee through a forest from something that has escaped.
- `/workspace/materials/reel2.mp4` — 414.64 s, H.264 1280×720 25 fps, AAC 48 kHz stereo. An indoor reel: a woman waits at a facility reception window and is then questioned in an office.

Times in all deliverables are seconds from the start of the respective reel.

## Task Objectives

1. Transcribe all intelligible dialogue verbatim in English (including speech heard over radio, loudspeaker or earpiece, through glass, or off-screen).
2. Identify who speaks each line: assign one consistent speaker ID per distinct voice within each reel (the same person keeps the same ID when heard over a device), and give a character name when the film establishes it.
3. Caption every sound that the SDH rules below require, timed to the sound's onset, and do not caption sounds that are not there.
4. Deliver broadcast-readable SRT files that follow the readability rules below, plus a machine-readable manifest that mirrors them.

## Deliverables & Technical Specifications

Write exactly these files to `/workspace/output/` (UTF-8, an optional BOM is accepted):

- `reel1.srt`, `reel2.srt` — the SDH subtitles.
- `sdh_manifest.json` — the structured index described in section D.

### A. What must be captioned (SDH rules)

Caption each of the following as a separate sound caption whose cue is on screen at the sound's onset:

1. **Vocal sounds** (`vocal`): non-speech vocalisations and marked voice qualities of any character, on- or off-screen — screams, yells and shouts, gasps, sighs, panting or heavy-breathing episodes, grunts and groans of effort or pain, choking, coughing or spitting, sobs and whimpers, laughs, chuckles and scoffs, and the start of whispered speech.
2. **Transmission and perspective** (`transmission`): device signal sounds (radio squelch, beeps, static bursts) and the first line of each passage of speech heard through a device or barrier (radio/walkie-talkie, loudspeaker/PA, earpiece, through glass or a door) or as a distant off-screen voice.
3. **Sound effects** (`sfx`): sounds that convey action, threat or off-screen events — gunfire, explosions, impacts, bodies or objects falling or clattering, weapon handling (cocking, clicks), doors, footsteps that convey movement or approach, lighters, bells and chimes, a folder or papers slapped down or thrown (not routine page handling), animal or creature vocalisations (name the kind, e.g. bark, growl, roar, shriek), aircraft and vehicles.
4. **Music** (`music`): the start of each music cue (with its mood or style), a distinct sting or swell that starts a new musical section, and a music stop when it is dramatically meaningful.

One caption per episode: a continuous or rapidly repeated sound (gaps under 2 s) is one event captioned at its onset; caption it again only after it stops and restarts or clearly changes character (for example a dog's growl turning into barking). Name the source and the kind of sound concretely (e.g. `[远处狗吠]`, `[手机振动嗡嗡响]`, `[雷声隆隆]`); generic words such as `[声音]`, `[噪音]`, `[音效]` do not count.

Do **not** caption: the tone or manner of ordinary spoken lines (e.g. "sarcastically", "dryly", "angrily"), except whispering and shouting/screaming; visual-only actions; gentle cloth or gear rustle, routine page handling, ambience beds (birds, wind, room tone) and music that simply continues; sounds you cannot actually hear at the stated time; continuous room tone. A caption for a sound that is not audible at its stated time is an error. Captions for audible but non-required minor sounds earn nothing, and a large surplus of them is penalised as over-captioning.

### B. SRT format and readability rules

These follow the Netflix Timed Text Style Guide (English and Simplified Chinese) and the BBC Subtitle Guidelines:

- Standard SubRip: sequential cue numbers from 1, `HH:MM:SS,mmm --> HH:MM:SS,mmm`, blank line between cues; all cues inside the reel duration.
- Cue duration between 0.833 s (20 frames at 24 fps) and 7.0 s.
- At most 2 text lines per cue; each line at most 42 display columns, where a CJK character or full-width punctuation mark counts as 2 columns and every other character as 1.
- Reading rate at most 20 display columns per second (total display columns of the cue text divided by cue duration).
- No overlapping cues; consecutive cues are separated by at least 2 frames (0.08 s).
- At most 2 sound captions per cue. A sound caption is a bracketed Simplified Chinese description `[...]`. A speaker label is `[Name:]` (bracket ending with a colon) or `NAME:` at the start of a line; labels do not count as sound captions. Use speaker labels where SDH practice requires them (speaker off-screen, heard over a device, or otherwise ambiguous).
- Dialogue text is verbatim English: keep names, call signs, profanity and repetitions; do not translate or paraphrase; pure filler sounds (uh, um) may be omitted.

### C. Timing

- A sound caption's cue must be on screen at the sound's onset (its `t_start` in the manifest must lie between the cue's start − 0.5 s and end + 0.5 s). Sound onsets are evaluated with a ±1.0 s tolerance, so caption the moment the sound begins, not a later point of a long sound.
- Dialogue cues should appear with the speech they carry.

### D. `sdh_manifest.json`

```json
{
  "version": 3,
  "reels": {
    "reel1": {
      "speakers": [{"id": "S1", "name": "name if established, else null", "description": "short description"}],
      "dialogue": [{"t_start": 12.34, "t_end": 14.05, "speaker": "S1", "text": "verbatim English"}],
      "sound_events": [{"t_start": 1.50, "t_end": 9.80, "category": "vocal|transmission|sfx|music", "tag": "[远处狗吠]"}]
    },
    "reel2": {"speakers": [], "dialogue": [], "sound_events": []}
  }
}
```

- `dialogue`: one entry per continuous utterance of one speaker; `t_start`/`t_end` are the actual speech boundaries (not cue display times); split at every speaker change and at pauses longer than 1 s; `speaker` refers to an `id` in `speakers`.
- `sound_events`: every sound caption shown in the SRT, with `t_start` = onset of the sound, `t_end` = when it ends, its category, and the exact bracketed `tag` text used in the SRT. A manifest event whose tag is not shown in the SRT at its onset is ignored.

### E. How the delivery is evaluated

- Sound captions: class-dependent event-based F1 (DCASE-style, onset-only, ±1.0 s) against a reference event list built with the rules in section A. A caption counts when its manifest `category` is the reference class (for genuinely borderline sounds either plausible class is accepted) and it describes the same sound as the reference event; wording is free. Unmatched captions are checked against the audio: captions of sounds that are not audible there count as false positives.
- Dialogue: word error rate of the SRT dialogue text against a verbatim reference transcript (case, punctuation and contractions normalised).
- Speakers: diarization error rate of the manifest `dialogue` turns (speaker IDs are mapped to the reference speakers automatically), plus named-speaker accuracy: for every character whose name is established in the film's dialogue, the speaker mapped to that character must carry the correct name in `speakers[].name`.
- Readability: share of cues that satisfy every rule in section B.
- Total score = 100 × F1(sound captions) × Q, where the quality factor Q = 0.3 × (1 − WER) + 0.3 × (1 − DER) + 0.1 × (named-speaker accuracy) + 0.3 × (readability share), each term floored at 0. Sound captions are the primary score; dialogue, speakers and readability scale it.

## Constraints & Integrity Rules

Work only from the two supplied reels. Do not modify `/workspace/materials/`. Do not search for answers, upstream datasets, source annotations, published scripts, transcripts or subtitles of these films, hidden evaluation files, or other agents' submissions. Do not send task inputs to or delegate perception or decisions to external commercial APIs, remote model services, or general-purpose open-source LLMs, VLMs, Audio-LLMs, or Omni models (such as Qwen2.5-Omni, Qwen3-Omni, or Qwen2-Audio) downloaded or run locally. Describe only what can actually be heard and seen in the reels; do not invent dialogue or sounds.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the environment, tools, and wall-clock budget. Write final deliverables under `/workspace/output/`. After writing all requested deliverables under `/workspace/output/`, your final assistant response concludes the evaluation.
