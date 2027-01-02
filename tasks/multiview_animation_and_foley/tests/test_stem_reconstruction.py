import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from review_io import HERE, gate_state, hashes, load, native_gates
from stem_reconstruction import integer_bit_depth, reconstruction_metrics


class ResidualLimits(unittest.TestCase):
    def test_integer_bit_depth_handles_na_and_zero_raw_sample(self):
        self.assertEqual(integer_bit_depth({"bits_per_raw_sample": "N/A", "bits_per_sample": 16}), 16)
        self.assertEqual(integer_bit_depth({"bits_per_raw_sample": "0", "bits_per_sample": 24}), 24)
        self.assertEqual(integer_bit_depth({"bits_per_raw_sample": "24", "bits_per_sample": 0}), 24)
        with self.assertRaises(ValueError):
            integer_bit_depth({"bits_per_raw_sample": "N/A", "bits_per_sample": 0})

    def test_float_peaks_and_rms_are_joint_limits(self):
        mix = np.full(48000, 0.1)
        for peak in (0.00133, 0.00143):
            error = np.zeros_like(mix)
            error[::240] = peak
            self.assertTrue(reconstruction_metrics(mix, mix + error, 4, [])["passed"])
            self.assertFalse(reconstruction_metrics(mix, mix + peak, 4, [])["passed"])

    def test_missing_quiet_stem_is_not_a_rounding_error(self):
        mix = np.full(48000, 0.1)
        self.assertFalse(reconstruction_metrics(mix, mix - 0.003, 4, [])["passed"])

    def test_silent_and_nonfinite_signals_are_not_verified(self):
        for value in (0, float("nan")):
            mix = np.full(48000, value)
            with self.assertRaises(ValueError):
                reconstruction_metrics(mix, mix, 4, [])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
class ReconstructionTests(unittest.TestCase):
    def inspect(self, residual, mix=8192):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        root = folder / "submission"
        root.mkdir()
        layout = {"mix": "mix.wav", "stems": ["a.wav", "b.wav"]}
        (root / "delivery.json").write_text(json.dumps(layout), encoding="utf-8")
        samples = np.full(48000, mix, dtype="<i2")
        samples[1::2] *= -1
        for name, values in (("mix.wav", samples), ("a.wav", samples // 2),
                             ("b.wav", samples // 2 + residual)):
            with wave.open(str(root / name), "wb") as stream:
                stream.setparams((1, 2, 48000, 0, "NONE", ""))
                stream.writeframes(values.astype("<i2").tobytes())
        receipt = folder / "receipt.json"
        observations = folder / "observations.json"
        shutil.copyfile(HERE / "gate-review.template.json", observations)
        subprocess.run([
            sys.executable, HERE / "prepare_gate_review.py", "--submission", root,
            "--observations", observations, "--inspector", "test", "--output", receipt,
            "--measure-stems",
        ], check=True, stdout=subprocess.DEVNULL)
        checks = native_gates(SimpleNamespace(submission=root, gate_review=receipt), hashes(root))
        gate = next(row for row in checks if row["check"] == "stems_reconstruct_mix")
        evidence = gate["detail"]["evidence"][0]
        path = folder / evidence["artifact_path"]
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), evidence["sha256"])
        self.assertEqual(gate_state({"checks": checks})[1], int(gate["status"] == "ok"))
        return gate["status"], load(path)

    def test_sparse_rounding_noise(self):
        residual = np.zeros(48000, dtype="<i2")
        residual[0] = 47
        status, metrics = self.inspect(residual)
        self.assertEqual(status, "ok")
        self.assertAlmostEqual(metrics["peak_error"], 47 / 32768)
        self.assertAlmostEqual(metrics["rms_error"], 47 / 32768 / np.sqrt(48000))

    def test_sustained_error_and_outlier(self):
        self.assertEqual(self.inspect(47)[0], "fail")
        residual = np.zeros(48000, dtype="<i2")
        residual[0] = 70
        self.assertEqual(self.inspect(residual)[0], "fail")

    def test_quiet_mix_and_integer_rounding(self):
        self.assertEqual(self.inspect(5, mix=20)[0], "fail")
        self.assertEqual(self.inspect(1, mix=20)[0], "ok")


if __name__ == "__main__":
    unittest.main()
