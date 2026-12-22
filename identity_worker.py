"""Persistent InsightFace inference worker, run with the configured app venv."""
import json
import os
import sys
import traceback

protocol = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr

analysis = None
startup_error = None
try:
    import cv2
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
        image = cv2.imread(path)
        if image is None:
            raise ValueError(f'Could not read image: {os.path.basename(path)}')
        vectors = [face.normed_embedding.astype(float).tolist() for face in analysis.get(image)]
        reply({'embeddings': vectors})
    except Exception as exc:
        reply({'error': f'{type(exc).__name__}: {exc}'})
