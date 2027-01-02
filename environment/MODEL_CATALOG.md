# OmniALE local model catalog

The container provides **weights and libraries, not a running inference service**.
Choose a model if useful, load it in your own process and reuse it for multiple inputs.
There is no model endpoint, API key or server startup step. The task instructions
take precedence over this reference, including any restrictions on tool use.

- `python` is the default environment. `omniale-torch-python` is the separate
  `/opt/omniale/venv-torch/bin/python` interpreter, including on CPU. Switch
  interpreters before trying to install missing packages.
- `/models` and `/workspace/materials` are read-only. Use `/workspace/work` for
  scratch files and `/workspace/output` only for requested deliverables. The
  examples use local artifacts and do not require uploading any input.
- Run **one block at a time** from the same working directory. Start with short
  inputs. An inference process uses the run's time, RAM and any assigned GPU;
  exit it to release memory. GPU availability is not implied by the interpreter.

## Quick lookup

`base` = `python`; `torch` = `omniale-torch-python`. Numbers match the examples below.
Paths are exact files or model directories inside the container.

| # | Model | Result | Run with | Local path |
|---|---|---|---|---|
| 1 | Whisper small | Timed transcript | base | `/models/asr/whisper-small` |
| 2 | Whisper large-v3-turbo | Timed transcript | base | `/models/asr/whisper-large-v3-turbo` |
| 3 | Whisper large-v3 | Timed transcript | base | `/models/asr/whisper-large-v3` |
| 4 | SenseVoice int8 | Speech text | base | `/models/asr/sherpa-onnx-sense-voice-int8` |
| 5 | Silero VAD | Speech intervals | base | `/models/vad/silero-vad/silero_vad.onnx` |
| 6 | Kokoro int8 | Mandarin speech | base | `/models/tts/kokoro-int8-multi-lang-v1_1` |
| 7 | WeSpeaker ResNet34-LM | Speaker embedding | torch or base with features | `/models/speaker/wespeaker-voxceleb-resnet34-lm/voxceleb_resnet34_LM.onnx` |
| 8 | Basic Pitch | Note, onset and contour activations | base | `/models/music/basic-pitch/nmp.onnx` |
| 9 | Piano transcription CRNN | Piano and pedal activations | base | `/models/music/piano-transcription-crnn/bytedance_fp32.onnx` |
| 10 | Xenova CLAP int8 | Audio or text embeddings | torch or base with features | `/models/onnx/clap-htsat-unfused` |
| 11 | RapidOCR PP-OCR | Text detection, orientation and recognition tensors | base | `/models/ocr/rapidocr-ppocr` |
| 12 | YuNet | Face boxes and keypoints | base | `/models/vision/opencv_zoo/face_detection_yunet_2023mar.onnx` |
| 13 | SFace | Face embedding | base | `/models/vision/opencv_zoo/face_recognition_sface_2021dec.onnx` |
| 14 | YOLOv8n | Object boxes and classes | torch | `/models/vision/yolov8n/yolov8n.pt` |
| 15 | MediaPipe Face Landmarker | Face landmarks | torch | `/models/vision/mediapipe/face_landmarker.task` |
| 16 | SyncNet v2 + S3FD | Audio/video offsets by face track | torch | `/models/av/syncnet_v2` |
| 17 | TransNetV2 | Shot boundaries | torch | `/models/video/transnetv2/transnetv2-pytorch-weights.pth` |
| 18 | HTDemucs | Music stems | torch | `/models/torch/hub/checkpoints/955717e8-8726e21a.th` |
| 19 | CosyVoice2 0.5B | Prompted speech | torch | `/models/tts/CosyVoice2-0.5B` |
| 20 | LAION CLAP HTSAT unfused | General audio embedding | torch | `/models/huggingface/hub/models--laion--clap-htsat-unfused` |
| 21 | LAION larger CLAP music | Music embedding | torch | `/models/huggingface/hub/models--laion--larger_clap_music` |
| 22 | MIT AST AudioSet | Sound event scores | torch | `/models/huggingface/hub/models--MIT--ast-finetuned-audioset-10-10-0.4593` |
| 23 | Wav2Vec2 base 960h | English transcript | torch | `/models/huggingface/hub/models--facebook--wav2vec2-base-960h` |
| 24 | SepFormer WSJ0-3mix | Three separated speech signals | torch | `/models/huggingface/hub/models--speechbrain--sepformer-wsj03mix` |

## Example inputs

Use a fresh scratch directory. Replace `input.mp4` with an actual permitted file.
The examples use `clip.mp4` (short video with sound), `frame.jpg` (one image) or
`clip.wav` (mono 16 kHz). Prepare only what you need. For audio-only input, run
the WAV conversion directly on your source. The synthesis examples need no video.

```bash
cd /workspace/work
ffmpeg -v error -i /workspace/materials/input.mp4 -t 10 -map 0:v:0 -map 0:a:0 -r 25 -c:v libx264 -c:a aac clip.mp4
ffmpeg -v error -i clip.mp4 -frames:v 1 frame.jpg
ffmpeg -v error -i clip.mp4 -t 10 -vn -ac 1 -ar 16000 -c:a pcm_s16le clip.wav
```

## Speech and synthesis

### 1-3. faster-whisper

Substitute either large model directory from the table for `whisper-small`.
On a compatible GPU, the pair `device="cuda", compute_type="int8_float16"`
is an alternative to the CPU settings below. Iterating `segments` runs decoding.

```bash
python - <<'PY'
from faster_whisper import WhisperModel
model = WhisperModel('/models/asr/whisper-small', device='cpu',
                     compute_type='int8', local_files_only=True)
segments, info = model.transcribe('clip.wav', beam_size=1)
for s in segments:
    print(round(s.start, 2), round(s.end, 2), s.text)
PY
```

### 4. SenseVoice

```bash
python - <<'PY'
import sherpa_onnx as so, soundfile as sf
d = '/models/asr/sherpa-onnx-sense-voice-int8'
r = so.OfflineRecognizer.from_sense_voice(model=d+'/model.int8.onnx',
        tokens=d+'/tokens.txt', language='auto', use_itn=True, num_threads=1)
x, sr = sf.read('clip.wav', dtype='float32')
s = r.create_stream()
s.accept_waveform(sr, x)
r.decode_stream(s)
print(s.result.text)
PY
```

### 5. Silero VAD

Feed one model window at a time. Passing the entire waveform at once can
silently lose earlier speech. Start and end times are in seconds. A silent
clip can produce no intervals.

```bash
python - <<'PY'
import sherpa_onnx as so, soundfile as sf
x, sr = sf.read('clip.wav', dtype='float32')
cfg = so.VadModelConfig()
cfg.sample_rate = sr
cfg.silero_vad.model = '/models/vad/silero-vad/silero_vad.onnx'
vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
window = cfg.silero_vad.window_size
for start in range(0, len(x), window):
    vad.accept_waveform(x[start:start + window])
vad.flush()
while not vad.empty():
    s = vad.front
    print(s.start / sr, (s.start + len(s.samples)) / sr)
    vad.pop()
PY
```

### 6. Kokoro

The bundled wrapper selects the local weights and voice. `--speed` accepts
0.7 to 1.4. Measure the resulting WAV rather than assuming its duration.

```bash
printf '%s\n' '这是一个简短的语音合成示例，今天的天气很好。' > prompt.txt
python /opt/omniale/bin/narration_tts.py --text-file prompt.txt --out prompt.wav --speed 1.0
ffprobe -v error -show_entries format=duration prompt.wav
```

## ONNX inference

Both interpreters include ONNX Runtime. Examples 7 and 10 use the torch
interpreter for **preprocessing** with torchaudio or Transformers. With features
already prepared, the ONNX calls themselves can also run in `python`.

### 7. WeSpeaker

Use a short single-speaker recording. The input is a sequence of 80-bin
mean-normalized filter banks, not waveform samples. An embedding is not a name.

```bash
omniale-torch-python - <<'PY'
import onnxruntime as ort, torch, soundfile as sf
from torchaudio.compliance.kaldi import fbank
x, sr = sf.read('clip.wav', dtype='float32')
f = fbank(torch.from_numpy(x)[None] * 32768, sample_frequency=sr,
          num_mel_bins=80, dither=0.0)
features = (f - f.mean(0))[None].numpy()
path = '/models/speaker/wespeaker-voxceleb-resnet34-lm/voxceleb_resnet34_LM.onnx'
s = ort.InferenceSession(path, providers=['CPUExecutionProvider'])
embedding = s.run(None, {s.get_inputs()[0].name: features})[0]
print(embedding.shape)
PY
```

### 8-9. Basic Pitch and piano CRNN

One window per model, zero-padded if short. Outputs are frame activations, not
a MIDI file. Use the original audio for full bandwidth when resampling.

```bash
python - <<'PY'
import librosa, onnxruntime as ort
for name, sr, n in [('basic-pitch/nmp.onnx', 22050, 43844),
                    ('piano-transcription-crnn/bytedance_fp32.onnx', 16000, 160000)]:
    s = ort.InferenceSession('/models/music/'+name, providers=['CPUExecutionProvider'])
    x, _ = librosa.load('clip.wav', sr=sr, mono=True, duration=10)
    x = librosa.util.fix_length(x, size=n)[None, :]
    inp = s.get_inputs()[0]
    outputs = s.run(None, {inp.name: x[..., None] if len(inp.shape) == 3 else x})
    print(name, [(k.name, v.shape) for k, v in zip(s.get_outputs(), outputs)])
PY
```

### 10. Quantized CLAP audio encoder

Use the feature extractor bundled with this export. The separate text encoder
is `onnx/text_model_quantized.onnx` under the same directory.

```bash
omniale-torch-python - <<'PY'
import librosa, onnxruntime as ort
from transformers import ClapFeatureExtractor
d = '/models/onnx/clap-htsat-unfused'
x, sr = librosa.load('clip.wav', sr=48000, mono=True)
extract = ClapFeatureExtractor.from_pretrained(d, local_files_only=True)
features = extract(x, sampling_rate=sr, return_tensors='np')
s = ort.InferenceSession(d+'/onnx/audio_model_quantized.onnx', providers=['CPUExecutionProvider'])
embedding = s.run(None, {i.name: features[i.name] for i in s.get_inputs()})[0]
print(embedding.shape)
PY
```

### 11. RapidOCR PP-OCR detection

The example returns a text probability map for a resized image, not decoded
text. For cropped lines, the same directory contains `ch_ppocr_mobile_v2.0_cls_infer.onnx`
for orientation and `ch_PP-OCRv4_rec_infer.onnx` for recognition.

```bash
python - <<'PY'
import cv2, numpy as np, onnxruntime as ort
p = '/models/ocr/rapidocr-ppocr/ch_PP-OCRv4_det_infer.onnx'
s = ort.InferenceSession(p, providers=['CPUExecutionProvider'])
img = cv2.resize(cv2.imread('frame.jpg'), (320, 320)) / 255.0
x = (img - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
prob = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None].astype(np.float32)})[0]
print(prob.shape, float(prob.max()))
PY
```

## Images and video

### 12-13. YuNet and SFace

```bash
python - <<'PY'
import cv2
d = '/models/vision/opencv_zoo/'
img = cv2.imread('frame.jpg')
h, w = img.shape[:2]
det = cv2.FaceDetectorYN.create(d+'face_detection_yunet_2023mar.onnx', '', (w, h))
_, faces = det.detect(img)
print('faces:', 0 if faces is None else len(faces))
if faces is not None and len(faces):
    sf = cv2.FaceRecognizerSF.create(d+'face_recognition_sface_2021dec.onnx', '')
    print(sf.feature(sf.alignCrop(img, faces[0])).shape)
PY
```

### 14. YOLOv8n

```bash
omniale-torch-python - <<'PY'
from ultralytics import YOLO
model = YOLO('/models/vision/yolov8n/yolov8n.pt')
r = model.predict('frame.jpg', device='cpu', verbose=False)[0]
print(r.boxes.xyxy, r.boxes.conf, [r.names[int(c)] for c in r.boxes.cls])
PY
```

### 15. MediaPipe Face Landmarker

```bash
omniale-torch-python - <<'PY'
import mediapipe as mp
p = '/models/vision/mediapipe/face_landmarker.task'
with mp.tasks.vision.FaceLandmarker.create_from_model_path(p) as model:
    result = model.detect(mp.Image.create_from_file('frame.jpg'))
    print([len(points) for points in result.face_landmarks])
PY
```

### 16. SyncNet v2

Use a 25 fps clip with embedded audio and a visible speaking face for more
than 50 consecutive frames. Offsets are in frames. No usable track is different
from a measured offset of zero. The thread limits suit a small CPU allocation.

```bash
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 omniale-torch-python - <<'PY'
from syncnet_python import SyncNetPipeline
d = '/models/av/syncnet_v2/'
pipe = SyncNetPipeline({'s3fd_weights': d+'sfd_face.pth',
                        'syncnet_weights': d+'syncnet_v2.model'}, device='cpu')
offsets, confs, dists, *_, has_face = pipe.inference(video_path='clip.mp4', audio_path=None)
print(list(zip(offsets, confs, dists)) if has_face else 'no face track')
PY
```

### 17. TransNetV2

```bash
omniale-torch-python - <<'PY'
import torch
from transnetv2_pytorch import TransNetV2
path = '/models/video/transnetv2/transnetv2-pytorch-weights.pth'
model = TransNetV2(device='cpu')
model.load_state_dict(torch.load(path, map_location='cpu', weights_only=True))
model.eval()
with torch.inference_mode():
    print(model.detect_scenes('clip.mp4')[:3])
PY
```

## Separation and prompted speech

### 18. HTDemucs

Point `--repo` at the local checkpoint directory and use the HTDemucs weight
identifier. Using the name `htdemucs` alone can trigger a remote lookup even
when the checkpoint is present. Expect four WAV files in `stems/955717e8/clip/`.

```bash
OMP_NUM_THREADS=2 omniale-torch-python -m demucs.separate --repo /models/torch/hub/checkpoints -n 955717e8 -d cpu -o stems clip.wav
```

### 19. CosyVoice2

Use the synthetic `prompt.txt` and `prompt.wav` from example 6. The text must
match the reference audio. Use only authorized reference voices. For CPU runs,
limit worker threads to avoid oversubscribing the container.

In `omniale:v1.0` with Transformers 4.57.6, the incremental decoder can pass a
one-step padding mask that hides cached context. For this **single unpadded**
utterance, let the decoder build its own causal mask. Do not drop padding masks
for padded batches. Check the words in the WAV, not just that the file exists.

```bash
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 omniale-torch-python - <<'PY'
from pathlib import Path
import soundfile as sf
from cosyvoice.cli.cosyvoice import CosyVoice2
from cosyvoice.utils.common import set_all_random_seed
model = CosyVoice2('/models/tts/CosyVoice2-0.5B')
text = Path('prompt.txt').read_text(encoding='utf-8').strip()
set_all_random_seed(0)
def unpadded(module, args, kwargs):
    kwargs.pop('attention_mask', None)

decoder = model.model.llm.llm.model
with decoder.register_forward_pre_hook(unpadded, with_kwargs=True):
    parts = model.inference_zero_shot('今天是星期三，我们一起去公园散步。', text, 'prompt.wav',
                                      stream=False, text_frontend=False)
    audio = next(parts)['tts_speech'].squeeze(0).detach().cpu().numpy()
sf.write('speech.wav', audio, model.sample_rate)
PY
```

## Hugging Face snapshots

Pass the **snapshot directory** to the loader, not the `models--...` cache
root. A snapshot containing only an extra weight file is not a complete model.

### 20-21. LAION CLAP

Choose one `name` per run. Each returns an embedding, not a predicted class.
Compare vectors only within the same model.

```bash
omniale-torch-python - <<'PY'
from pathlib import Path
import librosa, torch
from transformers import ClapFeatureExtractor, ClapModel
name = 'clap-htsat-unfused'  # or 'larger_clap_music'
root = Path('/models/huggingface/hub/models--laion--'+name)
d = next(p.parent for p in root.glob('snapshots/*/config.json')
         if (p.parent/'pytorch_model.bin').is_file())
extract = ClapFeatureExtractor.from_pretrained(d, local_files_only=True)
model = ClapModel.from_pretrained(d, local_files_only=True, use_safetensors=False).eval()
x, sr = librosa.load('clip.wav', sr=48000, mono=True)
with torch.inference_mode():
    z = model.get_audio_features(**extract(x, sampling_rate=sr, return_tensors='pt'))
    print(z.shape)
PY
```

### 22. AST AudioSet

```bash
omniale-torch-python - <<'PY'
from pathlib import Path
import soundfile as sf, torch
from transformers import ASTFeatureExtractor, ASTForAudioClassification
root = Path('/models/huggingface/hub/models--MIT--ast-finetuned-audioset-10-10-0.4593')
d = next(root.glob('snapshots/*/config.json')).parent
extract = ASTFeatureExtractor.from_pretrained(d, local_files_only=True)
model = ASTForAudioClassification.from_pretrained(d, local_files_only=True).eval()
x, sr = sf.read('clip.wav', dtype='float32')
with torch.inference_mode():
    scores = model(**extract(x, sampling_rate=sr, return_tensors='pt')).logits[0].sigmoid()
    for i in scores.topk(5).indices.tolist():
        print(model.config.id2label[i], float(scores[i]))
PY
```

### 23. Wav2Vec2 English ASR

```bash
omniale-torch-python - <<'PY'
from pathlib import Path
import soundfile as sf, torch
from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
root = Path('/models/huggingface/hub/models--facebook--wav2vec2-base-960h')
d = next(root.glob('snapshots/*/config.json')).parent
proc = Wav2Vec2Processor.from_pretrained(d, local_files_only=True)
model = Wav2Vec2ForCTC.from_pretrained(d, local_files_only=True).eval()
x, sr = sf.read('clip.wav', dtype='float32')
with torch.inference_mode():
    logits = model(**proc(x, sampling_rate=sr, return_tensors='pt')).logits
    print(proc.batch_decode(logits.argmax(-1))[0])
PY
```

### 24. SepFormer

This model expects 8 kHz mono audio. The last output dimension indexes the
three sources; their order does not identify speakers across recordings.

```bash
omniale-torch-python - <<'PY'
from pathlib import Path
import librosa, soundfile as sf, torch
from speechbrain.inference.separation import SepformerSeparation
root = Path('/models/huggingface/hub/models--speechbrain--sepformer-wsj03mix')
d = next(root.glob('snapshots/*/hyperparams.yaml')).parent
model = SepformerSeparation.from_hparams(source=str(d), savedir='sepformer',
                                         run_opts={'device': 'cpu'})
x, sr = librosa.load('clip.wav', sr=8000, mono=True, duration=5)
with torch.inference_mode():
    sources = model.separate_batch(torch.from_numpy(x)[None])[0].cpu().numpy()
# Use one gain for all tracks to avoid PCM clipping without changing their balance.
sources = sources / max(1.0, float(abs(sources).max()) / 0.99)
for i, signal in enumerate(sources.T):
    sf.write(f'source-{i}.wav', signal, sr)
PY
```

## Quick checks

- **Import error:** check `python -c 'import sys; print(sys.executable)'` or
  `omniale-torch-python -c 'import sys; print(sys.executable)'` against the table.
- **CUDA unavailable or out of memory:** check `omniale-torch-python -c 'import torch; print(torch.cuda.is_available())'`.
  Use CPU where supported, shorten the clip or reduce batch size.
- **Missing file, snapshot lookup failure or unexpected download:** check the
  exact mounted path and interpreter. Do not modify `/models`. Report missing
  required artifacts to the operator with the path and error message.
- **ONNX shape or dtype error:** inspect `[(i.name, i.shape, i.type) for i in s.get_inputs()]`
  on the session and check sampling rate, channels and batch dimension.
