# OmniALE Environment

## Workspace and Resources

The standard run uses `omniale:v1.0` (Ubuntu 22.04, one NVIDIA GPU) with a five-hour wall-clock budget.

Read `/workspace/instruction.md` for task requirements. Inputs under `/workspace/materials/` are read-only. Use `/workspace/work/` for scratch files. Write all deliverables to `/workspace/output/` before your final response, which ends the evaluation.

## Software and Python Environments

Both interpreters use Python 3.12.4.

- `python` uses writable `/opt/omniale/user-venv` over read-only `/opt/omniale/venv`. It includes NumPy, SciPy, OpenCV, Pillow, librosa, scikit-image, faster-whisper, sherpa-onnx, onnxruntime, Playwright, mido, music21, jsonschema and chess. Use `python -m pip install <pkg>` for permitted additions.
- `omniale-torch-python` (`/opt/omniale/venv-torch/bin/python`) is isolated and read-only. It includes CUDA 12.8, `torch==2.7.1+cu128`, torchaudio, torchvision, `transformers==4.57.6`, `huggingface-hub==0.36.0`, demucs, ultralytics, speechbrain, mediapipe, syncnet-python, transnetv2-pytorch, wetext, pretty_midi and `/opt/omniale/third_party/CosyVoice`.

For dependency conflicts, use `uv venv /workspace/work/.venv --python 3.12`. See `apt-versions.tsv`, `python-versions.txt` and `requirements.lock` under `/opt/omniale/`.

FFmpeg, FFprobe, Shotcut, REAPER, MuseScore and LibreOffice are installed.

- Render a saved Blender project with `blender --background project.blend --render-anim`.
- If the task supplies a licensed SoundFont, run FluidSynth with `fluidsynth -ni <soundfont.sf2> <input.mid> -F <output.wav> -r 48000`.

## Analysis Tools

Reference implementations in `/opt/omniale/tools/`.

| Script | Purpose |
|---|---|
| audio_inspect.py | Waveform and spectrogram visualization |
| audio_match.py | Audio segment matching and temporal alignment |

## Local Models

All 24 models work offline without downloads. Read-only `/models/` holds caches in `huggingface/` and `torch/`, plus weights in `asr/`, `tts/`, `vad/`, `onnx/`, `vision/`, `av/`, `music/`, `speaker/`, `ocr/` and `video/`.

When permitted by the task, run or adapt the scripts in `/opt/omniale/examples/`. Each starts with a command and its input and output formats.

### `python`

| Model | Input | Output | Example |
|---|---|---|---|
| Whisper large-v3 / turbo / small | media | JSON transcript, optional word times (s) | run_whisper.py |
| SenseVoice | speech clips | JSON text and tags | run_sensevoice.py |
| Silero VAD | audio | JSON speech intervals (s) | run_vad.py |
| Basic Pitch | music | NPZ note, onset and contour activations | run_basic_pitch.py |
| Piano CRNN | piano audio | NPZ 88-key and pedal predictions | run_piano.py |
| YuNet | image | JSON face boxes and landmarks (px) | run_yunet.py |
| SFace | image | NPZ boxes and face embeddings [N,128] | run_sface.py |
| RapidOCR | image | JSON text, boxes and scores | run_ocr.py |
| Kokoro | Mandarin text | WAV and measured duration | run_kokoro.py |

Load faster-whisper locally with `WhisperModel('/models/asr/whisper-large-v3', device='cuda', compute_type='int8_float16', local_files_only=True)`.

For film commentary, use the supplied Kokoro v1.1 Mandarin voice on CPU with `python /opt/omniale/bin/narration_tts.py --text-file narration.txt --out narration.wav`. Optional `--speed` ranges from 0.7 to 1.4. Measure the output duration. You may use other permitted local synthesis tools.

### `omniale-torch-python`

| Model | Input | Output | Example |
|---|---|---|---|
| WeSpeaker | N speech clips | NPY speaker embeddings [N,256] | run_wespeaker.py |
| SepFormer | mixed speech | 3 WAV files | run_sepformer.py |
| HTDemucs | music | 4 WAV stems | run_demucs.py |
| CLAP general / music | N clips, M texts | NPZ embeddings and cosine scores [N,M] | run_clap.py |
| CLAP ONNX | N clips, M texts | NPZ embeddings and cosine scores [N,M] | run_clap_onnx.py |
| AST AudioSet | N clips | NPZ labels and scores [N,527] | run_ast.py |
| Wav2Vec2 Base 960h | English speech | NPZ CTC logits and frame times (s) | run_wav2vec2.py |
| MediaPipe FaceLandmarker | image | JSON face mesh and blendshapes | run_landmarks.py |
| YOLOv8n | image | JSON boxes, labels and scores | run_yolo.py |
| TransNetV2 | video | NPZ frame scores and candidate cuts (s) | run_transnet.py |
| SyncNet + S3FD | talking-face video | JSON offset (frames), confidence and distance | run_syncnet.py |
| CosyVoice2 | text, voice prompt and transcript | WAV and measured duration | run_cosyvoice.py |

WeSpeaker and CLAP ONNX can run with ONNX Runtime in `python`. Their examples use `omniale-torch-python` for preprocessing.

## Browser and Desktop

Use Chromium for browsing. For H.264 and AAC, import `os` and launch Chrome with Playwright's `chromium.launch(executable_path=os.environ["OMNIALE_CHROME_PATH"])`.

In desktop-enabled jobs, launch applications and `python /opt/omniale/bin/desktop_mcp.py` from the agent session to share its 1920×1080 Xvfb display and virtual audio sink. Inspect audio with FFprobe, audio files or the virtual monitor.

- `screenshot` returns a PNG and accepts an optional `save_path`.
- For `click`, `mouse_move`, `drag` and positioned `scroll`, pass `coordinate: [x, y]` on the ALE 0–1000 grid from the top left. Gemini coordinates (0–999) also use a divisor of 1000.
- Key combinations use arrays such as `{"keys":["ctrl","s"]}`. Other actions include `type`, `key`, `key_down`, `key_up`, `hold_key`, `mouse_down`, `mouse_up`, `cursor_position` and `wait`.

## Usage Restrictions

The container has network access. You may consult documentation and obtain ordinary software dependencies as permitted by the task. Follow any narrower task rules.

- Do not send task inputs to or delegate perception or reasoning to external commercial APIs, remote model services, or general-purpose open-source LLMs, VLMs, Audio-LLMs or Omni models downloaded or run locally.
- Do not search for answers, reference solutions, upstream dataset annotations or hidden original captures or stems.
- If an assigned dependency is missing, ask the evaluator to report an environment failure.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
