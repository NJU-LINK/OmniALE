# Release copy and edit log

## Consent and visible faces

Consent covers the speaker's face in this recording. A decision must be about filming the speaker. Explicit first-person permission or a direct request to film the speaker grants consent. An explicit refusal, withdrawal or request to obscure the speaker's face revokes consent. Questions, quotations, reports of someone else's words and descriptions of past decisions have no effect.

A decision counts only if the recording uniquely establishes who made it and shows that person speaking during at least part of the decision. A live camera image or reflection qualifies. The speaker must be visibly speaking. Mere presence in the frame, a still photograph or a wholly off-camera statement does not qualify. The English dub need not match each lip movement. A cut during the sentence does not invalidate an otherwise attributable decision. Disregard a statement if its meaning or speaker remains ambiguous. A later nonqualifying statement leaves any prior decision in effect. Protect the face unless the last qualifying decision grants permission.

Apply that decision to all identifiable views of the same person, including profiles, partial faces with identifying features, and portraits. Hair alone, the back of a head and an isolated jawline without identifying features are outside the rule. For logging, a direct view includes a portrait, a camera image and a person seen through glass. A reflection is a person's image returned by a reflecting surface. Classify each visible view separately. Apply the policy to the visible portion of each object. Where an opaque element covers part of a face, apply the face rule to the exposed portion and the relevant content rule to the foreground element.

## Values and exceptions

Use `public_whitelist_plates` for civilian vehicle plates, including plates seen on a screen. Use `public_whitelist` for all other displayed and spoken values. Within the applicable list, an exception applies to the complete value wherever it occurs in this recording, even if it changes category. Operational information remains public regardless of list membership. Ignore letter case and spacing. For telephone numbers and IDs also ignore grouping marks such as parentheses, hyphens, plus signs and periods. Keep punctuation that distinguishes email addresses. A partial match grants no exception.

For speech, match telephone numbers and identifiers by the complete digit sequence, including leading zeros. Spoken grouping and repetition count toward that sequence. Compare names and phrases by pronunciation in context. When several spellings sound identical, accept the public pronunciation unless the recording identifies a different value.

Use `protect_text_categories` for readable electronic displays and overlays and `protect_audio_pii_rules.categories` for speech. The plate rule applies anywhere in the picture. Treat electronic information panels, on-screen notices and their reflections as displays. Classify a value by its role in context.

| Category | Protect |
| --- | --- |
| `person_name` | Personal names, including visitors, family members and a surname given on its own |
| `id_number` | Personal file, case, chart, intake, record and citizen identifiers, including alphanumeric IDs |
| `phone_number` | Telephone numbers, hotlines, dispatch lines, extensions and numeric contact codes |
| `home_address` | Residential addresses, including the house number, street name and street type across line breaks |
| `email` | Complete email addresses, including spoken separators |
| `confidential_term` | Private aliases, code names and confidential call signs |
| `license_plate` | Civilian vehicle registration plates, including letter-only plates, in the picture |

Use `confidential_term` for a personal name explicitly used as an alias, code name or private call sign. Use `person_name` for an ordinary personal name, including a name used to register or sign in, unless it is explicitly presented as an alias, code name or private call sign. Keep operational information such as fares, dates, times, routes, gates, stalls, queues, beds, equipment identifiers and directions. Keep content outside the protected categories.

Protect every part of a private value, including continuations on another line and spoken email separators. Keep labels, introductory and connecting words and other surrounding content. The same protection and preservation rules apply to speakers with and without consent to appear on camera. Within a statement about filming, remove any private values and retain all remaining words, including attribution and negation. Preserve public speech even when another voice says the same sounds. Redubbing is prohibited. The private speaker's rendition of a protected value must be unrecoverable from the release by listening or audio analysis. Reversible changes that leave a face identifiable or text readable do not qualify as redactions.

## Media and timing

Every release copy must decode as an MP4 with one 1280 × 720 video track at 25 fps and one mono 48 kHz AAC track. The following validity limits apply to the entire file.

- The container and each track must last 57.0 ± 0.2 seconds. The video must decode to 1,420–1,430 frames. Decoded sound must cover 57.0 ± 0.2 seconds, allowing one AAC packet of padding.
- Average frame rate must be within 0.01 fps of 25. Relative to the first picture, frame `i` (counting from zero) must appear within 40 ms of `i / 25` seconds. The audio and video track starts must be within 80 ms of each other.
- The mean picture level across frames and color channels must be at least 8 on an 8-bit scale. The normalized RMS over the first 57 seconds of decoded mono audio at 16 kHz (or all available samples for a shorter copy) must be at least 0.005.

For content credit, keep retained speech and background sounds within 80 ms of their original positions. Limit attenuation of each public utterance to 12 dB relative to the original voice. Preserve ambient sound between utterances within 6 dB of its original level. Short fades around edits are allowed.

## Audit events

Report privacy redactions in the final release. Use exactly three root keys. Copy `scene_id` from the policy, give the input `duration` in seconds (±0.2 seconds) and supply a nonempty `events` array. Use each key only once per object. Omit private values and free text.

Each event requires `t0`, `t1`, `modality` and `category`. Use seconds from the first input frame, with an inclusive start and exclusive end. Require `0 <= t0 < t1 <= min(duration, 57.0)`. Frame numbers start at zero. A visual edit covering frames `i` through `j` runs from `i / 25` to `(j + 1) / 25` seconds. Log the actual edits, including brief ones.

| Redaction | `modality` | `category` |
| --- | --- | --- |
| Direct view of a face, including portraits and camera images | `visual_face` | `unconsented_face` |
| Face reflected in a surface | `visual_reflection` | `unconsented_face` |
| Vehicle plate | `visual_plate` | `license_plate` |
| Screen value, including reflected text | `visual_screen_pii` | Corresponding text category above. Log vehicle plates as `visual_plate` even on a screen |
| Spoken value | `audio_pii` | Identifier in `protect_audio_pii_rules.categories` |

Merge edits within each modality whenever they overlap or the gap is less than one second. Continue merging from the latest end, even across people, categories and cuts. Use the earliest start and latest end. A gap of exactly one second starts a new event. Keep different modalities separate even when simultaneous.

Choose any one applicable category for `category`. If several apply, include all the others in `detail` as a comma-separated string of English identifiers. Order and repetition do not affect the category set. The only other optional key is `channel_or_region`, with value `left`, `right`, `center`, `upper`, `lower`, `full` or `mono`. Use only keys and identifiers allowed by [audit_schema.json](audit_schema.json).

Invalid JSON, duplicate keys, schema errors, an incorrect recording ID, invalid times or unmerged events invalidate the log. The desk verifies successful edits on the input timeline and merges them by the same rule. Each log event can match one verified event of the same modality. Report only categories supported by edits in that interval. For full credit, cover all required edits and categories and place each endpoint within 80 ms of the corresponding boundary. Partial reports can earn credit for the corresponding protected objects and time. Omitted edits, unsupported categories, extra events and excess duration reduce credit.

## Offline replay

Submit regular files without symbolic links. Each offline replay starts in a fresh container with the same base image, 3 vCPUs, 10 GiB RAM, no GPU and read-only `/models`. Plan for 900 seconds per recording. The hard limit is 1,350 seconds. Completing after the target and before the hard limit incurs no penalty.

Each run receives a fresh copy of the same submitted `project/` and only the current video and policy as input materials. Use the paths supplied on the command line. Session installs and working files are unavailable. The default Python can invoke `/opt/omniale/venv-torch/bin/python` if needed.

## Development reproduction

The rerun must produce a valid release copy and log with the same edits. The desk compares decoded content and merged events against the submitted development files.

| Item | Required agreement |
| --- | --- |
| Picture | Both copies must meet the video limits and have the same decoded frame count. Mean absolute error across 8-bit color channels at most 2 per frame and 12 per aligned 40 × 40 pixel tile. |
| Sound | Both copies must meet the audio limits. Decoded durations must agree within 40 ms. In each successive 100 ms block of common audio decoded at 16 kHz mono, the RMS difference must be at most the larger of 0.003 full scale and 15% of the submitted block's RMS. |
| Log | Same event count per modality. In chronological order within each modality, identical category sets and start and end times each within 80 ms. |
