import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import wave

import numpy as np

from delivery_checks import FRAME_BYTES, REGIONS, SAMPLE_RATE
import judge_helium
from prepare_audio_review import QUALITY_LABELS, pcm24_to_pcm16, write_audio


def pack_s24(values):
    raw = bytearray()
    for val in values:
        raw.extend(int(val).to_bytes(3, "little", signed=True))
    return bytes(raw)


class DrumAudioReview16BitTests(unittest.TestCase):
    def test_pcm24_to_pcm16_rounding_and_clamping(self):
        samples24 = [
            0,
            127,
            128,
            -128,
            -129,
            8_388_607,   # +max 24-bit -> must clamp to +32767, never wrap to -32768
            -8_388_608,  # -min 24-bit -> -32768
            256 * 12345 + 10,
            -256 * 12345 - 200,
        ]
        out16 = np.frombuffer(pcm24_to_pcm16(pack_s24(samples24)), dtype="<i2").tolist()
        self.assertEqual(out16, [0, 0, 1, 0, -1, 32767, -32768, 12345, -12346])
        self.assertEqual(pcm24_to_pcm16(b""), b"")
        with self.assertRaises(ValueError):
            pcm24_to_pcm16(b"\x00\x01")

    def test_write_audio_exports_16bit_stereo_wav_with_exact_frames(self):
        frames = 1234
        # Create deterministic stereo 24-bit frames: L ramps up, R ramps down
        left = np.linspace(-8_388_608, 8_388_607, frames, dtype=np.int64)
        right = np.clip(-left, -8_388_608, 8_388_607)
        interleaved = np.empty(frames * 2, dtype=np.int64)
        interleaved[0::2] = left
        interleaved[1::2] = right
        # Pad 100 frames before and after to verify start/end slicing
        full = pack_s24(np.zeros(200, dtype=np.int64)) + pack_s24(interleaved) + pack_s24(np.zeros(200, dtype=np.int64))

        with TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "E1_inside.wav"
            write_audio(wav_path, full, 100, 100 + frames)
            with wave.open(str(wav_path), "rb") as sound:
                self.assertEqual(sound.getnchannels(), 2)
                self.assertEqual(sound.getsampwidth(), 2)
                self.assertEqual(sound.getframerate(), SAMPLE_RATE)
                self.assertEqual(sound.getnframes(), frames)
                self.assertEqual(sound.getcomptype(), "NONE")
                decoded = np.frombuffer(sound.readframes(frames), dtype="<i2")
            self.assertEqual(decoded[0], -32768)
            self.assertEqual(decoded[1], 32767)
            self.assertEqual(decoded[-2], 32767)
            self.assertEqual(decoded[-1], -32768)

            # Verify wav_bytes_16bit keeps 16-bit WAV byte-for-byte identical
            self.assertEqual(judge_helium.wav_bytes_16bit(wav_path), wav_path.read_bytes())

    def test_judge_helium_transcodes_legacy_24bit_packet_to_16bit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            (sub / "repaired.wav").write_bytes(b"sealed-submission")
            packet = root / "packet"
            packet.mkdir()

            frames = 480  # 0.01s
            legacy_pcm24 = pack_s24([8_388_607, -8_388_608] * frames)
            units = []
            for region in REGIONS:
                media = []
                for label in QUALITY_LABELS:
                    name = f"{region}_{label}.wav"
                    with wave.open(str(packet / name), "wb") as stream:
                        stream.setparams((2, 3, SAMPLE_RATE, 0, "NONE", "not compressed"))
                        stream.writeframes(legacy_pcm24)
                    media.append({"label": label, "path": name})
                prompt_name = f"{region}_quality.md"
                (packet / prompt_name).write_text("Prompt text\n", encoding="utf-8")
                units.append({"id": f"{region}_quality", "prompt": prompt_name, "media": media})
            plan = packet / "judge-plan.json"
            plan.write_text(json.dumps({"units": units}), encoding="utf-8")

            sent_bodies = []

            def fake_transport(url, body, key, auth, timeout):
                sent_bodies.append(json.loads(body.decode("utf-8")))
                answer = {
                    "status": "scored",
                    "items": {
                        k: {"score": 1, "evidence": [{"local_start_s": 0.0, "local_end_s": 0.01, "heard": "clean"}]}
                        for k in ("M1_freq_balance", "M2_spatial_reverb", "M3_no_machine_gun", "M4_no_stack_dsp_artifact")
                    },
                }
                reply = {
                    "modelVersion": "gemini-helium",
                    "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(answer)}]}}],
                }
                return json.dumps(reply).encode("utf-8")

            args = SimpleNamespace(
                submission=sub,
                plan=plan,
                output_dir=root / "helium",
                reviewer_identity="unit-test",
                base_url="https://example.invalid/v1beta",
                auth_header="x-goog-api-key",
                timeout=30,
            )
            review_path = judge_helium.run_review(args, "secret-test-key", transport=fake_transport)
            self.assertTrue(review_path.is_file())
            self.assertEqual(len(sent_bodies), 5)

            for payload in sent_bodies:
                parts = payload["contents"][0]["parts"]
                inline_wavs = [p["inlineData"]["data"] for p in parts if "inlineData" in p]
                self.assertEqual(len(inline_wavs), 3)
                for b64 in inline_wavs:
                    wav_bytes = base64.b64decode(b64)
                    with wave.open(io.BytesIO(wav_bytes), "rb") as sound:
                        self.assertEqual(sound.getsampwidth(), 2)
                        self.assertEqual(sound.getnchannels(), 2)
                        self.assertEqual(sound.getframerate(), SAMPLE_RATE)
                        self.assertEqual(sound.getnframes(), frames)


if __name__ == "__main__":
    unittest.main()
