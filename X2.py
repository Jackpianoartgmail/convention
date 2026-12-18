"""
caption_suggest.py - multi-source tag suggester. No retrieval.

Sources:
  pose   : MediaPipe 33-pt pose -> geometric features
  dino   : DINOv3-L local checkpoint (torch.hub) OR DINOv2-L (HF fallback)
           features = CLS + mean patch tokens
  siglip : SigLIP2-so400m image embedding (defensively pooled)

Training : per source, one logistic head per tag; held-out AP per
           (source, tag) -> per-tag fusion weights.
Inference: per-source probabilities -> AP-weighted fusion -> top-N.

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
PARSER_VERSION = 2
POSE_CACHE_ID = "mp-pose-v2"
SIGLIP_ID = "google/siglip2-so400m-patch16-512"
SRC_LETTER = {"pose": "P", "dino": "D", "siglip": "S"}
BATCH_SIZE = 4
FUSION_PRESETS = {"very low": 0.25, "low": 0.5, "normal": 2.0}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DINO3_REPO = "facebookresearch/dinov3"
DINO3_ENTRY = "dinov3_vitl16"
DINO3_WEIGHTS = "dinov3_vitl16_pretrain_lvd1689m-8aa4cbdd.pth"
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

# ---------------- caption parsing ----------------

MODULE_RE = re.compile(
    r'(POSE DESCRIPTION|LEG CONFIGURATION|TORSO ORIENTATION|'
    r'PELVIS ORIENTATION|CAMERA DETAILS|COMPOSITION|FRAMING|'
    r'ARM POSITION|HAND POSITION|HEAD ORIENTATION|GAZE|'
    r'EXPRESSION|ACTION|INTERACTION)\s*:\s*',
    re.IGNORECASE)

def normalize_value(v):
    v = v.strip().lower().rstrip('.')
    return re.sub(r'\s+', ' ', v)

def read_tags(txt_path):
    raw = open(txt_path, encoding="utf-8", errors="ignore").read()
    tags = set()
    matches = list(MODULE_RE.finditer(raw))
    if matches:
        for i, m in enumerate(matches):
            module = m.group(1).upper()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
            value = normalize_value(raw[start:end])
            if value:
                for clause in re.split(r'[;|]|(?<=\.)\s+', value):
                    clause = normalize_value(clause)
                    if clause:
                        tags.add(f"{module}: {clause}")
    else:
        for part in (raw.split(",") if "," in raw else raw.splitlines()):
            p = part.strip().lower()
            if p:
                tags.add(p)
    return sorted(tags)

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
                old = {f: z["feats"][i]
                       for i, f in enumerate(list(z["files"]))}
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
    np.savez(cp, model_id=np.array(src.model_id),
             files=np.array(files), feats=F)
    log(f"  [{src.name}] done: {int(ok.sum())}/{len(files)} ok "
        f"({total} newly extracted)")
    return F, ok

# ---------------- training ----------------

def make_head():
    return OneVsRestClassifier(make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=2000, class_weight="balanced")),
        n_jobs=1)

def train(folder, min_count, sources, log, pump=None):
    files = scan_folder(folder)
    log(f"images with captions: {len(files)}")

    tags_per_img = [read_tags(os.path.join(
        folder, os.path.splitext(f)[0] + ".txt")) for f in files]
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

    feats = {}
    for src in sources:
        try:
            F, ok = extract_source(folder, files, src, log, pump)
            if F is not None and ok.sum() >= 20:
                feats[src.name] = (src, F, ok)
        except Exception as ex:
            log(f"  [{src.name}] extraction failed: {str(ex)[:100]}")
    if not feats:
        log("!! no feature sources available.")
        return None

    heads, ap = {}, {}
    for name, (src, F, ok) in feats.items():
        X, Ys = F[ok], Y[ok]
        log(f"  [{name}] fitting final head ({X.shape[0]} images, "
            f"{X.shape[1]} dims)...")
        if pump: pump()
        heads[name] = make_head().fit(X, Ys)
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
             "sources": names, "ap": ap,
             "parser_version": PARSER_VERSION,
             "fusion_exponent": FUSION_PRESETS["normal"]}
    joblib.dump(model, os.path.join(folder, MODEL_NAME))
    gc.collect()
    log(f"model saved -> {MODEL_NAME} | sources: {', '.join(names)}")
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

# ---------------- UI ----------------

import tkinter as tk
from tkinter import ttk, filedialog

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    ROOT_CLASS, HAS_DND = TkinterDnD.Tk, True
except ImportError:
    ROOT_CLASS, HAS_DND = tk.Tk, False

class App(ROOT_CLASS):
    def __init__(self):
        super().__init__()
        self.title("caption suggester (pose+dino+siglip, AP-fused)")
        self.geometry("820x740")
        self.folder, self.model = None, None
        self.src_objs = {"pose": PoseSource(),
                         "dino": DinoSource(),
                         "siglip": SiglipSource()}
        self.embed_loaded = False

        top = ttk.Frame(self); top.pack(fill="x", padx=8, pady=6)
        ttk.Button(top, text="Training folder...",
                   command=self.pick_folder).pack(side="left")
        self.lbl_folder = ttk.Label(top, text="(none)", foreground="#666")
        self.lbl_folder.pack(side="left", padx=8)
        ttk.Label(top, text="min examples/tag:").pack(side="left", padx=(16, 2))
        self.var_min = tk.IntVar(value=3)
        ttk.Spinbox(top, from_=2, to=100, width=4,
                    textvariable=self.var_min).pack(side="left")
        self.btn_train = ttk.Button(top, text="Train / Retrain",
                                    command=self.start_train)
        self.btn_train.pack(side="left", padx=12)

        self.log = tk.Text(self, height=17, state="disabled", bg="#111",
                           fg="#ccc", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=8, pady=4)

        mid = ttk.Frame(self); mid.pack(fill="x", padx=8, pady=6)
        self.drop = tk.Label(mid, text="DROP IMAGE HERE" if HAS_DND else
                             "(install tkinterdnd2 for drag-drop)",
                             relief="ridge", height=4, bg="#222", fg="#9cf")
        self.drop.pack(side="left", fill="x", expand=True)
        if HAS_DND:
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self.on_drop)
        ttk.Button(mid, text="Browse image...",
                   command=self.pick_image).pack(side="left", padx=8)
        ttk.Label(mid, text="top N:").pack(side="left")
        self.var_n = tk.IntVar(value=10)
        ttk.Spinbox(mid, from_=1, to=50, width=4,
                    textvariable=self.var_n).pack(side="left", padx=4)
        ttk.Label(mid, text="rare tag boost:").pack(side="left", padx=(12, 2))
        self.var_fusion = tk.StringVar(value="normal")
        ttk.Combobox(mid, textvariable=self.var_fusion, width=10,
                     values=["very low", "low", "normal"],
                     state="readonly").pack(side="left")

        self.out = tk.Text(self, height=14, state="disabled", bg="#111",
                           fg="#9f9", font=("Consolas", 10))
        self.out.pack(fill="both", expand=True, padx=8, pady=4)

    def _log(self, msg):
        self.log.config(state="normal")
        self.log.insert("end", str(msg) + "\n"); self.log.see("end")
        self.log.config(state="disabled")

    def _out(self, txt):
        self.out.config(state="normal")
        self.out.insert("end", str(txt) + "\n"); self.out.see("end")
        self.out.config(state="disabled")

    def _pump(self):
        try:
            self.update()
        except Exception:
            pass

    def pick_folder(self):
        d = filedialog.askdirectory()
        if d:
            self.folder = d
            self.lbl_folder.config(text=d)
            self._try_load_model()

    def pick_image(self):
        fs = filedialog.askopenfilenames(filetypes=[(
            "images", "*.jpg *.jpeg *.jfif *.png *.webp *.avif *.bmp")])
        if fs:
            self.run_predictions(list(fs))

    def on_drop(self, e):
        paths = [p for p in self.tk.splitlist(e.data)
                 if os.path.splitext(p)[1].lower() in IMG_EXTS]
        if paths:
            self.run_predictions(paths)

    def active_sources(self):
        srcs = [self.src_objs["pose"]] if HAS_MP else []
        if HAS_TORCH:
            srcs += [self.src_objs["dino"], self.src_objs["siglip"]]
        return srcs

    def start_train(self):
        if not self.folder:
            return
        self.btn_train.config(state="disabled")
        self._log(f"--- training on {self.folder} ---")
        try:
            def log(s):
                self._log(s); self._pump()
            srcs = self.active_sources()
            if HAS_TORCH:
                self.src_objs["dino"].load(log)
                self.src_objs["siglip"].load(log)
                self.embed_loaded = True
            m = train(self.folder, self.var_min.get(), srcs, log,
                      self._pump)
            if m:
                self.model = m
                self._log("model active.")
        except Exception as ex:
            self._log(f"!! train error: {ex}")
        finally:
            self.btn_train.config(state="normal")

    def _try_load_model(self):
        mp_ = os.path.join(self.folder, MODEL_NAME)
        if not os.path.exists(mp_):
            self._log("no model yet - hit Train / Retrain")
            return
        m = joblib.load(mp_)
        if m.get("parser_version") != PARSER_VERSION:
            self._log("!! stale model - retrain first")
            return
        self.model = m
        self._log(f"loaded model: {len(m['vocab'])} tags, "
                  f"sources: {', '.join(m['sources'])}")

    def run_predictions(self, paths):
        if self.model is None:
            self._log("!! no model loaded - train or pick folder first")
            return
        if HAS_TORCH and not self.embed_loaded and any(
                s in ("dino", "siglip") for s in self.model["sources"]):
            self._log("loading embedding models (one-time)...")
            self._pump()
            try:
                self.src_objs["dino"].load(lambda s: self._log(s))
                self.src_objs["siglip"].load(lambda s: self._log(s))
                self.embed_loaded = True
            except Exception as ex:
                self._log(f"!! embedding load failed: {str(ex)[:100]}")
        top_n = int(self.var_n.get())
        fusion_preset = self.var_fusion.get()
        for p in paths:
            self._log(f"predicting {os.path.basename(p)}...")
            self._pump()
            try:
                res = predict(self.model, self.src_objs, p, top_n,
                              fusion_preset)
                self._out(self._fmt(p, res))
            except Exception as ex:
                self._log(f"!! predict error on {os.path.basename(p)}: {ex}")

    def _fmt(self, path, res):
        name = os.path.basename(path)
        if res is None:
            return f"\n== {name}\n   no features from any source"
        lines = [f"\n== {name}"]
        for src_name in ("pose", "dino", "siglip"):
            if src_name not in res:
                continue
            lines.append(f"  -- {src_name} --")
            for t, p in res[src_name]:
                bar = "#" * int(round(p * 24))
                lines.append(f"   {p:0.3f}  {bar:<24} {t}")
        return "\n".join(lines)

if __name__ == "__main__":
    App().mainloop()