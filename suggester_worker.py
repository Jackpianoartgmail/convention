"""Long-lived single-threaded inference/training process, launched by CaptionX.

All MediaPipe creation and use happens on this process's main thread. Protocol
uses a duplicate of stdout; native-library output is redirected away from it.
"""
import json
import os
import sys
import traceback

protocol = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr

try:
    import suggester_core as core
    import joblib
    import learning_pool
    sources = {'pose': core.PoseSource(), 'dino': core.DinoSource(), 'siglip': core.SiglipSource()}
    startup_error = None
except Exception as exc:
    startup_error = f'Could not load the suggester dependencies: {exc}'
    sources = {}

model = None
model_key = None


def log_reply(value):
    protocol.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n')
    protocol.flush()


def report_progress(percent, stage):
    log_reply({'progress': {'percent': float(percent), 'stage': stage}})


def require_sources(names):
    for name in names:
        if name not in sources:
            raise ValueError(f'Unsupported model source: {name}')
        if name == 'pose' and not core.HAS_MP:
            raise RuntimeError('MediaPipe is not installed in the configured environment')
        if name in ('dino', 'siglip') and not core.HAS_TORCH:
            raise RuntimeError('Torch or transformers is not installed in the configured environment')
        # Never silently substitute DINOv2 or an online SigLIP model for the
        # feature extractors used to train the classifier heads.
        if name == 'dino' and not os.path.isfile(os.path.join(core.SCRIPT_DIR, core.DINO3_WEIGHTS)):
            raise RuntimeError(f'DINOv3 weights not found: {core.DINO3_WEIGHTS}')
        if name == 'siglip':
            path = 'C:/Users/Jack/.cache/huggingface/hub/models--google--siglip2-so400m-patch16-512/snapshots/main/model.safetensors'
            if not os.path.isfile(path):
                raise RuntimeError(f'SigLIP cached weights not found: {path}')


def load_model(path):
    global model, model_key
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ValueError(f'Trained model not found: {path}')
    stat = os.stat(path)
    # Keep nanosecond precision when model versions pass through JavaScript.
    key = (path, str(stat.st_mtime_ns), stat.st_size)
    if model_key != key:
        # joblib is pickle-based: the user must choose a model they trust.
        loaded = joblib.load(path)
        if not isinstance(loaded, dict) or loaded.get('parser_version') != core.PARSER_VERSION:
            raise ValueError('This model uses the old caption parser. Retrain it with the corrected headers before requesting suggestions.')
        if not isinstance(loaded.get('vocab'), (list, tuple)) or not isinstance(loaded.get('sources'), (list, tuple)) or not isinstance(loaded.get('heads'), dict):
            raise ValueError('Invalid suggester model')
        model, model_key = loaded, key
    return model


class _HeadstartSource:
    """Use the same feature models without GPU-to-system-RAM fallback."""
    def __init__(self, source): self.source = source
    def __getattr__(self, name): return getattr(self.source, name)
    def extract_batch(self, images): return core.headstart_extract_batch(self.source, images)
    def extract(self, image): return self.extract_batch([image])[0]


def run(request):
    global model, model_key
    if startup_error:
        raise RuntimeError(startup_error)
    operation = request.get('operation')
    path = request.get('model_path')
    if not isinstance(path, str) or not path.strip():
        raise ValueError('Enter a trained model path')
    if operation == 'check_model':
        active = load_model(path)
        return {'model_version': list(model_key), 'sources': active['sources']}
    if operation == 'predict':
        active = load_model(path)
        image = request.get('image_path')
        if not isinstance(image, str) or not os.path.isfile(image):
            raise ValueError('Image not found')
        result, warnings = {}, []
        for name in active['sources']:
            try:
                require_sources((name,))
                # Preserve the prototype's prediction function and isolate a
                # broken/missing source so other tracks can still be shown.
                one = dict(active, sources=[name])
                track = core.predict(one, sources, image, len(active['vocab']))
                if track: result.update(track)
                else: warnings.append(f'{name}: no usable features for this image (or source failed)')
            except Exception as exc:
                warnings.append(f'{name}: {exc}')
        return {'predictions': result, 'sources': active['sources'], 'warnings': warnings}
    if operation == 'prepare_headstart_vectors':
        name, images = request.get('source'), request.get('images')
        if name not in ('pose', 'dino', 'siglip') or not isinstance(images, list) or not images or len(images) > 4 or any(not isinstance(p, str) for p in images):
            raise ValueError('Invalid Head Start vector request')
        source = sources[name]
        if name == 'dino' and source.model_id is None: source.model_id = 'dinov3_vitl16_local'
        results = [{'image_path': image, 'warnings': []} for image in images]
        entries, indexes = [], []
        for index, image in enumerate(images):
            try:
                entries.append({'path': image, 'digest': learning_pool.image_digest(image)}); indexes.append(index)
            except (OSError, ValueError) as exc:
                results[index]['warnings'].append(f'Image unavailable or changed: {exc}')
        stats = {'cached': 0, 'added': 0}
        if entries:
            try:
                _, ok, missing = core.load_pooled_vectors(entries, source, lambda _: None)
                stats['cached'] = int(ok.sum())
                if missing:
                    missing_set = set(missing)
                    todo = [item for item in entries if item['path'] in missing_set]
                    try:
                        require_sources((name,)); source.load(lambda _: None)
                        extracted = {}
                        # Process at most four images with this one isolated source.
                        core.extract_pooled(todo, _HeadstartSource(source), lambda _: None, batch_size=4, stats=extracted, fail_on_oom=True)
                        stats['added'] = extracted.get('added', 0)
                    except Exception as exc:
                        if core.is_memory_error(exc):
                            raise RuntimeError(f'Out of memory while preparing {name}; stopped. Saved vectors were kept. {exc}') from exc
                        for i, entry in enumerate(entries):
                            if entry['path'] in missing_set:
                                results[indexes[i]]['warnings'].append(f'{name}: {exc}')
                _, _, missing = core.load_pooled_vectors(entries, source, lambda _: None)
                for i, entry in enumerate(entries):
                    if entry['path'] in missing:
                        results[indexes[i]]['warnings'].append(f'{name}: vector unavailable')
            except Exception as exc:
                if core.is_memory_error(exc): raise
                for index in indexes: results[index]['warnings'].append(f'{name}: {exc}')
        return {'items': results, 'source': name, 'vector_stats': stats}
    if operation == 'predict_batch':
        active = load_model(path)
        images = request.get('images')
        if not isinstance(images, list) or not images or len(images) > 16 or any(not isinstance(p, str) for p in images):
            raise ValueError('Select between 1 and 16 images')
        results = [{'image_path': image, 'predictions': {}, 'warnings': []} for image in images]
        if not active.get('source_ids'):
            for result in results:
                result['warnings'].append('Older model has no extractor IDs; cached vectors assume the current configured extractors.')
        entries, indexes = [], []
        for index, image in enumerate(images):
            try:
                digest = learning_pool.image_digest(image)
                entries.append({'path': image, 'digest': digest}); indexes.append(index)
            except (OSError, ValueError) as exc:
                results[index]['warnings'].append(f'Image unavailable or changed: {exc}')
        vector_stats = {}
        for name in dict.fromkeys([*sources, *active['sources']]):
            if not entries: break
            try:
                if name not in sources: raise ValueError(f'Unsupported model source: {name}')
                source = sources[name]
                if name == 'dino' and source.model_id is None: source.model_id = 'dinov3_vitl16_local'
                recorded = active.get('source_ids', {}).get(name)
                if recorded and recorded != source.model_id:
                    raise ValueError(f'Model expects {recorded}, but configured extractor is {source.model_id}')
                # Cache keys include both content hash and extractor identity.
                _, initially_ok, _ = core.load_pooled_vectors(entries, source, lambda _: None)
                source_stats = {'cached': int(initially_ok.sum()), 'added': 0}
                vector_stats[name] = source_stats
                if name not in active['sources']:
                    continue  # predictions only; vectors were prepared separately
                features, ok, _ = core.load_pooled_vectors(entries, source, lambda _: None)
                for i, entry in enumerate(entries):
                    result = results[indexes[i]]
                    if features is None or not ok[i]:
                        result['warnings'].append(f'{name}: no usable vector for this image')
                        continue
                    try:
                        probabilities = active['heads'][name].predict_proba(features[i].reshape(1, -1))[0]
                        if len(probabilities) != len(active['vocab']) or not core.np.isfinite(probabilities).all():
                            raise ValueError('model returned invalid scores')
                        order = core.np.argsort(-probabilities)[:len(active['vocab'])]
                        result['predictions'][name] = [(str(active['vocab'][j]), float(probabilities[j])) for j in order]
                    except Exception as exc:
                        if core.is_memory_error(exc): raise
                        result['warnings'].append(f'{name}: {exc}')
            except Exception as exc:
                if core.is_memory_error(exc): raise
                for index in indexes: results[index]['warnings'].append(f'{name}: {exc}')
        for i, entry in enumerate(entries):
            try:
                if learning_pool.image_digest(entry['path']) != entry['digest']:
                    raise ValueError('Image changed during prediction')
            except (OSError, ValueError) as exc:
                results[indexes[i]]['predictions'] = {}
                results[indexes[i]]['warnings'].append(f'Image unavailable or changed: {exc}')
        return {'items': results, 'sources': active['sources'], 'model_version': list(model_key), 'vector_stats': vector_stats}
    if operation == 'import_legacy':
        folder = request.get('folder')
        if not isinstance(folder, str) or not os.path.isdir(folder):
            raise ValueError('Load the original image folder before importing legacy caches')
        # The old arrays contain no content hashes or folder identity. This
        # operation is only enabled by an explicit user confirmation in the UI.
        if request.get('confirmed') is not True:
            raise ValueError('Confirm the caches belong to this exact, unchanged folder')
        sources['dino'].model_id = 'dinov3_vitl16_local'
        messages = []
        count = core.import_legacy_caches(folder, list(sources.values()), messages.append)
        return {'messages': messages, 'imported': count, **learning_pool.stats()}
    if operation == 'generate_vectors':
        folder = request.get('folder')
        if not isinstance(folder, str) or not os.path.isdir(folder):
            raise ValueError('Load an image folder before generating vectors')
        report_progress(3, 'Checking images in the loaded folder')
        entries = learning_pool.scan_images(folder, progress=lambda done, total: report_progress(3 + 2 * done / total, f'Checking images: {done}/{total}'))
        if not entries: raise ValueError('No supported images found in the loaded folder')
        messages, results = [], {}
        def log(value): messages.append(str(value))
        for index, name in enumerate(('pose', 'dino', 'siglip')):
            start, span = 5 + 90 * index / 3, 90 / 3
            report_progress(start, f'Loading {name.upper()} extractor')
            try:
                require_sources((name,))
                source = sources[name]
                source.load(log)
                summary = {}
                def feature_progress(done, total, start=start, span=span, name=name):
                    fraction = done / total if total else 1
                    report_progress(start + span * (0.15 + 0.85 * fraction), f'{name.upper()} vectors: {done}/{total} new images processed')
                def cache_check(done, total, start=start, span=span, name=name):
                    report_progress(start + span * 0.15 * done / total, f'Checking {name.upper()} cache: {done}/{total} images')
                core.extract_pooled(entries, source, log, stats=summary, progress=feature_progress, cache_progress=cache_check)
                results[name] = summary
            except Exception as exc:
                results[name] = {'error': str(exc)}
                log(f'  [{name}] failed: {exc}')
        report_progress(98, 'Finalizing vector results')
        return {'folder': os.path.abspath(folder), 'images': len(entries),
                'results': results, 'messages': messages[-100:], **learning_pool.stats()}
    if operation == 'train':
        if os.path.normcase(os.path.abspath(path)) != os.path.normcase(str(learning_pool.database_model())):
            raise ValueError(f'Retraining uses the central model: {learning_pool.database_model()}')
        minimum = request.get('min_count', 3)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or not 2 <= minimum <= 100:
            raise ValueError('Minimum examples must be between 2 and 100')
        entries = learning_pool.examples()
        if not entries: raise ValueError('The learning pool is empty. Load an image folder with non-empty same-named .txt captions beside the images; they do not belong in the model folder.')
        report_progress(3, 'Checking pooled images')
        entries, skipped = learning_pool.training_entries(entries, progress=lambda done, total: report_progress(3 + 3 * done / total, f'Checking pooled images: {done}/{total}'))
        skip_warning = learning_pool.describe_skipped(skipped)
        skipped_examples = [f'{reason}: {path}' for reason, paths in skipped.items() for path in paths[:3]][:8]
        failure_details = skip_warning + (' Examples: ' + '; '.join(skipped_examples) if skipped_examples else '')
        if not entries:
            raise ValueError('No available, unchanged pooled images with non-empty .txt captions to train on. '
                             + failure_details + ' The previous model was not changed.')
        # Training is CPU-only on saved feature vectors: do not load or run
        # the heavyweight extractors. The production worker exclusively uses
        # the local DINOv3 checkpoint, whose cache ID is fixed by DinoSource.
        if sources['dino'].model_id is None:
            sources['dino'].model_id = 'dinov3_vitl16_local'
        messages = []
        def log(value): messages.append(str(value))
        report_progress(8, 'Preparing saved vectors for CPU training')
        try:
            trained = core.train(str(learning_pool.database_dir()), minimum, list(sources.values()), log, pooled_entries=entries, progress=report_progress)
        except Exception as exc:
            if skip_warning: raise RuntimeError(f'{exc} {failure_details}') from exc
            raise
        if trained is None:
            raise RuntimeError('Training did not produce a model. ' + ' | '.join(messages[-8:]) + (' ' + failure_details if skip_warning else ''))
        if skip_warning:
            messages.append(skip_warning)
            for reason, paths in skipped.items():
                messages.extend(f'Skipped ({reason}): {path}' for path in paths[:20])
                if len(paths) > 20: messages.append(f'... and {len(paths) - 20} more ({reason})')
        model, model_key = None, None
        warnings = list(trained.get('training_warnings', []))
        if skip_warning: warnings.insert(0, skip_warning + ' See Training log for example paths.')
        return {'messages': messages[-100:], 'sources': trained['sources'], 'warnings': warnings,
                'trained_examples': len(entries), 'skipped_examples': sum(map(len, skipped.values())), **learning_pool.stats()}
    raise ValueError('Invalid suggester operation')


for line in sys.stdin:
    try:
        request = json.loads(line)
        result = run(request)
        log_reply({'ok': True, 'result': result})
    except Exception as exc:
        print(traceback.format_exc(), file=sys.stderr, flush=True)
        log_reply({'ok': False, 'error': str(exc) or type(exc).__name__})
