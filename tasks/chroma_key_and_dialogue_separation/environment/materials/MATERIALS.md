# Inputs

Paths are relative to /workspace/materials/. Text and JSON use UTF-8.

| Path | Specification |
| --- | --- |
| input/clip_1/0000.png through 0099.png | 100 source PNG frames, 512×288 at 25 fps |
| input/clip_2/0000.png through 0099.png | 100 source PNG frames, 512×288 at 25 fps |
| input/clip_1.mp4 and input/clip_2.mp4 | Four-second previews of the two image sequences |
| input/identity_1.jpg and input/identity_2.jpg | Foreground identity references for the corresponding clips |
| input/green.png | sRGB green background plate |
| input/dialogue_mix.wav | 24 s mono 48 kHz PCM dialogue mixture |
| input/speaker_A.wav, input/speaker_B.wav and input/speaker_C.wav | Short mono 48 kHz PCM voice identity references |
| input/route_guide.mp4 | Silent 24 s, 512×288, 25 fps SOLO guide |
| input_manifest.json | Input sizes and SHA-256 digests |
| OUTPUT_CONTRACT.md and rebuild.py | Delivery contract and offline renderer |
