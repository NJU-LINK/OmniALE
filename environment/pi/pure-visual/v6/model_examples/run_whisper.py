"""Transcribe a media file with faster-whisper.
python /opt/omniale/examples/run_whisper.py input.mp4 --model turbo --words --output text.json
Input: media with speech. Models: large-v3, turbo, small.
Output: JSON [{start, end, text}] in seconds from input start.
--words adds words [{start, end, word, probability}] to each segment.
"""
import argparse

from _media import save_json

MODELS = {"large-v3": "whisper-large-v3", "turbo": "whisper-large-v3-turbo", "small": "whisper-small"}


def load_model(name):
    from faster_whisper import WhisperModel

    return WhisperModel("/models/asr/" + MODELS[name], device="cuda",
                        compute_type="int8_float16", local_files_only=True)


def transcribe(model, path, language=None, words=False):
    segments, _ = model.transcribe(path, language=language, word_timestamps=words)
    rows = []
    for s in segments:
        row = dict(start=s.start, end=s.end, text=s.text.strip())
        if words:
            row["words"] = [dict(start=w.start, end=w.end, word=w.word, probability=float(w.probability))
                            for w in s.words or []]
        rows.append(row)
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--model", choices=MODELS, default="turbo")
    p.add_argument("--language", help="Language code, e.g. en or zh. Default: detect.")
    p.add_argument("--words", action="store_true")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, transcribe(load_model(args.model), args.input, args.language, args.words))
