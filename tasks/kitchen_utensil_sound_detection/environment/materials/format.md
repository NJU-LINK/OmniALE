# Delivery formats

- `detect.py`, `src/`, `requirements.lock`, `README.md` and `models.json` — runnable implementation and reproducible local model/dependency inventory.
- `results/` — a directory per development query with schema-valid `events.json`, `triggers.jsonl`, AV clips, and the contact sheet. Report query-local seconds and confidence from 0 to 1.
- `CREDITS.txt` and `design-notes.md` — credit sources and describe the method and limitations in Simplified Chinese.

`triggers.jsonl` has one record per event with `event_id`, `class`, `start`, `end`. Only `impact` and `friction` events are in scope. Derive all identifiers from the query input.

## Required paths

- `detect.py`
- `src/`
- `requirements.lock`
- `README.md`
- `models.json`
- `results/`
- `CREDITS.txt`
- `design-notes.md`

Within each query folder, use `review/<event_id>.mp4` for the event AV clip and `review/<event_id>.jpg` for its thumbnail. Use `index.html` for the local contact sheet. The two event files can list the same events in different orders.
