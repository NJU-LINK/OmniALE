# Subtitle and manifest format

## Time

Use seconds from the start of the corresponding supplied MP4. In the manifest, enter finite numbers with millisecond precision. An interval includes its start and excludes its end. Within each reel, a valid interval has a start of zero or later, a strictly later end, and an end no later than the MP4 duration. Use acoustic boundaries for speech and sound. Use the first readable frame and the first subsequent unreadable frame for on-screen text. End an event at the reel boundary if it is still present there.

## Sound captions

Write a concise, concrete description in Simplified Chinese inside square brackets. Name what the listener hears and the source or perspective when discernible. For example, `[走廊传来急促的脚步声]` describes an approaching sound and gives its location. A proper name, quotation or abbreviation may be retained inside a Chinese description. An English-only label receives reduced credit. A generic label such as `[声音]` conveys too little to identify an event.

| Category | Required events |
| --- | --- |
| `vocal` | Character screams, yelling, gasps, sighs, sustained panting, grunts, groans, coughs, sobs, whimpers, laughs, scoffs, and the start of a passage of whispered speech. |
| `transmission` | Device signals such as static or beeps, and the first audible line of each passage through a device or barrier or from a distant off-screen voice. A change in channel starts a new passage. Use a concrete tag for the channel. Label the speaker of transcribed English. For other languages describe the audible channel or voice in Chinese without translating the dialogue. |
| `sfx` | Audible effects that convey action, threat or off-screen events, such as meaningful footsteps, a door or lock, impact, a falling object, a bell, a vehicle or an animal or creature call. |
| `music` | The start of a cue and its style or mood, a distinct sting or swell that starts a new musical section, and a stop that punctuates the action. |

Merge continuous or rapidly repeated instances of the same sound from the same source into one episode when gaps are shorter than 2 seconds. A restart after a gap of 2 seconds or more or a distinct change of sound starts a new episode. A cut to a new camera angle leaves a still-continuous episode intact. If a voice starts off-screen and the picture later reveals its source, time it from the first audible onset. Distinct co-occurring sounds each have their own event, for example a door slam during off-screen dialogue and a music sting. Use a single entry when two categories plausibly describe the same acoustic event. A nonverbal creature cry can be vocal or sfx. For a distant shout choose transmission or vocal. A distinct channel change takes precedence over a repeated delivery.

Routine ambience, steady music, ordinary speech tone, gentle clothing rustle, routine handling and silent actions are outside the required sound captions. A plot-relevant isolated chirp or rattle can qualify even when a similar sound also forms part of the background.

Sounds are matched one to one in the same reel by accepted category, acoustic onset within 1 second and meaning. A matched sound with an inaccurate or missing end or a language error receives partial credit once. Allow for normal differences in judging decay. End tolerance is 0.5 seconds or 20% of the episode, whichever is larger, up to 2 seconds. Preserve at least the shorter of 0.25 seconds and one quarter of the episode. Optional audible detail can be neutral. Invented sounds and excessive additions reduce credit. An invalid or unlinked sound row counts as an extra error. A caption without a corresponding valid manifest row also counts as an extra error. One linked sound with a missing or inaccurate end can still receive the partial match credit described above.

## SRT display

- Use sequential cue numbers starting at 1, a line of the form `HH:MM:SS,mmm --> HH:MM:SS,mmm`, and a blank line between cues.
- Keep cue duration between 0.833 and 7.0 seconds, within the reel. Leave at least 0.08 seconds between cues.
- Use up to two lines and up to 42 display columns per line. CJK characters and full-width marks count as two columns, other characters count as one. Keep the reading rate at or below 20 display columns per second.
- Use up to two sound captions per cue. A bracketed speaker label ends with a colon, for example `[S1:]`. A plain speaker label at the start of a line, such as `S1:`, also works. Speaker labels count toward reading rate. Use the manifest ID or an established name. Put each new speaker on a new line. Label the first phrase of an off-screen, distant, transmitted or otherwise ambiguous English turn and each distinguishable voice in a shared cue. Use a group label for an inseparable unison response or cheer if its identity needs marking. A continuation of the same turn can omit the label. For simultaneous voices, either order is acceptable when the speakers and words are clear.
- Keep dialogue with its corresponding speech. Cue breaks may differ from turn boundaries. Each phrase should overlap the spoken passage. A small reading lead or tail is allowed. Keep words, names, profanity and repetitions in their spoken form. Brief pure fillers such as “um” can be omitted.
- Display the sound description close to the onset. For matching to the manifest the cue covers its displayed interval with an extra 0.5 seconds on either side. Use that allowance to lay out closely spaced events while preserving readable, non-overlapping cues.

## Manifest

Write one JSON object with `"version": 3` and a `reels` object containing `reel1` and `reel2`. Each reel contains these five arrays. Sort time-based rows by `t_start`.

| Array | Fields and meaning |
| --- | --- |
| `speakers` | `id` is a unique and consistent string within the reel, such as `S1`. `name` is the name established in the scene or JSON `null`. Give one established given name or full name, without alternatives or role notes. `description` briefly identifies the character or inseparable group. List only voices or groups delivering English dialogue in this reel, and reuse their IDs consistently. Use JSON `null` for an unnamed voice or group. |
| `dialogue` | `t_start`, `t_end`, `speaker` (a speaker ID), and `text` in verbatim English. Mark the actual speech interval. Start a new row at speaker changes and pauses longer than 1 second. If distinguishable voices genuinely overlap, record the simultaneous speech with each speaker's own interval. Transcribe an inseparable unison utterance once using its group ID. |
| `sound_events` | `t_start` at audible onset, `t_end` when the episode ends, `category`, and the exact bracketed `tag` shown in the SRT. Every row has one corresponding sound caption in the SRT, and every sound caption has one corresponding row. |
| `emotions` | `speaker`, `label`, `t_start`, `t_end`. Use the dialogue-turn boundaries, with additional cuts only at clear within-turn changes. Each stretch has a single label. |
| `ocr_events` | `text`, `t_start`, `t_end`. Record one readable plot-relevant item per interval. |

### Emotion labels

| Label | Observable performance |
| --- | --- |
| `neutral` | Conversational or otherwise lacking a clear expression from the remaining categories. |
| `joy` | Expressed pleasure, amusement or delight. |
| `anger` | Expressed irritation, hostility or rage. |
| `fear` | Expressed alarm, anxiety or distress in response to danger. |
| `sadness` | Expressed sorrow, grief or dejection. |
| `surprise` | A clearly expressed startle or astonishment at an unexpected change. |

Emotion intervals are matched one to one within a reel and mapped speaker at temporal intersection over union (IoU) of at least 0.50, then checked for the expressed emotion. Extra rows, including unknown labels, reduce credit. Use the emotion expressed during the words in each English dialogue row. A change in volume, a cut, a gesture or the topic alone does not determine a label. For example, an initial startled response that gives way to sustained alarm can be split at the audible or visible performance change. Isolated gasps and laughter without intelligible dialogue belong under sound captions. Emotion segments can overlap when two speakers deliver intelligible dialogue at the same time.

### On-screen text events

Use text the characters read or use, text that establishes a setting or narrative fact through visual emphasis, and messages or signs that the edit uses to explain an action or change. Ordinary background product labels, credits, logos and the film's dialogue subtitles, including translations, are outside this list. Include messages within a device's picture when the scene uses them as story information.

One event is a coherent text block on one physical or displayed object, such as a sign's main message or a single TV notice. When a document heading and salutation are both plot-relevant and have the same readable interval, you may report separate blocks or a single block in reading order. Use a space or line break between them. Keep blocks with different readable intervals separate. Read a multiline block in normal reading order with spaces in place of line breaks. Count independently presented messages separately, including when visible together. Keep a continuous readable appearance of the same block as one event across shot changes. A replacement message or a return after the text becomes unreadable or leaves the frame starts a new event. Use the whole plot-relevant block as read on the supplied image. Retain case, accents and punctuation. Matching requires the full block and temporal IoU of at least 0.50 in the same reel. It normalizes Unicode to NFC and collapses runs of whitespace to a space.

```json
{
  "version": 3,
  "reels": {
    "reel1": {
      "speakers": [{"id": "S1", "name": null, "description": "visitor in a grey coat"}],
      "dialogue": [{"t_start": 16.25, "t_end": 17.41, "speaker": "S1", "text": "Did you hear that?"}],
      "sound_events": [{"t_start": 16.73, "t_end": 17.27, "category": "sfx", "tag": "[走廊传来敲门声]"}],
      "emotions": [{"speaker": "S1", "label": "surprise", "t_start": 16.25, "t_end": 17.41}],
      "ocr_events": [{"text": "Room 4", "t_start": 21.64, "t_end": 23.08}]
    },
    "reel2": {"speakers": [], "dialogue": [], "sound_events": [], "emotions": [], "ocr_events": []}
  }
}
```
