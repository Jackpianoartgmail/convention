"""Preview and safely repair image names that share a caption sidecar.

Unrecognised sidecars are never moved or interpreted. A small transaction
journal makes an interrupted filesystem/database/workspace update recoverable.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import learning_pool

JOURNAL = '.convention-rename-journal.json'
WORKSPACE = '.pose_workspace.json'


def _db():
    path = learning_pool.database_dir() / learning_pool.POOL_FILENAME
    if not path.is_file():
        return None
    return learning_pool.connect(create=False)


def _db_rows(conn, folder):
    if conn is None:
        return {}
    result = {}
    for path, digest, caption in conn.execute('SELECT path,digest,caption FROM examples'):
        if Path(path).parent == folder:
            result[Path(path).name] = (digest, caption)
    return result


def _name(value):
    return isinstance(value, str) and value not in ('', '.', '..') and Path(value).name == value and not any(c in value for c in ('/', '\\', '\x00'))


def _remap(data, changes):
    return {changes.get(name, name): value for name, value in data.items()}


def plan(folder, images):
    folder = Path(folder)
    if (folder / JOURNAL).exists():
        raise ValueError('A previous duplicate-name repair needs recovery. Reload the folder before trying again.')
    entries = sorted(folder.iterdir(), key=lambda p: (p.name.casefold(), p.name))
    current = sorted(p.name for p in entries if p.is_file() and p.suffix.lower() in learning_pool.IMAGE_EXTS)
    if current != sorted(images):
        raise ValueError('Image files changed since this folder was loaded. Reload the folder and try again.')
    conn = _db()
    try:
        rows = _db_rows(conn, folder)
    finally:
        if conn is not None: conn.close()
    occupied_stems = {p.stem.casefold() for p in entries} | {Path(n).stem.casefold() for n in rows}
    occupied_names = {p.name.casefold() for p in entries} | {n.casefold() for n in rows}
    by_stem = {}
    for name in images:
        by_stem.setdefault(Path(name).stem.casefold(), []).append(name)
    image_names = set(images)
    groups, renames, blocked = [], [], []
    stamps = {}
    for stem, names in sorted(by_stem.items()):
        if len(names) < 2: continue
        # Keep a non-WebP where possible; every choice remains visible in preview.
        names = sorted(names, key=lambda n: (Path(n).suffix.lower() == '.webp', n.casefold(), n))
        related = [p for p in entries if p.name not in image_names and p.name.casefold().startswith(stem + '.')]
        captions = [p.name for p in related if p.suffix.lower() == '.txt' and p.stem.casefold() == stem and p.is_file() and not p.is_symlink()]
        other = [p.name for p in related if p.name not in captions]
        reasons = []
        if other: reasons.append('Other potentially associated files: ' + ', '.join(other))
        if any((folder / n).is_symlink() for n in names): reasons.append('Symbolic-link images need manual review')
        group = {'images': names, 'keep': names[0], 'captions': captions, 'reasons': reasons, 'renames': []}
        for name in names:
            st = (folder / name).stat()
            stamps[name] = [st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev]
        if reasons:
            blocked.append(group)
        else:
            for name in names[1:]:
                source = Path(name); number = 2
                while True:
                    new_stem = f'{source.stem}__{number}'
                    target = new_stem + source.suffix
                    if new_stem.casefold() not in occupied_stems and target.casefold() not in occupied_names:
                        break
                    number += 1
                occupied_stems.add(new_stem.casefold()); occupied_names.add(target.casefold())
                change = {'old': name, 'new': target}
                group['renames'].append(change); renames.append(change)
            groups.append(group)
    payload = {'folder': str(folder), 'groups': groups, 'blocked': blocked, 'renames': renames,
               'stamps': stamps, 'pooled': {n: list(rows[n]) for n in sorted(rows) if n in images},
               'db_present': conn is not None}
    payload['token'] = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return payload


def _atomic_write(path, text):
    path = Path(path); tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('x', encoding='utf-8') as file:
            file.write(text); file.flush(); os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()



def _use_windows_rename():
    return os.name == 'nt'


def _rename_no_replace(source, destination):
    # Windows os.rename uses a no-replace move, including on filesystems such
    # as exFAT which do not support hard links. POSIX rename may replace an
    # existing file, so retain the exclusive link-and-unlink approach there.
    if _use_windows_rename():
        os.rename(source, destination)
    else:
        os.link(source, destination)
        try:
            source.unlink()
        except Exception:
            destination.unlink()
            raise


def _publish_json(path, value):
    """Publish a complete JSON file exclusively; never replace a file."""
    path = Path(path); tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('x', encoding='utf-8') as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.flush(); os.fsync(file.fileno())
        _rename_no_replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()


def _move_no_replace(source, destination):
    if source.is_symlink() or not source.is_file():
        raise ValueError(f'Image is missing or is a symbolic link: {source.name}')
    _rename_no_replace(source, destination)


def _valid_journal(journal):
    if not isinstance(journal, dict) or journal.get('version') != 1: return False
    old, new, changes = journal.get('old_data'), journal.get('new_data'), journal.get('changes')
    if not isinstance(old, dict) or not isinstance(new, dict) or not isinstance(changes, list) or not changes: return False
    mapping = {}
    for item in changes:
        if not isinstance(item, dict): return False
        source, target, digest = item.get('old'), item.get('new'), item.get('digest')
        if not _name(source) or not _name(target) or source == target or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest): return False
        if Path(source).suffix.lower() not in learning_pool.IMAGE_EXTS or Path(source).suffix != Path(target).suffix: return False
        if source in mapping or target in old or target in mapping.values(): return False
        if item.get('pooled') is not None and (not isinstance(item['pooled'], list) or len(item['pooled']) != 2 or not all(isinstance(x, str) for x in item['pooled'])): return False
        mapping[source] = target
    audit = journal.get('audit_name')
    return (all(name in old for name in mapping) and _remap(old, mapping) == new
            and isinstance(journal.get('db_present'), bool) and isinstance(journal.get('db_path'), str)
            and isinstance(audit, str) and re.fullmatch(r'rename-[0-9a-f]{32}\.json', audit) is not None)



def _audit_data(journal):
    return {'version': 1, 'renames': [{'old': item['old'], 'new': item['new']} for item in journal['changes']],
            'note': 'Workspace snapshots from before this rename use the old filenames.'}


def _validate_recovery(folder, journal, conn):
    workspace = folder / WORKSPACE
    try: current = json.loads(workspace.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as exc: raise ValueError('Workspace changed or is unreadable during rename recovery') from exc
    if current != journal['old_data'] and current != journal['new_data']:
        raise ValueError('Workspace changed during rename recovery; preserve the journal and contact support')
    rows = _db_rows(conn, folder)
    for item in journal['changes']:
        source, target = folder / item['old'], folder / item['new']
        for path in (source, target):
            if path.is_symlink(): raise ValueError(f'Unexpected symbolic link during rename recovery: {path.name}')
            if path.exists() and not path.is_file(): raise ValueError(f'Unexpected non-file during rename recovery: {path.name}')
        old_exists, new_exists = source.is_file(), target.is_file()
        if not old_exists and not new_exists: raise ValueError(f'Image missing during rename recovery: {item["old"]}')
        if old_exists and new_exists and not os.path.samefile(source, target):
            raise ValueError(f'Both image names exist but refer to different files: {item["old"]}, {item["new"]}')
        existing = source if old_exists else target
        if learning_pool.image_digest(existing) != item['digest']:
            raise ValueError(f'Image changed during rename recovery: {existing.name}')
        expected = tuple(item['pooled']) if item['pooled'] is not None else None
        a, b = rows.get(item['old']), rows.get(item['new'])
        if expected is None:
            if a is not None or b is not None: raise ValueError('Learning database changed during rename recovery')
        elif (a, b) not in ((expected, None), (None, expected)):
            raise ValueError('Learning database changed during rename recovery')


def recover(folder):
    """Roll back a recorded interrupted rename, refusing unexpected changes."""
    folder = Path(folder); journal_path = folder / JOURNAL
    if not journal_path.exists(): return False
    try:
        journal = json.loads(journal_path.read_text(encoding='utf-8'))
        if not _valid_journal(journal): raise ValueError('Invalid rename journal')
        db_path = str(learning_pool.database_dir() / learning_pool.POOL_FILENAME)
        if journal['db_path'] != db_path or journal['db_present'] != Path(db_path).is_file():
            raise ValueError('The learning database location or availability changed')
        audit = folder / '.convention_backups' / journal['audit_name']
        if audit.is_symlink() or (audit.exists() and (not audit.is_file() or json.loads(audit.read_text(encoding='utf-8')) != _audit_data(journal))):
            raise ValueError('Unexpected rename audit file; preserve it for review')
        conn = _db()
        try:
            if conn is not None: conn.execute('BEGIN IMMEDIATE')
            _validate_recovery(folder, journal, conn)
            for item in reversed(journal['changes']):
                source, target = folder / item['old'], folder / item['new']
                if target.is_file():
                    if not source.exists(): _move_no_replace(target, source)
                    else: target.unlink()  # preflight verified both are the same inode
                if conn is not None and item['pooled'] is not None:
                    conn.execute('UPDATE examples SET path=? WHERE path=?', (str(source), str(target)))
            _atomic_write(folder / WORKSPACE, json.dumps(journal['old_data'], indent=2))
            if conn is not None: conn.commit()
            if audit.exists(): audit.unlink()
            journal_path.unlink()
            return True
        finally:
            if conn is not None: conn.close()
    except Exception as exc:
        raise ValueError(f'Cannot safely recover interrupted duplicate-name repair in {folder}. '
                         f'No files were intentionally overwritten; preserve {journal_path.name} and workspace backups. {exc}') from exc


def execute(folder, preview, old_data, new_data, save_workspace):
    """Rename only previewed images; preserve bytes and remap pooled paths.

    `save_workspace` must save the already-remapped in-memory workspace using
    its existing backup/atomic-write logic. Any failure rolls back the batch.
    """
    folder = Path(folder); conn = _db(); journal_path = folder / JOURNAL
    journal_written = False
    try:
        if conn is not None: conn.execute('BEGIN IMMEDIATE')
        rows = _db_rows(conn, folder)
        if (conn is not None) != preview['db_present'] or {n: list(rows[n]) for n in sorted(rows) if n in old_data} != preview['pooled']:
            raise ValueError('The learning database changed since the preview. Review the names again.')
        disk_data = json.loads((folder / WORKSPACE).read_text(encoding='utf-8'))
        if disk_data != old_data:
            raise ValueError('The workspace changed since it was loaded. Reload the folder before renaming.')
        entries_before = sorted(p.name for p in folder.iterdir())
        changes = []
        for item in preview['renames']:
            old, new = item['old'], item['new']
            source, target = folder / old, folder / new
            if os.path.lexists(target) or any(name.casefold() == new.casefold() for name in rows):
                raise ValueError(f'The new name is already in use: {new}')
            if source.is_symlink() or not source.is_file():
                raise ValueError(f'Image is missing or is a symbolic link: {old}')
            st = source.stat()
            if [st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev] != preview['stamps'][old]:
                raise ValueError(f'The image changed since the preview: {old}')
            digest = learning_pool.image_digest(source)
            st = source.stat()
            if [st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev] != preview['stamps'][old]:
                raise ValueError(f'The image changed while preparing the rename: {old}')
            pooled = rows.get(old)
            if pooled is not None and pooled[0] != digest:
                raise ValueError(f'The learning database has an outdated image: {old}. Restore or re-register it before renaming.')
            changes.append({'old': old, 'new': new, 'digest': digest, 'pooled': list(pooled) if pooled is not None else None})
        journal = {'version': 1, 'changes': changes, 'old_data': old_data, 'new_data': new_data,
                   'db_present': conn is not None, 'db_path': str(learning_pool.database_dir() / learning_pool.POOL_FILENAME),
                   'audit_name': 'rename-' + uuid.uuid4().hex + '.json'}
        if not _valid_journal(journal): raise ValueError('Invalid rename plan')
        if sorted(p.name for p in folder.iterdir()) != entries_before:
            raise ValueError('The folder changed while preparing the rename. Review the duplicate names again.')
        _publish_json(journal_path, journal)
        journal_written = True
        for item in changes:
            _move_no_replace(folder / item['old'], folder / item['new'])
            if conn is not None and item['pooled'] is not None:
                conn.execute('UPDATE examples SET path=? WHERE path=?', (str(folder / item['new']), str(folder / item['old'])))
        save_workspace()
        if conn is not None: conn.commit()
        audit_dir = folder / '.convention_backups'; audit_dir.mkdir(exist_ok=True)
        _publish_json(audit_dir / journal['audit_name'], _audit_data(journal))
        journal_path.unlink()
    except Exception as exc:
        if conn is not None:
            conn.rollback(); conn.close(); conn = None
        if journal_written:
            try: recover(folder)
            except Exception as recovery_error:
                raise ValueError(f'{exc}. Automatic rollback needs attention: {recovery_error}') from exc
        raise
    finally:
        if conn is not None: conn.close()
