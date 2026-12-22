# Local recurring-identity matching

Identity matching is optional and runs locally. It runs through the same dedicated Python interpreter configured for the app's suggester worker (`CAPTIONX_SUGGESTER_PYTHON`, defaulting to the existing CaptionX venv path in `suggester_client.py`). Install its dependencies in that interpreter:

```sh
python -m pip install -r requirements-identity.txt
```

In **Pose Actions**, use **Scan identities** to detect faces and match them across the loaded dataset. The first run may download InsightFace's `buffalo_l` model into InsightFace's local model cache. Face embeddings and names stay in the local `.convention_identities.sqlite3` registry; the registry is shared across dataset folders. The dataset workspace stores only each image's identity references. Back up the SQLite registry if you want cross-dataset identity matching on another machine.

A recurring identity means the same matched identity was found in at least two distinct images in the currently loaded dataset. All detected identities are retained, including one-offs, so they can match in later datasets. The generated `identity-…` value is the fallback label until a name is entered below the compiled caption. Renaming an identity updates its caption wherever that identity is referenced, including when another dataset is loaded later.

On Windows, the optional requirements select `onnxruntime-gpu`; on other systems they select CPU `onnxruntime`. The worker prefers `CUDAExecutionProvider` when that runtime exposes it and otherwise falls back to CPU. Verify the provider with `python -c "import onnxruntime as ort; print(ort.get_available_providers())"` in the configured interpreter. A Windows CUDA/cuDNN setup compatible with the installed ONNX Runtime GPU build is required to use the GPU.

Matching uses cosine similarity with a default threshold of 0.45. The threshold is currently an implementation default; review matches carefully because face recognition can produce false matches or miss the same person under changed lighting, pose, makeup, or age.
