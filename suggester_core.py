"""
Suggester core extracted from X2.py. Feature extraction stays unchanged.

Sources:
  pose   : MediaPipe 33-pt pose -> geometric features
  dino   : DINOv3-L local checkpoint (torch.hub) OR DINOv2-L (HF fallback)
           features = CLS + mean patch tokens
  siglip : SigLIP2-so400m image embedding (defensively pooled)

Training : per source, one logistic head per tag; held-out AP per
           (source, tag) -> per-tag fusion weights.
Inference: independent per-source rankings; no score fusion.

Captions are read ONLY as training labels. At inference the model has
no access to captions; predictions are a function of the image only.

Setup:
  - dinov3_vitl16_pretrain_lvd1689m-8aa4cbdd.pth next to this script
  - git installed (torch.hub clones dinov3 repo code once)
  - siglip files in the HF cache (already done)

Files written into the training folder:
  _cache_pose.npz / _cache_dino.npz / _cache_siglip.npz
  _suggester.joblib
"""

import os, math, re, gc, warnings
import numpy as np
from PIL import Image

warnings.filterwarnings("ignore")
Image.MAX_IMAGE_PIXELS = 200_000_000

try:
    import pillow_avif  # noqa: F401
except ImportError:
    print("[warn] pillow-avif-plugin not installed; .avif will fail")

try:
    import mediapipe as mp
    HAS_MP = True
except ImportError:
    HAS_MP = False
    print("[warn] mediapipe missing; pose source disabled")

try:
    import torch
    from transformers import AutoModel, AutoImageProcessor, AutoProcessor
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False
    print("[warn] torch/transformers missing; embedding sources disabled")

from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import train_test_split
from sklearn.metrics import average_precision_score
import joblib

IMG_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".avif", ".bmp"}
MODEL_NAME = "_suggester.joblib"
from caption_schema import PARSER_VERSION, read_tags, parse_tags
import learning_pool
POSE_CACHE_ID = "mp-pose-v2"
SIGLIP_ID = "google/siglip2-so400m-patch16-512"
SRC_LETTER = {"pose": "P", "dino": "D", "siglip": "S"}
BATCH_SIZE = 4
FUSION_PRESETS = {"very low": 0.25, "low": 0.5, "normal": 2.0}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DINO3_REPO = "facebookresearch/dinov3"
DINO3_ENTRY = "dinov3_vitl16"
DINO3_WEIGHTS = os.environ.get("CAPTIONX_DINO_WEIGHTS", r"C:\Users\Jack\Desktop\ActiveProjects\CaptionX\dinov3_vitl16_pretrain_lvd1689m-8aa4cbdd.pth")
DINO_HF_FALLBACKS = ["facebook/dinov2-large"]

# ---------------- image loading ----------------

def load_pil(path, max_dim=1024):
    im = Image.open(path).convert("RGB")
    if max(im.size) > max_dim:
        im.thumbnail((max_dim, max_dim), Image.LANCZOS)
    return im

# ---------------- pose source ----------------

_pose = None
def get_pose():
    global _pose
    if _pose is None:
        _pose = mp.solutions.pose.Pose(
            static_image_mode=True, model_complexity=2,
            enable_segmentation=False, min_detection_confidence=0.5)
    return _pose

LS, RS, LE, RE, LW, RW = 11, 12, 13, 14, 15, 16
LH, RH, LK, RK, LA, RA = 23, 24, 25, 26, 27, 28

def _angle(a, b, c):
    ba, bc = a - b, c - b
    cos = np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-6)
    return math.degrees(math.acos(np.clip(cos, -1.0, 1.0)))

def pose_to_features(lm):
    xy, vis = lm[:, :2].copy(), lm[:, 2].copy()
    mid_hip = (xy[LH] + xy[RH]) / 2
    mid_sh  = (xy[LS] + xy[RS]) / 2
    scale = np.linalg.norm(mid_hip - mid_sh) + 1e-6
    xy = (xy - mid_hip) / scale
    angs = [
        _angle(xy[LH], xy[LK], xy[LA]) / 180,
        _angle(xy[RH], xy[RK], xy[RA]) / 180,
        _angle(xy[LS], xy[LH], xy[LK]) / 180,
        _angle(xy[RS], xy[RH], xy[RK]) / 180,
        _angle(xy[LS], xy[LE], xy[LW]) / 180,
        _angle(xy[RS], xy[RE], xy[RW]) / 180,
    ]
    dh, ds = xy[RH] - xy[LH], xy[RS] - xy[LS]
    angs += [math.atan2(dh[1], dh[0]) / math.pi,
             math.atan2(ds[1], ds[0]) / math.pi]
    dists = [
        np.linalg.norm(xy[LA] - xy[RA]),
        np.linalg.norm(xy[LK] - xy[RK]),
        np.linalg.norm(xy[LW] - xy[LH]),
        np.linalg.norm(xy[RW] - xy[RH]),
        xy[LA, 0] - xy[RA, 0],
        xy[LK, 0] - xy[RK, 0],
    ]
    return np.concatenate([xy.flatten(), vis, angs, dists]).astype(np.float32)

class PoseSource:
    name = "pose"
    model_id = POSE_CACHE_ID
    def load(self, log):
        pass
    def extract(self, im):
        if not HAS_MP:
            return None
        res = get_pose().process(np.asarray(im, dtype=np.uint8))
        if not res.pose_landmarks:
            return None
        lm = np.array([[l.x, l.y, l.visibility]
                       for l in res.pose_landmarks.landmark],
                      dtype=np.float32)
        return pose_to_features(lm)
    def extract_batch(self, ims):
        # mediapipe is single-image by design
        return [self.extract(im) for im in ims]

# ---------------- embedding sources ----------------

def pick_device():
    if not torch.cuda.is_available():
        return "cpu"
    try:
        a = torch.randn(8, 8, device="cuda")
        _ = (a @ a).sum().item()
        return "cuda"
    except Exception:
        return "cpu"

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD  = np.array([0.229, 0.224, 0.225], dtype=np.float32)

def dino_preprocess(im):
    w, h = im.size
    s = 256.0 / min(w, h)
    im = im.resize((max(1, round(w * s)), max(1, round(h * s))),
                   Image.BICUBIC)
    left = (im.width - 224) // 2
    top = (im.height - 224) // 2
    im = im.crop((left, top, left + 224, top + 224))
    a = np.asarray(im, dtype=np.float32) / 255.0
    a = (a - _IMAGENET_MEAN) / _IMAGENET_STD
    return torch.from_numpy(a.transpose(2, 0, 1)).unsqueeze(0)

class DinoSource:
    name = "dino"
    def __init__(self):
        self.net = self.proc = self.device = None
        self.model_id = None
        self.mode = None

    def load(self, log):
        if self.net is not None:
            return
        self.device = pick_device()
        wpath = os.path.join(SCRIPT_DIR, DINO3_WEIGHTS)
        if os.path.exists(wpath):
            log(f"  loading local DINOv3 ViT-L/16 on {self.device}...")
            self.net = torch.hub.load(DINO3_REPO, DINO3_ENTRY,
                                      source="github", weights=wpath)
            self.net.eval().to(self.device)
            self.model_id = "dinov3_vitl16_local"
            self.mode = "hub"
            return
        log(f"  !! {DINO3_WEIGHTS} not found; falling back to HF models")
        for mid in DINO_HF_FALLBACKS:
            try:
                log(f"  loading {mid} on {self.device} (one-time)...")
                self.proc = AutoImageProcessor.from_pretrained(mid)
                self.net = AutoModel.from_pretrained(mid).eval().to(self.device)
                self.model_id = mid
                self.mode = "hf"
                return
            except Exception as ex:
                log(f"  {mid} unavailable: {str(ex)[:100]}")
        raise RuntimeError("no DINO model could be loaded")

    def _to_cpu(self):
        self.device = "cpu"
        self.net = self.net.to("cpu")

    def extract_batch(self, ims):
        if not HAS_TORCH:
            return [None] * len(ims)
        self.load(lambda s: None)
        try:
            return self._extract_batch(ims)
        except RuntimeError:
            if self.device == "cuda":
                self._to_cpu()
                return self._extract_batch(ims)
            raise

    def _extract_batch(self, ims):
        with torch.no_grad():
            if self.mode == "hub":
                x = torch.cat([dino_preprocess(im)
                               for im in ims]).to(self.device)
                out = self.net.forward_features(x)
                if isinstance(out, dict):
                    cls = out["x_norm_clstoken"]
                    patches = out["x_norm_patchtokens"]
                    f = torch.cat([cls, patches.mean(1)], dim=1)
                else:
                    f = out
            else:
                inp = self.proc(images=ims,
                                return_tensors="pt").to(self.device)
                hs = self.net(**inp).last_hidden_state
                f = torch.cat([hs[:, 0], hs[:, 1:].mean(1)], dim=1)
        return [row.float().cpu().numpy().astype(np.float32) for row in f]

    def extract(self, im):
        return self.extract_batch([im])[0]

class SiglipSource:
    name = "siglip"
    def __init__(self):
        self.net = self.proc = self.device = None
        self.model_id = SIGLIP_ID

    def load(self, log):
        if self.net is not None:
            return
        self.device = pick_device()
        log(f"  loading {SIGLIP_ID} on {self.device}...")
        siglip_path = ("C:/Users/Jack/.cache/huggingface/hub/"
                       "models--google--siglip2-so400m-patch16-512/"
                       "snapshots/main")
        if os.path.exists(os.path.join(siglip_path, "model.safetensors")):
            log("  using local siglip files (no download)")
            self.proc = AutoProcessor.from_pretrained(siglip_path)
            self.net = AutoModel.from_pretrained(
                siglip_path).eval().to(self.device)
        else:
            self.proc = AutoProcessor.from_pretrained(SIGLIP_ID)
            self.net = AutoModel.from_pretrained(
                SIGLIP_ID).eval().to(self.device)

    def extract_batch(self, ims):
        if not HAS_TORCH:
            return [None] * len(ims)
        self.load(lambda s: None)
        inp = self.proc(images=ims, return_tensors="pt").to(self.device)
        try:
            with torch.no_grad():
                out = self.net.get_image_features(**inp)
        except RuntimeError:
            if self.device == "cuda":
                self.device = "cpu"
                self.net = self.net.to("cpu")
                inp = self.proc(images=ims, return_tensors="pt")
                with torch.no_grad():
                    out = self.net.get_image_features(**inp)
            else:
                raise
        # unwrap container objects: some transformers versions return
        # BaseModelOutputWithPooling instead of a raw tensor
        if hasattr(out, "pooler_output") and out.pooler_output is not None:
            out = out.pooler_output
        elif hasattr(out, "last_hidden_state"):
            out = out.last_hidden_state
        # defensive pooling: (B, N, dim) tokens -> (B, dim)
        if out.dim() == 3:
            out = out.mean(1)
        if out.dim() == 1:
            out = out.unsqueeze(0)
        return [row.float().cpu().numpy().astype(np.float32) for row in out]

    def extract(self, im):
        return self.extract_batch([im])[0]

def headstart_extract_batch(src, images):
    """Run existing extractors without their CUDA-to-CPU fallback.

    A GPU failure must not silently copy a multi-GB network into system RAM.
    Keep the prototype extractors unchanged for other workflows.
    """
    if isinstance(DinoSource, type) and isinstance(src, DinoSource):
        if not HAS_TORCH: return [None] * len(images)
        src.load(lambda _: None)
        return src._extract_batch(images)
    if isinstance(SiglipSource, type) and isinstance(src, SiglipSource):
        if not HAS_TORCH: return [None] * len(images)
        src.load(lambda _: None)
        inputs = src.proc(images=images, return_tensors="pt").to(src.device)
        with torch.no_grad():
            output = src.net.get_image_features(**inputs)
        if hasattr(output, "pooler_output") and output.pooler_output is not None:
            output = output.pooler_output
        elif hasattr(output, "last_hidden_state"):
            output = output.last_hidden_state
        if output.dim() == 3: output = output.mean(1)
        if output.dim() == 1: output = output.unsqueeze(0)
        return [row.float().cpu().numpy().astype(np.float32) for row in output]
    return src.extract_batch(images)


# ---------------- caching / extraction ----------------

def scan_folder(folder):
    return [f for f in sorted(os.listdir(folder))
            if os.path.splitext(f)[1].lower() in IMG_EXTS
            and os.path.exists(os.path.join(
                folder, os.path.splitext(f)[0] + ".txt"))]

def extract_source(folder, files, src, log, pump=None,
                   batch_size=BATCH_SIZE):
    cp = os.path.join(folder, f"_cache_{src.name}.npz")
    old = {}
    if os.path.exists(cp):
        try:
            z = np.load(cp, allow_pickle=False)
            if str(z["model_id"].item()) == src.model_id:
                # Old prototype caches wrote failed detections as zero vectors
                # without a validity mask. Do not train on those fake features.
                valid = z["valid"] if "valid" in z.files else np.any(z["feats"] != 0, axis=1)
                old = {f: z["feats"][i] for i, f in enumerate(list(z["files"])) if valid[i]}
        except Exception:
            pass
    feats = [old.get(f) for f in files]
    todo = [i for i, f in enumerate(files) if f not in old]
    total = len(todo)

    for b in range(0, total, batch_size):
        idxs = todo[b:b + batch_size]
        log(f"  [{src.name}] {b + 1}-{min(b + batch_size, total)}"
            f"/{total} new images")
        if pump: pump()
        ims, good = [], []
        for i in idxs:
            try:
                ims.append(load_pil(os.path.join(folder, files[i])))
                good.append(i)
            except Exception:
                pass
        if good:
            try:
                outs = src.extract_batch(ims)
                for i, v in zip(good, outs):
                    feats[i] = v
            except Exception as ex:
                log(f"    !! batch failed ({str(ex)[:70]}); "
                    f"falling back to singles")
                for i, im in zip(good, ims):
                    try:
                        feats[i] = src.extract(im)
                    except Exception:
                        pass
        if pump: pump()

    # only well-formed 1D vectors count; anything else -> invalid
    dim = next((x.shape[0] for x in feats
                if x is not None and getattr(x, "ndim", 0) == 1), None)
    if dim is None:
        log(f"  [{src.name}] no features extracted - source disabled")
        return None, None
    ok = np.array([x is not None and getattr(x, "ndim", 0) == 1
                   and x.shape[0] == dim for x in feats])
    F = np.zeros((len(feats), dim), np.float32)
    for i, x in enumerate(feats):
        if ok[i]:
            F[i] = x
    # Replace only after the new cache is complete.
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".captionx-cache-", suffix=".npz", dir=folder)
    os.close(fd)
    try:
        np.savez(tmp, model_id=np.array(src.model_id), files=np.array(files), feats=F, valid=ok)
        os.replace(tmp, cp)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    log(f"  [{src.name}] done: {int(ok.sum())}/{len(files)} ok "
        f"({total} newly extracted)")
    return F, ok

def is_memory_error(exc):
    """Recognize common Python, Windows, CUDA and CPU allocator failures."""
    import errno
    if isinstance(exc, MemoryError) or getattr(exc, 'errno', None) == errno.ENOMEM:
        return True
    if getattr(exc, 'winerror', None) in (8, 14, 1455):
        return True
    message = str(exc).lower()
    return any(text in message for text in ('out of memory', 'not enough memory', 'cannot allocate memory',
                                             "can't allocate memory", 'bad_alloc', 'bad alloc', 'resource exhausted'))


def extract_pooled(entries, src, log, pump=None, batch_size=BATCH_SIZE, stats=None, progress=None, cache_progress=None, fail_on_oom=False):
    """Reuse content-addressed vectors and persist each successful batch."""
    feats = [None] * len(entries)
    pending = {}
    conn = learning_pool.connect()
    try:
        for i, entry in enumerate(entries):
            digest = entry['digest']
            row = conn.execute('SELECT dimension,data,valid FROM vectors WHERE digest=? AND source=? AND model_id=?',
                               (digest, src.name, src.model_id)).fetchone()
            if row and row[2] and row[0] > 0 and row[1] is not None:
                vector = np.frombuffer(row[1], dtype=np.float32)
                if len(vector) != row[0] or not np.isfinite(vector).all():
                    raise ValueError(f'Corrupt {src.name} vector in learning database for {entry["path"]}')
                feats[i] = vector.copy()
            else:
                pending.setdefault(digest, []).append(i)
            done = i + 1
            if cache_progress and (done == len(entries) or done % max(1, len(entries) // 100) == 0):
                cache_progress(done, len(entries))
    finally:
        conn.close()
    dimensions = {len(v) for v in feats if v is not None}
    if len(dimensions) > 1:
        raise ValueError(f'Inconsistent {src.name} feature dimensions in learning database')
    expected_dim = next(iter(dimensions), None)
    todo = list(pending.items())
    if progress: progress(0, len(todo))
    cached = len(entries) - sum(map(len, pending.values()))
    added = 0
    log(f"  [{src.name}] {len(entries) - sum(map(len, pending.values()))} cached entries; {len(todo)} new unique images")
    for b in range(0, len(todo), batch_size):
        chunk = todo[b:b + batch_size]
        if pump: pump()
        ims, good = [], []
        for item in chunk:
            try:
                ims.append(load_pil(entries[item[1][0]]['path']))
                good.append(item)
            except Exception as ex:
                if fail_on_oom and is_memory_error(ex): raise
                log(f"  [{src.name}] cannot read {entries[item[1][0]]['path']}: {ex}")
        if not good:
            if progress: progress(min(b + batch_size, len(todo)), len(todo))
            continue
        try:
            outputs = src.extract_batch(ims)
            if len(outputs) != len(ims): raise ValueError('Unexpected feature batch size')
            succeeded = [True] * len(ims)
        except Exception as ex:
            if fail_on_oom and is_memory_error(ex): raise
            log(f"  [{src.name}] batch failed ({ex}); retrying separately")
            outputs, succeeded = [], []
            for im in ims:
                try:
                    outputs.append(src.extract(im))
                    succeeded.append(True)
                except Exception as exc:
                    if fail_on_oom and is_memory_error(exc): raise
                    outputs.append(None)
                    succeeded.append(False)
        rows, no_pose = [], []
        for (digest, indexes), vector, extracted in zip(good, outputs, succeeded):
            if vector is None:
                # Only a successful pose call returning no landmarks is a
                # confirmed no-detection; exceptions must remain missing.
                if src.name == 'pose' and extracted:
                    if learning_pool.image_digest(entries[indexes[0]]['path']) != digest:
                        raise ValueError(f"Image changed during extraction: {entries[indexes[0]]['path']}; add its folder again")
                    no_pose.append((digest, src.name, src.model_id, 0, None, 0))
                continue
            vector = np.asarray(vector, dtype=np.float32)
            if vector.ndim != 1 or not len(vector) or not np.isfinite(vector).all(): continue
            if expected_dim is None: expected_dim = len(vector)
            if len(vector) != expected_dim:
                log(f"  [{src.name}] unexpected vector dimensions for {entries[indexes[0]]['path']}; skipped")
                continue
            # Verify the file has not changed between the original identity check and extraction.
            if learning_pool.image_digest(entries[indexes[0]]['path']) != digest:
                raise ValueError(f"Image changed during extraction: {entries[indexes[0]]['path']}; add its folder again")
            rows.append((digest, src.name, src.model_id, len(vector), vector.tobytes(), 1))
            for i in indexes: feats[i] = vector
        added += learning_pool.save_vectors(rows)
        learning_pool.save_vectors(no_pose)
        if progress: progress(min(b + batch_size, len(todo)), len(todo))
        log(f"  [{src.name}] processed {min(b + batch_size, len(todo))}/{len(todo)} new images")
    dim = next((len(v) for v in feats if v is not None), None)
    if dim is None:
        if stats is not None: stats.update(cached=cached, added=added, usable=0, missing=len(entries))
        log(f'  [{src.name}] no usable vectors; failed images will be retried')
        return None, None
    if any(v is not None and len(v) != dim for v in feats):
        raise ValueError(f'Inconsistent {src.name} feature dimensions in learning database')
    ok = np.array([v is not None for v in feats])
    F = np.zeros((len(feats), dim), np.float32)
    for i, vector in enumerate(feats):
        if vector is not None: F[i] = vector
    usable = int(ok.sum())
    if stats is not None: stats.update(cached=cached, added=added, usable=usable, missing=len(entries)-usable)
    log(f"  [{src.name}] {usable}/{len(entries)} usable; failed detections will be retried")
    return F, ok


def load_pooled_vectors(entries, src, log, progress=None):
    """Read saved vectors only; never load models or extract features."""
    features, missing = [None] * len(entries), []
    no_pose = 0
    conn = learning_pool.connect()
    try:
        for i, entry in enumerate(entries):
            row = conn.execute('SELECT dimension,data,valid FROM vectors WHERE digest=? AND source=? AND model_id=?',
                               (entry['digest'], src.name, src.model_id)).fetchone()
            if row and row[2] == 1 and row[0] > 0 and row[1] is not None:
                vector = np.frombuffer(row[1], dtype=np.float32)
                if len(vector) != row[0] or not np.isfinite(vector).all():
                    raise ValueError(f'Corrupt {src.name} vector in learning database for {entry["path"]}')
                features[i] = vector.copy()
            elif row and src.name == 'pose' and row[2] == 0 and row[0] == 0 and row[1] is None:
                no_pose += 1
            else:
                missing.append(entry['path'])
            done = i + 1
            if progress and (done == len(entries) or done % max(1, len(entries) // 100) == 0):
                progress(done, len(entries))
    finally:
        conn.close()
    dimensions = {len(v) for v in features if v is not None}
    if len(dimensions) > 1:
        raise ValueError(f'Inconsistent {src.name} vector dimensions in learning database')
    ok = np.array([v is not None for v in features])
    F = None
    if dimensions:
        F = np.zeros((len(features), next(iter(dimensions))), dtype=np.float32)
        for i, vector in enumerate(features):
            if vector is not None: F[i] = vector
    log(f'  [{src.name}] {int(ok.sum())} saved vectors, {no_pose} confirmed no-pose images, {len(missing)} missing')
    return F, ok, missing


def import_legacy_caches(folder, sources, log):
    """Import only after explicit user attestation that caches belong to folder."""
    entries = learning_pool.scan_captioned_folder(folder)
    if not entries: raise ValueError('No image and caption pairs found in this folder')
    by_name = {os.path.basename(str(image)): image for image, _ in entries}
    rows, seen_files = [], 0
    for src in sources:
        path = learning_pool.database_dir() / f'_cache_{src.name}.npz'
        if not path.exists():
            log(f'{path.name}: not found; new vectors will be extracted')
            continue
        seen_files += 1
        try:
            with np.load(path, allow_pickle=False) as z:
                if str(z['model_id'].item()) != src.model_id:
                    raise ValueError(f'extractor ID does not match {src.model_id}')
                files, feats = z['files'], z['feats']
                if files.ndim != 1 or feats.ndim != 2 or len(files) != len(feats) or not feats.shape[1]:
                    raise ValueError('invalid array shapes')
                names = [str(n) for n in files]
                if len(set(names)) != len(names) or any(os.path.basename(n) != n for n in names):
                    raise ValueError('duplicate or unsafe filenames')
                valid = z['valid'] if 'valid' in z.files else np.any(feats != 0, axis=1)
                if valid.ndim != 1 or len(valid) != len(files): raise ValueError('invalid validity mask')
                matched = 0
                for i, name in enumerate(names):
                    if name not in by_name or not valid[i]: continue
                    vector = np.asarray(feats[i], dtype=np.float32)
                    if not np.isfinite(vector).all() or not np.any(vector): continue
                    digest = learning_pool.image_digest(by_name[name])
                    rows.append((digest, src.name, src.model_id, len(vector), vector.tobytes(), 1))
                    matched += 1
                log(f'{path.name}: {matched} usable filename matches; {len(names)-matched} unmatched or invalid')
        except Exception as ex:
            raise ValueError(f'Cannot safely import {path.name}: {ex}. Original caches were not changed.') from ex
    if not seen_files: raise ValueError('No _cache_pose.npz, _cache_dino.npz or _cache_siglip.npz found in DATABASE')
    learning_pool.register_examples(entries)
    count = learning_pool.save_vectors(rows)
    log('Imported cache vectors only for the explicitly confirmed folder. Original files were not changed.')
    return count

# ---------------- training ----------------

def make_head():
    return OneVsRestClassifier(make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=2000, class_weight="balanced")),
        n_jobs=1)

def train(folder, min_count, sources, log, pump=None, pooled_entries=None, progress=None):
    progress = progress or (lambda percent, stage: None)
    progress(9, "Reading caption labels")
    files = [e["path"] for e in pooled_entries] if pooled_entries is not None else scan_folder(folder)
    log(f"images with captions: {len(files)}")

    tags_per_img = ([parse_tags(e["caption"]) for e in pooled_entries] if pooled_entries is not None else
                    [read_tags(os.path.join(folder, os.path.splitext(f)[0] + ".txt")) for f in files])
    if tags_per_img:
        log(f"  sample tags from {files[0]}:")
        for t in tags_per_img[0][:6]:
            log(f"    [{t}]")
    counts = {}
    for ts in tags_per_img:
        for t in ts:
            counts[t] = counts.get(t, 0) + 1
    vocab = sorted([t for t, c in counts.items() if c >= min_count])
    T = len(vocab)
    log(f"tags with >= {min_count} examples: {T} (of {len(counts)})")
    if T < 2:
        log("!! not enough tags.")
        return None
    tidx = {t: i for i, t in enumerate(vocab)}
    Y = np.zeros((len(files), T), np.int8)
    for r, ts in enumerate(tags_per_img):
        for t in ts:
            if t in tidx:
                Y[r, tidx[t]] = 1

    feats, missing_vectors, training_warnings = {}, {}, []
    for source_index, src in enumerate(sources):
        try:
            start = 10 + 55 * source_index / len(sources)
            span = 55 / len(sources)
            def cache_check(done, total, start=start, span=span, name=src.name):
                progress(start + span * done / total, f"Reading {name.upper()} saved vectors: {done}/{total} images")
            progress(start, f"Reading {src.name.upper()} saved vectors")
            if pooled_entries is not None:
                F, ok, missing = load_pooled_vectors(pooled_entries, src, log, progress=cache_check)
                if src.name == 'pose':
                    skipped = len(pooled_entries) - int(ok.sum())
                    if skipped:
                        warning = (f'POSE used {int(ok.sum())}/{len(pooled_entries)} images; {skipped} '
                                   f'without a usable Pose vector were skipped for the Pose head. '
                                   f'This can mean no pose was detected or a vector was never saved. '
                                   f'DINO and SigLIP still use those images. No vectors were generated.')
                        training_warnings.append(warning)
                        log('  ' + warning)
                        if missing:
                            log(f'  [pose] {len(missing)} unrecorded Pose results; examples: ' + '; '.join(missing[:8]))
                elif missing:
                    missing_vectors[src.name] = missing
            else:
                F, ok = extract_source(folder, files, src, log, pump)
            if F is not None and ok.sum() >= 20:
                feats[src.name] = (src, F, ok)
        except Exception as ex:
            if pooled_entries is not None:
                raise RuntimeError(f"[{src.name}] could not read saved vectors: {ex}; the previous model was not replaced") from ex
            log(f"  [{src.name}] extraction failed: {str(ex)[:100]}")
    if missing_vectors:
        folders = sorted({os.path.dirname(path) for paths in missing_vectors.values() for path in paths})
        counts = ', '.join(f"{name.upper()}: {len(paths)} images" for name, paths in missing_vectors.items())
        shown = '; '.join(folders[:8])
        more = f" (and {len(folders)-8} more folders)" if len(folders) > 8 else ''
        raise RuntimeError(f"Saved vectors missing for {counts}. Folders: {shown}{more}. Load each affected folder and click Generate folder vectors, then retrain. No feature models ran and the previous model was not changed.")
    if not feats:
        log("!! no feature sources available; each source needs at least 20 usable vectors.")
        return None
    missing = [src.name for src in sources if src.name not in feats]
    if missing:
        raise RuntimeError("Training did not produce usable features for: " + ", ".join(missing) + "; each source needs at least 20 usable vectors; the previous model was not replaced")

    heads, ap = {}, {}
    for fit_index, (name, (src, F, ok)) in enumerate(feats.items()):
        start = 65 + 30 * fit_index / len(sources)
        span = 30 / len(sources)
        progress(start, f"Training {name.upper()} classifier")
        X, Ys = F[ok], Y[ok]
        log(f"  [{name}] fitting final head ({X.shape[0]} images, "
            f"{X.shape[1]} dims)...")
        if pump: pump()
        heads[name] = make_head().fit(X, Ys)
        progress(start + span * 0.7, f"Evaluating {name.upper()} classifier")
        log(f"  [{name}] head fitted. running held-out eval...")
        if pump: pump()
        ap[name] = np.zeros(T, np.float64)
        try:
            Xtr, Xte, Ytr, Yte = train_test_split(
                X, Ys, test_size=0.2, random_state=0)
            P = make_head().fit(Xtr, Ytr).predict_proba(Xte)
            for j in range(T):
                if Yte[:, j].sum() > 0 and Ytr[:, j].sum() > 0:
                    ap[name][j] = average_precision_score(Yte[:, j], P[:, j])
            srt = np.argsort(-ap[name])
            top = " | ".join(f"{vocab[j]} {ap[name][j]:.2f}"
                             for j in srt[:4] if ap[name][j] > 0)
            log(f"  [{name}] mAP {ap[name].mean():.3f}  strong: {top}")
        except Exception as ex:
            log(f"  [{name}] eval failed ({str(ex)[:60]}); "
                f"equal weights will be used")
        progress(start + span, f"{name.upper()} classifier complete")

    names = list(feats.keys())
    W = build_weights(ap, names, "normal")

    log("  routing preview (tag -> dominant source):")
    shown = 0
    for t, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        if t not in tidx or shown >= 12:
            continue
        j = tidx[t]
        dom = max(names, key=lambda n: W[n][j])
        log(f"    [{SRC_LETTER[dom]}] {t}")
        shown += 1

    model = {"vocab": vocab, "heads": heads, "W": W,
             "sources": names, "source_ids": {name: feats[name][0].model_id for name in names},
             "ap": ap, "training_warnings": training_warnings,
             "parser_version": PARSER_VERSION,
             "fusion_exponent": FUSION_PRESETS["normal"]}
    progress(96, "Saving the trained model and backing up the previous one")
    # Preserve the previous trained model and replace atomically only after
    # the new model was successfully serialized.
    import shutil, tempfile
    target = os.path.join(folder, MODEL_NAME)
    fd, tmp = tempfile.mkstemp(prefix=".captionx-model-", suffix=".joblib", dir=folder)
    os.close(fd)
    try:
        joblib.dump(model, tmp)
        if os.path.exists(target):
            from datetime import datetime
            import uuid
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = os.path.join(folder, f"_suggester-backup-{stamp}-{uuid.uuid4().hex[:8]}.joblib")
            shutil.copy2(target, backup)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    gc.collect()
    log(f"model saved -> {MODEL_NAME} | sources: {', '.join(names)}")
    progress(99, "Model saved")
    return model

# ---------------- inference ----------------

def build_weights(ap, names, preset_name):
    """Build per-tag fusion weights with adjustable rare-tag penalty."""
    exponent = FUSION_PRESETS[preset_name]
    W = {n: np.maximum(ap[n], 0.01) ** exponent for n in names}
    wsum = np.sum(np.stack([W[n] for n in names]), axis=0)
    for n in names:
        W[n] = W[n] / np.maximum(wsum, 1e-9)
    return W

def predict(model, src_objs, image_path, top_n, fusion_preset=None):
    """Parallel tracks: each source ranked independently, no fusion."""
    per_src = {}
    for name in model["sources"]:
        try:
            f = src_objs[name].extract(load_pil(image_path))
        except Exception:
            f = None
        if f is None or getattr(f, "ndim", 0) != 1:
            continue
        proba = model["heads"][name].predict_proba(f.reshape(1, -1))[0]
        order = np.argsort(-proba)[:top_n]
        per_src[name] = [(str(model["vocab"][j]), float(proba[j]))
                         for j in order]
    return per_src if per_src else None
