# Match report format
Report the matchup, result and scores in both games. Plot shot types overall and by player. Give two or three tactical observations citing specific rallies. Derive each count from the appendix and print one searchable legend line per category including NA:
COUNT | shot type | total | A | B | C | D

List all official rallies chronologically, skipping warm-ups and broadcast replays. Number rallies from 1 across both games and strikes from 1 within each rally. Print one searchable nine-column line per shot:
rally ID | shot number | source time | hitter | shot type | backhand | start frame | end frame | rally loss reason

On the same page place the original contact-frame image and a four-player position diagram with the hitter marked. Print:
POS R<rally>S<shot> | A=(x,y) | B=(x,y) | C=(x,y) | D=(x,y)
Use A=NA etc. when an entire position is unobservable. Positions are ground projections of the feet at contact. Near baseline doubles corners are (0,0), (61,0) and far corners are (0,134), (61,134) in the main broadcast view. Allow genuine out-of-court values. Explain inference from neighboring wide views.

Use HH:MM:SS.mmm since input start and zero-based decoded frames. Start at contact and end at the next opponent contact or dead ball. Keep official pre-serve rulings even with identical start and end. Player codes remain fixed across ends: A Fajar Alfian, B Muhammad Rian Ardianto, C Liang Wei Keng, D Wang Chang. Backhand is 1, 0 or NA.

Use short serve, long serve, net shot, push, drive, lift, clear, drop, smash or NA. Repeat the terminal loss reason on each shot in the rally; it is scored once. Use Out of Bounds, Opp Grounded within Boundaries, Net Fault, Failed Return, Faults, Judgment Error or NA. Use NA for unresolved fields. Coverage is measured; retain every identifiable strike.

## Audio event log

Use the rules in instruction.md and audio_events.schema.json on the broadcast interval [2520, 2580) seconds.
