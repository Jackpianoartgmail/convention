"""Local InsightFace identity matching and a persistent cross-dataset registry.

Face embeddings remain on this machine in a SQLite database; images and
embeddings are never uploaded. InsightFace is an optional runtime dependency.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import math
import os
import sys
import sqlite3
import subprocess
import threading
import uuid
from pathlib import Path

DEFAULT_THRESHOLD = 0.45


class IdentityRegistry:
    def __init__(self, path=None, threshold=DEFAULT_THRESHOLD):
        self.path = Path(path) if path else Path(__file__).resolve().parent / ".convention_identities.sqlite3"
        self.threshold = float(threshold)
        self.lock = threading.RLock()
        self._init_db()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    @staticmethod
    def _set_active_images(db, image_names):
        db.execute("CREATE TEMP TABLE IF NOT EXISTS active_identity_images (name TEXT PRIMARY KEY)")
        db.execute("DELETE FROM active_identity_images")
        db.executemany("INSERT OR IGNORE INTO active_identity_images(name) VALUES (?)",
                       ((name,) for name in image_names if isinstance(name, str)))

    def _init_db(self):
        with self.lock, self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS identities (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    race_category TEXT,
                    name_status TEXT NOT NULL DEFAULT 'unassigned',
                    name_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS faces (
                    face_key TEXT PRIMARY KEY,
                    identity_id TEXT NOT NULL REFERENCES identities(id),
                    image_hash TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    image_name TEXT NOT NULL,
                    face_index INTEGER NOT NULL,
                    embedding TEXT NOT NULL,
                    bbox TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS faces_identity ON faces(identity_id);
                CREATE INDEX IF NOT EXISTS faces_dataset ON faces(dataset);
                CREATE INDEX IF NOT EXISTS faces_image ON faces(dataset,image_name);
                CREATE TABLE IF NOT EXISTS photo_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dataset TEXT NOT NULL,
                    image_name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS photo_group_members (
                    group_id INTEGER NOT NULL REFERENCES photo_groups(id),
                    identity_id TEXT NOT NULL REFERENCES identities(id),
                    PRIMARY KEY (group_id, identity_id)
                );
                CREATE TABLE IF NOT EXISTS photo_sorting (
                    identity_id TEXT NOT NULL REFERENCES identities(id),
                    image_hash TEXT NOT NULL,
                    shoot INTEGER,
                    burst INTEGER,
                    PRIMARY KEY (identity_id, image_hash)
                );
                CREATE TABLE IF NOT EXISTS burst_known (
                    identity_id TEXT NOT NULL REFERENCES identities(id),
                    image_hash TEXT NOT NULL,
                    PRIMARY KEY (identity_id, image_hash)
                );
                CREATE TABLE IF NOT EXISTS burst_shoots (
                    identity_id TEXT PRIMARY KEY REFERENCES identities(id),
                    sequence INTEGER NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            columns = {row[1] for row in db.execute('PRAGMA table_info(faces)')}
            if 'bbox' not in columns:
                db.execute('ALTER TABLE faces ADD COLUMN bbox TEXT')
            # Burst shoots tagged before photos were remembered start from what they have now.
            db.execute("""INSERT OR IGNORE INTO burst_known SELECT b.identity_id,f.image_hash
                FROM burst_shoots b JOIN faces f ON f.identity_id=b.identity_id
                WHERE NOT EXISTS (SELECT 1 FROM burst_known k WHERE k.identity_id=b.identity_id)""")
            identity_columns = {row[1] for row in db.execute('PRAGMA table_info(identities)')}
            for column, declaration in (('race_category', 'TEXT'), ('name_status', "TEXT NOT NULL DEFAULT 'unassigned'"), ('name_error', "TEXT NOT NULL DEFAULT ''")):
                if column not in identity_columns:
                    db.execute(f'ALTER TABLE identities ADD COLUMN {column} {declaration}')

    @staticmethod
    def image_hash(path):
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _cosine(a, b):
        if len(a) != len(b) or not a:
            return -1.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)); nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na and nb else -1.0

    def assign_face(self, dataset, image_name, image_digest, face_index, embedding, bbox=None):
        """Persist a face embedding, matching it to the closest known identity."""
        vector = [float(x) for x in embedding]
        if not vector or any(not math.isfinite(x) for x in vector):
            raise ValueError("Invalid face embedding")
        face_key = hashlib.sha256(f"{Path(dataset).resolve()}\0{image_digest}\0{int(face_index)}".encode()).hexdigest()
        encoded = json.dumps(vector, separators=(",", ":"))
        encoded_bbox = json.dumps([float(x) for x in bbox], separators=(",", ":")) if isinstance(bbox, (list, tuple)) and len(bbox) == 4 else None
        with self.lock, self._connect() as db:
            known = db.execute("SELECT identity_id,embedding FROM faces").fetchall()
            best_id, best_score = None, -1.0
            for identity_id, raw in known:
                score = self._cosine(vector, json.loads(raw))
                if score > best_score:
                    best_id, best_score = identity_id, score
            if best_id is None or best_score < self.threshold:
                best_id = "identity-" + uuid.uuid4().hex[:10]
                db.execute("INSERT INTO identities(id) VALUES (?)", (best_id,))
            db.execute("""INSERT INTO faces(face_key,identity_id,image_hash,dataset,image_name,face_index,embedding,bbox)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(face_key) DO UPDATE SET
                identity_id=excluded.identity_id,image_hash=excluded.image_hash,dataset=excluded.dataset,
                image_name=excluded.image_name,face_index=excluded.face_index,embedding=excluded.embedding,
                bbox=excluded.bbox,updated_at=CURRENT_TIMESTAMP""",
                (face_key,best_id,image_digest,str(Path(dataset).resolve()),image_name,int(face_index),encoded,encoded_bbox))
            return {"id": best_id, "similarity": best_score if best_score >= self.threshold else None}

    def replace_image_faces(self, dataset, image_name, image_digest, embeddings):
        """Associate all detected faces in one image; return identity IDs in face order."""
        dataset = str(Path(dataset).resolve())
        results = []
        for n, face in enumerate(embeddings):
            vector = face.get('embedding') if isinstance(face, dict) else face
            bbox = face.get('bbox') if isinstance(face, dict) else None
            results.append(self.assign_face(dataset, image_name, image_digest, n, vector, bbox)["id"])
        # Remove face slots left over if a refreshed detection yields fewer faces.
        with self.lock, self._connect() as db:
            db.execute("DELETE FROM faces WHERE dataset=? AND image_name=? AND (image_hash<>? OR face_index>=?)",
                       (dataset, image_name, image_digest, len(embeddings)))
        return results

    def set_name(self, identity_id, name):
        if not isinstance(name, str):
            raise ValueError("Enter an identity name")
        name = name.strip()
        if len(name) > 100 or any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ValueError("Identity names must be a single line of at most 100 characters")
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT id,name FROM identities WHERE name<>'' AND id<>?", (identity_id,)).fetchall()
            if name and any(saved.casefold() == name.casefold() for _, saved in rows):
                raise ValueError("That name is already assigned to another identity")
            cur = db.execute("UPDATE identities SET name=?,name_status=CASE WHEN ?='' THEN 'unassigned' WHEN name_status='burst' THEN 'burst' ELSE 'manual' END,name_error='' WHERE id=?", (name,name,identity_id))
            if not cur.rowcount:
                raise ValueError("Identity not found")
        return name

    def mark_burst_shoot(self, identity_id):
        """Tag an identity as a burst shoot and assign its permanent sequence number."""
        if not isinstance(identity_id, str) or not identity_id:
            raise ValueError("Select a valid identity")
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM identities WHERE id=?", (identity_id,)).fetchone():
                raise ValueError("Identity not found")
            existing = db.execute("SELECT sequence FROM burst_shoots WHERE identity_id=?", (identity_id,)).fetchone()
            if existing:
                sequence = existing[0]
            else:
                sequence = db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM burst_shoots").fetchone()[0]
                while db.execute("SELECT 1 FROM identities WHERE id<>? AND lower(name)=lower(?)", (identity_id,f"Burst Shoot {sequence}")).fetchone():
                    sequence += 1
                db.execute("INSERT INTO burst_shoots(identity_id,sequence) VALUES(?,?)", (identity_id,sequence))
            name = f"Burst Shoot {sequence}"
            db.execute("UPDATE identities SET name=?,race_category=NULL,name_status='burst',name_error='' WHERE id=?", (name,identity_id))
            db.execute("""INSERT OR IGNORE INTO burst_known SELECT identity_id,image_hash
                FROM faces WHERE identity_id=?""", (identity_id,))
            return {"identity_id":identity_id,"sequence":sequence,"name":name}

    def assign_race_category(self, identity_id, category):
        if not isinstance(category, str) or not category.strip():
            raise ValueError("Choose a race category")
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT name_status FROM identities WHERE id=?", (identity_id,)).fetchone()
            if not row:
                raise ValueError("Identity not found")
            if row[0] == 'burst':
                raise ValueError("Burst shoots cannot also be assigned a race category")
            db.execute("UPDATE identities SET race_category=?,name_status=CASE WHEN name<>'' THEN name_status ELSE 'queued' END,name_error='' WHERE id=?",
                       (category, identity_id))

    def identity_naming(self, identity_id):
        with self.lock, self._connect() as db:
            row = db.execute("SELECT race_category,name_status,name_error,name FROM identities WHERE id=?", (identity_id,)).fetchone()
        if not row:
            raise ValueError("Identity not found")
        return {'race_category':row[0] or '', 'name_status':row[1], 'name_error':row[2] or '', 'name':row[3] or ''}

    def queue_generated_name(self, identity_id):
        with self.lock, self._connect() as db:
            db.execute("UPDATE identities SET name_status='queued',name_error='' WHERE id=? AND race_category IS NOT NULL AND name_status<>'burst' AND (name='' OR name_status IN ('queued','error'))", (identity_id,))
            return db.execute("SELECT race_category,name_status,name FROM identities WHERE id=?", (identity_id,)).fetchone()

    def set_name_generation_status(self, identity_id, status, error=''):
        with self.lock, self._connect() as db:
            db.execute("UPDATE identities SET name_status=?,name_error=? WHERE id=? AND name_status<>'burst'", (status,error[:500],identity_id))

    def commit_generated_name(self, identity_id, category, name):
        clean = ' '.join(name.split()) if isinstance(name, str) else ''
        if not clean or len(clean) > 100 or any(ord(c) < 32 or ord(c) == 127 for c in clean):
            raise ValueError("Generator returned an invalid name")
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT race_category,name_status,name FROM identities WHERE id=?", (identity_id,)).fetchone()
            if not row or row[0] != category or row[1] == 'burst':
                return 'stale'
            if row[2]:
                return 'already_named'
            existing = db.execute("SELECT id,name FROM identities WHERE name<>'' AND id<>?", (identity_id,)).fetchall()
            folded = clean.casefold()
            if any(saved.casefold() == folded for _, saved in existing):
                return 'duplicate'
            db.execute("UPDATE identities SET name=?,name_status='named',name_error='' WHERE id=?", (clean,identity_id))
            return 'saved'

    def identity_name_jobs(self, identity_ids):
        ids=list(dict.fromkeys(identity_ids))
        if not ids:return {}
        rows=[]
        with self.lock, self._connect() as db:
            for start in range(0,len(ids),500):
                chunk=ids[start:start+500]
                marks=','.join('?' for _ in chunk)
                rows.extend(db.execute(f"SELECT id,race_category,name_status,name_error,name FROM identities WHERE id IN ({marks})",chunk).fetchall())
        return {i:{'race_category':race or '', 'name_status':status, 'name_error':error or '', 'name':name or ''}
                for i,race,status,error,name in rows}

    def image_identities(self, dataset, image_name):
        dataset = str(Path(dataset).resolve())
        with self.lock, self._connect() as db:
            rows = db.execute("""SELECT i.id,i.name,f.face_index,f.bbox FROM faces f JOIN identities i ON i.id=f.identity_id
                WHERE f.dataset=? AND f.image_name=? ORDER BY f.face_index""", (dataset,image_name)).fetchall()
        return [{"id":i,"name":n or i,"face_index":idx,"bbox":json.loads(box) if box else None}
                for i,n,idx,box in rows]

    def gallery(self, dataset, image_names):
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return []
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            totals = dict(db.execute("SELECT identity_id,COUNT(DISTINCT image_hash) FROM faces GROUP BY identity_id"))
            rows = db.execute("""SELECT f.identity_id,i.name,i.race_category,i.name_status,i.name_error,f.image_name,f.face_index,f.bbox,c.image_count
                FROM faces f JOIN active_identity_images a ON a.name=f.image_name
                JOIN identities i ON i.id=f.identity_id
                JOIN (SELECT f2.identity_id,COUNT(DISTINCT f2.image_name) AS image_count FROM faces f2
                      JOIN active_identity_images a2 ON a2.name=f2.image_name
                      WHERE f2.dataset=? GROUP BY f2.identity_id) c ON c.identity_id=f.identity_id
                WHERE f.dataset=?
                ORDER BY f.identity_id,f.image_name,f.face_index""", (dataset,dataset)).fetchall()
        seen, result = set(), []
        for identity_id, name, race_category, name_status, name_error, image_name, face_index, bbox, image_count in rows:
            if identity_id in seen:
                continue
            seen.add(identity_id)
            result.append({'id':identity_id,'name':name or '', 'display':name or identity_id,
                           'image':image_name,'face_index':face_index,'race_category':race_category or '',
                           'name_status':name_status,'name_error':name_error or '',
                           'bbox':json.loads(bbox) if bbox else None,'image_count':image_count,
                           'recurring':totals[identity_id] >= 2,'total_count':totals[identity_id]})
        return result

    def occurrences(self, dataset, identity_id, image_names):
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return []
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT f.image_name,f.face_index,f.bbox,f.image_hash FROM faces f
                JOIN active_identity_images a ON a.name=f.image_name
                WHERE f.dataset=? AND f.identity_id=? ORDER BY f.image_name,f.face_index""", (dataset,identity_id)).fetchall()
        return [{'image':image_name,'face_index':index,'bbox':json.loads(box) if box else None,'hash':image_hash}
                for image_name,index,box,image_hash in rows]

    def names(self, identity_ids):
        ids = list(dict.fromkeys(i for i in identity_ids if isinstance(i, str)))
        if not ids:
            return {}
        rows=[]
        with self.lock, self._connect() as db:
            for start in range(0,len(ids),500):
                chunk=ids[start:start+500]
                marks=','.join('?' for _ in chunk)
                rows.extend(db.execute(f"SELECT id,name FROM identities WHERE id IN ({marks})",chunk).fetchall())
        return {identity_id: name for identity_id, name in rows}

    def recurring_ids(self, dataset, image_names):
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return set()
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT f.identity_id,COUNT(DISTINCT f.image_name) FROM faces f
                JOIN active_identity_images a ON a.name=f.image_name
                WHERE f.dataset=? GROUP BY f.identity_id HAVING COUNT(DISTINCT f.image_name)>=2""", (dataset,)).fetchall()
        return {identity_id for identity_id, _ in rows}

    def dataset_links(self, dataset, image_names):
        """Return {image name: identity IDs in face order} from stored faces."""
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return {}
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT f.image_name,f.identity_id FROM faces f
                JOIN active_identity_images a ON a.name=f.image_name
                WHERE f.dataset=? ORDER BY f.image_name,f.face_index""", (dataset,)).fetchall()
        links = {}
        for image_name, identity_id in rows:
            links.setdefault(image_name, []).append(identity_id)
        return links

    def dataset_faces(self, dataset, image_names):
        """Return every stored face in these images, ordered by image and face."""
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return []
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT f.identity_id,f.image_name,f.face_index,f.bbox FROM faces f
                JOIN active_identity_images a ON a.name=f.image_name
                WHERE f.dataset=? ORDER BY f.image_name,f.face_index""", (dataset,)).fetchall()
        return [{'identity_id':i,'image':n,'face_index':x,'bbox':json.loads(b) if b else None}
                for i,n,x,b in rows]

    def groups(self, dataset):
        """Return saved group photos: [{'id', 'image', 'members'}], oldest first."""
        dataset = str(Path(dataset).resolve())
        with self.lock, self._connect() as db:
            rows = db.execute("""SELECT g.id,g.image_name,m.identity_id FROM photo_groups g
                JOIN photo_group_members m ON m.group_id=g.id
                WHERE g.dataset=? ORDER BY g.id,m.identity_id""", (dataset,)).fetchall()
        groups = {}
        for group_id, image_name, identity_id in rows:
            groups.setdefault(group_id, {'id':group_id,'image':image_name,'members':[]})['members'].append(identity_id)
        return list(groups.values())

    def add_group(self, dataset, image_name, identity_ids):
        """Save a group photo, joining a group that already has two of its people."""
        dataset = str(Path(dataset).resolve())
        members = set(identity_ids)
        existing = next((g for g in self.groups(dataset)
                         if g['image'] == image_name or len(members & set(g['members'])) >= 2), None)
        with self.lock, self._connect() as db:
            group_id = existing['id'] if existing else db.execute(
                "INSERT INTO photo_groups(dataset,image_name) VALUES(?,?)", (dataset,image_name)).lastrowid
            db.executemany("INSERT OR IGNORE INTO photo_group_members(group_id,identity_id) VALUES(?,?)",
                           ((group_id, i) for i in members))
        return group_id

    def remove_group(self, dataset, group_id):
        dataset = str(Path(dataset).resolve())
        with self.lock, self._connect() as db:
            if not db.execute("DELETE FROM photo_groups WHERE id=? AND dataset=?", (group_id,dataset)).rowcount:
                raise ValueError("Group not found")
            db.execute("DELETE FROM photo_group_members WHERE group_id=?", (group_id,))

    def burst_reviews(self, dataset, image_names):
        """Burst shoots in this dataset that have since matched photos they did not have."""
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return []
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT b.identity_id,i.name,COUNT(DISTINCT f.image_hash)
                FROM burst_shoots b JOIN identities i ON i.id=b.identity_id
                JOIN faces f ON f.identity_id=b.identity_id
                LEFT JOIN burst_known k ON k.identity_id=f.identity_id AND k.image_hash=f.image_hash
                WHERE k.image_hash IS NULL AND b.identity_id IN
                    (SELECT f2.identity_id FROM faces f2
                     JOIN active_identity_images a ON a.name=f2.image_name WHERE f2.dataset=?)
                GROUP BY b.identity_id ORDER BY b.sequence""", (dataset,)).fetchall()
        return [{'identity_id':i,'name':n,'new_images':c} for i,n,c in rows]

    def resolve_burst_review(self, identity_id, promote):
        """Keep a burst shoot, or make it an identity with the old photos kept together."""
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM burst_shoots WHERE identity_id=?", (identity_id,)).fetchone():
                raise ValueError("That identity is not a burst shoot")
            if not promote:
                db.execute("""INSERT OR IGNORE INTO burst_known SELECT identity_id,image_hash
                    FROM faces WHERE identity_id=?""", (identity_id,))
                return
            number = db.execute("SELECT COALESCE(MAX(burst),0)+1 FROM photo_sorting WHERE identity_id=?",
                                (identity_id,)).fetchone()[0]
            db.execute("""INSERT OR IGNORE INTO photo_sorting(identity_id,image_hash,burst)
                SELECT identity_id,image_hash,? FROM burst_known WHERE identity_id=?""", (number,identity_id))
            db.execute("DELETE FROM burst_shoots WHERE identity_id=?", (identity_id,))
            db.execute("DELETE FROM burst_known WHERE identity_id=?", (identity_id,))
            db.execute("UPDATE identities SET name='',name_status='unassigned',name_error='' WHERE id=?",
                       (identity_id,))

    def sorting(self, identity_id):
        """Return {image hash: (same shoot number, burst shoot number)}."""
        with self.lock, self._connect() as db:
            rows = db.execute("SELECT image_hash,shoot,burst FROM photo_sorting WHERE identity_id=?",
                              (identity_id,)).fetchall()
        return {h: (shoot, burst) for h, shoot, burst in rows}

    def sort_images(self, identity_id, hashes, target, number=None):
        """File photos under a same shoot or a burst shoot. A burst sits inside one shoot."""
        hashes = list(dict.fromkeys(hashes))
        if not hashes:
            raise ValueError("Select at least one image")
        current = self.sorting(identity_id)
        shoots = {shoot for shoot, _ in current.values() if shoot}
        bursts = {burst for _, burst in current.values() if burst}
        values = {h: list(current.get(h, (None, None))) for h in hashes}
        if target in ('new_shoot', 'shoot'):
            if target == 'new_shoot':
                number = max(shoots, default=0) + 1
            elif number not in shoots:
                raise ValueError("Same shoot not found")
            # A burst moved whole stays a burst; part of one leaves it.
            whole = {b for b in bursts if all(h in values for h, (_, x) in current.items() if x == b)}
            for value in values.values():
                if value[0] != number and value[1] not in whole:
                    value[1] = None
                value[0] = number
        elif target == 'new_burst':
            parents = {shoot for shoot, _ in values.values() if shoot}
            if len(parents) > 1:
                raise ValueError("A burst shoot has to come from a single same shoot")
            number = max(bursts, default=0) + 1
            values = {h: [next(iter(parents), None), number] for h in values}
        elif target == 'burst':
            if number not in bursts:
                raise ValueError("Burst shoot not found")
            parent = next(shoot for shoot, burst in current.values() if burst == number)
            values = {h: [parent, number] for h in values}
        elif target == 'none':
            values = {h: [None, None] for h in values}
        else:
            raise ValueError("Unknown sorting choice")
        with self.lock, self._connect() as db:
            for image_hash, (shoot, burst) in values.items():
                db.execute("DELETE FROM photo_sorting WHERE identity_id=? AND image_hash=?", (identity_id,image_hash))
                if shoot or burst:
                    db.execute("INSERT INTO photo_sorting VALUES(?,?,?,?)", (identity_id,image_hash,shoot,burst))

    def globally_recurring_ids(self):
        with self.lock, self._connect() as db:
            rows = db.execute("""SELECT identity_id,COUNT(DISTINCT image_hash) FROM faces
                GROUP BY identity_id HAVING COUNT(DISTINCT image_hash)>=2""").fetchall()
        return {identity_id for identity_id, _ in rows}

    def dataset_status(self, dataset, image_names):
        dataset = str(Path(dataset).resolve())
        names = list(image_names)
        if not names:
            return {"recurring": 0, "identities": 0}
        with self.lock, self._connect() as db:
            self._set_active_images(db, names)
            rows = db.execute("""SELECT t.identity_id,COUNT(DISTINCT t.image_hash) FROM faces t
                WHERE t.identity_id IN (SELECT f.identity_id FROM faces f
                    JOIN active_identity_images a ON a.name=f.image_name WHERE f.dataset=?)
                GROUP BY t.identity_id""", (dataset,)).fetchall()
        counts = [n for _,n in rows]
        return {"recurring": sum(n >= 2 for n in counts), "identities": len(counts)}

    def rename_active_datasets(self, identity_id, name):
        """Alias for callers; names are global and therefore update every dataset."""
        return self.set_name(identity_id, name)


class InsightFaceScanner:
    """Run InsightFace in the same dedicated venv as the app's suggester worker."""
    def __init__(self, model_name="buffalo_l", python=None, worker=None):
        self.model_name = model_name
        self.python = python
        self.worker = Path(worker) if worker else Path(__file__).resolve().with_name('identity_worker.py')
        self._process = None
        self._lock = threading.Lock()
        self._cancel_requested = threading.Event()

    def _python_path(self):
        if self.python:
            return self.python
        configured = os.environ.get('CAPTIONX_SUGGESTER_PYTHON')
        if configured:
            return configured
        try:
            import suggester_client
            return suggester_client.DEFAULT_PYTHON
        except Exception:
            return sys.executable

    def _read_reply(self):
        line = self._process.stdout.readline()
        if not line:
            code = self._process.poll()
            raise RuntimeError(f'InsightFace worker exited unexpectedly (code {code})')
        try:
            result = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RuntimeError('InsightFace worker returned invalid protocol data') from exc
        if not isinstance(result, dict):
            raise RuntimeError('InsightFace worker returned an invalid response')
        return result

    @property
    def cancel_requested(self):
        return self._cancel_requested.is_set()

    def cancel(self):
        """Interrupt an active inference request so server reboot can drain."""
        self._cancel_requested.set()
        process = self._process
        if process and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def _start(self):
        if self.cancel_requested:
            raise RuntimeError('Identity scan cancelled for application reboot')
        if self._process is not None and self._process.poll() is None:
            return
        python = self._python_path()
        if not Path(python).is_file():
            raise RuntimeError(f'Identity scanning Python not found: {python}. Set CAPTIONX_SUGGESTER_PYTHON to the app venv interpreter.')
        env = os.environ.copy()
        env['PYTHONUTF8'] = '1'
        env['CONVENTION_INSIGHTFACE_MODEL'] = self.model_name
        try:
            self._process = subprocess.Popen(
                [python, '-u', str(self.worker)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, encoding='utf-8', text=True, bufsize=1, env=env,
                cwd=str(self.worker.parent), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as exc:
            raise RuntimeError(f'Could not start InsightFace with the configured app venv: {exc}') from exc
        try:
            ready = self._read_reply()
            if ready.get('ready') is not True:
                raise RuntimeError(ready.get('error') or 'InsightFace failed to initialize')
        except Exception:
            self.close()
            raise

    def start(self):
        with self._lock:
            self._start()

    def embeddings(self, image_path):
        with self._lock:
            self._start()
            try:
                self._process.stdin.write(json.dumps({'image_path': str(image_path)}) + '\n')
                self._process.stdin.flush()
            except (OSError, BrokenPipeError) as exc:
                self.close()
                raise RuntimeError(f'Could not send image to InsightFace worker: {exc}') from exc
            reply = self._read_reply()
            if 'error' in reply:
                raise RuntimeError(reply['error'])
            vectors = reply.get('embeddings')
            if not isinstance(vectors, list):
                raise RuntimeError('InsightFace worker omitted face embeddings')
            return vectors

    def close(self):
        process, self._process = self._process, None
        if process and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=3)
        if process:
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()


REGISTRY = IdentityRegistry(os.environ.get("CONVENTION_IDENTITY_DB"))
SCANNER = InsightFaceScanner()
atexit.register(SCANNER.close)
