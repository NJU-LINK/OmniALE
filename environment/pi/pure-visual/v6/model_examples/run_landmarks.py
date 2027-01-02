"""MediaPipe face mesh and expression scores.
omniale-torch-python /opt/omniale/examples/run_landmarks.py frame.jpg --output mesh.json
Input: one image. JSON per face: landmarks [478,3] and blendshapes {name: score}.
x and y are fractions of width and height. z is relative depth, not meters.
"""
import argparse

from _media import save_json


def detect(path, count):
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    options = vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path="/models/vision/mediapipe/face_landmarker.task"),
        num_faces=count, output_face_blendshapes=True,
    )
    with vision.FaceLandmarker.create_from_options(options) as model:
        result = model.detect(mp.Image.create_from_file(path))
    return [dict(landmarks=[[pt.x, pt.y, pt.z] for pt in mesh],
                 blendshapes={c.category_name: c.score for c in categories})
            for mesh, categories in zip(result.face_landmarks, result.face_blendshapes, strict=True)]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--max-faces", type=int, default=1)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, detect(args.input, args.max_faces))
