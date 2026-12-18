"""Central, transactional registry of captioned images and cached features.

The user's original NPZ and joblib files are never modified by this module.
Vectors are stored by image-content hash, source and extractor version, so
same-named files in different folders cannot collide.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3

IMAGE_EXTS = {'.jpg', '.jpeg', '.jfif', '.png', '.webp', '.avif', '.bmp'}
POOL_FILENAME = 'captionx_learning.sqlite3'


def database_dir():
    default = (r'C:\Users\Jack\Desktop\ActiveProjects\CaptionX\CAPTION_X\CX2\DATABASE'
               if os.name == 'nt' else Path(__file__).resolve().parent / 'DATABASE')
    return Path(os.environ.get('CAPTIONX_DATABASE_DIR') or default).expanduser().resolve()


def database_model():
    return database_dir() / '_suggester.joblib'


def connect(create=True):
    directory = database_dir()
    if not directory.is_dir():
        if not create:
            return None
        directory.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(directory / POOL_FILENAME, timeout=30)
    try:
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            raise ValueError('The learning database uses an unsupported version; it was not changed')
        conn.execute('''CREATE TABLE IF NOT EXISTS examples (
            path TEXT PRIMARY KEY, digest TEXT NOT NULL, caption TEXT NOT NULL)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS vectors (
            digest TEXT NOT NULL, source TEXT NOT NULL, model_id TEXT NOT NULL,
            dimension INTEGER NOT NULL, data BLOB, valid INTEGER NOT NULL,
            PRIMARY KEY (digest, source, model_id))''')
        # Additive, disposable suggestion cache; never touches caption or vector rows.
        conn.execute('''CREATE TABLE IF NOT EXISTS suggestion_cache (
            cache_key TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS caption_revision (
            singleton INTEGER PRIMARY KEY CHECK (singleton=1), revision INTEGER NOT NULL)''')
        conn.execute('INSERT OR IGNORE INTO caption_revision(singleton,revision) VALUES(1,0)')
        conn.execute('''CREATE TRIGGER IF NOT EXISTS caption_revision_insert AFTER INSERT ON examples
            BEGIN UPDATE caption_revision SET revision=revision+1 WHERE singleton=1; END''')
        conn.execute('''CREATE TRIGGER IF NOT EXISTS caption_revision_update AFTER UPDATE ON examples
            WHEN OLD.digest != NEW.digest OR OLD.caption != NEW.caption OR OLD.path != NEW.path
            BEGIN UPDATE caption_revision SET revision=revision+1 WHERE singleton=1; END''')
        conn.execute('''CREATE TRIGGER IF NOT EXISTS caption_revision_delete AFTER DELETE ON examples
            BEGIN UPDATE caption_revision SET revision=revision+1 WHERE singleton=1; END''')
        conn.execute('PRAGMA user_version = 1')
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def image_digest(path):
    path = Path(path)
    before = path.stat()
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f'The image changed while it was being read: {path}')
    return digest.hexdigest()


def register_examples(examples, create=True, progress=None):
    """Snapshot approved captions and identities. Existing examples accumulate."""
    conn = connect(create=create)
    if conn is None:
        return None
    try:
        rows = []
        total = len(examples)
        for index, (image, caption) in enumerate(examples, 1):
            path = Path(image).expanduser().resolve(strict=True)
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
                raise ValueError(f'Not a supported image: {path}')
            if isinstance(caption, str) and caption.strip():
                rows.append((str(path), image_digest(path), caption))
            if progress and (index == total or index % max(1, total // 100) == 0):
                progress(index, total)
        with conn:
            conn.executemany('''INSERT INTO examples(path,digest,caption) VALUES(?,?,?)
                ON CONFLICT(path) DO UPDATE SET digest=excluded.digest, caption=excluded.caption''', rows)
        return len(rows)
    finally:
        conn.close()


def scan_images(folder, progress=None):
    """Snapshot all supported images, including those without captions."""
    folder = Path(folder).expanduser().resolve(strict=True)
    if not folder.is_dir():
        raise ValueError(f'Image folder not found: {folder}')
    result = []
    images = [image for image in sorted(folder.iterdir()) if image.is_file() and image.suffix.lower() in IMAGE_EXTS]
    for index, image in enumerate(images, 1):
        image = image.resolve(strict=True)
        result.append({'path': str(image), 'digest': image_digest(image)})
        if progress and (index == len(images) or index % max(1, len(images) // 100) == 0):
            progress(index, len(images))
    return result


def scan_captioned_folder(folder):
    folder = Path(folder).expanduser().resolve(strict=True)
    if not folder.is_dir():
        raise ValueError(f'Image folder not found: {folder}')
    entries = []
    for image in sorted(folder.iterdir()):
        if not image.is_file() or image.suffix.lower() not in IMAGE_EXTS:
            continue
        caption = image.with_suffix('.txt')
        if caption.is_file():
            entries.append((image, caption.read_text(encoding='utf-8', errors='ignore')))
    return entries


def register_folder(folder, progress=None):
    return register_examples(scan_captioned_folder(folder), progress=progress)


def examples():
    conn = connect()
    try:
        return [{'path': row[0], 'digest': row[1], 'caption': row[2]}
                for row in conn.execute('SELECT path,digest,caption FROM examples ORDER BY path')]
    finally:
        conn.close()


def validate_entries(entries, progress=None):
    """Refuse to train with stale image identities or missing originals."""
    for index, entry in enumerate(entries, 1):
        try:
            digest = image_digest(entry['path'])
        except OSError as exc:
            raise ValueError(f"Pooled image unavailable: {entry['path']}. Restore it before retraining.") from exc
        if digest != entry['digest']:
            raise ValueError(f"Pooled image changed: {entry['path']}. Add its folder again before retraining.")
        if progress and (index == len(entries) or index % max(1, len(entries) // 100) == 0):
            progress(index, len(entries))


def training_entries(entries, progress=None):
    """Select current captioned, unchanged examples without mutating the pool.

    Cached vectors remain content-addressed even for skipped entries. Reading
    current sidecars prevents removed or edited captions from silently teaching
    stale labels; registering a loaded folder still persists its snapshots.
    """
    selected = []
    skipped = {'image unavailable': [], 'caption missing or empty': [],
               'caption unreadable': [], 'image changed': []}
    total = len(entries)
    for index, entry in enumerate(entries, 1):
        image = Path(entry['path'])
        try:
            if not image.is_file():
                skipped['image unavailable'].append(str(image))
                continue
            caption_path = image.with_suffix('.txt')
            try:
                caption = caption_path.read_text(encoding='utf-8', errors='ignore')
            except FileNotFoundError:
                skipped['caption missing or empty'].append(str(image))
                continue
            except (OSError, UnicodeError):
                skipped['caption unreadable'].append(str(image))
                continue
            if not caption.strip():
                skipped['caption missing or empty'].append(str(image))
                continue
            try:
                digest = image_digest(image)
            except (OSError, ValueError):
                skipped['image unavailable'].append(str(image))
                continue
            if digest != entry['digest']:
                skipped['image changed'].append(str(image))
                continue
            selected.append({**entry, 'caption': caption})
        finally:
            if progress and (index == total or index % max(1, total // 100) == 0):
                progress(index, total)
    return selected, {reason: paths for reason, paths in skipped.items() if paths}


def describe_skipped(skipped):
    if not skipped: return ''
    count = sum(len(paths) for paths in skipped.values())
    details = ', '.join(f'{len(paths)} {reason}' for reason, paths in skipped.items())
    return (f'Skipped {count} pooled example(s): {details}. '
            'Records and vectors were kept. Restore missing files or regenerate vectors for changed images if needed.')


def vector_row(digest, source, model_id):
    conn = connect()
    try:
        return conn.execute('SELECT dimension,data,valid FROM vectors WHERE digest=? AND source=? AND model_id=?',
                            (digest, source, model_id)).fetchone()
    finally:
        conn.close()


def save_vectors(rows):
    conn = connect()
    try:
        with conn:
            before = conn.total_changes
            conn.executemany('''INSERT INTO vectors(digest,source,model_id,dimension,data,valid)
                VALUES(?,?,?,?,?,?) ON CONFLICT(digest,source,model_id) DO UPDATE SET
                dimension=excluded.dimension, data=excluded.data, valid=excluded.valid
                WHERE vectors.valid=0 AND excluded.valid=1''', rows)
            return conn.total_changes - before
    finally:
        conn.close()


def stats():
    conn = connect()
    try:
        return {'examples': conn.execute('SELECT COUNT(*) FROM examples').fetchone()[0],
                'vectors': conn.execute('SELECT COUNT(*) FROM vectors WHERE valid=1').fetchone()[0],
                'database': str(database_dir()), 'model': str(database_model())}
    finally:
        conn.close()


# Version this whenever the cached response schema or lexical algorithm changes.
SUGGESTION_CACHE_VERSION = 1

def suggestion_cache_key(kind, identity):
    raw = json.dumps([SUGGESTION_CACHE_VERSION, kind, identity], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def model_identity(path):
    if not isinstance(path, str) or not path.strip(): return None
    path = os.path.abspath(path.strip())
    try:
        stat = os.stat(path)
        if not os.path.isfile(path): return None
        return [path, str(stat.st_mtime_ns), stat.st_size]
    except OSError:
        return None


def caption_revision():
    conn=connect()
    try: return conn.execute('SELECT revision FROM caption_revision WHERE singleton=1').fetchone()[0]
    finally: conn.close()


def read_suggestion_cache(keys, kind):
    if not keys: return {}
    conn=connect(); result={}
    try:
        for key in dict.fromkeys(keys):
            row=conn.execute('SELECT payload FROM suggestion_cache WHERE cache_key=? AND kind=?', (key, kind)).fetchone()
            if not row or not isinstance(row[0],str) or len(row[0])>4_000_000: continue
            try:
                value=json.loads(row[0])
                if isinstance(value,dict): result[key]=value
            except (ValueError, TypeError): continue
        return result
    finally: conn.close()


def write_suggestion_cache(kind, values):
    rows=[]
    for key,value in values.items():
        raw=json.dumps(value,ensure_ascii=False,separators=(',', ':'),allow_nan=False)
        if len(raw)>4_000_000: raise ValueError('Suggestion data is too large to save')
        rows.append((key,kind,raw))
    if not rows: return 0
    conn=connect()
    try:
        with conn:
            conn.executemany('INSERT INTO suggestion_cache(cache_key,kind,payload) VALUES(?,?,?) '
                             'ON CONFLICT(cache_key) DO UPDATE SET kind=excluded.kind,payload=excluded.payload',rows)
        return len(rows)
    finally: conn.close()
