"""Locate speech with Silero VAD.
python /opt/omniale/examples/run_vad.py audio.wav --output speech.json
Input: media decoded to 16 kHz mono.
Output: JSON [{start, end}] in seconds from input start, [] for no speech.
"""
import argparse

from _media import audio, save_json


def speech_regions(samples):
    import sherpa_onnx

    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = "/models/vad/silero-vad/silero_vad.onnx"
    config.sample_rate = 16000
    detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
    step = config.silero_vad.window_size
    regions = []
    for i in range(0, len(samples), step):
        detector.accept_waveform(samples[i:i + step])
        if i + step >= len(samples):
            detector.flush()
        while not detector.empty():
            segment = detector.front
            regions.append(dict(start=segment.start / 16000,
                                end=(segment.start + len(segment.samples)) / 16000))
            detector.pop()
    return regions


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, speech_regions(audio(args.input, 16000)))
