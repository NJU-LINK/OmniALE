"""Synthesize Mandarin narration with the image's Kokoro v1.1 voice.
python /opt/omniale/examples/run_kokoro.py narration.txt --output narration.wav
Input: UTF-8 text. Optional --speed from 0.7 to 1.4.
Output: mono PCM16 WAV. The supplied runner prints the measured duration in seconds.
"""
import argparse
import subprocess
import sys


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    subprocess.run([sys.executable, "/opt/omniale/bin/narration_tts.py", "--text-file", args.input,
                    "--speed", str(args.speed), "--out", args.output], check=True)
