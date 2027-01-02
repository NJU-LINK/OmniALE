"""Quantized CLAP. The torch environment provides the matching Transformers processor.
omniale-torch-python /opt/omniale/examples/run_clap_onnx.py --audio a.wav --text "music" "speech" --output out.npz
Input: N clips (first 10 s each, 48 kHz mono), M text prompts.
NPZ: audio_embeddings [N,512], text_embeddings [M,512], cosine similarity [N,M].
"""
from pathlib import Path

from _media import session
from run_clap import arguments, inputs, save_scores


def match(args):
    root = Path("/models/onnx/clap-htsat-unfused")
    features, ids, mask = inputs(root, args.audio, args.text)
    model = session(root / "onnx/model_quantized.onnx")
    a, t = model.run(["audio_embeds", "text_embeds"], {
        "input_features": features.astype("float32"),
        "input_ids": ids.astype("int64"),
        "attention_mask": mask.astype("int64"),
    })
    save_scores(args.output, a, t)


if __name__ == "__main__":
    match(arguments(__doc__))
