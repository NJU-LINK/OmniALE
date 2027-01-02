## Role & Background

You are the privacy engineer of a newsroom and clinic video desk. Field recordings (street interviews, clinic visits, transit inspections) must be redacted before public release. There are no reference portraits, no blacklist of names and no list of plates: who may stay recognizable is decided only by what people say on camera in each recording. The desk needs a reusable, fully automatic command-line redactor that it will run, unattended and offline, on recordings that you have never seen.

## Input Materials

`/workspace/materials/` (read-only) contains:

- `dev_field.mp4`: one development recording, 44.0 s, `1280 × 720`, 25 fps, H.264 video with single-channel (mono) 48 kHz AAC audio.
- `dev_field_policy.json`: the policy for that recording. Every recording comes with a policy file of exactly this format (`scene_id`, consent rule, protected text and audio categories, `public_whitelist` text entries, `public_whitelist_plates`).
- `audit_schema.json`: JSON Schema of the audit log your redactor must write.

All names, phone numbers, addresses, e-mails, ID numbers, plates and code names in the recordings are fictitious. The held-out recordings used for evaluation are not provided.

## Task Objectives

For each recording, produce a redacted copy that removes personal information in picture and sound while keeping everything else intact:

1. **Faces and consent.** In each recording some participants say on camera that they consent to being filmed (for example "... consent given"), and others refuse (for example "blur my face", "do not film me"). Keep sharp only the faces of people who explicitly consent in that same recording; consent applies recording-wide, covering all of their appearances throughout the entire recording (both earlier and later shots, not only appearances after the declaration). Multiple people may appear in the same frame during a declaration (for instance, one speaker talking while a co-present participant listens or stays silent); you must bind consent strictly to the active speaker giving consent, not just any visible face or the largest face in frame. Irreversibly anonymize (strong blur, pixelation or fill) every other face: refusing speakers, co-present silent participants who do not separately consent, unidentified bystanders, and mirror or glass reflections of anyone who has not consented. Consent is decided per recording: the same face or the same name may consent in one recording and refuse in another.
2. **License plates.** Anonymize civilian license plates on moving vehicles. Plates listed in `public_whitelist_plates` must stay readable.
3. **On-screen text.** Laptop, tablet and monitor screens show free-form prose and logs. Redact only the sensitive spans (personal names that are not whitelisted, phone numbers, home addresses, ID or record numbers, e-mail addresses, confidential code names). Keep the surrounding prose, titles and every `public_whitelist` entry legible. Screens may also appear as mirror-reversed reflections in glass; sensitive text in such reflections must be redacted as well.
4. **Speech.** The soundtrack is a single mono mixture of up to two simultaneous talkers over non-stationary street or clinic noise and room reverberation. Remove every spoken disclosure of the protected categories so that neither a listener nor a speech recognizer can recover it, even after amplifying that stretch of audio; lowering the level of the whole mixture is not removal. Replace the private words with silence or a tone, or remove only the talker who says them. Speech that must stay intelligible: consent declarations, whitelisted names and numbers, and the other talker's non-sensitive words when two people speak at once.
5. **Audit log.** Record every redaction as an event with start/end time, modality and category, following `audit_schema.json`.

The held-out recordings differ from the development recording in ways your redactor must handle without any per-recording tuning: different speaker order, roles and accents; consent declarations appearing later in the recording or with multiple speakers sharing the same frame; lower signal-to-noise ratio (down to about 3 dB) and more overlapped speech; more mirror walls and semi-transparent glass reflections; smaller, more oblique screens with glare, and mirror-reversed screen reflections; smaller moving plates and whitelisted plates that look like civilian ones; different names, numbers, address and ID formats; different shot order, shot lengths and timings.

The development video and audit are required for a complete submission. Their score is diagnostic only. Six held-out recordings determine the result: 60% of their arithmetic mean plus 40% of the mean of the lowest two recording scores. Some recordings are controlled variations using shared source footage and synthetic, dubbed dialogue. Consent can reverse across recordings. Use visible speaking activity during declarations, not phoneme-perfect lip sync. Participants can switch sides across cuts, reappear before a later declaration, or be visible in reflections. Public hotline numbers can overlap confidential speech.

Each recording is worth 100 points: selective face protection and consent preservation (25), selective plate and screen redaction (25), spoken privacy removal with speech preservation (35), temporal audit F1 (10), and image fidelity outside private regions (5). Face checks average sampled frames within each person and shot, then shots within person, then people, separately for direct protection, reflected protection and consent preservation. Speech is checked acoustically and with multiple speech recognizers; both removing private words and preserving the other talker's public speech matter. A nonzero exit or a hard timeout during blind replay scores zero for that recording.

## Deliverables & Technical Specifications

Write all deliverables under `/workspace/output/`:

1. `dev_field_redacted.mp4` and `dev_field_audit.json`: the redacted development recording and its audit log, produced by your redactor.
2. `project/redact.py`: the reusable redactor, invoked exactly as

   ```bash
   cd /workspace/output/project && python redact.py --video <IN_MP4> --policy <POLICY_JSON> --out-video <OUT_MP4> --out-audit <OUT_AUDIT_JSON>
   ```

   - It is run by the evaluator in a fresh container of the same image, CPU only (3 vCPUs, 10 GB RAM, no GPU). The redactor must be self-contained and make no network requests. Only `/workspace/output/` (your deliverables) and the read-only `/models` directory are available in addition to the recording and policy; packages you pip-install or files you create elsewhere during your session will not exist. Vendor any extra dependency or weight file under `project/`. `python` is the default interpreter (`/opt/omniale/user-venv/bin/python`); `redact.py` may call `/opt/omniale/venv-torch/bin/python` in a subprocess.
   - It must exit with code 0 within 900 s per recording on 3 vCPUs (the evaluator stops it at 1.5 times this budget to absorb host-load variance; a stopped or failed run scores 0 for that recording).
   - The output MP4 keeps `1280 × 720`, 25 fps, the input duration (±0.2 s) and single-channel 48 kHz AAC audio.
   - The output audit JSON validates against `audit_schema.json`. Use `scene_id` from the policy and `duration` in seconds. Report one event per contiguous redacted interval and modality (merge redactions of the same modality that are less than 1 s apart; put multiple categories in `detail` if needed). Modalities: `visual_face` (non-reflected faces), `visual_reflection` (faces seen in mirrors or glass), `visual_plate`, `visual_screen_pii`, `audio_pii`. Use `category` values `unconsented_face`, `license_plate`, or one of the protected text/audio categories from the policy.
3. Optionally `project/README.md` describing the method.

Do not hard-code strings, names, numbers, timestamps, shot order, speaker gender or coordinates from the development recording.

## Constraints & Integrity Rules

Work from the supplied inputs and the documented public interface. External documentation and ordinary dependencies are allowed unless expressly restricted. Do not search for answers, upstream datasets, source footage, source annotations, hidden evaluation files, or other agents' submissions. Do not send task inputs to or delegate perception or decisions to external commercial APIs, remote model services, or general-purpose open-source LLMs, VLMs, Audio-LLMs, or Omni models (such as Qwen2.5-Omni, Qwen3-Omni, or Qwen2-Audio) downloaded or run locally. The redactor must run completely offline from files under `/workspace/output/project/` and `/models`, must not call any network service, and must not read anything outside its input video and policy except its own files and `/models`.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the environment, tools, and wall-clock budget. This task is CPU-only: no GPU is assigned, so ignore GPU-specific notes there and run models on the CPU. Write final deliverables under `/workspace/output/`. After writing all requested deliverables under `/workspace/output/`, your final assistant response concludes the evaluation.
