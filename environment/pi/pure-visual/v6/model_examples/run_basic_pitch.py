"""Basic Pitch polyphonic activations.
python /opt/omniale/examples/run_basic_pitch.py music.wav --output pitch.npz
Input: one recording, decoded to 22.05 kHz mono.
NPZ: note and onset [T,88] (MIDI 21..108), contour [T,264], time_s [T].
"""
import argparse
import numpy as np

from _media import audio, session


def predict(model, samples):
    # 30 overlapping frames. Discard 15 predictions at each window edge.
    window = 43844
    step = window - 30 * 256
    padded = np.pad(samples, (15 * 256, window))
    names = ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2", "StatefulPartitionedCall:0"]
    outputs = {"note": [], "onset": [], "contour": []}
    times = []
    for start in range(0, len(samples), step):
        x = padded[start:start + window][None, :, None]
        values = model.run(names, {"serving_default_input_2:0": x})
        for key, value in zip(outputs, values):
            outputs[key].append(value[0, 15:-15])
        times.extend(start + np.arange(142) * 256)
    count = np.searchsorted(times, len(samples))
    result = {k: np.concatenate(v)[:count] for k, v in outputs.items()}
    result["time_s"] = np.asarray(times[:count]) / 22050
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    model = session("/models/music/basic-pitch/nmp.onnx")
    result = predict(model, audio(args.input, 22050))
    np.savez(args.output, **result)
    print(args.output, result["note"].shape)
