"""CosyVoice2 zero-shot synthesis with a supplied speech prompt.
omniale-torch-python /opt/omniale/examples/run_cosyvoice.py text.txt ref.wav ref.txt --output speech.wav
Input: target UTF-8 text, a short reference speech clip, its matching UTF-8 transcript.
Output: mono WAV at the model sample rate (24 kHz), duration printed in seconds.
"""
import argparse
from pathlib import Path


def synthesize(text, wav, transcript, output):
    import soundfile as sf
    import torch
    from cosyvoice.cli.cosyvoice import CosyVoice2

    model = CosyVoice2("/models/tts/CosyVoice2-0.5B", fp16=True)
    chunks = model.inference_zero_shot(text, transcript, wav, stream=False, text_frontend=False)
    samples = torch.cat([chunk["tts_speech"].flatten() for chunk in chunks]).float().cpu().numpy()
    sf.write(output, samples, model.sample_rate)
    print(output, f"{len(samples) / model.sample_rate:.3f} s")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("text", type=Path)
    p.add_argument("reference")
    p.add_argument("transcript", type=Path)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    synthesize(args.text.read_text(encoding="utf-8").strip(), args.reference,
               args.transcript.read_text(encoding="utf-8").strip(), args.output)
