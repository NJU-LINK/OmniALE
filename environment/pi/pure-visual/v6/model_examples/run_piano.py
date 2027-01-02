"""Piano CRNN note and pedal activations.
python /opt/omniale/examples/run_piano.py piano.wav --output piano.npz
Input: recording decoded to 16 kHz mono. NPZ time_s [T] in 10 ms steps.
reg_onset_output, reg_offset_output, frame_output, velocity_output [T,88] (MIDI 21..108).
reg_pedal_onset_output, reg_pedal_offset_output, pedal_frame_output [T,1].
"""
import argparse
import numpy as np

from _media import audio, session


def predict(model, samples):
    # Keep the middle 8 s of each 10 s window to reduce edge artifacts.
    padded = np.pad(samples, (16000, 160000))
    outputs = {item.name: [] for item in model.get_outputs()}
    for start in range(0, len(samples), 128000):
        window = padded[start:start + 160000]
        values = model.run(list(outputs), {"waveform": window[None]})
        for key, value in zip(outputs, values):
            outputs[key].append(value[0, 100:900])
    frames = (len(samples) + 159) // 160
    result = {k: np.concatenate(v)[:frames] for k, v in outputs.items()}
    result["time_s"] = np.arange(frames) / 100
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    model = session("/models/music/piano-transcription-crnn/bytedance_fp32.onnx")
    result = predict(model, audio(args.input, 16000))
    np.savez(args.output, **result)
    print(args.output, result["frame_output"].shape)
