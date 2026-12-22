"""Persistent InsightFace inference worker, run with the configured app venv."""
import json
import os
import sys

protocol = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr

analysis = None
startup_error = None
try:
    import cv2
    import numpy as np
    import onnxruntime
    from insightface.app import FaceAnalysis

    providers = [p for p in ('CUDAExecutionProvider', 'CPUExecutionProvider')
                 if p in onnxruntime.get_available_providers()]
    if not providers:
        providers = ['CPUExecutionProvider']
    analysis = FaceAnalysis(name=os.environ.get('CONVENTION_INSIGHTFACE_MODEL', 'buffalo_l'), providers=providers)
    analysis.prepare(ctx_id=0 if providers[0] == 'CUDAExecutionProvider' else -1, det_size=(640, 640))
except Exception as exc:
    startup_error = f'{type(exc).__name__}: {exc}'


def read_image(path):
    """Decode with Unicode-safe OpenCV first, then Pillow as a codec fallback."""
    try:
        raw = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
    except (OSError, ValueError):
        image = None
    if image is None:
        try:
            from PIL import Image
            with Image.open(path) as source:
                rgb = np.asarray(source.convert('RGB'))
            image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        except Exception as exc:
            raise ValueError(f'Could not decode image {os.path.basename(path)} with OpenCV or Pillow: {exc}') from exc
    return image


def reply(value):
    protocol.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n')
    protocol.flush()


reply({'ready': analysis is not None, 'error': startup_error})
for raw in sys.stdin:
    try:
        request = json.loads(raw)
        path = request.get('image_path') if isinstance(request, dict) else None
        if not isinstance(path, str) or not path:
            raise ValueError('Invalid image path')
        if analysis is None:
            raise RuntimeError(startup_error or 'InsightFace failed to initialize')
        image = read_image(path)
        detected = analysis.get(image)
        faces = [{'embedding':face.normed_embedding.astype(float).tolist(),
                  'bbox':face.bbox.astype(float).tolist()} for face in detected]
        reply({'embeddings': faces})
    except Exception as exc:
        reply({'error': f'{type(exc).__name__}: {exc}'})
