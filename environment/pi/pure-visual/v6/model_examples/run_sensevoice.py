"""Recognize short utterances with SenseVoice.
python /opt/omniale/examples/run_sensevoice.py a.wav b.wav --output speech.json
Input: speech clips, decoded to 16 kHz mono.
Output: JSON [{file, text, lang, emotion, event}] in input order. Tags may be empty.
"""
import argparse

from _media import audio, save_json


def load_model():
    import sherpa_onnx

    root = "/models/asr/sherpa-onnx-sense-voice-int8"
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=f"{root}/model.int8.onnx", tokens=f"{root}/tokens.txt", use_itn=True
    )


def recognize(model, path):
    stream = model.create_stream()
    stream.accept_waveform(16000, audio(path, 16000))
    model.decode_stream(stream)
    r = stream.result
    return dict(file=path, text=r.text, lang=r.lang, emotion=r.emotion, event=r.event)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    recognizer = load_model()
    save_json(args.output, [recognize(recognizer, path) for path in args.inputs])
