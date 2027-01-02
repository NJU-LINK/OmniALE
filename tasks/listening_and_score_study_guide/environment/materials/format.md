# Delivery formats

- `answers.json`, `evidence.json`, `site/index.html` with all local dependencies under `site/`, and `README.md`. Use Simplified Chinese explanatory text, preserve pitch spelling and use seconds from the head of the task-local recording.



## Required paths

- `answers.json`
- `evidence.json`
- `site/index.html`
- `README.md`

## JSON records

Use the provided top-level `case_id` and `answers` array. Keep each template `question_id` and `work_id`. Use a string for `answer` or `null` for an omitted answer. Write numeric answers as strings (for example `"2.5"`) and ordered pitch lists as one comma-separated string (for example `"A3, C4"`), following each question’s answer notation.

Keep `case_id` and the top-level `items` array in `evidence.json`. Each item uses the template `question_id` and `piece_id`. Put half-open intervals such as `[12.1, 13.5]` into `audio_ranges_s`, in seconds from the task-local WAV. Joint questions use nonempty `score_regions` with `page` (one-based) and `bbox` (`[left, top, right, bottom]`, normalized to 0–1 from the top left). Use `null` for score regions on listening-only questions. Use `explanation` for the evidence and `alternative_explanation` for the listening question’s rejected alternative.
