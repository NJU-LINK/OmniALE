# 04 Vocal Synthesis Quality Evaluation Prompt

Listen strictly to the provided dry vocal track **X**. Evaluate item by item whether distinguishable processing defects are present, noting the local timestamps and their audible impact. Natural breathing, normal vibrato, stylistic slides/portamento, and register shifts are acceptable. Timbre resemblance to the target singer, singing-style preference, pitch/melody accuracy, and visuals are NOT scored here. If the audio file plays normally but the singing section is silent or contains no recognizable singing voice, assign `fail` to every check. If audio is missing or unplayable, return `null`.

| Key | Check | `pass` | `partial` | `fail` |
|---|---|---|---|---|
| `no_mechanical_artifacts` | Natural texture (10 pts) | No distinguishable metallic, robotic, grainy, doubled/chorus, or watery artifacts | Single mild, brief instance while the main vocal body remains natural | Recurs across multiple syllables or is prominent enough on sustained notes to overpower the vocal body |
| `note_transitions` | Pitch & legato transitions (7 pts) | Smooth, coherent note attacks, slides, legato joins, and releases | Single brief jump or tail glitch while surrounding phrasing remains connected | Repeated stair-stepping, snapping, abrupt jumps, abnormal jitter, or broken phrase boundaries |
| `syllable_integrity` | Syllable integrity (6 pts) | Consonants, vowels, and word endings are intact | Single mild slurring or clipped ending | Dropped words, repetitions, fragmentation, or vowel distortion making multiple syllables hard to recognize |
| `natural_dynamics` | Breath & dynamics (4 pts) | Natural loudness envelope and breath transitions | Single pumping artifact or sudden loudness jump | Repeated gate cutoffs, pumping, over-flattening, or unmotivated abrupt level shifts |
| `clean_signal` | Level & signal integrity (3 pts) | No distinguishable clipping, digital clicks/pops, or abnormal dropouts | Single mild localized signal flaw | Repeated pops/clicks, obvious clipping, or prolonged dropout |

Submit `rating` and `evidence` for all five checks. For `pass`, cite representative syllables or transitions you actually heard. For `partial` or `fail`, state the concrete symptom, extent, and corresponding local timestamps in seconds. Penalize a single symptom only under its primary dimension; deduct under another dimension only when an independent audible defect exists there as well. Output a JSON object ONLY: `{"checks":{"no_mechanical_artifacts":{"rating":"fail","evidence":"sustained metallic ringing on long vowel at 1.2–2.4s"},"note_transitions":null,"syllable_integrity":null,"natural_dynamics":null,"clean_signal":null}}`, filling in every check that can be heard.

The human calibration identified abrupt register transitions, high-note breakup, audible background distortion and fluctuating loudness as separate defects. Judge each using audible evidence in the excerpt. Do not infer quality from a recognizable melody.
