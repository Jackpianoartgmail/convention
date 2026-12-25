import argparse
from collections import OrderedDict
import copy
from datetime import datetime, timezone
import hashlib
import json
import mimetypes
import os
import re
import sys
import threading
import time
import uuid
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import trees
import color_coding
import limb_counts
import appearance
import identity
import app_update
import name_generator
import production
import group
import caption_schema
import suggestion_tiers
import pose_suggestions
import tag_suggestions
import suggester_client
import learning_pool
import duplicate_names
import node_library
import seated_leg_tiers
import lexical_correlation
import concise_labels
try:
    import extensions  # noqa: F401
except ImportError:
    pass

PORT = 8765
IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".avif", ".bmp"}


BACKUP_DIR_NAME = '.convention_backups'
BACKUP_RETAIN = 25
CLOTHING_PLACEHOLDER = re.compile(r'(?<![\w-])X(?![\w-])')
BODY_PART_PLACEHOLDER = re.compile(r'(?<![\w-])Y(?![\w-])')


def _valid_clothing_items(items):
    return (isinstance(items, list) and len(items) <= 50 and
            all(isinstance(v, str) and v.strip() == v and 0 < len(v) <= 80 and
                not any(ord(c) < 32 or ord(c) == 127 for c in v) for v in items) and
            len({v.casefold() for v in items}) == len(items))


def _valid_body_parts(items):
    return _valid_clothing_items(items)


def _workspace_valid(data):
    return (isinstance(data, dict) and all(isinstance(name, str) and isinstance(record, dict)
            and isinstance(record.get('state'), dict) for name, record in data.items()))


def _action_groups_valid(value):
    if not isinstance(value, dict) or any(stage not in ('pose_action', 'action_detail', 'singleton_action') for stage in value):
        return False
    for groups in value.values():
        if not isinstance(groups, list) or len(groups) > 102:
            return False
        ids, names, plates = set(), set(), set()
        for item in groups:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not re.fullmatch(r'action_group_[0-9a-f]{32}', item['id'])
                    or not isinstance(item.get('label'), str) or not item['label'].strip()
                    or len(item['label']) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in item['label'])
                    or not isinstance(item.get('color'), str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', item['color'])
                    or not isinstance(item.get('plates'), list) or len(item['plates']) > 1000
                    or any(not isinstance(p, str) or not p or len(p) > 100 for p in item['plates'])):
                return False
            name = item['label'].casefold()
            if item['id'] in ids or name in names or len(set(item['plates'])) != len(item['plates']) or plates.intersection(item['plates']):
                return False
            ids.add(item['id']); names.add(name); plates.update(item['plates'])
    return True


def _singleton_library_valid(items):
    if not isinstance(items, list) or len(items) > 200:
        return False
    ids, names = set(), set()
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                or not re.fullmatch(r'custom_[0-9a-f]{32}', item['id'])
                or any(not isinstance(item.get(k), str) or len(item[k]) > limit
                       or any(ord(c) < 32 or ord(c) == 127 for c in item[k])
                       for k, limit in (('label', 80), ('caption', 300), ('second_caption', 300)))
                or not item['label'].strip()
                or ('clothing_items' in item and not _valid_clothing_items(item['clothing_items']))
                or ('body_parts' in item and not _valid_body_parts(item['body_parts']))
                or ('silent_name' in item and not isinstance(item['silent_name'], bool))
                or (item.get('silent_name') and not item['caption'].strip())):
            return False
        if item['id'] in ids or item['label'].casefold() in names:
            return False
        ids.add(item['id']); names.add(item['label'].casefold())
    return True


def _modules_valid(data):
    return (isinstance(data, dict) and _singleton_library_valid(data.get('singleton_action', []))
            and ('action_groups' not in data or _action_groups_valid(data['action_groups']))
            and ('hidden_singleton_actions' not in data or isinstance(data['hidden_singleton_actions'], list)
                 and len(data['hidden_singleton_actions']) <= 1000
                 and all(isinstance(item, str) and 0 < len(item) <= 100 for item in data['hidden_singleton_actions'])
                 and len(set(data['hidden_singleton_actions'])) == len(data['hidden_singleton_actions']))
            and ('deleted_action_details' not in data or isinstance(data['deleted_action_details'], list)
                 and len(data['deleted_action_details']) <= 1000
                 and all(isinstance(item, str) and 0 < len(item) <= 100 for item in data['deleted_action_details'])
                 and len(set(data['deleted_action_details'])) == len(data['deleted_action_details']))
            and all(isinstance(data.get(stage, []), list)
            and all(isinstance(item, dict) and isinstance(item.get('id'), str)
                    and isinstance(item.get('label'), str) and isinstance(item.get('caption'), str)
                    and isinstance(item.get('pair_only'), bool)
                    and ('schemaVersion' not in item or (stage == 'action_detail' and item['schemaVersion'] == 2
                         and item.get('actorScope') in ('together', 'per_model') and isinstance(item.get('hasMultiplicity'), bool)
                         and all(isinstance(item.get(k), str) and len(item[k]) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in item[k]) for k in ('actionText1', 'actionText2'))
                         and (item.get('pose_module') or bool(item.get('actionText1', '').strip()) and (not item['hasMultiplicity'] or bool(item.get('actionText2', '').strip())))
                         and ('possessive' not in item or isinstance(item['possessive'], bool))
                         and all(k not in item or isinstance(item[k], str) and len(item[k]) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in item[k]) for k in ('pluralText1', 'pluralText2'))))
                    and ('pose_module' not in item or stage == 'action_detail' and isinstance(item['pose_module'], bool))
                    and ('pose_only' not in item or stage == 'action_detail' and isinstance(item['pose_only'], bool) and (not item['pose_only'] or item.get('pose_module')))
                    and ('pose_text' not in item or stage == 'action_detail' and isinstance(item['pose_text'], str) and len(item['pose_text']) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in item['pose_text']))
                    and (not item.get('pose_module') or bool(item.get('pose_text', '').strip()))
                    and ('number_forms' not in item or stage == 'action_detail' and isinstance(item['number_forms'], dict)
                         and set(item['number_forms']) == {'one', 'two'}
                         and all(isinstance(form, dict) and all(isinstance(form.get(k), str) and (form[k].strip() or item.get('schemaVersion') == 2 and item.get('pose_module') and k == 'caption') and len(form[k]) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in form[k]) for k in (('caption', 'singular', 'plural') if item.get('model_specific') else ('caption',))) for form in item['number_forms'].values()))
                    and ('parent_id' not in item or stage == 'action_detail' and isinstance(item['parent_id'], str) and bool(item['parent_id']) and len(item['parent_id']) <= 100)
                    and ('model_specific' not in item or isinstance(item['model_specific'], bool))
                    and (not item.get('model_specific') or stage == 'action_detail' and all(isinstance(item.get(k), str) and item[k].strip() and len(item[k]) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in item[k]) for k in ('singular', 'plural'))
                         and '{' not in item['singular'].replace('{possessive}', '') and '}' not in item['singular'].replace('{possessive}', '') and '{' not in item['plural'] and '}' not in item['plural'])
                    and ('counts' not in item or isinstance(item['counts'], list) and all(isinstance(n, int) and not isinstance(n, bool) and 2 <= n <= 12 for n in item['counts']))
                    and ('contexts' not in item or isinstance(item['contexts'], list) and all(c in ('standing', 'sitting', 'kneeling', 'reclining', 'mixed_level') for c in item['contexts']))
                    for item in data.get(stage, []))
            for stage in ('cohesion', 'macro_interaction', 'action_detail', 'pose_action')))


def _backup_paths(folder, kind):
    return sorted((Path(folder) / BACKUP_DIR_NAME).glob(kind + '-*.json'))


def _read_valid_json(path, validator, label, folder, kind):
    try:
        raw = path.read_text(encoding='utf-8')
        value = json.loads(raw)
        if not validator(value):
            raise ValueError('unexpected JSON structure')
        return raw, value
    except (OSError, UnicodeError, ValueError) as exc:
        location = Path(folder) / BACKUP_DIR_NAME
        raise ValueError(f'{label} is unreadable or invalid: {path}. It was not overwritten. '
                         f'Check backups in {location} ({kind}-*.json).') from exc


def _atomic_write(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()


def _snapshot_json(folder, kind, raw, validator):
    """Keep recent distinct valid snapshots in the dataset folder, never corrupt input."""
    try:
        value = json.loads(raw)
        if not validator(value):
            raise ValueError('Invalid backup content')
        existing = _backup_paths(folder, kind)
        if existing and existing[-1].read_text(encoding='utf-8') == raw:
            return
        directory = Path(folder) / BACKUP_DIR_NAME
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        path = directory / f'{kind}-{stamp}-{uuid.uuid4().hex[:8]}.json'
        _atomic_write(path, raw)
        for old in _backup_paths(folder, kind)[:-BACKUP_RETAIN]:
            old.unlink()
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f'Could not make a valid {kind} backup in {Path(folder) / BACKUP_DIR_NAME}. '
                         'Check the folder permissions and free space.') from exc


def _require_not_missing(path, folder, kind, label):
    if not Path(path).exists() and _backup_paths(folder, kind):
        raise ValueError(f'{label} is missing: {path}. It was not recreated. '
                         f'Restore a backup from {Path(folder) / BACKUP_DIR_NAME} ({kind}-*.json).')


class GrabPlateSettings:
    """One app-wide user-defined grabbing target, outside image workspaces."""
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def get(self) -> str:
        with self.lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                value = data.get("grab_target", "") if isinstance(data, dict) else ""
                return value if isinstance(value, str) else ""
            except (FileNotFoundError, json.JSONDecodeError, UnicodeError):
                return ""

    def set(self, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Enter what is being grabbed, for example: the hair.")
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("The grabbing target must be a single line of text.")
        value = value.strip().lstrip(",").strip()
        if not value or len(value) > 200:
            raise ValueError("Enter a grabbing target of 1–200 characters.")
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                tmp.write_text(json.dumps({"grab_target": value}, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
            finally:
                if tmp.exists():
                    tmp.unlink()
        return value


GRAB_PLATE_SETTINGS = GrabPlateSettings(Path(__file__).resolve().parent / ".convention_settings.json")


_ARM_SUPPORT_PREPOSITIONS = (
    "in front of ",
    "behind ",
    "against ",
    "atop ",
    "along ",
    "beside ",
    "across ",
    "around ",
    "between ",
    "inside ",
    "under ",
    "over ",
    "near ",
    "on ",
    "by ",
    "to ",
)


def _normalize_support_object_phrase(value: str) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Enter a single-line object phrase (for example: a kitchen island or the windowsill).")
    text = value.strip().lstrip(",").strip()
    if text.lower().startswith("against "):
        text = text[len("against "):].strip()
    if not text or len(text) > 200:
        raise ValueError("Enter an object phrase of 1–200 characters.")
    m = re.fullmatch(r"(a|an|the)\s+(\S(?:.*\S)?)", text, re.IGNORECASE)
    if not m:
        raise ValueError("Begin the object with a, an, or the (for example: a kitchen island or the windowsill).")
    return f"{m.group(1).lower()} {m.group(2)}"


def _normalize_support_arm_phrase(value: str) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Enter a single-line target phrase (for example: on a windowsill or against a balustrade).")
    text = value.strip().lstrip(",").strip()
    if not text or len(text) > 200:
        raise ValueError("Enter a target phrase of 1–200 characters.")
    low = text.lower()
    for prep in _ARM_SUPPORT_PREPOSITIONS:
        if low.startswith(prep):
            rest = text[len(prep):].strip()
            if not rest:
                break
            return prep + rest
    m = re.fullmatch(r"(a|an|the)\s+(\S(?:.*\S)?)", text, re.IGNORECASE)
    if m:
        return f"on {m.group(1).lower()} {m.group(2)}"
    raise ValueError(
        "Begin the target with on/against/atop/behind… or a/an/the (for example: on a windowsill, against a pillar, or a balustrade)."
    )


def _auto_support_plate_label(scope: str, phrase: str) -> str:
    s = phrase
    if scope == "object":
        s = re.sub(r"^(?:a|an|the)\s+", "", s, flags=re.IGNORECASE).strip()
    return (s[0].upper() + s[1:]) if s else phrase


class SupportPlateSettings:
    """Persistent cross-session custom support plates for Object and Arm support."""
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else None
        self.lock = threading.Lock()
        self._memory: dict[str, list[dict]] = {"object": [], "arm": []}

    def _normalize_data(self, raw) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {"object": [], "arm": []}
        if not isinstance(raw, dict):
            return out
        for scope in ("object", "arm"):
            items = raw.get(scope, [])
            if not isinstance(items, list):
                continue
            seen_ids = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                pid = item.get("id")
                label = item.get("label")
                phrase = item.get("phrase")
                if not isinstance(pid, str) or not pid.startswith("custom_support_") or pid in seen_ids:
                    continue
                if not isinstance(phrase, str) or not phrase.strip():
                    continue
                try:
                    norm_phrase = (
                        _normalize_support_object_phrase(phrase)
                        if scope == "object"
                        else _normalize_support_arm_phrase(phrase)
                    )
                except ValueError:
                    continue
                norm_label = (
                    label.strip()
                    if isinstance(label, str) and label.strip() and len(label.strip()) <= 80
                    else _auto_support_plate_label(scope, norm_phrase)
                )
                seen_ids.add(pid)
                out[scope].append({"id": pid, "label": norm_label, "phrase": norm_phrase})
        return out

    def _read_unlocked(self) -> dict[str, list[dict]]:
        if self.path is None:
            return copy.deepcopy(self._memory)
        try:
            return self._normalize_data(json.loads(self.path.read_text(encoding="utf-8")))
        except (FileNotFoundError, json.JSONDecodeError, UnicodeError, OSError):
            return {"object": [], "arm": []}

    def _write_unlocked(self, data: dict[str, list[dict]]) -> None:
        cleaned = self._normalize_data(data)
        if self.path is None:
            self._memory = copy.deepcopy(cleaned)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            if tmp.exists():
                tmp.unlink()

    def get(self, scope: str | None = None):
        with self.lock:
            data = self._read_unlocked()
        if scope is not None:
            if scope not in ("object", "arm"):
                raise ValueError("Invalid support plate scope.")
            return copy.deepcopy(data[scope])
        return copy.deepcopy(data)

    def save(self, scope: str, phrase: str, label: str | None = None, plate_id: str | None = None) -> list[dict]:
        if scope not in ("object", "arm"):
            raise ValueError("Invalid support plate scope.")
        norm_phrase = (
            _normalize_support_object_phrase(phrase)
            if scope == "object"
            else _normalize_support_arm_phrase(phrase)
        )
        raw_label = "" if label is None else str(label).strip()
        if any(ord(c) < 32 or ord(c) == 127 for c in raw_label) or len(raw_label) > 80:
            raise ValueError("Plate label must be a single line up to 80 characters.")
        norm_label = raw_label or _auto_support_plate_label(scope, norm_phrase)
        with self.lock:
            data = self._read_unlocked()
            plates = data[scope]
            existing = next((p for p in plates if plate_id and p["id"] == plate_id), None)
            if any(
                (p["phrase"].casefold() == norm_phrase.casefold() or p["label"].casefold() == norm_label.casefold())
                and (not existing or p["id"] != existing["id"])
                for p in plates
            ):
                raise ValueError("A saved support plate with that label or phrase already exists.")
            if existing:
                existing["label"] = norm_label
                existing["phrase"] = norm_phrase
            else:
                if len(plates) >= 100:
                    raise ValueError("Maximum 100 saved support plates per section.")
                prefix = "custom_support_obj_" if scope == "object" else "custom_support_arm_"
                plates.append({"id": prefix + uuid.uuid4().hex[:12], "label": norm_label, "phrase": norm_phrase})
            self._write_unlocked(data)
            return copy.deepcopy(plates)

    def delete(self, scope: str, plate_id: str) -> list[dict]:
        if scope not in ("object", "arm") or not isinstance(plate_id, str) or not plate_id:
            raise ValueError("Invalid support plate.")
        with self.lock:
            data = self._read_unlocked()
            plates = data[scope]
            remaining = [p for p in plates if p["id"] != plate_id]
            if len(remaining) == len(plates):
                raise ValueError("Saved support plate not found.")
            data[scope] = remaining
            self._write_unlocked(data)
            return copy.deepcopy(remaining)


SUPPORT_PLATE_SETTINGS = SupportPlateSettings(Path(__file__).resolve().parent / ".convention_support_plates.json")


class ArchetypeFrequencySettings:
    """App-wide cross-session selection counts for Pose Archetype sections."""
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else None
        self.lock = threading.Lock()
        self._memory_counts: dict[str, dict[str, int]] = {}

    def _normalize(self, raw) -> dict[str, dict[str, int]]:
        counts = raw.get("counts", raw) if isinstance(raw, dict) else {}
        if not isinstance(counts, dict):
            return {}
        out: dict[str, dict[str, int]] = {}
        for node_id, mapping in counts.items():
            if not isinstance(node_id, str) or not isinstance(mapping, dict):
                continue
            cleaned = {
                opt_id: int(val)
                for opt_id, val in mapping.items()
                if isinstance(opt_id, str) and isinstance(val, int) and not isinstance(val, bool) and val > 0
            }
            if cleaned:
                out[node_id] = cleaned
        return out

    def _read_unlocked(self) -> dict[str, dict[str, int]]:
        if self.path is None:
            return {nid: dict(m) for nid, m in self._memory_counts.items()}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return self._normalize(data)
        except (FileNotFoundError, json.JSONDecodeError, UnicodeError, OSError):
            return {}

    def _write_unlocked(self, counts: dict[str, dict[str, int]]) -> None:
        cleaned = self._normalize({"counts": counts})
        if self.path is None:
            self._memory_counts = cleaned
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(
                json.dumps({"counts": cleaned}, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        finally:
            if tmp.exists():
                tmp.unlink()

    def get_node_counts(self, node_id: str) -> dict[str, int]:
        with self.lock:
            return dict(self._read_unlocked().get(node_id, {}))

    def record(self, node_id: str, option_id: str, delta: int = 1) -> int:
        if (
            not isinstance(node_id, str) or not node_id
            or not isinstance(option_id, str) or not option_id
            or not isinstance(delta, int) or isinstance(delta, bool) or delta <= 0
        ):
            return 0
        with self.lock:
            counts = self._read_unlocked()
            node_counts = counts.setdefault(node_id, {})
            updated = int(node_counts.get(option_id, 0)) + delta
            node_counts[option_id] = updated
            self._write_unlocked(counts)
            return updated

    def reset(self, node_id: str | None = None) -> None:
        with self.lock:
            if not node_id:
                self._write_unlocked({})
                return
            counts = self._read_unlocked()
            if node_id in counts:
                counts.pop(node_id, None)
                self._write_unlocked(counts)


ARCHETYPE_FREQUENCY_SETTINGS = ArchetypeFrequencySettings(
    os.environ.get(
        "CONVENTION_ARCHETYPE_FREQUENCIES_PATH",
        str(Path(__file__).resolve().parent / ".convention_archetype_frequencies.json"),
    )
)

def _migrate_removed_leg_pages(record: dict) -> None:
    """Leg visibility is no longer described, so its pages no longer exist."""
    state = record["state"]
    if str(state.get("primary_framing", "")).startswith("Upper body and "):
        state["primary_framing"] = "Upper body framing"
    state.pop("upper_body_leg_count", None)
    removed = ("upper_body_extent", "upper_body_leg_count", "upper_body_leg_crop", "framing_occlusion")
    pending = record.get("camera_node_id")
    if pending in removed:
        record["camera_node_id"] = "secondary_crop" if pending == "framing_occlusion" else "camera_azimuth_bracket"
    for node in removed:
        record.get("choices", {}).get("camera", {}).pop(node, None)


def _migrate_removed_rotation_pages(record: dict) -> None:
    """The second twist question duplicated the first, so its pages and wording are gone."""
    state = record["state"]
    state.pop("shoulder_rotation_direction", None)
    state.pop("shoulder_rotation_degree", None)
    removed = ("shoulder_rotation", "shoulder_rotation_degree")
    if record.get("pose_node_id") in removed:
        record["pose_node_id"] = trees.resolve_next_node_id("torso_twist_degree", state)
    for node in removed:
        record.get("choices", {}).get("pose", {}).pop(node, None)


def _migrate_kneel_sit_choices(record: dict) -> None:
    """Some kneeling plates moved one level down, behind a grouped plate."""
    state = record.get("state", {})
    if state.get("pose_archetype") in ("kneeling_heel_sit", "kneeling_birds_eye_heel_sit") and state.get("kneeling_leg_clause"):
        state["kneeling_leg_clause"] = trees._assumptive_kneeling_leg_clause(state, state["kneeling_leg_clause"])
    choices = record.get("choices", {}).get("pose", {})
    # The raised-surface half-kneel's object picker now belongs to Prop variations.
    if (state.get("pose_archetype") == "kneeling_one_knee"
            and "on a raised surface" in state.get("kneeling_base_text", "")):
        for make_key in (trees._surface_context_key, trees._surface_object_key,
                         trees._surface_group_key, trees._surface_detail_key):
            old = make_key("kneeling_archetype")
            if state.get(old):
                state[make_key("kneeling_prop_menu")] = state.pop(old)
        for prefix in ("support_surface__", "support_surface_detail__"):
            if record.get("pose_node_id") == prefix + "kneeling_archetype":
                record["pose_node_id"] = prefix + "kneeling_prop_menu"
            saved = choices.pop(prefix + "kneeling_archetype", None)
            if saved:
                choices[prefix + "kneeling_prop_menu"] = {**saved, "node_id": prefix + "kneeling_prop_menu"}
    entry = choices.get("kneeling_archetype")
    if not isinstance(entry, dict):
        return
    option = entry.get("option_id")
    if option in ("kn_low_glute_arch_elbows", "kn_low_glute_arch_no_elbows"):
        option = "kn_low_glute_arch"
    pages = ("kneeling_upright_type", "kneeling_sit_type", "kneeling_glute_arch_type", *trees.KNEEL_MENU_PAGES)
    for page in pages:
        node = trees.get_node(page, state)
        if any(o["id"] == option for o in node["options"] if o["id"] != "__silent_default__"):
            choices[page] = {**entry, "node_id": page, "title": node["title"], "option_id": option}
            del choices["kneeling_archetype"]
            return


def _restore_wiped_ledge_surface(state: dict, choices: dict) -> None:
    """Recover surfaces that earlier loads blanked, using the recorded choices."""
    origin = "sitting_ledge_menu"
    object_key, group_key, detail_key, context_key = (
        trees._surface_object_key(origin), trees._surface_group_key(origin),
        trees._surface_detail_key(origin), trees._surface_context_key(origin))

    def recorded(node_id: str) -> dict:
        entry = choices.get(node_id)
        updates = entry.get("updates") if isinstance(entry, dict) else None
        return updates if isinstance(updates, dict) else {}

    if state.get(context_key) or not recorded(origin).get(context_key):
        return
    state[context_key] = recorded(origin)[context_key]
    if state.get(object_key) or state.get(group_key) or state.get(detail_key):
        return
    for prefix in ("support_surface__", "support_surface_group__", "support_surface_detail__"):
        updates = recorded(prefix + origin)
        if prefix == "support_surface_group__" and state.get(object_key):
            continue
        for key in (object_key, group_key, detail_key, trees._surface_category_key(origin)):
            if updates.get(key):
                state[key] = updates[key]


def _migrate_ledge_sit_choices(record: dict) -> None:
    """Ass-sit and lap-dance plates moved one level down, behind the Ass sit plate."""
    state = record.get("state", {})
    if not trees.is_ledge_menu_pose(state):
        return
    old, new = "sitting_archetype", "sitting_ledge_menu"
    choices = record.get("choices", {}).get("pose", {})
    for make_key in (trees._surface_context_key, trees._surface_object_key,
                     trees._surface_group_key, trees._surface_detail_key):
        if make_key(old) in state:
            value = state.pop(make_key(old))
            # The Sitting page leaves empty keys behind; they must not wipe the
            # surface chosen on the Ass sit page every time a folder is loaded.
            if value or make_key(new) not in state:
                state[make_key(new)] = value
    for prefix in ("support_surface__", "support_surface_detail__"):
        if record.get("pose_node_id") == prefix + old:
            record["pose_node_id"] = prefix + new
        saved = choices.pop(prefix + old, None)
        if saved:
            choices[prefix + new] = {**saved, "node_id": prefix + new}
    _restore_wiped_ledge_surface(state, choices)
    entry = choices.get(old)
    if not isinstance(entry, dict):
        return
    option = entry.get("option_id")
    node = trees.get_node(new, state)
    if any(o["id"] == option for o in node["options"]):
        choices[new] = {**entry, "node_id": new, "title": node["title"]}
        group = next(o for o in trees.get_node(old, state)["options"] if o["id"] == "sit_ledge_menu")
        choices[old] = {**entry, "option_id": group["id"], "label": group["label"],
                        "updates": copy.deepcopy(group["updates"])}


# Exit plates at the bottom of the Sitting pose page: plate id -> entry-step option.
_SITTING_EXITS = {"move_to_crouching": "crouching", "move_to_kneeling": "kneeling"}
_SITTING_EXIT_PLATES = tuple(
    {"id": plate_id, "label": f"Send to {target.title()} \u2192",
     "display_label": f"Send to {target.title()} \u2192"}
    for plate_id, target in _SITTING_EXITS.items())


class FramingWordingSettings:
    """App-wide "-cropped instead of -up" tick box; stays as set until changed."""
    def __init__(self, path: Path | None = None):
        self.path = path
        self.enabled = False
        if path is not None:
            try:
                self.enabled = json.loads(path.read_text(encoding="utf-8")).get("cropped") is True
            except (OSError, ValueError, AttributeError):
                pass

    def set(self, enabled) -> dict:
        if not isinstance(enabled, bool):
            raise ValueError("Invalid framing wording choice")
        if self.path is not None:
            _atomic_write(self.path, json.dumps({"cropped": enabled}))
        self.enabled = enabled
        return {"cropped": enabled}


def _cropped_framing_options(node: dict) -> dict:
    """Show the framing plates with the wording they will caption."""
    def reword(value):
        return re.sub(r"-up\b", "-cropped", value) if isinstance(value, str) else value
    out = copy.deepcopy(node)
    for key in ("options", "buckets", "ui_buckets"):
        for option in out.get(key) or []:
            for field, value in option.items():
                if field not in ("id", "updates"):
                    option[field] = reword(value)
    return out


class GroupModuleSettings:
    """App-wide reusable plates; image records store snapshots of applied text."""
    STAGES = ('cohesion', 'macro_interaction', 'action_detail', 'pose_action')

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def _read_unlocked(self):
        _require_not_missing(self.path, self.path.parent, 'group-modules', 'Custom Group module library')
        if self.path.exists():
            _, data = _read_valid_json(self.path, _modules_valid, 'Custom Group module library',
                                       self.path.parent, 'group-modules')
        else:
            data = {}
        result = {stage: data.get(stage, []) for stage in self.STAGES}
        result['singleton_action'] = data.get('singleton_action', [])
        if 'action_groups' in data:
            result['action_groups'] = data['action_groups']
        if 'deleted_action_details' in data:
            result['deleted_action_details'] = data['deleted_action_details']
        if 'hidden_singleton_actions' in data:
            result['hidden_singleton_actions'] = data['hidden_singleton_actions']
        if data.get('group_action_groups_version') not in (1, 2):
            groups = result.setdefault('action_groups', {}).setdefault('action_detail', [])
            assigned = {plate for category in groups for plate in category['plates']}
            for label, color, default_ids in (
                ('GC', '#415e91', group.GROUP_CONFIGURATION_ACTION_IDS),
                ('Physics', '#4f6d54', {o['id'] for o in group.MACRO_OPTIONS['action_detail']
                                        if o.get('caption') and not o.get('parent_id')} - group.GROUP_CONFIGURATION_ACTION_IDS),
            ):
                category = next((g for g in groups if g['label'].casefold() == label.casefold()), None)
                if category is None:
                    ident = 'action_group_' + ('0' * 31 + ('1' if label == 'GC' else '2'))
                    salt = 0
                    while any(g['id'] == ident for g in groups):
                        salt += 1
                        ident = 'action_group_' + uuid.uuid5(uuid.NAMESPACE_OID, label + str(salt)).hex
                    category = {'id': ident, 'label': label, 'color': color, 'plates': []}
                    groups.insert(0 if label == 'GC' else 1, category)
                for option in group.MACRO_OPTIONS['action_detail']:
                    if option['id'] in default_ids and option['id'] not in assigned:
                        category['plates'].append(option['id']); assigned.add(option['id'])
            groups.sort(key=lambda g: 0 if g['label'].casefold() == 'gc' else 1 if g['label'].casefold() == 'physics' else 2)
            result['group_action_groups_version'] = 1
        else:
            result['group_action_groups_version'] = data['group_action_groups_version']
        if result['group_action_groups_version'] < 2:
            groups = result.setdefault('action_groups', {}).setdefault('action_detail', [])
            assigned = {plate for category in groups for plate in category['plates']}
            for label, ids in (
                ('GC', {item[0] for item in group.SIMPLE_GC_PLATES}),
                ('Physics', {'simple_hands_shoulders', 'simple_hands_waist', 'simple_hands_hips'}),
            ):
                category = next((g for g in groups if g['label'].casefold() == label.casefold()), None)
                if category:
                    for opt in group.MACRO_OPTIONS['action_detail']:
                        if opt['id'] in ids and opt['id'] not in assigned:
                            category['plates'].append(opt['id']); assigned.add(opt['id'])
            result['group_action_groups_version'] = 2
        # Seed once without overwriting existing user group choices. The version
        # is persisted on the next library write, so deleting Clothing sticks.
        if data.get('solo_action_groups_version') != 1:
            groups = result.setdefault('action_groups', {}).setdefault('singleton_action', [])
            if not any(g['label'].casefold() == 'clothing' for g in groups):
                ident = 'action_group_' + uuid.uuid5(uuid.NAMESPACE_OID, 'solo-clothing').hex
                while any(g['id'] == ident for g in groups):
                    ident = 'action_group_' + uuid.uuid4().hex
                groups.append({'id': ident, 'label': 'Clothing', 'color': '#71548b', 'plates': []})
            result['solo_action_groups_version'] = 1
        else:
            result['solo_action_groups_version'] = 1
        return result

    def get(self):
        with self.lock:
            return copy.deepcopy(self._read_unlocked())

    def _write_unlocked(self, data, backup_folder=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data, ensure_ascii=False, indent=2)
        destinations = list(dict.fromkeys([self.path.parent] + ([Path(backup_folder)] if backup_folder is not None else [])))
        # Keep an app-local copy too, so a missing library is detected even if
        # the user opens a different dataset that has no prior backup yet.
        for folder in destinations:
            _require_not_missing(self.path, folder, 'group-modules', 'Custom Group module library')
        if self.path.exists():
            previous, _ = _read_valid_json(self.path, _modules_valid, 'Custom Group module library', destinations[0], 'group-modules')
            for folder in destinations:
                _snapshot_json(folder, 'group-modules', previous, _modules_valid)
        for folder in destinations:
            _snapshot_json(folder, 'group-modules', raw, _modules_valid)
        _atomic_write(self.path, raw)

    def _backup_unlocked(self, folder):
        destinations = list(dict.fromkeys([Path(folder), self.path.parent]))
        for destination in destinations:
            _require_not_missing(self.path, destination, 'group-modules', 'Custom Group module library')
        if self.path.exists():
            raw, _ = _read_valid_json(self.path, _modules_valid, 'Custom Group module library', folder, 'group-modules')
            for destination in destinations:
                _snapshot_json(destination, 'group-modules', raw, _modules_valid)

    def backup_to(self, folder):
        with self.lock:
            self._backup_unlocked(folder)

    def save(self, stage, label, caption, pair_only, module_id='', backup_folder=None, counts=None, contexts=None, model_specific=None, singular='', plural='', parent_id=None, number_forms=None, pose_module=None, pose_text=None, pose_only=None, v2=None):
        if stage not in self.STAGES or not isinstance(pair_only, bool):
            raise ValueError('Invalid custom Group module')
        if v2 is not None:
            if stage != 'action_detail' or not isinstance(v2, dict) or v2.get('schemaVersion') != 2 or v2.get('actorScope') not in ('together', 'per_model') or not isinstance(v2.get('hasMultiplicity'), bool):
                raise ValueError('Invalid action format')
            text1 = group._text(v2.get('actionText1'), 'Action text', 300)
            text2 = group._text(v2.get('actionText2', ''), 'Second action text', 300)
            if not pose_module and (not text1 or (v2['hasMultiplicity'] and not text2)): raise ValueError('Enter the action text or enable the pose module')
            if '{possessive}' in text1 or '{possessive}' in text2: raise ValueError('Use plain words instead of {possessive}')
            possessive = v2.get('possessive', False)
            if not isinstance(possessive, bool): raise ValueError('Invalid possessive setting')
            plural1 = group._text(v2.get('pluralText1', ''), 'Multiple-model wording', 300)
            plural2 = group._text(v2.get('pluralText2', ''), 'Multiple-model wording', 300)
            if any('{possessive}' in text for text in (plural1, plural2)): raise ValueError('Use plain words instead of {possessive}')
            if (plural1 and not text1) or (v2['hasMultiplicity'] and plural2 and not text2): raise ValueError('Multiple-model wording requires action text')
            v2 = {'schemaVersion': 2, 'actorScope': v2['actorScope'], 'hasMultiplicity': v2['hasMultiplicity'], 'actionText1': text1, 'actionText2': text2 if v2['hasMultiplicity'] else '', 'possessive': possessive, 'pluralText1': plural1, 'pluralText2': plural2 if v2['hasMultiplicity'] else ''}

        if counts is not None and (not isinstance(counts, list) or any(not isinstance(n, int) or isinstance(n, bool) or not 2 <= n <= 12 for n in counts)):
            raise ValueError('Invalid module model count')
        if contexts is not None and (not isinstance(contexts, list) or any(c not in ('standing', 'sitting', 'kneeling', 'reclining', 'mixed_level') for c in contexts)):
            raise ValueError('Invalid module context')
        if model_specific is not None and (not isinstance(model_specific, bool) or stage != 'action_detail'):
            raise ValueError('Invalid model-specific action setting')
        if model_specific:
            singular = group._text(singular, 'Individual action phrase', 300)
            plural = group._text(plural, 'Multiple-model action phrase', 300)
            if (group.incomplete_model_action_phrase(singular, singular=True) or group.incomplete_model_action_phrase(plural)
                    or '{' in singular.replace('{possessive}', '') or '}' in singular.replace('{possessive}', '') or '{' in plural or '}' in plural):
                raise ValueError('Enter complete actions, not just a pronoun. Example: lifting {possessive} arm; each lifting an arm')
        if pose_module is not None and (stage != 'action_detail' or not isinstance(pose_module, bool)):
            raise ValueError('Invalid pose module setting')
        if pose_only is not None and (stage != 'action_detail' or not isinstance(pose_only, bool)):
            raise ValueError('Invalid pose-only setting')
        if pose_only and pose_module is False:
            raise ValueError('Pose-only plates need pose integration text')
        if pose_text is not None:
            if stage != 'action_detail': raise ValueError('Invalid pose module text')
            pose_text = group._text(pose_text, 'Pose integration text', 300)
        if pose_module and not pose_text:
            raise ValueError('Enter pose integration text for the module')
        if number_forms is not None:
            if stage != 'action_detail' or not isinstance(number_forms, dict) or (number_forms and set(number_forms) != {'one', 'two'}):
                raise ValueError('Invalid singular/plural action forms')
            for form in number_forms.values():
                if not isinstance(form, dict): raise ValueError('Invalid action wording')
                if 'label' in form and not group._text(form['label'], 'Action form label', 80):
                    raise ValueError('Enter a label or leave it out')
                for key in (('caption', 'singular', 'plural') if model_specific else ('caption',)):
                    text = group._text(form.get(key), 'Action wording', 300)
                    if (not text and not (v2 is not None and pose_module and key == 'caption')) or (key in ('singular', 'plural') and group.incomplete_model_action_phrase(text, singular=key == 'singular')):
                        raise ValueError('Enter complete wording for both action forms')
                    if key == 'singular' and ('{' in text.replace('{possessive}', '') or '}' in text.replace('{possessive}', '')) or key in ('plural', 'caption') and ('{' in text or '}' in text):
                        raise ValueError('Invalid action wording placeholder')
        label = group._text(label, 'Module name', 80)
        caption = group._text(caption, 'Caption text', 300)
        if not label or (not caption and not (stage == 'action_detail' and v2 is not None and pose_module)):
            raise ValueError('Enter a module name and action text, or enable the pose module')
        if not isinstance(module_id, str) or (module_id and not re.fullmatch(r'custom_[0-9a-f]{32}', module_id)):
            raise ValueError('Invalid custom Group module ID')
        with self.lock:
            if backup_folder is not None:
                self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            modules = data[stage]
            if any(m.get('label', '').casefold() == label.casefold() and m.get('id') != module_id for m in modules):
                raise ValueError('A custom module with that name already exists in this step')
            if module_id and not any(m.get('id') == module_id for m in modules):
                raise ValueError('Custom module not found')
            if not module_id and len(modules) >= 200:
                raise ValueError('Maximum 200 custom modules per step')
            previous = next((m for m in modules if m['id'] == module_id), None)
            if parent_id is None:
                parent_id = previous.get('parent_id', '') if previous else ''
            if not isinstance(parent_id, str) or (parent_id and stage != 'action_detail'):
                raise ValueError('Invalid variation parent')
            if parent_id:
                parent = next((o for o in group.MACRO_OPTIONS['action_detail'] if o['id'] == parent_id and o.get('caption') and not o.get('parent_id')), None)
                parent = parent or next((m for m in modules if m['id'] == parent_id and not m.get('parent_id')), None)
                if not parent or parent_id == module_id:
                    raise ValueError('Choose an existing action plate, not another variation')
                if module_id and any(m.get('parent_id') == module_id for m in modules):
                    raise ValueError('A plate with variations cannot become a variation')
                child_scope = {'counts': counts or [], 'pair_only': pair_only, 'model_specific': bool(previous.get('model_specific') if model_specific is None and previous else model_specific)}
                if any(group.action_detail_count_fits(child_scope, n) and not group.action_detail_count_fits(parent, n) for n in range(2, 13)):
                    raise ValueError('Variation model counts must fit the parent plate')
            item = {'id': module_id or 'custom_' + uuid.uuid4().hex, 'label': label,
                    'caption': caption, 'pair_only': pair_only}
            if parent_id: item['parent_id'] = parent_id
            if v2 is not None: item.update(v2)
            elif previous and previous.get('schemaVersion') == 2:
                item.update({k: copy.deepcopy(previous[k]) for k in ('schemaVersion', 'actorScope', 'hasMultiplicity', 'actionText1', 'actionText2', 'possessive', 'pluralText1', 'pluralText2') if k in previous})
            if pose_module is None and previous and previous.get('pose_module'):
                item.update(pose_module=True, pose_text=label if previous.get('pose_text_from_label') else caption if previous.get('pose_text_from_caption') else previous['pose_text'])
                if previous.get('pose_text_from_label'): item['pose_text_from_label'] = True
                if previous.get('pose_text_from_caption'): item['pose_text_from_caption'] = True
            elif pose_module:
                item.update(pose_module=True, pose_text=pose_text)
                if pose_text == label and not pose_only: item['pose_text_from_label'] = True
                if previous and previous.get('pose_text_from_caption') and pose_text == previous.get('pose_text'):
                    item['pose_text_from_caption'] = True
            if not item.get('pose_module') and previous and previous.get('pose_text'):
                item['pose_text'] = previous['pose_text']
                if previous.get('pose_text_from_caption'): item['pose_text_from_caption'] = True
            if pose_only is None and previous and previous.get('pose_only') and item.get('pose_module'):
                item['pose_only'] = True
            elif pose_only:
                if not item.get('pose_module'): raise ValueError('Pose-only plates need pose integration text')
                item['pose_only'] = True
            if number_forms is None and previous and previous.get('number_forms'):
                item['number_forms'] = copy.deepcopy(previous['number_forms'])
            elif number_forms:
                item['number_forms'] = copy.deepcopy(number_forms)
            if model_specific is None and module_id:
                previous = next(m for m in modules if m['id'] == module_id)
                if previous.get('model_specific'):
                    item.update(model_specific=True, singular=previous['singular'], plural=previous['plural'])
            elif model_specific:
                item.update(model_specific=True, singular=singular, plural=plural)
            if counts is not None: item['counts'] = list(dict.fromkeys(counts))
            if contexts is not None: item['contexts'] = list(dict.fromkeys(contexts))
            if item.get('number_forms') and any(not all(k in form for k in (('caption', 'singular', 'plural') if item.get('model_specific') else ('caption',))) for form in item['number_forms'].values()):
                raise ValueError('Update both singular/plural forms to match the model-specific setting')
            if stage == 'action_detail' and module_id:
                for child in (m for m in modules if m.get('parent_id') == module_id):
                    if any(group.action_detail_count_fits(child, n) and not group.action_detail_count_fits(item, n) for n in range(2, 13)):
                        raise ValueError('The new model counts exclude a saved variation')
            if parent_id:
                for category in data.get('action_groups', {}).get(stage, []):
                    category['plates'] = [p for p in category['plates'] if p != module_id]
            if module_id:
                data[stage] = [item if m.get('id') == module_id else m for m in modules]
            else:
                modules.append(item)
            self._write_unlocked(data, backup_folder)
            return copy.deepcopy(item)

    def set_pose_only(self, module_id, enabled, backup_folder=None):
        """Change one custom plate without disturbing its other library fields."""
        if not isinstance(module_id, str) or not isinstance(enabled, bool):
            raise ValueError('Invalid pose module choice')
        with self.lock:
            if backup_folder is not None:
                self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            module = next((m for m in data['action_detail'] if m['id'] == module_id), None)
            if module is None:
                raise ValueError('Custom action plate not found')
            if not enabled and module.get('schemaVersion') == 2 and (not module.get('actionText1', '').strip() or module.get('hasMultiplicity') and not module.get('actionText2', '').strip()):
                raise ValueError('Add action text before disabling the pose module')
            if enabled:
                module['pose_text'] = module['label']
                module['pose_text_from_label'] = True
                module.pop('pose_text_from_caption', None)
                module['pose_module'] = True
                module.pop('pose_only', None)
            else:
                module.pop('pose_module', None)
                module.pop('pose_only', None)
                module.pop('pose_text_from_label', None)
            self._write_unlocked(data, backup_folder)
            return copy.deepcopy(module)

    def delete(self, stage, module_id, backup_folder=None):
        if stage not in self.STAGES or not isinstance(module_id, str):
            raise ValueError('Invalid custom Group module')
        with self.lock:
            if backup_folder is not None:
                self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            if not any(m.get('id') == module_id for m in data[stage]):
                raise ValueError('Custom module not found')
            data[stage] = [m for m in data[stage] if m.get('id') != module_id]
            if stage == 'action_detail':
                # Removing a parent must not delete its reusable variations.
                for child in data[stage]:
                    if child.get('parent_id') == module_id: child.pop('parent_id')
            for category in data.get('action_groups', {}).get(stage, []):
                category['plates'] = [p for p in category['plates'] if p != module_id]
            self._write_unlocked(data, backup_folder)

    def save_singleton_action(self, label, caption, second_caption='', module_id='', backup_folder=None, silent_name=None, clothing_items=None, body_parts=None):
        label = group._text(label, 'Plate name', 80)
        caption = group._text(caption, 'Action text', 300)
        second_caption = group._text(second_caption, 'Second action text', 300)
        if clothing_items is None: clothing_items = []
        if body_parts is None: body_parts = []
        if not _valid_clothing_items(clothing_items):
            raise ValueError('Clothing items must be unique, non-empty single lines of at most 80 characters (maximum 50).')
        if not _valid_body_parts(body_parts):
            raise ValueError('Body parts must be unique, non-empty single lines of at most 80 characters (maximum 50).')
        if any(CLOTHING_PLACEHOLDER.search(text) for text in (caption, second_caption)) and not clothing_items:
            raise ValueError('Add at least one clothing item for X.')
        if any(BODY_PART_PLACEHOLDER.search(text) for text in (caption, second_caption)) and not body_parts:
            raise ValueError('Add at least one body part for Y.')
        if not label:
            raise ValueError('Enter a plate name')
        if not isinstance(module_id, str) or (module_id and not re.fullmatch(r'custom_[0-9a-f]{32}', module_id)):
            raise ValueError('Invalid custom action ID')
        if silent_name is not None and not isinstance(silent_name, bool):
            raise ValueError('Invalid silent plate name setting')
        for text in (caption, second_caption):
            if text and _SINGLETON_PAIR_TEXT.search(text) and not (group.quoted_variant_groups([text]) or group.slash_variant_groups([text])):
                raise ValueError('Use action wording for one person, not an action requiring another person')
        with self.lock:
            if backup_folder is not None: self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            modules = data['singleton_action']
            existing = next((m for m in modules if m['id'] == module_id), None)
            # Editing a Group-sourced plate creates a solo-only override with
            # the same ID. Group definitions and applied snapshots stay intact.
            imported = next((m for m in _singleton_action_candidates(data)
                             if m['id'] == module_id and m['source'] == 'group' and not m['hidden']), None) if module_id and not existing else None
            if module_id and not existing and not imported:
                raise ValueError('Singleton custom action not found')
            silent = existing.get('silent_name', False) if silent_name is None and existing else bool(silent_name)
            if silent and not caption:
                raise ValueError('Enter action text when the plate name is silent')
            if any(m['label'].casefold() == label.casefold() and m['id'] != module_id for m in modules):
                raise ValueError('A Pose Actions plate with that name already exists')
            if not existing and len(modules) >= 200:
                raise ValueError('Maximum 200 custom Pose Actions plates')
            item = {'id': module_id or 'custom_' + uuid.uuid4().hex, 'label': label,
                    'caption': caption, 'second_caption': second_caption}
            if silent: item['silent_name'] = True
            if clothing_items and any(CLOTHING_PLACEHOLDER.search(text) for text in (caption, second_caption)):
                item['clothing_items'] = list(clothing_items)
            if body_parts and any(BODY_PART_PLACEHOLDER.search(text) for text in (caption, second_caption)):
                item['body_parts'] = list(body_parts)
            if existing:
                data['singleton_action'] = [item if m['id'] == module_id else m for m in modules]
            else:
                modules.append(item)
            self._write_unlocked(data, backup_folder)
            return copy.deepcopy(item)

    def hide_singleton_action(self, module_id, hidden, backup_folder=None):
        if not isinstance(module_id, str) or not isinstance(hidden, bool):
            raise ValueError('Invalid action')
        with self.lock:
            if backup_folder is not None: self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            if not any(m['id'] == module_id for m in data['action_detail'] + data['singleton_action']):
                raise ValueError('Custom action not found')
            ids = data.setdefault('hidden_singleton_actions', [])
            if hidden and module_id not in ids: ids.append(module_id)
            if not hidden and module_id in ids: ids.remove(module_id)
            self._write_unlocked(data, backup_folder)

    def set_builtin_action_deleted(self, option_id, deleted, backup_folder=None):
        if (not isinstance(option_id, str) or not isinstance(deleted, bool)
                or not any(opt['id'] == option_id for opt in group.MACRO_OPTIONS['action_detail'])):
            raise ValueError('Built-in action plate not found')
        with self.lock:
            if backup_folder is not None: self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            hidden = data.setdefault('deleted_action_details', [])
            if deleted and option_id not in hidden: hidden.append(option_id)
            if not deleted and option_id in hidden: hidden.remove(option_id)
            # Group memberships and children are retained, so restoring a
            # built-in returns it to its former group without touching images.
            self._write_unlocked(data, backup_folder)

    def update_action_groups(self, stage, operation, group_id='', label='', color='', plate_id='', backup_folder=None):
        if stage not in ('pose_action', 'action_detail', 'singleton_action') or operation not in ('save', 'delete', 'assign'):
            raise ValueError('Invalid action group operation')
        if not isinstance(group_id, str) or not isinstance(plate_id, str):
            raise ValueError('Invalid action group or plate')
        if operation == 'save':
            label = group._text(label, 'Group name', 80)
            if not label or label.casefold() in ('all', 'ungrouped'):
                raise ValueError('Enter a group name other than All or Ungrouped')
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('Choose a valid group color')
            color = color.lower()
        with self.lock:
            if backup_folder is not None:
                self._backup_unlocked(backup_folder)
            data = self._read_unlocked()
            groups = data.setdefault('action_groups', {}).setdefault(stage, [])
            current = next((g for g in groups if g['id'] == group_id), None)
            if group_id and not current:
                raise ValueError('Action group not found')
            if stage == 'action_detail' and current and current['label'].casefold() == 'gc':
                if operation == 'delete' or operation == 'save' and label.casefold() != 'gc':
                    raise ValueError('The default GC tab cannot be removed or renamed')
            if operation == 'save':
                if any(g['label'].casefold() == label.casefold() and g['id'] != group_id for g in groups):
                    raise ValueError('An action group with that name already exists')
                if current:
                    current.update(label=label, color=color)
                else:
                    if len(groups) >= 100: raise ValueError('Maximum 100 action groups per section')
                    groups.append({'id': 'action_group_' + uuid.uuid4().hex, 'label': label, 'color': color, 'plates': []})
            elif operation == 'delete':
                if not current: raise ValueError('Action group not found')
                groups.remove(current)
            else:
                if stage == 'singleton_action':
                    available = {m['id'] for m in _singleton_action_candidates(data)}
                elif stage == 'action_detail':
                    available = {o['id'] for o in group.MACRO_OPTIONS['action_detail'] if o.get('caption')} | {m['id'] for m in data[stage]}
                else:
                    available = {ident for ident, _, caption in trees.POSE_ACTIONS if caption} | {m['id'] for m in data[stage]}
                if plate_id not in available:
                    raise ValueError('Action plate not found')
                if stage == 'action_detail' and (any(m['id'] == plate_id and m.get('parent_id') for m in data[stage])
                        or any(o['id'] == plate_id and o.get('parent_id') for o in group.MACRO_OPTIONS['action_detail'])):
                    raise ValueError('Variations inherit the parent action group')
                if current and plate_id in current['plates']:
                    return
                for category in groups:
                    category['plates'] = [p for p in category['plates'] if p != plate_id]
                if current: current['plates'].append(plate_id)
            self._write_unlocked(data, backup_folder)


GROUP_MODULE_SETTINGS = GroupModuleSettings(Path(__file__).resolve().parent / '.convention_group_modules.json')

_GRAB_PLATE_IDS = ("custom_grab_one_hand", "custom_grab_both_hands")

CAMERA_FLOW = {
    "primary_framing",
    "hip_up_leg_visibility",
    "foreshortened_extent",
    "secondary_crop",
    "camera_azimuth_bracket",
    "camera_vertical_facing",
    "camera_azimuth_detail",
    "camera_longitudinal_side",
    "camera_elevation_group",
    "camera_elevation_tier",
    "camera_perspective",
    "secondary_figure",
    "secondary_figure_detail",
    "camera_tilt_direction",
    "camera_tilt_strength",
    "composition_placement",
}

CAMERA_START = "primary_framing"
POSE_START = "entry_profile"

ARCHETYPE_KEYS = (
    "standing_archetype",
    "sitting_archetype",
    "sitting_ledge_menu",
    "kneeling_archetype",
    "crouching_archetype",
    "straddling_archetype",
    "lying_on_back_archetype",
    "lying_on_side_archetype",
    "lying_on_stomach_archetype",
    "bending_over_archetype",
    "nadir_undershot_archetype",
)


def _default_image_record() -> dict:
    return {
        "state": {},
        "camera_node_id": CAMERA_START,
        "pose_node_id": POSE_START,
        "production_node_id": production.HARDWARE,
    }


def build_entry_profile_node() -> dict:
    profiles = trees.get_entry_profiles()
    options = []
    for p in profiles:
        options.append({
            "id": p["id"],
            "label": f"{p['label']} — {p['description']}",
            "updates": copy.deepcopy(p["initial_state"]),
        })
    return {
        "id": POSE_START,
        "title": "Primary Posture Family",
        "prompt": "Select the overarching posture family for the selected image(s):",
        "options": options,
    }


def _leg_pair_key(node_id: str) -> str:
    return "_leg_pair_choice_" + node_id


def _pose_bucket_class(option_id: str, state: dict) -> str:
    """Stable, semantic colors for pose classes, never for leg side."""
    oid = option_id.lower()
    if "knee_cross" in oid:
        return "knee-cross"
    if "cross_step" in oid:
        return "cross-step"
    if "low_cross" in oid or "high_scissor" in oid:
        return "scissor"
    if "thigh_squeeze" in oid or oid.startswith("ts_"):
        return "thigh-squeeze"
    if "side_step" in oid or oid.startswith(("ss_", "ss_crop_")):
        return "side-step"
    if "side_sway" in oid or oid.startswith("sw_"):
        return "side-sway"
    if "front_step" in oid or oid.startswith("fs_"):
        return "front-step"
    if "knee_pop" in oid or oid.startswith("kp_"):
        return "knee-pop"
    if "front_brace" in oid or oid.startswith("fb_"):
        return "front-brace"
    if "standing_l_split" in oid or oid.startswith("l_split_"):
        return "standing-l-split"
    if "standing_split" in oid or oid.startswith("split_"):
        return "standing-split"
    if "leg_lift_foot_slight" in oid:
        return "foot-lift"
    if "leg_lift" in oid or "knee_lift" in oid:
        return "leg-lift"
    if "cross" in oid:
        return "crossed"
    arch = state.get("pose_archetype", "")
    for term, color in (("side_step", "side-step"), ("side_sway", "side-sway"),
                        ("thigh_squeeze", "thigh-squeeze"), ("front_step", "front-step"),
                        ("knee_pop", "knee-pop"), ("front_brace", "front-brace"),
                        ("leg_lift", "leg-lift"), ("standing_l_split", "standing-l-split"), ("standing_split", "standing-split"), ("knee_cross", "knee-cross"),
                        ("cross_step", "cross-step")):
        if term in arch:
            return color
    return "general"


# Colors and ordering for the opening direction clause on the standing
# direction/toe-support page. Toe support never changes the direction group.
_DISTAL_DIRECTION_ORDER = {"parallel": 1, "inward-one": 2, "inward-both": 3,
                           "outward-one": 4, "outward-both": 5, "opposed": 6, "splayed": 7}


def _distal_direction_class(updates: dict) -> str:
    if updates.get("standing_distal_splayed", False):
        return "splayed"
    inward = updates.get("standing_distal_inward", "none")
    outward = updates.get("standing_distal_outward", "none")
    if inward != "none" and outward != "none":
        return "opposed"
    if inward != "none":
        return "inward-both" if inward == "both" else "inward-one"
    if outward != "none":
        return "outward-both" if outward == "both" else "outward-one"
    return "parallel"



def _arm_bracing_class(option_id: str) -> str:
    """Color Rule A by the bracing target, not its punctuation or pose."""
    if option_id in ("none", "unseen_support"):
        return "none"
    if "behind_body" in option_id:
        return "behind"
    if "raised_surface" in option_id:
        return "raised"
    if "vertical" in option_id:
        return "vertical"
    if option_id.endswith("_ground"):
        return "ground"
    if "braced_surface" in option_id:
        return "surface"
    if "braced_knee" in option_id or "braced_thigh" in option_id:
        return "body"
    if "_figure" in option_id:
        return "figure"
    if option_id.startswith("head_"):
        return "head"
    if option_id.startswith(("propped_", "leaning_forward_")):
        return "propped"
    return "none"


def _get_raw_tab_node(tab: str, node_id: str, state: dict) -> dict:
    if tab == "pose" and node_id == POSE_START:
        return build_entry_profile_node()
    return dict(trees.get_node(node_id, state))


def _leg_pair_category_id(bucket: dict) -> str:
    return "leg_pair__" + bucket["variants"][0]["id"]


def _knee_cross_plate_label(option_id: str) -> str:
    """Compact only the three standing knee-cross overlap plates."""
    option_id = option_id.removeprefix("leg_pair__")
    if re.fullmatch(r"r4_knee_cross_partial_(?:left|right|near|far|lower|upper)", option_id):
        return "Partial overlap"
    if re.fullmatch(r"r4_knee_cross_full_(?:left|right|near|far|lower|upper)", option_id):
        return "Full overlap"
    if re.fullmatch(r"r4_knee_cross_moderate_(?:left|right|near|far|lower|upper)", option_id):
        return "Moderate overlap"
    return ""


_MIRRORED_ANCHORS = {"left": "right", "right": "left", "near": "far", "far": "near",
                     "lower": "upper", "upper": "lower"}
_ANCHOR_TOKEN = re.compile(r"\b(left|right|near|far|lower|upper)\b", re.IGNORECASE)
_DISTAL_SIDE_KEYS = {"standing_distal_inward", "standing_distal_outward", "standing_toes_propped"}


def _unspecified_leg_updates(first: dict, second: dict, anchor: str) -> dict:
    """Preserve mirrored pose details while omitting which physical leg is used.

    Only replace anchor tokens which actually differ in the mirrored updates;
    e.g. anatomical 'upper thighs' and the distance 'far forward' stay intact.
    """
    a, b = first.get("updates", {}), second.get("updates", {})
    opposite = _MIRRORED_ANCHORS[anchor]
    # The first leg mentioned in prose becomes 'one'; its counterpart becomes
    # 'the other', consistently across the full set of update clauses.
    primary = None
    for key, value in a.items():
        other = b.get(key)
        if key in _DISTAL_SIDE_KEYS or not isinstance(value, str) or not isinstance(other, str) or value == other:
            continue
        left, right = _ANCHOR_TOKEN.split(value), _ANCHOR_TOKEN.split(other)
        for x, y in zip(left, right):
            if x.lower() in (anchor, opposite) and _MIRRORED_ANCHORS[x.lower()] == y.lower():
                primary = x.lower()
                break
        if primary:
            break
    primary = primary or anchor
    result = copy.deepcopy(a)
    primary_mentions = 0
    for key, value in a.items():
        other = b.get(key)
        if value == other:
            continue
        if key in _DISTAL_SIDE_KEYS and value in (anchor, opposite) and other == _MIRRORED_ANCHORS[value]:
            result[key] = "one" if value == primary else "other"
            continue
        if not isinstance(value, str) or not isinstance(other, str):
            raise ValueError("Cannot omit a non-text mirrored leg distinction")
        left, right = _ANCHOR_TOKEN.split(value), _ANCHOR_TOKEN.split(other)
        if len(left) != len(right):
            raise ValueError("Cannot omit an unmatched mirrored leg distinction")
        parts = []
        for x, y in zip(left, right):
            if x == y:
                parts.append(x)
            elif x.lower() in (anchor, opposite) and _MIRRORED_ANCHORS[x.lower()] == y.lower():
                if x.lower() == primary:
                    parts.append("one" if primary_mentions == 0 else "first")
                    primary_mentions += 1
                else:
                    parts.append("other")
            else:
                raise ValueError("Cannot omit an unmatched mirrored leg distinction")
        text = "".join(parts)
        # Remove the definite article for 'one', including cases where the
        # original anchor followed an adjective ('the extended right leg').
        text = re.sub(r"\bthe ((?:(?:straight|vertical|extended|bent|supporting)\s*,?\s*)*)one\b",
                      lambda m: "one" + (" " + m.group(1).strip() if m.group(1) else ""), text, flags=re.IGNORECASE)
        if value[:1].isupper() and text[:1].islower():
            text = text[0].upper() + text[1:]
        text = re.sub(r"\bthe ((?:(?:straight|vertical|extended|bent|supporting)\s*,?\s*)+)other\b",
                      lambda m: "the other " + m.group(1).strip(), text, flags=re.IGNORECASE)
        result[key] = text
    return result


def _independent_distal_groups(raw: dict) -> list[dict]:
    """Find mirrored direction/toe combinations where both sides can vary."""
    options = {o["id"]: o for o in raw.get("options", [])}
    buckets = trees.build_leg_pair_buckets(raw.get("options", []))
    groups = []
    for bucket in buckets:
        if not bucket.get("leg_split"):
            continue
        variant = bucket["variants"][0]
        anchor = variant["anchor"]
        updates = options[variant["id"]].get("updates", {})
        direction_key = next((key for key in ("standing_distal_inward", "standing_distal_outward")
                              if updates.get(key) == anchor), None)
        if not direction_key or updates.get("standing_toes_propped") != anchor:
            continue
        opposite = _MIRRORED_ANCHORS[anchor]
        other_id = next((o["id"] for o in options.values()
                         if o.get("updates", {}).get("standing_toes_propped") == opposite
                         and all(o.get("updates", {}).get(k) == v for k, v in updates.items()
                                 if k not in ("standing_toes_propped", _leg_pair_key("standing_distal_orientation")))), None)
        partner = next((b for b in buckets if b.get("leg_split") and
                        any(v["id"] == other_id for v in b["variants"])), None)
        if not partner:
            continue
        groups.append({"id": "independent_distal__" + variant["id"], "label": bucket["label"],
                       "direction_key": direction_key, "first_bucket": bucket, "second_bucket": partner})
    return groups


def _independent_distal_node(state: dict, raw: dict, group: dict) -> dict:
    """Enumerate two independently chosen sides as one atomic/replayable choice."""
    variants = group["first_bucket"]["variants"]
    anchors = [v["anchor"] for v in variants]
    raw_options = {o["id"]: o for o in raw["options"]}
    hidden = trees._secondary_hidden_leg_parts(state, "foot").intersection(anchors)
    lifted = trees._standing_effective_lifted_foot(state)
    disabled = [sorted(hidden), sorted(hidden | ({lifted} if lifted in anchors else set()))]
    choices = []
    for direction in ("unspecified", *anchors):
        for prop in ("unspecified", *anchors):
            base_anchor = anchors[0] if direction == "unspecified" else direction
            variant = next(v for v in variants if v["anchor"] == base_anchor)
            updates = copy.deepcopy(raw_options[variant["id"]].get("updates", {}))
            if direction == "unspecified":
                updates[group["direction_key"]] = "one"
                other_key = ("standing_distal_outward" if group["direction_key"] == "standing_distal_inward"
                             else "standing_distal_inward")
                if updates.get(other_key) == _MIRRORED_ANCHORS[base_anchor]:
                    updates[other_key] = "other"
            # Unlike the legacy 'one' value, this is independent of the
            # direction side; it must never be merged with it by the compiler.
            updates["standing_toes_propped"] = "independent_unspecified" if prop == "unspecified" else prop
            choices.append({"id": f"distal_independent_side__{direction}__{prop}",
                            "label": f"Direction: {direction}; toe support: {prop}", "updates": updates})
    return {"id": "leg_side__standing_distal_orientation", "title": "Choose the affected leg",
            "prompt": "Choose the side for each clause, in order.", "options": choices,
            "buckets": [], "side_context": {"selected_template": group["label"]},
            "independent_distal": {"anchors": anchors, "part": "foot", "clauses": group["label"].split("; ", 1), "disabled_sides": disabled}}


# Only the broad pose-archetype plates get the large, compact treatment.
# The later Phase 2 mechanics and all other workflow pages retain their labels.
_POSE_ARCHETYPE_NODES = frozenset({
    "kneeling_sit_type", "kneeling_upright_type", "kneeling_glute_arch_type", "kneeling_upright_menu", "kneeling_dog_menu", "kneeling_prop_menu", "standing_archetype", "bending_over_archetype", "nadir_undershot_archetype",
    "crouching_archetype", "kneeling_archetype", "sitting_archetype", "sitting_ledge_menu", "sitting_overhang_archetype",
    "crouching_overhang_archetype",
    "straddling_archetype", "lying_on_back_archetype", "lying_on_side_archetype",
    "lying_on_stomach_archetype",
})
# CO steps ranked like pose archetypes. Ordered scales (degrees, tilt strength)
# keep their natural order.
_RANKED_CAMERA_NODES = frozenset({"primary_framing", "camera_azimuth_bracket", "camera_elevation_group"})


def _is_ranked_node(tab: str, node_id: str) -> bool:
    return node_id in (_POSE_ARCHETYPE_NODES if tab == "pose" else _RANKED_CAMERA_NODES if tab == "camera" else ())


_POSE_PLATE_NAMES = {
    # These choices are differentiated only in the parenthetical detail.
    "crouching_base": "Crouching — standard squat",
    "crouching_asymmetrical": "Crouching — asymmetrical / side-lunge",
    "crouching_single_leg": "Crouching — single-leg occlusion",
    "pu_held_together": "Pelvic undershot — legs together",
    "pu_hip_width": "Pelvic undershot — legs at hip width",
    "pu_spread_apart": "Pelvic undershot — legs apart",
    "pu_shifted_left": "Pelvic undershot — one leg shifted outward",
    "pu_shifted_near": "Pelvic undershot — one leg shifted outward",
    "pu_staggered_left": "Pelvic undershot — staggered legs",
    "pu_staggered_near": "Pelvic undershot — staggered legs",
    "pu_straddle_wide": "Straddle pelvic undershot — wide",
    "pu_straddle_full": "Straddle pelvic undershot — full split",
}


def _decorate_pose_archetype_plates(node: dict) -> None:
    """Add display-only labels; original choices and descriptions stay intact."""
    for key in ("buckets", "ui_buckets"):
        for bucket in node.get(key, []):
            full = bucket.get("label", "")
            compact = _POSE_PLATE_NAMES.get(bucket.get("id"))
            if compact is None:
                # Parenthetical explanations and dash-separated mechanics are
                # descriptions, not part of the main archetype name.
                compact = re.sub(r"\s*\([^()]*\)", "", full).split(" — ", 1)[0].strip()
            bucket["display_label"] = compact or full


_ARCHETYPE_FREQUENCY_IGNORED_IDS = frozenset({
    "__silent_default__", "pose_dance", "pose_locomotion", "knee_up_knees_visible", "sitting_quarantined", "sitting_crossed_under_thigh",
})


def _is_sitting_quarantined(rec: dict) -> bool:
    if not isinstance(rec, dict):
        return False
    st = rec.get("state")
    if not isinstance(st, dict) or st.get("group_mode"):
        return False
    return rec.get("pose_node_id") == "sitting_archetype" and bool(st.get("sitting_quarantined"))


def _canonical_archetype_option_id(node_id: str, option_id: str) -> str:
    if node_id == "standing_archetype":
        if option_id == "standing_hip_cock":
            return "standing_neutral"
        if option_id.endswith("_hip_cock"):
            return option_id[:-len("_hip_cock")]
    return option_id


def _bucket_archetype_frequency(bucket: dict, counts: dict[str, int]) -> int:
    bid = bucket.get("id", "")
    total = int(counts.get(bid, 0)) if isinstance(bid, str) else 0
    for variant in bucket.get("variants", []) or []:
        vid = variant.get("id", "") if isinstance(variant, dict) else ""
        if isinstance(vid, str) and vid and vid != bid:
            total += int(counts.get(vid, 0))
    return total


def _apply_archetype_frequency_order(
    node: dict,
    node_id: str,
    freq_settings: ArchetypeFrequencySettings,
) -> dict:
    """Sort Pose Archetype buckets by descending persisted frequency with stable tie-breaking."""
    counts = freq_settings.get_node_counts(node_id)
    out = copy.deepcopy(node)
    keys = ("buckets", "ui_buckets")
    if node_id in _RANKED_CAMERA_NODES:
        keys += ("options",)  # CO steps list their plates as plain options.
    for key in keys:
        items = out.get(key)
        if not isinstance(items, list):
            continue
        indexed = []
        for idx, bucket in enumerate(items):
            freq = _bucket_archetype_frequency(bucket, counts)
            if freq > 0:
                bucket["usage_count"] = freq
            else:
                bucket.pop("usage_count", None)
            pin = 0 if bucket.get("id") == "__silent_default__" else 1
            indexed.append((pin, -freq, idx, bucket))
        indexed.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        out[key] = [entry[3] for entry in indexed]
    total_selections = sum(counts.values())
    out["archetype_order_state"] = {
        "node_id": node_id,
        "node_has_counts": total_selections > 0,
        "total_selections": total_selections,
    }
    return out


def _both_forward_leg_option(state: dict, group: dict, raw_options: dict) -> dict | None:
    """Offer bilateral forward angle without inventing a side or hidden bend."""
    if (state.get("root_posture", "standing") != "standing" or trees.compute_visibility_flags(state)["legs_visible"] == "none"
            or not trees._walking_both_thighs_visible(state)):
        return None
    variants = group.get("variants", [])
    if len(variants) != 2:
        return None
    first = raw_options.get(variants[0]["id"], {})
    oid = first.get("id", "")
    updates = copy.deepcopy(first.get("updates", {}))
    clause = updates.get("standing_leg_clause", "")
    width = r"(The legs are (?:held together|loosely held together|at hip width|spread (?:moderately |wide )?apart))"
    side = r"(?:left|right|near|far|lower|upper)"
    # Only pure forward-angle selections, not cross-body, outward or unrelated
    # forward shins. Asymmetric step/bend mechanics keep an unspecified side.
    direct = re.fullmatch(width + rf", with the {side} leg angled forward", clause)
    crop = re.fullmatch(width + rf", with the {side} (?:leg|thigh) vertical and the {side} (?:leg|thigh) angled forward", clause)
    full = re.fullmatch(width + rf", with the {side} leg straight and vertical, and the {side} leg (slightly |moderately |sharply )?bent at the knee with the thigh angled forward", first.get("label", ""))
    step = re.fullmatch(width + rf", with the {side} leg (stepped (?:far )?forward)(?: and (slightly bent|bent) at the knee)? with the thigh angled forward", clause)
    if not ((oid.startswith("thigh_crop_shift_") and oid.endswith("_forward") and direct)
            or (oid.startswith(("kp_crop_", "tu_fwd")) and crop)
            or (oid.startswith("kp_") and full) or (oid.startswith("fs_") and step)):
        return None
    match = direct or crop or full or step
    result = match[1] + ", with the thighs angled forward"
    knees_visible = trees.compute_visibility_flags(state)["knees_visible"] and not any(
        region == "legs" and level in ("hip", "thigh", "knee") and count in
        ("one", "both", "left", "right", "near", "far", "lower", "upper")
        for region, count, level, _ in trees._secondary_details(state))
    if full and knees_visible:
        degree = full[2] or ""
        result += f", with one knee straight and the other {degree}bent"
    elif step:
        distance = {"slight": "slightly ", "moderate": "moderately ", "far": "far "}.get(updates.get("standing_step_distance_v2"), "")
        if not distance and "far " in step[2]:
            distance = "far "
        result += f", with one leg stepped {distance}forward"
        if step[3] is not None and knees_visible:
            result += " and " + step[3] + " at the knee"
    updates.update(standing_leg_clause=result, standing_both_forward_from_side=True,
                   standing_step_knee_active=False, standing_step_thigh_active=False,
                   standing_knee_pop_thigh_active=False, standing_stagger_active=False)
    return {"id": "leg_anchor_both", "label": "Both legs", "updates": updates}


_TAB_NODE_CACHE_LOCK = threading.RLock()
_TAB_NODE_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_TAB_NODE_CACHE_MAX = 256
_FILTER_DISPLAY_CACHE: OrderedDict[tuple, tuple[str, dict, str]] = OrderedDict()
_FILTER_DISPLAY_CACHE_MAX = 4096
_RECORD_SUMMARY_CACHE: OrderedDict[str, dict] = OrderedDict()
_RECORD_SUMMARY_CACHE_MAX = 4096


def _tab_node_cache_key(tab: str, node_id: str, state: dict) -> tuple | None:
    try:
        clean_state = (
            {k: v for k, v in state.items() if k not in ("suggestion_locks", "group_suggestion_locks")}
            if ("suggestion_locks" in state or "group_suggestion_locks" in state)
            else state
        )
        state_sig = json.dumps(clean_state, sort_keys=True, ensure_ascii=False)
        ext_parts = [tuple(sorted(trees.STRUCTURAL_ARM_BRACING_ENABLED_POSTURES))]
        if node_id == "arm_limb_holding":
            ext_parts.append(GRAB_PLATE_SETTINGS.get())
        elif tab == "pose" and node_id == "pose_action":
            ext_parts.append(json.dumps(GROUP_MODULE_SETTINGS.get().get("pose_action", []), sort_keys=True, ensure_ascii=False))
        elif tab == "pose" and node_id in ("torso_support_object", "torso_support_arm_target"):
            scope = "object" if node_id == "torso_support_object" else "arm"
            ext_parts.append(json.dumps(SUPPORT_PLATE_SETTINGS.get(scope), sort_keys=True, ensure_ascii=False))
        return (tab, node_id, tuple(ext_parts), state_sig)
    except (TypeError, ValueError):
        return None


def _is_pelvis_node(node_id: str) -> bool:
    if node_id == "pelvis_orientation":
        return True
    parsed = seated_leg_tiers.parse(node_id or "")
    return bool(parsed and parsed[0] == "pelvis_orientation")


def _seated_leg_node(origin: str, depth: int, state: dict, original: dict = None) -> dict:
    """Filter existing seated/pelvis options through a saved, per-image choice path."""
    if original is None:
        bypass_state = {k: v for k, v in state.items() if not k.startswith('_seated_leg_tier_')}
        bypass_state['_seated_leg_bypass'] = True
        bypass_state['_skip_hover_compile'] = True
        original = (_get_tab_node_readonly('pose', origin, bypass_state) if depth
                    else get_tab_node('pose', origin, bypass_state))
    buckets = [b for b in original.get('ui_buckets', original.get('buckets', []))
               if b.get('id') != '__silent_default__']
    path = [state.get(seated_leg_tiers.key(origin, i)) for i in range(depth)]
    if any(not part for part in path):
        msg = ('Choose the earlier pelvic orientation first.'
               if origin == 'pelvis_orientation'
               else 'Choose the earlier configuration tier first.')
        raise ValueError(msg)
    buckets, used, chosen_labels = seated_leg_tiers.descend(buckets, origin, path)
    division = seated_leg_tiers.groups(buckets, origin, used)
    raw_by_id = {o['id']: o for o in original.get('options', [])}
    shin_omissible = origin in seated_leg_tiers.SHIN_OMISSIBLE_ORIGINS
    if depth:
        result = {
            'id': seated_leg_tiers.node_id(origin, depth),
            'title': original.get('title', 'Seated leg configuration'),
        }
        # Pelvis degrees are independent components of a dual tilt. Do not
        # echo the earlier combined orientation as a plate prefix/context.
        if origin != 'pelvis_orientation':
            result['side_context'] = {'selected_template': ' · '.join(chosen_labels)}
        if original.get('modifiers'):
            result['modifiers'] = copy.deepcopy(original['modifiers'])
        if original.get('lift_mechanics_controls'):
            result['lift_mechanics_controls'] = copy.deepcopy(original['lift_mechanics_controls'])
    else:
        result = copy.deepcopy(original)
    reset = {seated_leg_tiers.key(origin, i): None for i in range(depth, seated_leg_tiers.MAX_DEPTH)}
    bend_silent = {'id': '__silent_default__',
                   'label': '🔇 Silent — knee bend not clear (omit knee bend)'}
    if seated_leg_tiers.bend_omitted(state):
        chosen_labels = [c for c in chosen_labels if 'bent' not in c.lower()]
    if depth == 0:
        reset['_leg_bend_omitted'] = False
    if depth == 0 and shin_omissible:
        reset['_seated_shin_omitted'] = False
    if division:
        dim, prompt, groups = division
        if shin_omissible and dim == 'shin':
            reset = {**reset, '_seated_shin_omitted': False}
        bend_page = seated_leg_tiers.is_bend_page(origin, dim, prompt)
        if bend_page:
            reset = {**reset, '_leg_bend_omitted': False}
        choices, ui_choices, direct, ordered_ui = [], [], [], []
        for ident, label, entries in groups:
            pelvis_tier_group = origin == 'pelvis_orientation' and dim in (
                'pelvis_sagittal_tier', 'pelvis_lateral_tier'
            )
            if len(entries) == 1:
                direct_option = copy.deepcopy(entries[0])
                if pelvis_tier_group:
                    direct_option.setdefault('updates', {})[seated_leg_tiers.key(origin, depth)] = ident
                    direct_option['label'] = label
                    if dim == 'pelvis_lateral_tier':
                        direct_option['display_label'] = label
                direct.append(direct_option)
                ordered_ui.append(copy.deepcopy(direct_option))
            else:
                updates = {**reset, seated_leg_tiers.key(origin, depth): ident, _leg_pair_key(origin): None}
                if origin == 'pelvis_orientation':
                    # Tier headers are navigation, not a pelvis choice. Clear
                    # prior orientation while drilling so a stale side-tilt
                    # selection cannot linger in the live caption.
                    updates.update({
                        'pelvis_sagittal': 'Neutral', 'pelvis_sagittal_strength': '',
                        'pelvis_lateral_tilt': False, 'pelvis_tilt_strength': 'none',
                        'pelvis_lateral_hike': False, 'pelvis_hip_cocked': False,
                        'pelvis_pose_module': 'none',
                    })
                cat_choice = {'id': 'seated_group__' + ident, 'label': label, 'updates': updates}
                choices.append(cat_choice)
                sample_ids = []
                for b_entry in entries:
                    for v_entry in b_entry.get('variants', [b_entry]):
                        vid = v_entry.get('id')
                        if vid in raw_by_id and vid not in sample_ids:
                            sample_ids.append(vid)
                        if len(sample_ids) >= 8:
                            break
                    if len(sample_ids) >= 8:
                        break
                sample_opts = [copy.deepcopy(raw_by_id[vid]) for vid in sample_ids]
                pose_classes = {b_entry.get('pose_class') for b_entry in entries if b_entry.get('pose_class')}
                if not pose_classes:
                    pose_classes = {o.get('pose_class') for o in sample_opts if o.get('pose_class')}
                group_ui = {
                    **copy.deepcopy(cat_choice),
                    '_sample_leaf_options': sample_opts,
                }
                if len(pose_classes) == 1:
                    group_ui['pose_class'] = next(iter(pose_classes))
                ui_choices.append(group_ui)
                ordered_ui.append(group_ui)
        bend_plate = None
        if bend_page and groups:
            # Stay on the middle bend's branch; the caption drops the bend itself.
            ident, label, entries = next(
                (g for g in groups if g[1].lower().startswith(('moderately', 'bent')) and len(g[2]) > 1),
                next((g for g in groups if len(g[2]) > 1), groups[0]))
            if len(entries) > 1:
                updates = {**reset, seated_leg_tiers.key(origin, depth): ident, _leg_pair_key(origin): None}
            else:
                leaf = entries[0].get('variants', entries)[0]['id']
                updates = {**copy.deepcopy(raw_by_id.get(leaf, {}).get('updates', {})), **reset}
            updates['_leg_bend_omitted'] = seated_leg_tiers.bend_signature(state)
            bend_plate = {**bend_silent, 'updates': updates}
        direct_ids = {b['id'] for b in direct}
        leaf_ids = {v['id'] for b in direct for v in b.get('variants', [b])}
        direct_options = [copy.deepcopy(o) for o in original.get('options', []) if o['id'] in leaf_ids]
        direct_labels = {entry['id']: entry['label'] for entry in direct}
        if origin == 'pelvis_orientation' and dim in ('pelvis_sagittal_tier', 'pelvis_lateral_tier'):
            for option in direct_options:
                if option['id'] in direct_labels:
                    option['label'] = direct_labels[option['id']]
                    if dim == 'pelvis_lateral_tier':
                        option['display_label'] = direct_labels[option['id']]
        direct_categories = [copy.deepcopy(o) for o in original.get('category_options', []) if o['id'] in direct_ids]
        for opt in direct_options + direct_categories:
            opt.setdefault('updates', {}).update(reset)
        if origin == 'pelvis_orientation' and dim in ('pelvis_sagittal_tier', 'pelvis_lateral_tier'):
            for option in direct_options:
                if option['id'] in direct_labels:
                    option.setdefault('updates', {})[seated_leg_tiers.key(origin, depth)] = next(
                        ident for ident, label, entries in groups if label == direct_labels[option['id']]
                    )
        if depth == 0:
            # Keep original option IDs for saved records and API clients. Only
            # the visible plates are grouped; the silent default remains direct.
            for opt in original.get('options', []) + original.get('category_options', []):
                opt.setdefault('updates', {}).update(reset)
            silent = next((copy.deepcopy(o) for o in original.get('options', []) if o.get('id') == '__silent_default__'), None)
            result['options'] = original.get('options', [])
            result['category_options'] = original.get('category_options', []) + choices
            result['ui_buckets'] = ([silent] if silent else []) + ordered_ui
            if bend_plate:
                # The stock silent default still names a bend here, so replace it.
                others = [o for o in result['options'] if o.get('id') != '__silent_default__']
                result['options'] = [copy.deepcopy(bend_plate)] + others
                result['ui_buckets'] = [copy.deepcopy(bend_plate)] + ordered_ui
        else:
            for item in direct:
                clause = seated_leg_tiers.clean_clause(item.get('label', ''))
                if shin_omissible and clause and clause != item.get('label', '').rstrip('.'):
                    item['display_label'] = clause[0].upper() + clause[1:]
            silent_list = [bend_plate] if bend_plate else []
            if shin_omissible and dim == 'shin' and groups:
                silent_list.append({
                    'id': '__silent_default__',
                    'label': '🔇 Silent — shin not visible or unclear (omit shin orientation)',
                    'updates': {
                        **reset,
                        seated_leg_tiers.key(origin, depth): groups[0][0],
                        _leg_pair_key(origin): None,
                        '_seated_shin_omitted': True,
                    },
                })
            result['options'] = copy.deepcopy(silent_list) + copy.deepcopy(choices) + direct_options
            result['category_options'] = direct_categories
            result['buckets'] = copy.deepcopy(silent_list) + copy.deepcopy(ordered_ui)
            result['ui_buckets'] = copy.deepcopy(silent_list) + ordered_ui
        result['prompt'] = prompt + ':'
        result = color_coding.decorate_node(result['id'], result)
    elif depth:
        # The last tier contains the exact, existing leaf choices and any
        # equivalent left/right pairs, not generated or predicted captions.
        leaf_prompt_text = seated_leg_tiers.leaf_prompt(buckets, origin, used)
        is_shin_leaf = shin_omissible and leaf_prompt_text == 'Choose shin orientation:'
        if is_shin_leaf:
            reset = {**reset, '_seated_shin_omitted': False}
        visible = {b['id'] for b in buckets}
        leaf_ids = {v['id'] for b in buckets for v in b.get('variants', [b])}
        result['options'] = [copy.deepcopy(o) for o in original.get('options', []) if o['id'] in leaf_ids]
        result['category_options'] = [copy.deepcopy(o) for o in original.get('category_options', []) if o['id'] in visible]
        for opt in result['options'] + result['category_options']:
            opt.setdefault('updates', {}).update(reset)
        shared_clause, leaf_labels = seated_leg_tiers.summarize_leaf_tier(buckets, origin, used)
        silent_leaf = None
        if is_shin_leaf and buckets:
            clause_key = 'straddling_leg_clause' if origin == 'straddling_leg_details' else 'sitting_leg_clause'
            singular = any((disp or '').startswith('Shin ') for disp in (leaf_labels or []))
            silent_label = (
                '🔇 Silent — shin not visible or unclear (omit shin orientation)'
                if singular
                else '🔇 Silent — shins not visible or unclear (omit shin orientation)'
            )
            first_direct = next((b for b in buckets if not b.get('variants')), None)
            if first_direct is not None:
                base_opt = next((o for o in result['options'] if o['id'] == first_direct['id']), None)
                silent_updates = {
                    **copy.deepcopy(base_opt.get('updates', {}) if base_opt else {}),
                    **reset,
                    _leg_pair_key(origin): None,
                    '_seated_shin_omitted': True,
                }
                silent_updates[clause_key] = seated_leg_tiers.strip_shin_clause(silent_updates.get(clause_key, ''))
            else:
                first_pair = buckets[0]
                first_cat = next((c for c in result['category_options'] if c['id'] == first_pair['id']), None)
                silent_updates = {
                    **copy.deepcopy(first_cat.get('updates', {}) if first_cat else {}),
                    **reset,
                    '_seated_shin_omitted': True,
                }
            silent_leaf = {
                'id': '__silent_default__',
                'label': silent_label,
                'updates': silent_updates,
            }
            result['options'].insert(0, copy.deepcopy(silent_leaf))
        if seated_leg_tiers.is_bend_page(origin, '', leaf_prompt_text) and result['options']:
            leaf = next((o for o in result['options'] if 'moderately' in o.get('label', '').lower()),
                        result['options'][0])
            silent_leaf = {**bend_silent, 'updates': {
                **copy.deepcopy(leaf.get('updates', {})), **reset,
                '_leg_bend_omitted': seated_leg_tiers.bend_signature(state)}}
            result['options'].insert(0, copy.deepcopy(silent_leaf))
        result['buckets'] = ([copy.deepcopy(silent_leaf)] if silent_leaf else []) + copy.deepcopy(buckets)
        result['ui_buckets'] = ([copy.deepcopy(silent_leaf)] if silent_leaf else []) + copy.deepcopy(buckets)
        result['prompt'] = leaf_prompt_text
        result = color_coding.decorate_node(result['id'], result)
        if shared_clause:
            if seated_leg_tiers.bend_omitted(state):
                shared_clause = seated_leg_tiers.strip_bend_clause(shared_clause + '.').rstrip('.')
            if shin_omissible and state.get('_seated_shin_omitted') and not is_shin_leaf:
                shared_clause = seated_leg_tiers.strip_shin_clause(shared_clause + '.').rstrip('.')
            result['shared_clause'] = shared_clause + ('' if shared_clause.endswith('.') else '.')
        if leaf_labels and len(leaf_labels) == len(buckets):
            by_id = {b['id']: disp for b, disp in zip(buckets, leaf_labels)}
            for collection in (result['ui_buckets'], result['buckets']):
                for b in collection:
                    disp = by_id.get(b['id'])
                    if disp:
                        b['display_label'] = disp
    else:
        # A short list needs no drill-down, but still clears any old route.
        for opt in result.get('options', []) + result.get('category_options', []):
            opt.setdefault('updates', {}).update(reset)
    # The selected parent tier already supplies the shared family words. Keep
    # full labels (used for captions and saved choices) intact; shorten only
    # the visible name plates on the next tier.
    if depth and chosen_labels and origin in ('torso_pitch', 'torso_lateral_and_arch', 'pelvis_orientation') and not (
        origin == 'pelvis_orientation' and used & {'pelvis_sagittal_tier', 'pelvis_lateral_tier'}
    ):
        parent = chosen_labels[-1].strip()
        if parent:
            parent_re = re.compile(r'^' + re.escape(parent) + r'(?=$|[\s,;:—–-])', re.I)
            for bucket in result.get('ui_buckets', []) + result.get('buckets', []):
                full = bucket.get('label', '')
                if not full:
                    continue
                short = parent_re.sub('', full, count=1).lstrip(' ,;:—–-')
                short = re.sub(r'^and\s+', '', short, flags=re.I)
                short = re.sub(r'\s*\([^()]*\)', '', short).split(' — ', 1)[0].strip(' ,;:—–-')
                if short and short != full:
                    bucket['display_label'] = short[0].upper() + short[1:]
    return result


def _build_tab_node_raw(tab: str, node_id: str, state: dict) -> dict:
    if node_id == "DONE":
        return {"id": "DONE", "title": "Completed", "prompt": "All steps in this tab are complete.", "options": []}
    if tab == "production":
        return production.node(node_id)
    tier = seated_leg_tiers.parse(node_id) if tab == 'pose' else None
    if tier:
        return _seated_leg_node(tier[0], tier[1], state)
    if node_id.startswith(limb_counts.COUNT_PREFIX):
        origin = node_id.removeprefix(limb_counts.COUNT_PREFIX)
        selection = state.get(limb_counts.key(origin))
        if not isinstance(selection, dict):
            return {"id": node_id, "title": "Choose how many", "prompt": "Choose the action again.",
                    "options": [{"id": "choose_again", "label": "Choose the action again",
                                 "updates": {limb_counts.key(origin): None}}]}
        unit = selection["unit"]
        options = []
        for count in ("one", "both"):
            variant = selection[count]
            options.append({"id": count, "label": ("One " + unit if count == "one" else "Both " + limb_counts.PLURAL[unit]),
                            "description": variant["label"], "updates": copy.deepcopy(variant["updates"]),
                            "original_option_id": variant["id"]})
        return color_coding.decorate_node(node_id, {"id": node_id, "title": "Choose how many",
                "prompt": "How many are involved in this action?", "options": options,
                "buckets": copy.deepcopy(options), "side_context": {"selected_template": selection["label"]}})
    if node_id.startswith("leg_side__"):
        origin = node_id.removeprefix("leg_side__")
        selection = state.get(_leg_pair_key(origin))
        raw = _get_raw_tab_node(tab, origin, state)
        raw_options = {opt["id"]: opt for opt in raw.get("options", [])}
        if origin == "standing_distal_orientation" and isinstance(selection, dict):
            independent = next((g for g in _independent_distal_groups(raw) if g["id"] == selection.get("id")), None)
            if independent:
                return _independent_distal_node(state, raw, independent)
        group = next((b for b in trees.build_leg_pair_buckets(raw.get("options", []))
                      if b.get("leg_split") and isinstance(selection, dict)
                      and _leg_pair_category_id(b) == selection.get("id")), None)
        options = []
        if group:
            first, second = group["variants"]
            shin_omitted = origin in seated_leg_tiers.SHIN_OMISSIBLE_ORIGINS and bool(state.get("_seated_shin_omitted"))
            clause_key = "straddling_leg_clause" if origin == "straddling_leg_details" else "sitting_leg_clause"
            try:
                neutral_updates = _unspecified_leg_updates(raw_options[first["id"]], raw_options[second["id"]], first["anchor"])
            except (KeyError, ValueError):
                neutral_updates = None
            if neutral_updates is not None:
                if shin_omitted and clause_key in neutral_updates:
                    neutral_updates[clause_key] = seated_leg_tiers.strip_shin_clause(neutral_updates[clause_key])
                options.append({"id": "__silent_default__",
                                "label": "🔇 Silent default — leave the leg unspecified (e.g. mirrored poses)",
                                "updates": neutral_updates})
            for variant in group["variants"]:
                old = raw_options.get(variant["id"])
                if not old:
                    continue
                anchor = variant["anchor"]
                part = "leg"
                if (origin == "standing_leg_details" and trees.compute_visibility_flags(state)["legs_visible"] == "thighs_only"
                        and re.search(r"\bleg shifted\b", old.get("updates", {}).get("standing_leg_clause", ""), re.IGNORECASE)):
                    part = "thigh"
                label = anchor.capitalize() + " " + part
                if origin == "standing_propped_surface":
                    opposite = {"left": "right", "right": "left", "near": "far", "far": "near",
                                "upper": "lower", "lower": "upper"}.get(anchor, "other")
                    label = f"{anchor.capitalize()} leg straight; {opposite} leg raised"
                elif (origin == "standing_leg_details" and state.get("standing_mode") in ("knee_pop", "glute_pop")
                      and variant["id"].startswith("kp_")):
                    opposite = _MIRRORED_ANCHORS.get(anchor, "other")
                    label = (f"{anchor.capitalize()} thigh vertical; {opposite} thigh angled"
                             if variant["id"].startswith("kp_crop_") else
                             f"{anchor.capitalize()} leg straight; {opposite} leg bent")
                elif origin == "standing_foot_stance":
                    part = " supporting foot" if variant["id"].startswith("foot_resting_on_") else " foot"
                    label = anchor.capitalize() + part
                elif origin == "standing_distal_orientation":
                    visibility = trees.compute_visibility_flags(state)
                    part = "foot" if visibility["feet_visible"] else "knee" if visibility["knees_visible"] else "thigh"
                    label = anchor.capitalize() + " " + part
                elif origin == "sitting_leg_details" and "_stg_" in variant["id"]:
                    opposite = _MIRRORED_ANCHORS.get(anchor, "other")
                    if "_stg_vfwd_" in variant["id"]:
                        label = f"{anchor.capitalize()} shin vertical; {opposite} shin forward"
                    elif "_stg_vbwd_" in variant["id"]:
                        label = f"{anchor.capitalize()} shin vertical; {opposite} shin back"
                    elif "_stg_fbwd_" in variant["id"]:
                        label = f"{anchor.capitalize()} shin forward; {opposite} shin back"
                var_updates = copy.deepcopy(old.get("updates", {}))
                if origin in seated_leg_tiers.SHIN_OMISSIBLE_ORIGINS:
                    var_updates.setdefault("_seated_shin_omitted", shin_omitted)
                if shin_omitted and clause_key in var_updates:
                    var_updates[clause_key] = seated_leg_tiers.strip_shin_clause(var_updates[clause_key])
                options.append({"id": "leg_anchor_" + anchor, "label": label,
                                "leg_side": trees.LEG_SIDE_CLASSES[anchor],
                                "updates": var_updates,
                                "original_option_id": variant["id"]})
        if origin == "standing_leg_details" and group:
            both = _both_forward_leg_option(state, group, raw_options)
            if both:
                options.append(both)
        if not options:
            # If upstream edits invalidated a saved/pending pair, return to the
            # category page rather than trapping an image on an empty node.
            options = [{"id": "choose_again", "label": "Choose the pose or tier again",
                        "updates": {_leg_pair_key(origin): None}}]
        node = {"id": node_id, "title": "Choose the affected leg",
                "prompt": "Choose the side for the selection shown below, not an earlier choice.",
                "options": options, "buckets": copy.deepcopy(options)}
        if not group:
            node["prompt"] = "The previous selection is no longer available. Choose the pose or tier again."
        if group:
            # This is exactly the plate selected on the preceding page.
            vid = group["variants"][0]["id"]
            concise = (_knee_cross_plate_label(vid)
                       if origin == "standing_leg_details" and state.get("root_posture", "standing") == "standing" else "")
            if not concise and origin == "sitting_leg_details" and "_stg_" in vid:
                concise = ("Vertical-forward" if "_stg_vfwd_" in vid
                           else "Vertical-back" if "_stg_vbwd_" in vid
                           else "Forward-back" if "_stg_fbwd_" in vid else "")
            if not concise and origin in seated_leg_tiers.SHIN_OMISSIBLE_ORIGINS and state.get("_seated_shin_omitted"):
                concise = seated_leg_tiers.strip_shin_clause(group["label"])
            node["side_context"] = {"selected_template": concise or group["label"]}
            if origin == "standing_distal_orientation":
                a, b = (raw_options[v["id"]].get("updates", {}) for v in group["variants"])
                direction_varies = any(a.get(k) != b.get(k) for k in ("standing_distal_inward", "standing_distal_outward"))
                prop_varies = a.get("standing_toes_propped") != b.get("standing_toes_propped")
                # Older saved same/other choices keep their original meaning.
                if direction_varies != prop_varies:
                    clauses = group["label"].split("; ", 1)
                    if len(clauses) == 1:
                        clauses.append("Toe support not visible")
                    vis = trees.compute_visibility_flags(state)
                    part = "foot" if vis["feet_visible"] else "knee" if vis["knees_visible"] else "thigh"
                    anchors = [v["anchor"] for v in group["variants"]]
                    hidden_direction = trees._secondary_hidden_leg_parts(state, part).intersection(anchors)
                    hidden_feet = trees._secondary_hidden_leg_parts(state, "foot").intersection(anchors)
                    lifted = trees._standing_effective_lifted_foot(state)
                    blocked_support = hidden_feet | ({lifted} if lifted in anchors else set())
                    node["simple_distal"] = {"anchors": anchors, "part": part, "clauses": clauses,
                                             "active_row": 0 if direction_varies else 1,
                                             "disabled_sides": [sorted(hidden_direction), sorted(blocked_support)]}
        if origin in seated_leg_tiers.ORIGINS and not state.get(seated_leg_tiers.key(origin, 0)):
            reset = {seated_leg_tiers.key(origin, i): None for i in range(seated_leg_tiers.MAX_DEPTH)}
            for opt in node['options']:
                opt.setdefault('updates', {}).update(reset)
            node['buckets'] = copy.deepcopy(node['options'])
        return color_coding.decorate_node(node_id, node)

    node = _get_raw_tab_node(tab, node_id, state)
    if tab == 'pose' and node_id == 'pose_action':
        for module in GROUP_MODULE_SETTINGS.get()['pose_action']:
            node['options'].append({'id': module['id'], 'label': module['label'],
                                    'description': module['caption'],
                                    'updates': {'pose_action_id': module['id'], 'pose_action_text': module['caption']}})
    if tab == "pose" and node_id == "arm_limb_holding":
        target = GRAB_PLATE_SETTINGS.get()
        grab_options = []
        if target:
            for oid, hands in zip(_GRAB_PLATE_IDS, ("one hand", "both hands")):
                clause = f", with {hands} grabbing {target}"
                grab_options.append({"id": oid, "label": clause, "updates": {"structural_arm_rule_bc": clause}})
            node.setdefault("options", []).extend(grab_options)
        node["custom_grab_plate"] = {"target": target, "options": grab_options}
    if tab == "pose" and node_id in ("torso_support_object", "torso_support_arm_target"):
        scope = "object" if node_id == "torso_support_object" else "arm"
        active_plates = SUPPORT_PLATE_SETTINGS.get(scope)
        id_key = "torso_support_object" if scope == "object" else "torso_support_arm_target"
        text_key = "torso_support_object_text" if scope == "object" else "torso_support_arm_target_text"
        stem_preview = (
            trees._torso_object_support_stem(state).lstrip(", ")
            if scope == "object"
            else trees._torso_arm_brace_prefix(
                trees._effective_torso_arm_count(state) or "one",
                state.get("torso_support_arm_part", "hand") or "hand",
            ).lstrip(", ")
        )
        injected = []
        for plate in active_plates:
            injected.append(
                {
                    "id": plate["id"],
                    "label": f"{plate['label']} ('{stem_preview}{plate['phrase']}')",
                    "display_label": plate["label"],
                    "hover_detail": f"Saved plate — {stem_preview}{plate['phrase']}",
                    "custom_support_plate": True,
                    "updates": {id_key: plate["id"], text_key: plate["phrase"]},
                }
            )
        saved_id = str(state.get(id_key, "") or "")
        saved_text = str(state.get(text_key, "") or "").strip()
        if (
            saved_id.startswith("custom_support_")
            and saved_text
            and not any(p["id"] == saved_id for p in active_plates)
        ):
            injected.append(
                {
                    "id": saved_id,
                    "label": f"{_auto_support_plate_label(scope, saved_text)} ('{stem_preview}{saved_text}')",
                    "display_label": _auto_support_plate_label(scope, saved_text),
                    "custom_support_plate": True,
                    "legacy_custom_support": True,
                    "updates": {id_key: saved_id, text_key: saved_text},
                }
            )
        opts = node.setdefault("options", [])
        custom_idx = next((i for i, o in enumerate(opts) if o.get("id") == "custom_surface"), len(opts))
        opts[custom_idx:custom_idx] = injected
        node["custom_support_plates"] = {"scope": scope, "plates": active_plates}
    # Group only genuinely equivalent one/both action choices. Raw historical
    # IDs remain in options for saved workspaces and external callers.
    count_groups = []
    if tab in ("pose", "camera") and not node_id.startswith("torso_support_"):
        node["options"], count_groups = limb_counts.groups(node_id, node.get("options", []))
        if count_groups or limb_counts.key(node_id) in state:
            for option in node["options"]:
                option.setdefault("updates", {})[limb_counts.key(node_id)] = None
    # This page already exists solely to choose one or both legs; don't
    # insert a redundant pose-selection step before its left/right answers.
    parsed_secondary = trees._secondary_node_id(node_id)
    already_side_page = node_id in ("standing_side_sway_side", "standing_stagger_side", "sitting_stagger_side", "standing_generic_side", "shoulder_tilt", "standing_split_torso_direction", "standing_split_bend", "sitting_crossed_over_leg", "sitting_lift_side", "sitting_knee_pop_side", "sitting_splay_side", "sitting_tilted_v_side", "sitting_knee_rotation", "sitting_foot_side", "torso_support_arm_count", "sitting_splay_vertical_side", "toe_support_side") or bool(parsed_secondary and parsed_secondary[0] == "count")
    buckets = (copy.deepcopy(node.get("options", [])) if already_side_page
               else trees.build_leg_pair_buckets(node.get("options", [])))
    has_pairs = any(b.get("leg_split") for b in buckets)
    categories = copy.deepcopy(node.get("category_options", []))
    if has_pairs or _leg_pair_key(node_id) in state:
        # Keep direct original options as a backwards-compatible API for old
        # workspaces and callers; the UI renders only the new category buckets.
        for opt in node.get("options", []):
            opt.setdefault("updates", {})[_leg_pair_key(node_id)] = None
    if has_pairs:
        for bucket in buckets:
            if bucket.get("leg_split"):
                group_id = _leg_pair_category_id(bucket)
                bucket["id"] = group_id
                bucket["pose_class"] = _pose_bucket_class(bucket["variants"][0]["id"], state)
                if tab == "pose" and node_id == "standing_leg_details" and state.get("root_posture", "standing") == "standing":
                    compact = _knee_cross_plate_label(bucket["variants"][0]["id"])
                    if compact:
                        bucket["label"] = compact
                categories.append({"id": group_id, "label": bucket["label"],
                                   "updates": {_leg_pair_key(node_id): {"id": group_id}}})
            elif bucket.get("id") != "__silent_default__":
                bucket.pop("leg_side", None)
                bucket["pose_class"] = _pose_bucket_class(bucket.get("id", ""), state)
    # Hip-cock is selected later with the pelvis, not as a second version of
    # an otherwise identical standing geometry. Keep historical IDs in the
    # raw options for saved paths and API compatibility.
    if tab == "pose" and node_id == "standing_archetype":
        node["ui_buckets"] = [b for b in buckets if "hip_cock" not in b.get("id", "")]
    if tab == "pose" and node_id == "standing_leg_details" and state.get("root_posture", "standing") == "standing":
        def posthoc_bucket(bucket):
            if bucket.get("id", "").startswith("choose_module_") and "hip_cock" in bucket["id"]:
                return False
            variants = bucket.get("variants", [bucket])
            # Cropped cross offers the same squeeze twice; retain the neutral
            # version and its side-pair mechanics, not the old hip-cock copy.
            return not any(v.get("id", "").startswith("tu_thigh_squeeze_")
                           and not v["id"].startswith(("tu_thigh_squeeze_no_hc_", "tu_thigh_squeeze_cropped_"))
                           for v in variants)
        node["ui_buckets"] = [b for b in buckets if posthoc_bucket(b)]
    # Keep the established named standing-pose colors on the entry page too,
    # not only on later pages that happen to contain mirrored leg pairs.
    if tab == "pose" and node_id == "standing_archetype":
        for bucket in buckets:
            if bucket.get("id") != "__silent_default__":
                pose_class = _pose_bucket_class(bucket.get("id", ""), state)
                if pose_class != "general":
                    bucket["pose_class"] = pose_class
    if tab == "pose" and node_id == "arm_configuration" and trees.compute_visibility_flags(state)["legs_visible"] != "none":
        for bucket in buckets:
            if bucket.get("id") != "__silent_default__":
                bucket["brace_class"] = _arm_bracing_class(bucket.get("id", ""))
                bucket.pop("pose_class", None)
    if tab == "pose" and node_id == "sitting_rear_brace":
        for bucket in buckets:
            if bucket.get("id") != "__silent_default__":
                bucket["brace_class"] = _arm_bracing_class(bucket.get("id", ""))
                bucket.pop("pose_class", None)
    if tab == "pose" and node_id == "standing_distal_orientation":
        independent = _independent_distal_groups(node)
        replaced = {_leg_pair_category_id(g[key]) for g in independent for key in ("first_bucket", "second_bucket")}
        by_first = {_leg_pair_category_id(g["first_bucket"]): g for g in independent}
        ui_buckets = []
        for bucket in buckets:
            group = by_first.get(bucket.get("id"))
            if group:
                ui_buckets.append({"id": group["id"], "label": group["label"], "leg_split": True,
                                   "pose_class": _pose_bucket_class(group["id"], state)})
            elif bucket.get("id") not in replaced:
                ui_buckets.append(bucket)
        for g in independent:
            categories.append({"id": g["id"], "label": g["label"],
                               "updates": {_leg_pair_key(node_id): {"id": g["id"]}}})
        raw_options = {opt["id"]: opt for opt in node.get("options", [])}
        independent_by_id = {g["id"]: g for g in independent}
        for bucket in ui_buckets:
            if bucket["id"] == "__silent_default__":
                continue  # Omit-the-whole-step is not a direction selection.
            group = independent_by_id.get(bucket["id"])
            variant = (group["first_bucket"]["variants"][0]["id"] if group else
                       bucket["variants"][0]["id"] if bucket.get("variants") else bucket["id"])
            original = raw_options.get(variant)
            if original:
                bucket["direction_class"] = _distal_direction_class(original.get("updates", {}))
                bucket.pop("pose_class", None)
        # Stable ordering keeps the existing toe-support order within each
        # opening-direction group and keeps the silent default at the top.
        ui_buckets.sort(key=lambda b: 0 if b["id"] == "__silent_default__" else _DISTAL_DIRECTION_ORDER.get(b.get("direction_class"), 99))
        node["ui_buckets"] = ui_buckets
    # Keep legacy bend-specific choices addressable for saved workspaces and
    # pending side pages, but show only the new bend-independent categories.
    if tab == "pose" and node_id == "standing_leg_details":
        legacy = {o["id"] for o in node.get("options", []) if o.get("legacy_step_bend")}
        legacy.update(o["id"] for o in node.get("options", [])
                      if state.get("root_posture", "standing") == "standing" and o["id"].startswith(("sm_staggered_", "tu_staggered_")))
        legacy.update(o["id"] for o in node.get("options", []) if o.get("legacy_split_side") or o.get("legacy_cropped_cross") or o.get("legacy_knee_cross_overlap"))
        if state.get("root_posture", "standing") == "standing" and state.get("standing_mode") in trees._GENERIC_STANDING_MODES:
            # Older combined width/detail IDs remain replayable but new batch
            # selections start with the simple stance, then its details.
            legacy.update(o["id"] for o in node.get("options", []) if o["id"].startswith(
                ("sm_", "hc_partial_overlap_", "tu_vert_", "tu_fwd", "tu_both_angled_forward", "tu_flush_together", "tu_flush_forward_pitch", "thigh_crop_shift_", "gen_")))
        if state.get("root_posture", "standing") == "standing" and state.get("standing_mode") == "side_sway":
            legacy.update(o["id"] for o in node.get("options", []) if o["id"].startswith("sw_"))
        if legacy:
            node["ui_buckets"] = [b for b in node.get("ui_buckets", buckets) if not any(v["id"] in legacy for v in b.get("variants", []))
                                  and b.get("id") not in legacy]
    if node_id == "arm_limb_holding":
        node["ui_buckets"] = [b for b in buckets if b.get("id") not in _GRAB_PLATE_IDS]
    if trees._surface_node_origin(node_id) or trees._surface_detail_node_origin(node_id):
        hidden = {o["id"] for o in node.get("options", []) if o.get("legacy_surface")} | {"other"}
        node["ui_buckets"] = [b for b in node.get("ui_buckets", buckets) if b.get("id") not in hidden]
    if tab == "pose" and node_id in ("sitting_archetype", "sitting_surface", "sitting_leg_details", "sitting_crossed_module", "sitting_foot_stance", "torso_pitch", "torso_lateral_and_arch", "torso_support_object", "torso_support_arm_target", "kneeling_dog_menu"):
        legacy_ids = {
            o["id"] for o in node.get("options", [])
            if o.get("legacy_sitting_archetype")
            or o.get("legacy_sitting_surface")
            or o.get("legacy_kneeling")
            or o.get("legacy_sitting_crossed")
            or o.get("legacy_sitting_low_legs")
            or o.get("legacy_sitting_foot_stagger")
            or o.get("legacy_torso_pitch")
            or o.get("legacy_torso_lateral")
            or o.get("legacy_custom_support")
        }
        if legacy_ids:
            node["ui_buckets"] = [
                b for b in node.get("ui_buckets", buckets)
                if b.get("id") not in legacy_ids and not any(v["id"] in legacy_ids for v in b.get("variants", []))
            ]
    if tab == "pose" and node_id == "standing_archetype":
        node.setdefault("modifiers", []).extend([
            {"id": "pose_dance", "label": "Dance", "description": "Add dance to the selected pose description."},
            {"id": "pose_locomotion", "label": "Locomotion", "description": "Walking: use the simplified leg, foot and torso choices."},
        ])
    if tab == "pose" and node_id == "sitting_archetype":
        node.setdefault("modifiers", []).insert(0, {
            "id": "sitting_quarantined",
            "label": "Quarantine",
            "description": "Mark misplaced images so the Pose workflow ignores them and won't pull back to this page.",
        })
    if tab == "pose" and node_id in ("sitting_crossed_module", "sitting_crossed_recline"):
        node.setdefault("modifiers", []).append({
            "id": "sitting_crossed_under_thigh",
            "label": "Under-thigh exposed",
            "description": "Combine under-thigh cross with the chosen module (e.g. leg-hook under-thigh cross).",
        })
    if (tab == "pose" and state.get("primary_framing") == "Knee-up framing"
            and (node_id.endswith("_archetype") or node_id == "sitting_ledge_menu" or node_id.endswith("_leg_details")
                 or node_id in ("sitting_thigh_lift_detail", "sitting_leg_lift_detail", "sitting_knee_pop_detail", "sitting_spread_detail", "sitting_splay_detail", "sitting_m_spread_detail", "sitting_hip_sit_detail", "sitting_perch_sit_detail", "sitting_tilted_v_side", "sitting_tilted_v_detail"))):
        node.setdefault("modifiers", []).append({"id": "knee_up_knees_visible", "label": "Knees visible",
            "description": "Uncheck when the knees are outside the image or hidden. Leg choices then describe visible thighs only."})
    if (tab == "pose" and node_id == "standing_leg_details"
            and state.get("standing_mode") in ("leg_lift", "knee_lift")
            and trees.compute_visibility_flags(state)["feet_visible"]):
        node.setdefault("modifiers", []).append({"id": "standing_wall_braced",
            "label": "Raised foot against a vertical surface",
            "description": "Names the pose wall-braced leg-lift; choose the leg lift separately."})
    if (tab == "pose" and (node_id == "standing_lift_height" or
            (node_id == "standing_leg_details" and state.get("standing_mode") in ("leg_lift", "knee_lift")))
            and trees.compute_visibility_flags(state)["legs_visible"] != "none"):
        controls = [{"key": "standing_lift_thigh", "label": "Lifted thigh",
                     "choices": [{"id": "", "label": "Unspecified / no added thigh lift"},
                                 {"id": "forward", "label": "Angled forward"},
                                 {"id": "level", "label": "Raised level"},
                                 {"id": "drawn_up", "label": "Drawn up"}]}]
        if trees.compute_visibility_flags(state)["knees_visible"]:
            controls.append({"key": "standing_lift_knee_bend", "label": "Lifted knee bend",
                             "choices": [{"id": "", "label": "Unspecified / keep existing bend"},
                                         {"id": "slightly", "label": "Slightly bent"},
                                         {"id": "moderately", "label": "Moderately bent"},
                                         {"id": "sharply", "label": "Sharply bent"}]})
        if node_id == "standing_lift_height":
            controls = [c for c in controls if trees._standing_lift_target(state,
                        "knee" if c["key"] == "standing_lift_knee_bend" else "thigh") != "none"]
        node["lift_mechanics_controls"] = controls
    if node_id == "standing_split_bend":
        node["ui_buckets"] = []
    if count_groups:
        member = {g[count]["id"]: g for g in count_groups for count in ("one", "both")}
        count_categories = []
        for group in count_groups:
            # Do not copy the reset added to original choices into the later
            # count choice: it is the persisted route back through this page.
            variants = {count: {**copy.deepcopy(group[count]),
                        "updates": {k: copy.deepcopy(v) for k, v in group[count]["updates"].items()
                                    if k != limb_counts.key(node_id)}} for count in ("one", "both")}
            selection = {"id": group["id"], "unit": group["unit"], "label": group["label"], **variants}
            count_categories.append({"id": group["id"], "label": group["label"],
                                     "updates": {limb_counts.key(node_id): selection}})
        categories.extend(count_categories)
        # Each grouped action gets one visible plate. The dynamic grabbing
        # action is rendered in its configurable plate below, not twice.
        displayed = node.get("ui_buckets", buckets)
        ordered, emitted = [], set()
        for bucket in displayed:
            group = member.get(bucket.get("id"))
            if not group:
                ordered.append(bucket)
            elif group["id"] not in emitted:
                emitted.add(group["id"])
                category = next(c for c in count_categories if c["id"] == group["id"])
                display = {"id": category["id"], "label": category["label"]}
                for name in ("brace_class", "pose_class", "color_family", "color_slot"):
                    if name in bucket:
                        display[name] = bucket[name]
                ordered.append(display)
        node["ui_buckets"] = ordered
        if node_id == "arm_limb_holding" and node.get("custom_grab_plate"):
            custom = next((c for c in count_categories if c["id"] == "limb_count_group__custom_grab_both_hands"), None)
            node["custom_grab_plate"]["count_option"] = custom
    node["category_options"] = categories
    node["buckets"] = buckets
    node = color_coding.decorate_node(node_id, node)
    if tab == "pose" and node_id in _POSE_ARCHETYPE_NODES:
        _decorate_pose_archetype_plates(node)
    if tab == 'pose' and node_id in seated_leg_tiers.ORIGINS and not state.get('_seated_leg_bypass'):
        node = _seated_leg_node(node_id, 0, state, node)
    return node


def _build_tab_node_uncached(tab: str, node_id: str, state: dict) -> dict:
    node = _build_tab_node_raw(tab, node_id, state)
    return concise_labels.decorate_node(tab, node_id, node, state)


def _get_tab_node_cached_ref(tab: str, node_id: str, state: dict) -> dict:
    if node_id == "DONE":
        return {"id": "DONE", "title": "Completed", "prompt": "All steps in this tab are complete.", "options": []}
    cache_key = _tab_node_cache_key(tab, node_id, state)
    if cache_key is None:
        return _build_tab_node_uncached(tab, node_id, state)
    with _TAB_NODE_CACHE_LOCK:
        cached = _TAB_NODE_CACHE.get(cache_key)
        if cached is not None:
            _TAB_NODE_CACHE.move_to_end(cache_key)
            return cached
    built = _build_tab_node_uncached(tab, node_id, state)
    with _TAB_NODE_CACHE_LOCK:
        _TAB_NODE_CACHE[cache_key] = built
        _TAB_NODE_CACHE.move_to_end(cache_key)
        while len(_TAB_NODE_CACHE) > _TAB_NODE_CACHE_MAX:
            _TAB_NODE_CACHE.popitem(last=False)
    return built


def get_tab_node(tab: str, node_id: str, state: dict) -> dict:
    return copy.deepcopy(_get_tab_node_cached_ref(tab, node_id, state))


_DEFAULT_GET_TAB_NODE = get_tab_node


def _get_tab_node_readonly(tab: str, node_id: str, state: dict) -> dict:
    if get_tab_node is not _DEFAULT_GET_TAB_NODE:
        return get_tab_node(tab, node_id, state)
    return _get_tab_node_cached_ref(tab, node_id, state)


def _custom_surface_value(value: str) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Enter a single-line object name beginning with a or an.")
    value = value.strip()
    if len(value) > 200 or not re.fullmatch(r"(?:a|an)\s+\S(?:.*\S)?", value, re.IGNORECASE):
        raise ValueError("Enter an object beginning with a or an, for example: a reclining chair.")
    return "custom:" + value


def _customize_surface_option(node_id: str, option_id: str, option: dict, value: str | None) -> dict:
    if option_id == "custom_surface" and node_id in ("torso_support_object", "torso_support_arm_target"):
        phrase = (
            _normalize_support_object_phrase(value)
            if node_id == "torso_support_object"
            else _normalize_support_arm_phrase(value)
        )
        option = copy.deepcopy(option)
        id_key = "torso_support_object" if node_id == "torso_support_object" else "torso_support_arm_target"
        text_key = "torso_support_object_text" if node_id == "torso_support_object" else "torso_support_arm_target_text"
        option["updates"][id_key] = "custom_surface"
        option["updates"][text_key] = phrase
        option["label"] = "Custom (one-off) — " + phrase
        return option
    origin = "sitting_surface" if node_id == "sitting_surface" else trees._surface_any_node_origin(node_id)
    if option_id != "custom_surface" or not origin:
        return option
    value = _custom_surface_value(value)
    option = copy.deepcopy(option)
    is_detail = bool(trees._surface_detail_node_origin(node_id))
    key = trees._surface_detail_key(origin) if is_detail else trees._surface_object_key(origin)
    option["updates"][key] = value
    if not is_detail:
        option["updates"][trees._surface_group_key(origin)] = ""
        option["updates"][trees._surface_detail_key(origin)] = ""
    option["label"] = "Custom object — " + value[len("custom:"):]
    return option


def _validate_foot_lift_and_toes(lift: str, toes: str) -> None:
    if lift not in (None, "none") and (toes == "both" or toes == lift):
        raise ValueError("A lifted foot cannot also be propped on its toes. Choose the other foot or no toe support.")


def _node_choices(node: dict) -> list:
    return node.get("options", []) + node.get("category_options", [])


def advance_tab_node(tab: str, current_node_id: str, state: dict) -> str:
    tier = seated_leg_tiers.parse(current_node_id) if tab == 'pose' else None
    if tier or (tab == 'pose' and current_node_id in seated_leg_tiers.ORIGINS):
        origin, depth = tier if tier else (current_node_id, 0)
        if (origin == 'pelvis_orientation' and depth == 3
                and state.get(seated_leg_tiers.key(origin, depth))):
            return _advance_tab_base(tab, origin, state)
        if (origin == 'pelvis_orientation' and depth == 1
                and state.get(seated_leg_tiers.key(origin, depth))
                and state.get('pelvis_lateral_tilt')
                and state.get('pelvis_sagittal') == 'Upright'):
            return _advance_tab_base(tab, origin, state)
        if state.get(seated_leg_tiers.key(origin, depth)):
            return seated_leg_tiers.node_id(origin, depth + 1)
        if isinstance(state.get(_leg_pair_key(origin)), dict):
            return 'leg_side__' + origin
        return _advance_tab_base(tab, origin, state)
    if current_node_id.startswith(limb_counts.COUNT_PREFIX):
        origin = current_node_id.removeprefix(limb_counts.COUNT_PREFIX)
        if not state.get(limb_counts.key(origin)):
            return origin
        return _advance_tab_base(tab, origin, state)
    if isinstance(state.get(limb_counts.key(current_node_id)), dict):
        return limb_counts.COUNT_PREFIX + current_node_id
    if current_node_id.startswith("leg_side__"):
        origin = current_node_id.removeprefix("leg_side__")
        if not state.get(_leg_pair_key(origin)):
            return origin
        return _advance_tab_base(tab, origin, state)
    if isinstance(state.get(_leg_pair_key(current_node_id)), dict):
        return "leg_side__" + current_node_id
    return _advance_tab_base(tab, current_node_id, state)


def _advance_tab_base(tab: str, current_node_id: str, state: dict) -> str:
    if tab == "camera":
        nxt = trees.resolve_next_node_id(current_node_id, state)
        if nxt in CAMERA_FLOW or trees._secondary_node_id(nxt):
            return nxt
        if current_node_id == "camera_perspective":
            return "secondary_figure"
        return "DONE"
    if current_node_id == POSE_START:
        pf = state.get("root_posture") or state.get("posture_family", "standing")
        mapping = {
            "standing": "standing_archetype", "bending_over": "bending_over_archetype",
            "nadir_undershot": "nadir_undershot_archetype", "pelvic_undershot": "nadir_undershot_archetype",
            "crouching": "crouching_archetype", "kneeling": "kneeling_archetype",
            "sitting": "sitting_archetype", "straddling": "straddling_archetype",
            "lying_back": "lying_on_back_archetype", "lying_on_back": "lying_on_back_archetype",
            "lying_side": "lying_on_side_archetype", "lying_on_side": "lying_on_side_archetype",
            "lying_stomach": "lying_on_stomach_archetype", "lying_on_stomach": "lying_on_stomach_archetype",
        }
        return mapping.get(pf, "standing_archetype")
    nxt = trees.resolve_next_node_id(current_node_id, state)
    if nxt in CAMERA_FLOW or trees._secondary_node_id(nxt) or nxt == "DONE":
        return "DONE"
    return nxt


def _pretty_token(val: str) -> str:
    if not val:
        return ""
    return str(val).replace("_", "-").title()


def _extract_context_features(node_id: str, st: dict) -> dict:
    arch = ""
    for k in ARCHETYPE_KEYS:
        if st.get(k):
            arch = _pretty_token(st[k])
            break
    try:
        pairs = trees.get_leg_pair_labels(st)
        leg_mode = {"left": "L/R", "near": "Near/Far", "upper": "Upper/Lower"}.get(pairs[0], "L/R")
    except Exception:
        leg_mode = "L/R"

    vis_parts = []
    if st.get("thighs_visible") is False:
        vis_parts.append("No-Legs")
    elif st.get("shins_visible") is False:
        vis_parts.append("Thighs-Up")
    elif st.get("feet_visible") is False:
        vis_parts.append("No-Feet")

    return {
        "posture": _pretty_token(st.get("root_posture") or st.get("posture_family", "")),
        "archetype": arch,
        "propped": _pretty_token(st.get("propped_surface") or ("Propped" if st.get("is_propped") else "")),
        "surface": _pretty_token(st.get("sitting_surface", "")),
        "leg_mode": leg_mode,
        "bracket": _pretty_token(st.get("camera_bracket", "")),
        "elevation": _pretty_token(st.get("elevation_group", "")),
        "framing": _pretty_token(st.get("framing", "")),
        "vis": "/".join(vis_parts),
        "arm_cfg": _pretty_token(st.get("arm_configuration") or st.get("arm_hold_target") or ""),
        "sec_fig": _pretty_token(st.get("secondary_figure_mode", "")),
    }


def _compute_node_filter_entry(node_id: str, tab: str, st: dict) -> tuple[str, dict, str]:
    base_key = _tab_node_cache_key(tab, node_id, st) if get_tab_node is _DEFAULT_GET_TAB_NODE else None
    if base_key is not None:
        with _TAB_NODE_CACHE_LOCK:
            cached = _FILTER_DISPLAY_CACHE.get(base_key)
            if cached is not None:
                _FILTER_DISPLAY_CACHE.move_to_end(base_key)
                return cached[0], dict(cached[1]), cached[2]
    try:
        node_def = _get_tab_node_readonly(tab, node_id, st)
    except Exception:
        node_def = {"options": []}
    display_options = [
        {key: opt[key] for key in ("id", "label", "display_label", "leg_side", "leg_split", "variants", "pose_class", "direction_class", "brace_class", "color_family", "color_slot") if key in opt}
        for opt in node_def.get("ui_buckets", node_def.get("buckets", node_def.get("options", [])))
    ]
    # The add-another step includes the image's completed details in its
    # prompt; don't group images whose displayed summaries differ.
    display_signature = json.dumps([display_options, node_def.get("foot_lift_choices", []), node_def.get("independent_distal"), node_def.get("simple_distal"), node_def.get("split_bend_controls"),
                                    node_def.get("prompt", "") if node_id.startswith("secondary_detail_more_") else ""],
                                   sort_keys=True, ensure_ascii=False)
    feats = _extract_context_features(node_id, st)
    parsed_seated_tier = seated_leg_tiers.parse(node_id) if tab == "pose" else None
    if parsed_seated_tier:
        feats["seated_tier"] = node_def.get("side_context", {}).get("selected_template", "")

    # On leg/surface detail nodes, also separate by upstream archetype so categories never mix
    extra_key = ""
    if any(tag in node_id for tag in ("_leg_details", "_foot_stance", "_shin_details", "_surface", "_hip_cock")):
        extra_key = f"{feats['posture']}:{feats['archetype']}:{feats['propped']}:{feats['surface']}"
    if parsed_seated_tier:
        origin_t, depth_t = parsed_seated_tier
        tier_tokens = ":".join(str(st.get(seated_leg_tiers.key(origin_t, i)) or "") for i in range(depth_t))
        extra_key = f"{extra_key}:tier={tier_tokens}:{feats.get('seated_tier', '')}"

    sig_str = f"{extra_key}|{display_signature}"
    gid = hashlib.md5(sig_str.encode("utf-8")).hexdigest()[:8]
    first_lbl = node_def["options"][0].get("label", "Group") if node_def.get("options") else ""
    if base_key is not None:
        with _TAB_NODE_CACHE_LOCK:
            _FILTER_DISPLAY_CACHE[base_key] = (gid, dict(feats), first_lbl)
            _FILTER_DISPLAY_CACHE.move_to_end(base_key)
            while len(_FILTER_DISPLAY_CACHE) > _FILTER_DISPLAY_CACHE_MAX:
                _FILTER_DISPLAY_CACHE.popitem(last=False)
    return gid, feats, first_lbl


def _compute_node_filter_groups(node_id: str, tab: str, items_at_node: list[tuple[str, dict]]) -> dict[str, tuple[str, str]]:
    """
    Returns {img_name: (group_id, group_label)} for all images sitting at `node_id`.
    Groups images by the exact left-panel option set they produce + active archetype on detail nodes.
    """
    if len(items_at_node) <= 1 or node_id in ("DONE", POSE_START, CAMERA_START):
        return {name: ("all", "All") for name, _ in items_at_node}

    raw_groups: dict[str, list[tuple[str, dict, dict, str]]] = {}
    for name, st in items_at_node:
        gid, feats, first_lbl = _compute_node_filter_entry(node_id, tab, st)
        raw_groups.setdefault(gid, []).append((name, st, feats, first_lbl))

    if len(raw_groups) <= 1:
        return {name: ("all", "All") for name, _ in items_at_node}

    # Find which feature keys actually vary across the groups at this node
    feat_keys = ["posture", "archetype", "propped", "surface", "seated_tier", "leg_mode", "bracket", "elevation", "framing", "vis", "arm_cfg", "sec_fig"]
    varying_keys = []
    for fk in feat_keys:
        vals = {entries[0][2].get(fk, "") for entries in raw_groups.values()}
        if len(vals) > 1:
            varying_keys.append(fk)

    result: dict[str, tuple[str, str]] = {}
    used_labels: dict[str, int] = {}

    for gid, entries in raw_groups.items():
        sample_feats = entries[0][2]
        sample_first_lbl = entries[0][3]
        parts = [sample_feats[k] for k in varying_keys if sample_feats.get(k)]
        if not parts:
            # Fallback to archetype or first option label
            if sample_feats.get("archetype"):
                parts.append(sample_feats["archetype"])
            elif sample_first_lbl:
                parts.append(sample_first_lbl[:28] + ("…" if len(sample_first_lbl) > 28 else ""))
            else:
                parts.append(f"Group {gid[:4]}")

        label = " • ".join(parts)
        if label in used_labels:
            used_labels[label] += 1
            label = f"{label} #{used_labels[label]}"
        else:
            used_labels[label] = 1

        for name, _, _, _ in entries:
            result[name] = (gid, label)

    return result


# Choice metadata supplements the existing state; older workspaces have no
# provenance, so infer only a uniquely supported option and mark the rest as
# unknown rather than attributing an arbitrary bucket to the image.
def _choice_entry(node, opt):
    return {"node_id": node["id"], "title": node.get("title", node["id"]),
            "option_id": opt["id"] if opt else None,
            "label": opt.get("label", "") if opt else "Previous choice not identifiable",
            "updates": copy.deepcopy(opt.get("updates", {})) if opt else {}}


def _infer_choice(node, state):
    opts = node.get("options", [])
    # Only keys which distinguish options can identify a selection. Ignoring
    # unrelated reset fields also handles later steps overwriting shared keys.
    keys = {k for o in opts for k in o.get("updates", {})}
    distinctive = {k for k in keys if len({json.dumps(o.get("updates", {}).get(k, "__absent__"), sort_keys=True) for o in opts}) > 1}
    scored = []
    for opt in opts:
        updates = opt.get("updates", {})
        relevant = [(k, v) for k, v in updates.items() if k in distinctive and k in state]
        if not relevant:
            continue
        matches = sum(state[k] == v for k, v in relevant)
        conflicts = len(relevant) - matches
        if matches and not conflicts:
            scored.append((matches, opt))
    if not scored:
        return None
    best = max(score for score, _ in scored)
    winners = [o for score, o in scored if score == best]
    if len(winners) != 1:
        return None
    winner = winners[0]
    # A value absent from another option is not proof that option was not
    # chosen: it may simply have left an older value untouched.
    observed = {k for k, v in winner.get("updates", {}).items() if k in state and state[k] == v}
    for other in opts:
        if other is winner:
            continue
        if not any(k in other.get("updates", {}) and other["updates"][k] != winner["updates"][k] for k in observed):
            return None
    return winner


def _choice_path(rec, tab):
    """Completed steps in the current route, never including its pending step."""
    st = rec["state"]
    current = rec["camera_node_id" if tab == "camera" else "pose_node_id"]
    saved = rec.get("choices", {}).get(tab, {})
    node_id = CAMERA_START if tab == "camera" else POSE_START
    seen = set()
    entries = []
    while node_id != "DONE" and node_id != current and node_id not in seen:
        seen.add(node_id)
        try:
            node = get_tab_node(tab, node_id, st)
            entry = copy.deepcopy(saved.get(node_id))
            if not isinstance(entry, dict):
                inferred = _infer_choice(node, st)
                group_page = trees.kneel_group_page(st.get("pose_archetype"))
                menu_page = trees.kneel_menu_page(st)
                if node_id == "kneeling_archetype" and menu_page:
                    plate = trees.KNEEL_MENU_PAGES[menu_page][0]
                    inferred = next((o for o in node.get("options", []) if o.get("id") == plate), None)
                elif node_id in trees.KNEEL_MENU_PAGES and group_page:
                    plate = trees.KNEEL_GROUP_PAGES[group_page][0]
                    inferred = next((o for o in node.get("options", []) if o.get("id") == plate), None)
                elif node_id == "sitting_archetype" and trees.is_ledge_menu_pose(st):
                    inferred = next((o for o in node.get("options", []) if o.get("id") == "sit_ledge_menu"), None)
                elif inferred is None and trees.is_kneel_page(node_id):
                    # Older captions worded some types differently.
                    matches = [o for o in node.get("options", [])
                               if o.get("updates", {}).get("pose_archetype") == st.get("pose_archetype")]
                    inferred = matches[0] if len(matches) == 1 else None
                if inferred is None and node_id == "sitting_knee_rotation" and "sitting_knee_rot_inward" not in st and "sitting_knee_rot_outward" not in st:
                    inferred = next((o for o in node.get("options", []) if o.get("id") == "__silent_default__"), None)
                if inferred is None and node_id in ("sitting_overhang_view", "crouching_overhang_view"):
                    # Saved before this page existed: the old "Air gapped" tick answers it.
                    want = "sit_overhang_legs_visible" if st.get("sitting_air_gapped") else "sit_overhang_inner_only"
                    inferred = next((o for o in node.get("options", []) if o.get("id") == want), None)
                if inferred is None and node_id == "kneeling_feet_cross" and "kneeling_feet_crossed" not in st:
                    inferred = next((o for o in node.get("options", []) if o.get("id") == "kn_feet_not_crossed"), None)
                if inferred is None and node_id == "sitting_stagger" and "sitting_stagger_tier" not in st:
                    inferred = next((o for o in node.get("options", []) if o.get("id") == "__silent_default__"), None)
                if inferred is None and node_id == "sitting_lower_cross_tier" and "sitting_lower_cross_tier" not in st:
                    inferred = next((o for o in node.get("options", []) if o.get("id") == "__silent_default__"), None)
                if inferred is None and node_id == "pelvis_leg_regime" and "pelvis_side_stack" not in st:
                    want_stack = trees.resolve_leg_anchor_mode(st) == "upper_lower"
                    inferred = next(
                        (o for o in node.get("options", []) if o.get("updates", {}).get("pelvis_side_stack") is want_stack),
                        None,
                    )
                entry = _choice_entry(node, inferred)
                entry["inferred"] = True
            # Present the current front-step label for a saved generated
            # choice: the supporting leg is now a silent pose assumption.
            oid = str(entry.get("option_id") or "")
            if (tab == "pose" and node_id == "standing_leg_details"
                    and st.get("root_posture", "standing") == "standing"
                    and st.get("pose_archetype") == "standing_front_step"
                    and oid.startswith(("fs_", "leg_pair__fs_"))):
                current_opt = next((o for o in _node_choices(node) if o.get("id") == oid), None)
                if current_opt:
                    entry["label"] = current_opt.get("label", entry.get("label", ""))
            # Saved knee-cross labels used to imply a step. Show the corrected
            # label while leaving the underlying saved choice unchanged.
            if (tab == "pose" and node_id == "standing_leg_details"
                    and st.get("root_posture", "standing") == "standing"
                    and st.get("pose_archetype") in ("standing_knee_cross", "standing_knee_cross_hip_tilt")
                    and oid.startswith(("r4_knee_cross_", "leg_pair__r4_knee_cross_"))):
                current_opt = next((o for o in _node_choices(node) if o.get("id") == oid), None)
                if current_opt:
                    entry["label"] = current_opt.get("label", entry.get("label", ""))
            # Older saved choice histories predate the structured side-sway
            # shift tier. Recover it from the exact recorded option ID so a
            # later upstream edit can replay the completed choice faithfully.
            if node_id == "standing_leg_details" and str(entry.get("option_id", "")).startswith("sw_"):
                updates = entry.setdefault("updates", {})
                if "standing_side_sway_shift_tier" not in updates:
                    opt = next((o for o in node.get("options", []) if o.get("id") == entry["option_id"]), None)
                    if opt and "standing_side_sway_shift_tier" in opt.get("updates", {}):
                        updates["standing_side_sway_shift_tier"] = opt["updates"]["standing_side_sway_shift_tier"]
            entry["node_id"] = node_id
            entry["title"] = node.get("title", node_id)
            if tab == "pose" and node_id == "standing_archetype":
                entry["pose_modifiers"] = (["dance"] if st.get("pose_dance") else []) + (["locomotion"] if st.get("pose_locomotion") else [])
            if tab == "pose" and node_id == "pelvis_orientation":
                entry["pose_modifiers"] = ["side-sway"] if st.get("pelvis_side_sway", False) else []
            if tab == "pose" and node_id == "shoulder_tilt":
                entry["pose_modifiers"] = [word for key, word in (("head_tilted", "head tilted"),
                                                                 ("shoulder_rotated", "rotated shoulders"))
                                          if st.get(key, False)]
            if tab == "pose" and node_id in ("standing_lift_height", "standing_leg_details") and st.get("standing_wall_braced"):
                entry["pose_modifiers"] = ["foot braced against a vertical surface"]
            if (
                tab == "pose"
                and node_id == "sitting_crossed_module"
                and st.get("sitting_crossed_under_thigh")
                and trees._split_sitting_crossed_module(st.get("sitting_crossed_module", ""))[0] != "under-thigh cross"
            ):
                entry["pose_modifiers"] = ["under-thigh"]
            if tab == "pose" and node_id == "standing_distal_orientation":
                lift = st.get("standing_lifted_foot", "none")
                entry["pose_modifiers"] = (["one foot lifted" if lift == "unspecified" else f"{lift} foot lifted"]
                                           if lift != "none" else [])
            entries.append(entry)
            node_id = advance_tab_node(tab, node_id, st)
        except (KeyError, ValueError):
            break
    # An old workspace may have been reset directly to a node that is no longer
    # on its inferred route. Do not claim that unrelated steps were completed.
    if current != "DONE" and node_id != current:
        return []
    return entries


def _inline_branch(tab: str, node_id: str) -> tuple[str, str]:
    """Stable, user-facing groups for related steps on an image's actual route."""
    origin = node_id.removeprefix("leg_side__").removeprefix(limb_counts.COUNT_PREFIX)
    parsed_tier = seated_leg_tiers.parse(origin)
    if parsed_tier:
        origin = parsed_tier[0]
    if tab == "camera":
        if origin.startswith("secondary_"):
            return "Camera — Crop and occlusion", "torso cropping occlusion hidden visibility"
        if origin in ("primary_framing", "hip_up_leg_visibility", "foreshortened_extent"):
            return "Camera — Framing and visibility", "crop hip legs visible"
        if "azimuth" in origin or "elevation" in origin or "perspective" in origin or origin == "camera_longitudinal_side":
            return "Camera — View and angle", "camera direction angle anterior posterior side"
        return "Camera — Composition", "camera framing placement"
    if tab == "production":
        return "Photo & Shoot", "photo hardware shoot"
    if origin == "standing_split_torso_direction":
        return "Pose — Split torso tilt", "torso lean tilt"
    if origin.startswith("torso_") or origin == "shoulder_tilt":
        return "Pose — Torso orientation", "torso spine shoulders chest lean back arch slouch slouched twist"
    if origin.startswith("pelvis_"):
        return "Pose — Pelvis orientation", "pelvis hip tilt sway side stacked upper lower leg regime"
    if origin in ("entry_profile",) or origin.endswith("_archetype") or origin == "sitting_ledge_menu":
        return "Pose — Modules", "posture pose archetype dance locomotion knees visible"
    if origin.startswith("arm_"):
        return "Pose — Arms and hands", "arms hands elbows chest holding support braced resting figure model"
    if origin.startswith(("support_surface__", "support_surface_group__", "support_surface_detail__")) or origin in ("sitting_surface", "sitting_seat_height"):
        return "Pose — Support surface", "surface seat chair bench sofa couch stool transit terminal armchair low standard-height high height"
    if origin in ("sitting_crossed_module", "sitting_crossed_recline", "sitting_recline"):
        return "Pose — Modules", "posture pose module crossed standard low-sit low sit tilted hip edge sit non-reclined upright semi-reclined fully reclined leg-hook under-thigh under thigh underside exposed raised thigh"
    if origin.startswith("sitting_crossed_"):
        return "Pose — Legs and knees", "leg legs thigh thighs knee knees bent angled forward crossed at the knees crossed at the thigh upper lower shin horizontal along the ground dangling planted resting surface rock boulder higher atop toes pointed ankle gap hovering"
    if origin == "footwear" or "distal" in origin or "foot_stance" in origin:
        return "Pose — Feet and footwear", "feet foot toes stance shoes heels"
    if origin == "pose_action":
        return "Pose — Actions", "action activity"
    if origin.startswith("secondary_figure"):
        return "Pose — Secondary figure", "person figure"
    return "Pose — Legs and knees", "leg legs thigh thighs knee knees bent angled forward"


def _option_signature(node, option_id):
    if option_id is None:
        return _node_choices(node)
    return next((o for o in _node_choices(node) if o.get("id") == option_id), None)


def _review_snapshot(rec, tab):
    entries = _choice_path(rec, tab)
    result = {}
    for entry in entries:
        try:
            node = get_tab_node(tab, entry["node_id"], rec["state"])
            signature = copy.deepcopy(_option_signature(node, entry.get("option_id")))
            if (entry.get("option_id") in _GRAB_PLATE_IDS and not entry.get("inferred")
                    and isinstance(signature, dict)):
                # Renaming the shared plate must not rewrite historical choices.
                signature["label"] = entry.get("label", "")
                signature["updates"] = copy.deepcopy(entry.get("updates", {}))
            if entry['node_id'] == 'pose_action' and not entry.get('inferred'):
                signature = {'saved_pose_action': entry['option_id']}
            result[entry["node_id"]] = {"entry": entry, "signature": signature}
        except (KeyError, ValueError):
            continue
    return result


def _continue_review(rec, tab, start):
    """Skip unchanged completed choices; stop at the first new/changed step."""
    review = rec.get("reviews", {}).get(tab)
    if not review:
        return
    saved = rec.setdefault("choices", {}).setdefault(tab, {})
    old = review["old"]
    visited = review.setdefault("visited", [])
    node_id = start
    seen = set()
    while node_id != "DONE" and node_id not in seen:
        seen.add(node_id)
        try:
            node = get_tab_node(tab, node_id, rec["state"])
        except (KeyError, ValueError):
            break
        previous = old.get(node_id)
        saved_custom_action = previous and node_id == 'pose_action' and previous.get('signature') == {'saved_pose_action': previous['entry'].get('option_id')}
        if not previous or previous["signature"] is None or (not saved_custom_action and _option_signature(node, previous["entry"].get("option_id")) != previous["signature"]):
            break
        entry = previous["entry"]
        if review.get("cross_tab") and any(
            key in review.get("changed", []) and key in rec["state"] and rec["state"][key] != value
            for key, value in entry.get("updates", {}).items()
        ):
            break
        # An inferred/unknown legacy answer cannot safely be replayed. If an
        # edit overwrote fields it might own, ask rather than invent a value.
        if entry.get("inferred"):
            affected = {key for option in node.get("options", []) for key in option.get("updates", {})}
            if affected.intersection(review.get("changed", [])):
                break
        saved[node_id] = entry
        if entry.get("option_id") is not None and not entry.get("inferred"):
            # Restore only values that this edit actually disturbed. Replaying
            # unrelated old writes could undo newer choices in the other tab.
            changed = set(review.get("changed", []))
            rec["state"].update(copy.deepcopy({k: v for k, v in entry.get("updates", {}).items() if k in changed}))
        if node_id not in visited:
            visited.append(node_id)
        node_id = advance_tab_node(tab, node_id, rec["state"])
    rec["camera_node_id" if tab == "camera" else "pose_node_id"] = node_id
    if node_id == "DONE" or node_id == review.get("original_pending"):
        # Remove values belonging exclusively to skipped decisions when they
        # still equal that decision's old value. Never remove a value claimed
        # by a retained decision or by the other workflow.
        keep = set(review.get("protected", []))
        for nid in visited:
            keep.update(saved.get(nid, {}).get("updates", {}))
        other = "pose" if tab == "camera" else "camera"
        for entry in rec.get("choices", {}).get(other, {}).values():
            keep.update(entry.get("updates", {}))
        for nid, previous in old.items():
            if nid in visited:
                continue
            for key, value in previous["entry"].get("updates", {}).items():
                if key not in keep and rec["state"].get(key, object()) == value:
                    rec["state"].pop(key, None)
            saved.pop(nid, None)
        del rec["reviews"][tab]
        if not rec["reviews"]:
            del rec["reviews"]


def _migrate_legacy_hip_cock(record: dict) -> None:
    """Remove the old bucket's forced tilt without affecting real tilt tiers."""
    state = record.get("state", {})
    if (isinstance(state, dict) and state.get("pelvis_sagittal") == "Upright"
            and state.get("pelvis_pose_module") == "hip-cock"
            and state.get("pelvis_hip_cocked") is True
            and state.get("pelvis_tilt_strength") == "none"
            and state.get("pelvis_lateral_tilt") is True):
        state["pelvis_lateral_tilt"] = False

    def migrate_choice(choice):
        if not isinstance(choice, dict) or choice.get("option_id", choice.get("id")) != "upright_hip_cocked":
            return
        if choice.get("label") == "Upright and cocked, tilted to the side":
            choice["label"] = "Upright and cocked"
        updates = choice.get("updates", {})
        if isinstance(updates, dict) and updates.get("pelvis_pose_module") == "hip-cock" and updates.get("pelvis_tilt_strength") == "none":
            updates["pelvis_lateral_tilt"] = False

    choices = record.get("choices", {})
    if isinstance(choices, dict) and isinstance(choices.get("pose"), dict):
        migrate_choice(choices["pose"].get("pelvis_orientation"))
    reviews = record.get("reviews", {})
    if isinstance(reviews, dict):
        for review in reviews.values():
            if not isinstance(review, dict) or not isinstance(review.get("old"), dict):
                continue
            saved = review["old"].get("pelvis_orientation")
            if isinstance(saved, dict):
                migrate_choice(saved.get("entry"))
                migrate_choice(saved.get("signature"))


def _migrate_splay_amount_pending_to_foot_width(record: dict) -> None:
    """Move in-progress full-body splay records from retired amount tier to foot width."""
    state = record.get("state")
    if not isinstance(state, dict) or record.get("reviews", {}).get("pose"):
        return
    if (state.get("root_posture") != "sitting"
            or state.get("pose_archetype") != "sitting_splay_sit"
            or not trees.compute_visibility_flags(state)["feet_visible"]):
        return
    pending = str(record.get("pose_node_id") or "")
    parsed = seated_leg_tiers.parse(pending)
    if pending != "sitting_splay_degree" and not (parsed and parsed[0] == "sitting_splay_degree"):
        return
    record["pose_node_id"] = "sitting_splay_foot_width"
    state["sitting_splay_degree"] = ""
    choices = record.get("choices", {}).get("pose", {})
    if isinstance(choices, dict):
        choices.pop("sitting_splay_degree", None)
        for key in list(choices):
            parsed_choice = seated_leg_tiers.parse(key)
            if parsed_choice and parsed_choice[0] == "sitting_splay_degree":
                choices.pop(key, None)


def _migrate_legacy_sitting_high_cross(record: dict) -> None:
    """Migrate in-progress sitting_high_cross records into sit_crossed without re-asking seat or seat height."""
    state = record.get("state")
    if not isinstance(state, dict) or record.get("reviews", {}).get("pose"):
        return
    if state.get("root_posture") != "sitting" or state.get("pose_archetype") != "sitting_high_cross":
        return
    pending = str(record.get("pose_node_id") or "")
    if pending == "DONE":
        return
    pose_choices = record.get("choices", {}).get("pose")
    leg_choice = pose_choices.get("sitting_leg_details") if isinstance(pose_choices, dict) else None
    leg_oid = str(leg_choice.get("option_id") or "") if isinstance(leg_choice, dict) else ""
    if leg_choice is not None and not leg_oid.startswith("highcross_") and leg_oid != "__silent_default__":
        return

    state["pose_archetype"] = "sitting_crossed"
    state["sitting_base_text"] = "Sitting"
    state["sitting_side_hip_stack"] = False
    state["sitting_semi_reclined"] = False
    state["sitting_leg_clause"] = ""
    state["crossed_legs_modifier"] = ", with the legs crossed"
    for k, v in trees._SITTING_CROSSED_RESET.items():
        state.setdefault(k, v)
    state["sitting_crossed_flow"] = False

    if isinstance(pose_choices, dict) and isinstance(pose_choices.get("sitting_archetype"), dict):
        pose_choices["sitting_archetype"] = {
            "node_id": "sitting_archetype",
            "title": "Sitting — Archetype & Sub-Posture",
            "option_id": "sit_crossed",
            "label": "Sitting [on a surface / prop], with the legs crossed",
            "updates": {
                "pose_archetype": "sitting_crossed",
                "sitting_base_text": "Sitting",
                "sitting_side_hip_stack": False,
                "sitting_semi_reclined": False,
                "crossed_legs_modifier": ", with the legs crossed",
                **trees._SITTING_CROSSED_RESET,
            },
        }

    for k in list(state):
        if k.startswith("_seated_leg_tier_sitting_leg_details_"):
            state.pop(k, None)
    state.pop("_leg_pair_sitting_leg_details", None)
    if isinstance(pose_choices, dict):
        for k in list(pose_choices):
            if k.startswith("seated_leg_tier__sitting_leg_details__") or k == "leg_side__sitting_leg_details":
                pose_choices.pop(k, None)

    if (
        pending == "sitting_leg_details"
        or pending.startswith("seated_leg_tier__sitting_leg_details__")
        or pending == "leg_side__sitting_leg_details"
    ):
        needs_height = (
            trees._sitting_seat_height_eligible(state)
            and "sitting_seat_height" not in state
            and not (isinstance(pose_choices, dict) and "sitting_seat_height" in pose_choices)
        )
        record["pose_node_id"] = "sitting_seat_height" if needs_height else "sitting_crossed_over_leg"
        return

    if leg_choice is not None:
        if isinstance(pose_choices, dict):
            pose_choices.pop("sitting_leg_details", None)
        over_leg = "unspecified"
        if leg_oid.startswith("highcross_"):
            cand = leg_oid.rsplit("_", 1)[-1]
            if cand in ("left", "right", "near", "far", "upper"):
                over_leg = cand
        state["sitting_crossed_over_leg"] = over_leg
        if isinstance(pose_choices, dict):
            over_node = get_tab_node("pose", "sitting_crossed_over_leg", state)
            target_id = "__silent_default__" if over_leg == "unspecified" else f"cross_over_{over_leg}"
            over_opt = next((o for o in _node_choices(over_node) if o["id"] == target_id), None)
            if over_opt:
                pose_choices["sitting_crossed_over_leg"] = _choice_entry(over_node, over_opt)
        record["pose_node_id"] = "sitting_crossed_module"


def _migrate_pending_seat_height(record: dict) -> None:
    """Step pre-sorted seated records with unsorted legs back to sitting_seat_height."""
    state = record.get("state")
    if not isinstance(state, dict):
        return
    pending = str(record.get("pose_node_id") or "")
    if not (
        pending == "sitting_leg_details"
        or pending.startswith("seated_leg_tier__sitting_leg_details__")
        or pending == "leg_side__sitting_leg_details"
    ):
        return
    if record.get("reviews", {}).get("pose"):
        return
    pose_choices = record.get("choices", {}).get("pose", {})
    if isinstance(pose_choices, dict) and (
        "sitting_seat_height" in pose_choices or "sitting_leg_details" in pose_choices
    ):
        return
    if "sitting_seat_height" in state:
        return
    if trees._sitting_seat_height_eligible(state):
        record["pose_node_id"] = "sitting_seat_height"
        for k in list(state):
            if k.startswith("_seated_leg_tier_sitting_leg_details_"):
                state.pop(k, None)
        state.pop("_leg_pair_sitting_leg_details", None)
        if isinstance(pose_choices, dict):
            for k in list(pose_choices):
                if k.startswith("seated_leg_tier__sitting_leg_details__") or k == "leg_side__sitting_leg_details":
                    pose_choices.pop(k, None)


def _migrate_pending_crossed_module(record: dict) -> None:
    """Normalize legacy raised-thigh crossed modules and step in-progress crossed-leg records onto sitting_crossed_module."""
    state = record.get("state")
    if not isinstance(state, dict):
        return
    raw_cross_mod = state.get("sitting_crossed_module")
    if isinstance(raw_cross_mod, str) and "raised thigh cross" in raw_cross_mod:
        state["sitting_crossed_module"] = raw_cross_mod.replace("raised thigh cross", "under-thigh cross")
    pose_choices = record.get("choices", {}).get("pose", {})
    if isinstance(pose_choices, dict):
        mod_choice = pose_choices.get("sitting_crossed_module")
        if isinstance(mod_choice, dict) and mod_choice.get("option_id") == "raised_thigh_cross":
            mod_choice["option_id"] = "under_thigh_cross"
            mod_choice["label"] = "Under-thigh cross ('Sitting … in an under-thigh cross pose' — underside of thigh exposed to camera; choose recline next)"
            if isinstance(mod_choice.get("updates"), dict):
                mod_choice["updates"]["sitting_crossed_module"] = "under-thigh cross"
        elif isinstance(mod_choice, dict) and mod_choice.get("option_id") == "semi_reclined_raised_thigh_cross":
            if isinstance(mod_choice.get("updates"), dict):
                mod_choice["updates"]["sitting_crossed_module"] = "under-thigh cross"
    if record.get("reviews", {}).get("pose"):
        return
    pending = str(record.get("pose_node_id") or "")
    if (
        pending != "DONE"
        and trees._is_sitting_crossed_active(state)
        and state.get("sitting_crossed_over_leg") in ("left", "right")
        and trees.resolve_leg_anchor_mode(state) == "near_far"
    ):
        state["sitting_crossed_over_leg"] = ""
        if isinstance(pose_choices, dict):
            pose_choices.pop("sitting_crossed_over_leg", None)
        record["pose_node_id"] = "sitting_crossed_over_leg"
        return
    if pending != "sitting_crossed_knee_gap":
        return
    if isinstance(pose_choices, dict) and (
        "sitting_crossed_module" in pose_choices or "sitting_crossed_knee_gap" in pose_choices
    ):
        return
    if "sitting_crossed_module" in state:
        return
    if trees._is_sitting_crossed_active(state):
        record["pose_node_id"] = "sitting_crossed_module"


def _pose_action_display(rec):
    entries = copy.deepcopy(trees.pose_action_entries(rec['state']))
    old = rec.get('choices', {}).get('pose', {}).get('pose_action', {})
    if 'pose_actions' not in rec['state'] and entries and old.get('option_id') == entries[0]['id']:
        entries[0]['label'] = old.get('label') or entries[0]['label']
    return entries


def _caption_state(rec):
    """Expose an old saved custom plate name to compilation without rewriting it."""
    state = rec['state']
    if 'pose_actions' not in state and state.get('pose_action_text'):
        old = rec.get('choices', {}).get('pose', {}).get('pose_action', {})
        if old.get('option_id') == state.get('pose_action_id') and isinstance(old.get('label'), str) and old['label'].strip():
            return {**state, 'pose_actions': _pose_action_display(rec)}
    return state


def _lexical_triggers_for_record(rec):
    """Effective explicit caption inputs; defaults and masked values are not triggers."""
    state = _caption_state(rec)
    group_mode = bool(state.get('group_mode'))
    raw = state.get('group_suggestion_locks' if group_mode else 'suggestion_locks', {})
    raw = raw if isinstance(raw, dict) else {}
    allowed = caption_schema.fields_for_state(state)
    triggers = {}
    for field, entries in raw.items():
        if field not in allowed or not isinstance(entries, list): continue
        values = [{'text':x['text'], 'source':x.get('source')} for x in entries
                  if isinstance(x, dict) and isinstance(x.get('text'), str) and x['text'].strip()]
        if values: triggers[field] = values
    # Appearance and production compilers emit text only for explicit choices.
    for field, text in appearance.caption_fields(state) + production.caption_fields(state):
        if field not in triggers and isinstance(text, str) and text.strip():
            triggers[field] = [{'text':text, 'source':'structured'}]
    if not group_mode:
        action = trees._compile_pose_action(state)
        if 'ACTION' not in triggers and action:
            triggers['ACTION'] = [{'text':action, 'source':'structured'}]
    # A pose's default "Standing" is not an annotation. Only an explicit
    # archetype (or a saved group posture) can supply a structured pose trigger.
    macro = state.get('group_macro') if group_mode else None
    legacy_group = group_mode and not isinstance(macro, dict) and bool(state.get('group_caption'))
    has_pose = bool(state.get('pose_archetype')) if not group_mode else bool(legacy_group or (isinstance(macro, dict) and macro.get('root')))
    if has_pose or group_mode:
        compiled = trees.compile_all_fields(state)
        fields = (['POSE DESCRIPTION'] if has_pose else []) + (['SPATIAL ARRANGEMENT', 'INTERACTION'] if group_mode else [])
        for field in fields:
            value = compiled.get(field)
            if field not in triggers and isinstance(value, str) and value.strip():
                triggers[field] = [{'text':value, 'source':'structured'}]
    return triggers


def _headstart_archetype_choice(rec):
    state = rec['state']
    if state.get('group_mode') or not state.get('pose_archetype'): return None
    for node, entry in rec.get('choices', {}).get('pose', {}).items():
        if (node in node_library.ARCHETYPE_ROOTS and isinstance(entry, dict)
                and isinstance(entry.get('updates'), dict)
                and entry['updates'].get('pose_archetype') == state.get('pose_archetype')
                and node_library.ARCHETYPE_ROOTS[node] == state.get('root_posture')):
            return node, entry
    return None


def _headstart_archetype_lock(rec, entry):
    """Identify a matching manual pose lock created along with the choice.

    Old workspaces lack provenance, so only an exact match to the current
    unlocked generated pose is considered. Unrelated locks are never removed.
    """
    state = _caption_state(rec)
    saved = state.get('suggestion_locks', {})
    locks = saved.get('POSE DESCRIPTION', []) if isinstance(saved, dict) else []
    if not isinstance(locks, list) or len(locks) != 1 or not isinstance(locks[0], dict): return None
    lock = locks[0]
    if lock.get('source') != 'manual' or not isinstance(lock.get('text'), str): return None
    created = lock.get('_headstart_search_pose')
    if isinstance(created, str):
        return lock if lock['text'] == created or node_library.remove_side_sway_from_lock(lock['text']) == created else None
    unlocked = copy.deepcopy(state); unlocked.pop('suggestion_locks', None)
    text = trees.compile_all_fields(unlocked).get('POSE DESCRIPTION')
    return lock if text and (lock['text'] == text or node_library.remove_side_sway_from_lock(lock['text']) == text) else None


def _headstart_side_sway_lock_removable(rec):
    state = rec['state']
    if state.get('group_mode'): return False
    saved = state.get('suggestion_locks', {})
    entries = saved.get('POSE DESCRIPTION', []) if isinstance(saved, dict) else []
    return isinstance(entries, list) and any(
        node_library.remove_side_sway_from_lock(entry.get('text')) is not None
        for entry in entries if isinstance(entry, dict))


# Scratch-only route for the ordinary pose workflow's leg and foot pages.
_HEADSTART_LEG_NODES = frozenset({
    'standing_propped_surface', 'standing_leg_details', 'standing_carry_separation', 'standing_step_knee_bend',
    'standing_thigh_cross_knee_bend', 'standing_cross_tier', 'standing_split_bend',
    'standing_split_torso_direction', 'standing_step_thigh_orientation',
    'standing_knee_pop_thigh_orientation', 'standing_thigh_contact',
    'standing_side_sway_shift', 'standing_side_sway_side', 'standing_flush_knee_bend',
    'standing_generic_forward_degree', 'standing_generic_both_knee_bend',
    'standing_generic_width', 'standing_generic_detail', 'standing_generic_shift',
    'standing_generic_bend', 'standing_generic_side', 'standing_stagger',
    'standing_stagger_side', 'standing_foot_stance', 'standing_distal_orientation',
    'standing_distal_angle_tier', 'standing_lift_height', 'crouching_leg_details',
    'crouching_foot_stance', 'crouching_lower_figure', 'crouching_thigh_angle', 'crouching_heel_contact', 'crouching_leg_width',
    'crouching_knee_rotation', 'crouching_knee_rotation_side', 'crouching_knee_rotation_tier', 'crouching_shin_angle', 'kneeling_leg_details', 'kneeling_feet_cross', 'kneeling_shin_details',
    'sitting_recline', 'sitting_rear_brace', 'sitting_rear_braced_module', 'sitting_knee_pop_flow', 'sitting_knee_pop_upright', 'sitting_overhang_view', 'sitting_overhang_inner', 'sitting_overhang_spread',
    'crouching_overhang_view', 'crouching_overhang_separation',
    'sitting_surface', 'sitting_seat_height',
    'sitting_lift_count', 'sitting_lift_side', 'sitting_thigh_lift_detail', 'sitting_leg_lift_detail',
    'sitting_thigh_lift_other_leg', 'sitting_thigh_lift_other_shin_direction', 'sitting_thigh_lift_other_shin_degree',
    'sitting_thigh_lift_other_thigh', 'sitting_thigh_lift_other_thigh_direction', 'sitting_thigh_lift_other_thigh_degree',
    'sitting_l_tuck_thigh_fold', 'sitting_l_tuck_thigh_relation',
    'sitting_l_tuck_thigh_occlusion', 'sitting_l_tuck_knee_bend', 'sitting_l_tuck_shin_relation',
    'sitting_half_tuck_thigh_angle', 'sitting_half_tuck_thigh_crossing', 'sitting_half_tuck_thigh_occlusion', 'sitting_half_tuck_knee_bend', 'sitting_half_tuck_shin_visibility',
    'sitting_knee_pop_side', 'sitting_knee_pop_detail',
    'sitting_spread_detail', 'sitting_spread_width', 'sitting_spread_thigh_pitch', 'sitting_spread_thigh_pitch_degree', 'sitting_spread_thigh_abduction', 'sitting_spread_bend', 'sitting_spread_shin', 'sitting_spread_shin_degree', 'sitting_splay_mode', 'sitting_splay_side', 'sitting_splay_detail',
    'sitting_m_spread_width', 'sitting_m_spread_thigh_pitch', 'sitting_m_spread_thigh_abduction',
    'sitting_m_spread_bend', 'sitting_m_spread_shin', 'sitting_m_spread_shin_degree', 'sitting_m_spread_detail',
    'sitting_hip_sit_detail', 'sitting_hip_sit_thigh_angle', 'sitting_hip_sit_thigh_angle_degree', 'sitting_hip_sit_upper_knee', 'sitting_hip_sit_lower_knee', 'sitting_hip_sit_shin_direction', 'sitting_perch_sit_detail',
    'sitting_tilted_v_side', 'sitting_tilted_v_width', 'sitting_tilted_v_thigh', 'sitting_tilted_v_direction', 'sitting_tilted_v_detail', 'sitting_tilted_v_lower_direction', 'sitting_tilted_v_lower', 'sitting_tilted_v_feet',
    'sitting_knee_rotation', 'sitting_knee_rotation_tier', 'sitting_stagger', 'sitting_stagger_side', 'sitting_foot_stance', 'sitting_lower_cross_tier', 'sitting_foot_side',
    *trees._SITTING_CROSSED_NODES,
    'sitting_leg_details', 'straddling_leg_details',
    'lying_on_back_leg_details', 'lying_on_side_leg_details', 'lying_on_stomach_leg_details',
})


def _headstart_leg_node(node):
    tier = seated_leg_tiers.parse(node)
    if tier:
        return tier[0] in _HEADSTART_LEG_NODES
    origin = node.removeprefix('leg_side__').removeprefix(limb_counts.COUNT_PREFIX)
    surface = trees._surface_any_node_origin(origin)
    if surface:
        return surface in _HEADSTART_LEG_NODES or surface in ('kneeling_archetype', 'kneeling_prop_menu', 'sitting_archetype', 'sitting_ledge_menu', 'straddling_archetype')
    return origin in _HEADSTART_LEG_NODES


def _headstart_pose_phrase(text):
    text = caption_schema.normalize_value(text or '')
    return re.sub(r'\s+', ' ', re.sub(r'[-‐‑‒–—]+', ' ', text)).strip(' .')


def _headstart_pose_matches(text, phrase):
    text, phrase = _headstart_pose_phrase(text), _headstart_pose_phrase(phrase)
    if not text or not phrase or re.search(r'\b(?:no|not|without)\b', text): return False
    if text == phrase: return True
    return text.startswith(phrase) and bool(re.match(r'^\s*,?\s+(?:with|while)\b', text[len(phrase):]))


def _headstart_leg_context(rec):
    state = _caption_state(rec)
    if state.get('group_mode'): raise ValueError('Leg workflow choices are for a single-person image.')
    locks = state.get('suggestion_locks', {})
    poses = locks.get('POSE DESCRIPTION', []) if isinstance(locks, dict) else []
    if not isinstance(poses, list) or len(poses) > 1:
        raise ValueError('Use one unambiguous pose description before opening the leg workflow.')
    pose = poses[0].get('text', '') if poses and isinstance(poses[0], dict) else ''
    choice = _headstart_archetype_choice(rec)
    if choice:
        unlocked = copy.deepcopy(state); unlocked.pop('suggestion_locks', None)
        existing = trees.compile_all_fields(unlocked).get('POSE DESCRIPTION') or ''
        if not poses or _headstart_pose_matches(pose, existing):
            return copy.deepcopy(state), choice[0], existing if not poses else pose, None
    if not pose and state.get('pose_archetype'):
        unlocked = copy.deepcopy(state); unlocked.pop('suggestion_locks', None)
        pose = trees.compile_all_fields(unlocked).get('POSE DESCRIPTION') or ''
    if not pose:
        raise ValueError('Choose or lock a recognizable pose description first.')
    # Knee-cross and cross-step are chosen inside the crossed-leg regime,
    # rather than on its archetype page. Preserve that real leg branch.
    crossed = None
    for name, ids in (('knee cross', 'r4_knee_cross_'), ('cross step', 'r4_cross_step_')):
        if any(_headstart_pose_matches(pose, 'Standing in a ' + name + suffix + ' pose')
               for suffix in ('', ' hip cock', ' hip tilt')):
            crossed = ids; break
    if crossed:
        candidate = copy.deepcopy(state); candidate.pop('suggestion_locks', None)
        profile = next(o for o in build_entry_profile_node()['options'] if o['id'] == 'standing')
        candidate.update(copy.deepcopy(profile['updates']))
        option = next((o for o in _node_choices(get_tab_node('pose', 'standing_archetype', candidate))
                       if o.get('id') == 'standing_crossed_or_knee_cross'), None)
        if not option: raise ValueError('This pose is not available with the current visibility.')
        candidate.update(copy.deepcopy(option['updates']))
        return candidate, 'standing_archetype', pose, crossed
    for core_mod in (*trees._SITTING_CROSSED_COMBINED_MODULES, *trees._SITTING_CROSSED_BASE_MODULES, 'raised thigh cross'):
        for rec_level in ('', 'semi-reclined', 'fully reclined'):
            full_mod = f'{rec_level} {core_mod}' if rec_level else core_mod
            art = 'an' if full_mod[:1].lower() in 'aeiou' else 'a'
            if any(_headstart_pose_matches(pose, f'Sitting in {prefix} {full_mod}{suffix} pose')
                   for prefix in {art, 'a'} for suffix in ('', ' hip cock', ' hip tilt')):
                candidate = copy.deepcopy(state); candidate.pop('suggestion_locks', None)
                profile = next(o for o in build_entry_profile_node()['options'] if o['id'] == 'sitting')
                candidate.update(copy.deepcopy(profile['updates']))
                option = next(o for o in _node_choices(get_tab_node('pose', 'sitting_archetype', candidate))
                              if o.get('id') == 'sit_crossed')
                candidate.update(copy.deepcopy(option['updates']))
                if core_mod in trees._SITTING_CROSSED_COMBINED_MODULES:
                    base_mod = core_mod[:-len(' under-thigh cross')] + ' cross'
                    under_thigh = True
                else:
                    base_mod = 'under-thigh cross' if core_mod == 'raised thigh cross' else core_mod
                    under_thigh = False
                candidate['sitting_crossed_module'] = base_mod
                candidate['sitting_crossed_under_thigh'] = under_thigh
                candidate['sitting_crossed_recline_flow'] = True
                candidate['sitting_recline_level'] = rec_level
                candidate['sitting_semi_reclined'] = (rec_level == 'semi-reclined')
                return candidate, 'sitting_archetype', pose, None
    for arch_key, (_, mod_name) in trees._SITTING_NAMED_RECLINE_MODULES.items():
        for rec_level in ('semi-reclined', 'fully reclined'):
            if any(_headstart_pose_matches(pose, f'Sitting in a {rec_level} {mod_name}{suffix} pose')
                   for suffix in ('', ' hip cock', ' hip tilt')):
                candidate = copy.deepcopy(state); candidate.pop('suggestion_locks', None)
                profile = next(o for o in build_entry_profile_node()['options'] if o['id'] == 'sitting')
                candidate.update(copy.deepcopy(profile['updates']))
                option = next((o for o in _node_choices(get_tab_node('pose', 'sitting_archetype', candidate))
                               if not o.get('legacy_sitting_archetype') and o.get('updates', {}).get('pose_archetype') == arch_key), None)
                if not option: raise ValueError('This pose is not available with the current visibility.')
                candidate.update(copy.deepcopy(option['updates']))
                candidate['sitting_recline_level'] = rec_level
                candidate['sitting_semi_reclined'] = (rec_level == 'semi-reclined')
                return candidate, 'sitting_archetype', pose, None
    for rec_level, head in (
        ('', 'Sitting in an asymmetrical splay-sit'),
        ('semi-reclined', 'Sitting in a semi-reclined asymmetrical splay-sit'),
        ('fully reclined', 'Sitting in a fully reclined asymmetrical splay-sit'),
    ):
        if any(_headstart_pose_matches(pose, f'{head}{suffix} pose') for suffix in ('', ' hip cock', ' hip tilt')):
            candidate = copy.deepcopy(state); candidate.pop('suggestion_locks', None)
            profile = next(o for o in build_entry_profile_node()['options'] if o['id'] == 'sitting')
            candidate.update(copy.deepcopy(profile['updates']))
            option = next((o for o in _node_choices(get_tab_node('pose', 'sitting_archetype', candidate))
                           if o.get('id') == 'sit_splay_sit'), None)
            if not option: raise ValueError('This pose is not available with the current visibility.')
            candidate.update(copy.deepcopy(option['updates']))
            candidate['sitting_splay_mode'] = 'asymmetrical'
            candidate['sitting_recline_level'] = rec_level
            candidate['sitting_semi_reclined'] = (rec_level == 'semi-reclined')
            return candidate, 'sitting_archetype', pose, None
    norm_pose = _headstart_pose_phrase(pose)
    knee_up = next((m for m in sorted(trees._SITTING_KNEE_UP_MODULES, key=len, reverse=True)
                    if norm_pose.startswith(f'sitting in a {_headstart_pose_phrase(m)} pose')), None)
    if knee_up or norm_pose.startswith('sitting, leaning backward'):
        candidate = copy.deepcopy(state); candidate.pop('suggestion_locks', None)
        profile = next(o for o in build_entry_profile_node()['options'] if o['id'] == 'sitting')
        candidate.update(copy.deepcopy(profile['updates']))
        plate = 'sit_knee_up' if knee_up else 'sit_rear_braced'
        option = next((o for o in _node_choices(get_tab_node('pose', 'sitting_archetype', candidate))
                       if o.get('id') == plate), None)
        if not option: raise ValueError('This pose is not available with the current visibility.')
        candidate.update(copy.deepcopy(option['updates']))
        if knee_up:
            candidate['sitting_rear_braced_module'] = knee_up
            candidate['sitting_knee_pop_upright'] = 'leaning backward' not in norm_pose
        for brace_opt in trees._build_sitting_rear_brace_node(candidate)['options']:
            clause = brace_opt['updates']['sitting_rear_brace_clause']
            if _headstart_pose_phrase(clause.lstrip(', ')) in norm_pose:
                candidate['sitting_rear_brace_clause'] = clause
                break
        return candidate, 'sitting_archetype', pose, None
    # Build candidates from the actual archetype workflow, not from model or
    # lexical predictions. Camera visibility remains the image's own context.
    candidates = []
    profiles = {o['id']:o for o in build_entry_profile_node()['options']}
    for node, root in node_library.ARCHETYPE_ROOTS.items():
        context = copy.deepcopy(state); context.pop('suggestion_locks', None)
        context.update(copy.deepcopy(profiles[root]['updates']))
        try: options = _node_choices(get_tab_node('pose', node, context))
        except (ValueError, KeyError): continue
        for option in options:
            if option.get('id') in ('__silent_default__', 'sit_straddling') or option.get('legacy_sitting_archetype') or not option.get('updates', {}).get('pose_archetype'): continue
            candidate = copy.deepcopy(context); candidate.update(copy.deepcopy(option['updates']))
            generated = trees.compile_all_fields(candidate).get('POSE DESCRIPTION') or ''
            label = option.get('label', '').split(' (', 1)[0]
            if _headstart_pose_matches(pose, generated) or _headstart_pose_matches(pose, label):
                candidates.append((node, option, candidate, generated))
    if len(candidates) > 1 and not poses and state.get('pose_archetype'):
        by_arch = [c for c in candidates if c[1].get('updates', {}).get('pose_archetype') == state.get('pose_archetype')]
        if len(by_arch) == 1:
            candidates = by_arch
    if len(candidates) > 1:
        max_len = max(len(_headstart_pose_phrase(c[3])) for c in candidates)
        narrowed = [c for c in candidates if len(_headstart_pose_phrase(c[3])) == max_len]
        if len(narrowed) == 1:
            candidates = narrowed
    if len(candidates) != 1:
        raise ValueError('The pose description does not identify one workflow pose. Select a specific pose in search first.')
    node, option, candidate, _ = candidates[0]
    return candidate, node, pose, None


def _headstart_leg_options(node, state, first_filter=None):
    # Preserve the workflow's category/side choices. Controls rendered as
    # two-dimensional grids in Pose are exposed as their valid complete options.
    if node.get('independent_distal') or node.get('simple_distal') or node.get('split_bend_controls'):
        shown = node.get('options', [])
    else:
        shown = node.get('ui_buckets', node.get('buckets', node.get('options', [])))
    valid = {o.get('id'):o for o in _node_choices(node)}
    result = []
    for item in shown:
        ident = item.get('id'); option = valid.get(ident)
        if not option or str(ident).startswith('choose_module_'): continue
        updates = option.get('updates', {})
        if 'root_posture' in updates: continue
        if first_filter and node.get('id') == 'standing_leg_details' and ident != '__silent_default__' and first_filter not in str(ident): continue
        if node.get('independent_distal') and str(ident).startswith('distal_independent_side__'):
            parts = ident.split('__'); spec=node['independent_distal']
            if len(parts) != 3 or any(parts[i+1] in spec['disabled_sides'][i] for i in range(2)): continue
        if node.get('simple_distal') and str(ident).startswith('leg_anchor_'):
            spec=node['simple_distal']
            if ident.removeprefix('leg_anchor_') in spec['disabled_sides'][spec['active_row']]: continue
        result.append({'id':ident, 'label':item.get('label', ident), 'description':item.get('description', ''),
                       'display_label':item.get('display_label'), 'hover_detail':item.get('hover_detail'),
                       'pose_class':item.get('pose_class'), 'leg_split':bool(item.get('leg_split'))})
    return result


_SLASH_FIELDS = ('caption', 'pose_text', 'singular', 'plural')


def _resolve_interaction_variants(entries, answers, inspect=False):
    """Resolve sentence choices first, then words in the chosen sentence."""
    def fields(entry):
        return tuple(field for field in _SLASH_FIELDS if field != 'pose_text' or not group.custom_pose_module_label(entry))
    texts = [entry.get(field) for entry in entries for field in fields(entry)]
    quoted = group.quoted_variant_groups(texts)
    if inspect and quoted and answers is None:
        return {'variant_groups': quoted, 'more_variants': True}
    supplied = answers if isinstance(answers, list) else []
    if quoted:
        quoted_answers = supplied[:len(quoted)]
        selections = group.validate_slash_choices(quoted, quoted_answers)
        texts = [group.resolve_quoted_variants(text, selections) for text in texts]
    else:
        selections = {}
    words = group.slash_variant_groups(texts)
    if inspect:
        return {'variant_groups': words, 'more_variants': False}
    if answers is not None and not isinstance(answers, list):
        raise ValueError('Choose an alternative for every interaction')
    word_choices = group.validate_slash_choices(words, supplied[len(quoted):])
    for entry in entries:
        templates = {}
        for field in fields(entry):
            value = entry.get(field)
            if not isinstance(value, str):
                continue
            if group.quoted_variant_groups([value]) or group.slash_variant_groups([value]) or '\\/' in value:
                templates[field] = value
            value = group.resolve_quoted_variants(value, selections)
            entry[field] = group.resolve_slash_variants(value, word_choices)
        if templates:
            entry['_slash_templates'] = templates
        else:
            entry.pop('_slash_templates', None)
    return None


# Heuristics are deliberately limited to explicit multi-person wording. A
# "together" actor scope or Group count restriction alone does not make a
# reusable action unsuitable for one person.
_SINGLETON_PAIR_TEXT = re.compile(r"\b(?:each other|one another|other (?:model|person|woman|man|girl|subject)|another (?:model|person|woman|man|girl|subject)|(?:both|two|three|four|several|multiple) (?:models|people|persons|women|men|girls|subjects|performers)|the models|their partner|her partner|his partner|kissing|embracing each other)\b", re.I)

def _singleton_action_text(module, mode='one', source='group'):
    if mode not in ('one', 'two'):
        raise ValueError('Invalid action wording')
    if module.get('pair_only'):
        raise ValueError('This action requires two people')
    if source == 'singleton':
        text = module['second_caption'] if mode == 'two' else module['caption']
    elif module.get('schemaVersion') == 2:
        if mode == 'two' and not module.get('hasMultiplicity'):
            raise ValueError('This action has only one wording')
        text = module.get('actionText2' if mode == 'two' else 'actionText1', '')
        if not text and module.get('pose_module'): text = module.get('pose_text', '')
    elif module.get('number_forms'):
        form = module['number_forms'][mode]
        text = form.get('singular' if module.get('model_specific') else 'caption', '')
    else:
        if mode == 'two': raise ValueError('This action has only one wording')
        text = module.get('singular' if module.get('model_specific') else 'caption', '')
    text = text.replace('{possessive}', 'her').strip()
    if not text and not (source == 'singleton' and mode == 'one'):
        raise ValueError('This action has no individual wording')
    return text

def _singleton_action_candidates(modules):
    result = []
    hidden = set(modules.get('hidden_singleton_actions', []))
    solo = modules.get('singleton_action', [])
    overridden = {m['id'] for m in solo}
    entries = [(m, 'group') for m in modules['action_detail'] if m['id'] not in overridden] + [(m, 'singleton') for m in solo]
    for module, source in entries:
        if module.get('pair_only'): continue
        modes = ['one', 'two'] if module.get('number_forms') or module.get('hasMultiplicity') or module.get('second_caption') else ['one']
        available = []
        for mode in modes:
            try: text = _singleton_action_text(module, mode, source)
            except ValueError: continue
            # Alternatives are checked after selection; don't lose a valid
            # individual alternative because another one mentions a partner.
            has_choices = bool(group.quoted_variant_groups([text]) or group.slash_variant_groups([text]))
            if not _SINGLETON_PAIR_TEXT.search(text) or has_choices:
                available.append({'id': mode, 'text': text})
        if available:
            item = {'id': module['id'], 'label': module['label'], 'modes': available,
                    'source': source, 'hidden': module['id'] in hidden}
            if source == 'singleton' and module.get('silent_name') is True: item['silent_name'] = True
            if source == 'singleton' and module.get('clothing_items'): item['clothing_items'] = list(module['clothing_items'])
            if source == 'singleton' and module.get('body_parts'): item['body_parts'] = list(module['body_parts'])
            result.append(item)
    return result

def piercing_labels_for_state(state):
    """Resolve the same image-relative anchors used by the pose workflow."""
    if not state.get('camera_azimuth'): return ()
    return tuple(side.title() + ' nipple pierced' for side in trees.get_leg_pair_labels(state))


class Workspace:
    def __init__(self, archetype_frequencies: ArchetypeFrequencySettings | None = None):
        self.lock = threading.Lock()
        self.folder: Path | None = None
        self.images: list[str] = []
        self.data: dict[str, dict] = {}
        self.history: list[dict] = []
        self.framing_wording = FramingWordingSettings()
        self.archetype_frequencies: ArchetypeFrequencySettings = (
            archetype_frequencies
            if archetype_frequencies is not None
            else ArchetypeFrequencySettings(None)
        )

    def _record_archetype_frequency(self, node_id: str, option_id: str, delta: int = 1) -> None:
        if (
            node_id not in _POSE_ARCHETYPE_NODES | _RANKED_CAMERA_NODES
            or not isinstance(option_id, str)
            or not option_id
            or option_id in _ARCHETYPE_FREQUENCY_IGNORED_IDS
            or delta <= 0
        ):
            return
        canonical = _canonical_archetype_option_id(node_id, option_id)
        self.archetype_frequencies.record(node_id, canonical, delta)

    def reset_archetype_order(self, node_id: str | None = None) -> dict:
        if node_id is not None and (
            not isinstance(node_id, str)
            or (node_id and node_id not in _POSE_ARCHETYPE_NODES | _RANKED_CAMERA_NODES)
        ):
            raise ValueError("Invalid pose archetype node")
        target = node_id if node_id else None
        self.archetype_frequencies.reset(target)
        return {"ok": True, "node_id": target}

    def _refresh_identity_captions_unlocked(self):
        if not self.folder:
            return
        recurring = identity.REGISTRY.globally_recurring_ids()
        ids = {identity_id for rec in self.data.values() for identity_id in rec.get('identity_ids', [])}
        names = identity.REGISTRY.names(ids)
        for rec in self.data.values():
            rec['state']['identity_caption'] = ', '.join(
                names.get(identity_id) or identity_id for identity_id in dict.fromkeys(rec.get('identity_ids', []))
                if identity_id in recurring or names.get(identity_id))
        self._apply_identity_races_unlocked(ids)

    def _identity_race_note_unlocked(self, rec):
        """Say why an image with an identity has no race, or '' when nothing is wrong."""
        state, ids = rec['state'], list(dict.fromkeys(rec.get('identity_ids', [])))
        if not ids or state.get('subject_race'):
            return ''
        people = identity.REGISTRY.identity_name_jobs(ids)
        recurring = identity.REGISTRY.globally_recurring_ids()
        shown = [(people[i]['name'] or i, people[i]['race_category']) for i in ids
                 if i in people and (i in recurring or people[i]['name'] or people[i]['race_category'])]
        if not shown:
            return ''
        listed = ', '.join(f"{name} ({race or 'no race saved'})" for name, race in shown)
        if state.get('group_mode'):
            return f'No race line: this is a Group image, so race is set per model. Here: {listed}.'
        if not any(race for _, race in shown):
            return f'No race line: {listed}. Drop this person onto a race plate in Recurring identities.'
        if len({race for _, race in shown}) > 1:
            return f'No race line: more than one person was recognised here: {listed}.'
        if state.get('identity_race') == shown[0][1]:
            return f'No race line: the tag was removed from this image by hand. Saved: {listed}.'
        return f'No race line although one is saved: {listed}. Please report this.'

    def _apply_identity_races_unlocked(self, ids):
        """Tag each single-person image with the race its identity was dropped on.

        identity_race remembers what was handled, so a tag the user removes stays
        removed and a race chosen by hand is never replaced.
        """
        people = identity.REGISTRY.identity_name_jobs(ids)
        recurring = identity.REGISTRY.globally_recurring_ids()
        for rec in self.data.values():
            state = rec['state']
            if state.get('group_mode'):
                continue
            # A face seen only once (poster, reflection, passer-by) does not make
            # the image ambiguous; a second assigned or recurring person does.
            found = [people[i] for i in dict.fromkeys(rec.get('identity_ids', []))
                     if i in people and (i in recurring or people[i]['race_category']
                                         or people[i]['name_status'] == 'burst')]
            if not found or len({(p['race_category'], p['name_status'] == 'burst') for p in found}) != 1:
                continue
            person = found[0]
            race, applied, current = person['race_category'], state.get('identity_race'), state.get('subject_race')
            if person['name_status'] == 'burst':
                # Burst Shoot replaces the race assignment, so take back our own tag.
                if applied:
                    if current == applied: state.pop('subject_race', None)
                    state.pop('identity_race', None)
            elif race in appearance.RACES:
                if current == race or (not current and applied != race) or (current and current == applied):
                    state['subject_race'] = state['identity_race'] = race

    def scan_identities(self):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder before scanning for identities')
            folder, images = self.folder, list(self.images)
            previous = {name: list(self.data[name].get('identity_ids', [])) for name in images}
        # Fail fast for unavailable runtime/model; per-image decode failures are skipped below.
        identity.SCANNER.start()
        assignments, scan_errors = {}, []
        for image_name in images:
            if identity.SCANNER.cancel_requested:
                raise RuntimeError('Identity scan cancelled for application reboot')
            try:
                path = folder / image_name
                digest = identity.REGISTRY.image_hash(path)
                vectors = identity.SCANNER.embeddings(path)
                assignments[image_name] = identity.REGISTRY.replace_image_faces(folder, image_name, digest, vectors)
            except Exception as exc:
                if identity.SCANNER.cancel_requested:
                    raise RuntimeError('Identity scan cancelled for application reboot') from exc
                assignments[image_name] = previous.get(image_name, [])
                scan_errors.append({'image': image_name, 'error': str(exc)})
        with self.lock:
            if self.folder != folder or self.images != images:
                raise ValueError('The loaded dataset changed during identity scanning; scan it again')
            for image_name, ids in assignments.items():
                self.data[image_name]['identity_ids'] = ids
            self._refresh_identity_captions_unlocked()
            self._save_unlocked()
            status = identity.REGISTRY.dataset_status(folder, images)
            return {**self._get_summary_unlocked(), 'identity_scan': 'complete', 'identity_status': status,
                    'identity_scan_skipped': len(scan_errors), 'identity_scan_errors': scan_errors[:20]}

    def _restore_identity_links_unlocked(self):
        """Copy image/identity links the scan stored but the workspace lacks.

        The registry is written image by image, the workspace only when a whole
        scan finishes, so an interrupted scan or an Undo can leave them apart.
        """
        changed = False
        for image_name, found in identity.REGISTRY.dataset_links(self.folder, self.images).items():
            current = self.data[image_name].get('identity_ids', [])
            if set(found) - set(current):
                self.data[image_name]['identity_ids'] = list(dict.fromkeys([*found, *current]))
                changed = True
        if changed:
            self._refresh_identity_captions_unlocked()
            self._save_unlocked()

    def set_identity_name(self, image, identity_id, name):
        with self.lock:
            if not self.folder or image not in self.data:
                raise ValueError('The selected image or dataset changed')
            if identity_id not in self.data[image].get('identity_ids', []):
                self._restore_identity_links_unlocked()
            if identity_id not in self.data[image].get('identity_ids', []):
                raise ValueError('That identity is not assigned to the selected image')
            identity.REGISTRY.set_name(identity_id, name)
            self._refresh_identity_captions_unlocked()
            self._save_unlocked()
            return {'ok': True, 'image': image, 'identity_id': identity_id,
                    'name': identity.REGISTRY.names([identity_id]).get(identity_id) or ''}

    def mark_identity_burst_shoot(self, image, identity_id):
        with self.lock:
            if not self.folder or image not in self.data:
                raise ValueError('The selected image or dataset changed')
            if identity_id not in self.data[image].get('identity_ids', []):
                self._restore_identity_links_unlocked()
            if identity_id not in self.data[image].get('identity_ids', []):
                raise ValueError('That identity is not assigned to the selected image')
            result = identity.REGISTRY.mark_burst_shoot(identity_id)
            # The name is durable in the identity registry. Refresh in-memory captions
            # without rewriting the potentially very large workspace JSON on this click.
            self._refresh_identity_captions_unlocked()
            return {'ok': True, **result}

    def assign_identity_race(self, image, identity_id, race_category):
        if race_category not in appearance.RACES:
            raise ValueError('Choose a valid race category')
        with self.lock:
            if self.folder and image in self.data and identity_id not in self.data[image].get('identity_ids', []):
                self._restore_identity_links_unlocked()
            if not self.folder or image not in self.data or identity_id not in self.data[image].get('identity_ids', []):
                raise ValueError('That identity is not present in the selected image')
            if identity_id not in identity.REGISTRY.globally_recurring_ids():
                raise ValueError('Only identities appearing in at least two images can be assigned here')
            identity.REGISTRY.assign_race_category(identity_id, race_category)
            # Dropping onto a plate again restores a tag that was removed earlier.
            for rec in self.data.values():
                if identity_id in rec.get('identity_ids', []) and not rec['state'].get('subject_race'):
                    rec['state'].pop('identity_race', None)
            self._refresh_identity_captions_unlocked()
            self._save_unlocked()
            row = identity.REGISTRY.queue_generated_name(identity_id)
            queued = NAME_GENERATION_QUEUE.submit(identity_id) if row and not row[2] else False
            return {'ok':True,'identity_id':identity_id,'race_category':race_category,
                    'name_status':'queued' if queued or (row and row[1]=='queued') else (row[1] if row else 'unassigned')}

    def identity_data(self, image):
        with self.lock:
            return self._identity_data_unlocked(image)

    def _identity_data_unlocked(self, image):
        if not self.folder or image not in self.data:
            raise ValueError('Image not found')
        ids = self.data[image].get('identity_ids', [])
        names = identity.REGISTRY.names(ids)
        recurring = identity.REGISTRY.recurring_ids(self.folder, self.images)
        return [{'id': i, 'name': names.get(i) or '', 'display': names.get(i) or i,
                 'recurring': i in recurring} for i in ids]

    def identity_gallery(self):
        with self.lock:
            if not self.folder:
                return []
            self._restore_identity_links_unlocked()
            entries = identity.REGISTRY.gallery(self.folder, self.images)
            self._hide_group_photos_unlocked(entries)
            if any(entry.get('name_status') == 'named' for entry in entries):
                self._refresh_identity_captions_unlocked()
            for entry in entries:
                if entry.get('race_category') and not entry.get('name'):
                    NAME_GENERATION_QUEUE.submit(entry['id'])
            return entries

    def _identity_groups_unlocked(self):
        """Saved groups with their photos: the dropped one and any sharing two people."""
        present = {}
        for face in identity.REGISTRY.dataset_faces(self.folder, self.images):
            present.setdefault(face['image'], set()).add(face['identity_id'])
        groups = []
        for group in identity.REGISTRY.groups(self.folder):
            members = set(group['members'])
            images = [name for name, ids in present.items()
                      if name == group['image'] or len(ids & members) >= 2]
            if images:
                cover = group['image'] if group['image'] in images else images[0]
                groups.append({'id': group['id'], 'image': cover, 'images': images,
                               'people': len(members)})
        return groups

    def _hide_group_photos_unlocked(self, entries):
        """Show each person with a non-group photo, or flag that they have none."""
        grouped = {name for group in self._identity_groups_unlocked() for name in group['images']}
        if not grouped:
            return
        other = {}
        for face in identity.REGISTRY.dataset_faces(self.folder, self.images):
            if face['image'] not in grouped:
                other.setdefault(face['identity_id'], face)
        for entry in entries:
            if entry['image'] not in grouped:
                continue
            face = other.get(entry['id'])
            if face:
                entry.update(image=face['image'], face_index=face['face_index'], bbox=face['bbox'])
            else:
                entry['grouped_only'] = True

    def identity_groups(self):
        with self.lock:
            return self._identity_groups_unlocked() if self.folder else []

    def add_identity_group(self, image, identity_id):
        with self.lock:
            if self.folder and image in self.data and identity_id not in self.data[image].get('identity_ids', []):
                self._restore_identity_links_unlocked()
            if not self.folder or image not in self.data or identity_id not in self.data[image].get('identity_ids', []):
                raise ValueError('That identity is not present in the selected image')
            members = identity.REGISTRY.dataset_faces(self.folder, [image])
            identity.REGISTRY.add_group(self.folder, image, [face['identity_id'] for face in members])
            return {'ok': True}

    def remove_identity_group(self, group_id):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder first')
            identity.REGISTRY.remove_group(self.folder, group_id)
            return {'ok': True}

    def identity_reviews(self):
        with self.lock:
            return identity.REGISTRY.burst_reviews(self.folder, self.images) if self.folder else []

    def resolve_identity_review(self, identity_id, promote):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder first')
            identity.REGISTRY.resolve_burst_review(identity_id, bool(promote))
            self._refresh_identity_captions_unlocked()
            self._save_unlocked()
            return {'ok': True}

    def sort_identity_images(self, identity_id, images, target, number=None):
        with self.lock:
            if not self.folder or not isinstance(images, list):
                raise ValueError('Select images in the loaded dataset')
            hashes = {face['image']: face['hash'] for face in
                      identity.REGISTRY.occurrences(self.folder, identity_id, self.images)}
            if any(image not in hashes for image in images):
                raise ValueError('Those images do not belong to this identity')
            identity.REGISTRY.sort_images(identity_id, [hashes[image] for image in images], target, number)
            return {'ok': True}

    def identity_occurrences(self, identity_id):
        with self.lock:
            if not self.folder or not isinstance(identity_id, str) or not re.fullmatch(r'identity-[0-9a-f]{10}', identity_id):
                raise ValueError('Invalid identity')
            name = identity.REGISTRY.names([identity_id]).get(identity_id) or ''
            faces = identity.REGISTRY.occurrences(self.folder, identity_id, self.images)
            filed = identity.REGISTRY.sorting(identity_id)
            for face in faces:
                face['shoot'], face['burst'] = filed.get(face['hash'], (None, None))
                face['name'] = name
                face['display'] = name or identity_id
            return faces

    def load_folder(self, folder_path: str, *, build_summary: bool = True) -> dict | None:
        p = Path(folder_path).expanduser().resolve()
        if not p.is_dir():
            raise ValueError(f"Directory not found: {folder_path}")

        with self.lock:
            if (p / duplicate_names.JOURNAL).exists():
                if not SUGGESTER.lock.acquire(blocking=False):
                    raise ValueError('Wait for the image suggestion or learning operation to finish before recovering this folder.')
                try:
                    if not LEARNING_PROGRESS.lock.acquire(blocking=False):
                        raise ValueError('Wait for the learning operation to finish before recovering this folder.')
                    try:
                        if LEARNING_PROGRESS.state and LEARNING_PROGRESS.state['status'] == 'running':
                            raise ValueError('Wait for the learning operation to finish before recovering this folder.')
                        duplicate_names.recover(p)
                    finally: LEARNING_PROGRESS.lock.release()
                finally: SUGGESTER.lock.release()
            images = sorted(f.name for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS)
            ws_file = p / ".pose_workspace.json"
            _require_not_missing(ws_file, p, 'workspace', 'Workspace JSON')
            loaded = {}
            if ws_file.exists():
                _raw, loaded = _read_valid_json(ws_file, _workspace_valid, 'Workspace JSON', p, 'workspace')
            # Also protect and snapshot the app-wide module library in this dataset.
            GROUP_MODULE_SETTINGS.backup_to(p)
            data = {}
            for img in images:
                rec = loaded.get(img)
                if isinstance(rec, dict) and "state" in rec:
                    data[img] = {
                        "state": rec.get("state", {}),
                        "camera_node_id": rec.get("camera_node_id", CAMERA_START),
                        "pose_node_id": rec.get("pose_node_id", POSE_START),
                        "production_node_id": rec.get("production_node_id", production.HARDWARE),
                        **({"choices": rec["choices"]} if isinstance(rec.get("choices"), dict) else {}),
                        **({"reviews": rec["reviews"]} if isinstance(rec.get("reviews"), dict) else {}),
                        **({"identity_ids": [value for value in rec["identity_ids"] if isinstance(value, str) and re.fullmatch(r'identity-[0-9a-f]{10}', value)]} if isinstance(rec.get("identity_ids"), list) else {}),
                    }
                    _migrate_legacy_hip_cock(data[img])
                    _migrate_legacy_sitting_high_cross(data[img])
                    _migrate_splay_amount_pending_to_foot_width(data[img])
                    _migrate_pending_seat_height(data[img])
                    _migrate_pending_crossed_module(data[img])
                    appearance.migrate_black_race_label(data[img]['state'])
                    appearance.migrate_skin_undertones(data[img]['state'])
                    appearance.migrate_lower_body_labels(data[img]['state'])
                    appearance.migrate_podgy_label(data[img]['state'])
                    appearance.migrate_lower_anatomy_labels(data[img]['state'])
                    _migrate_removed_leg_pages(data[img])
                    _migrate_removed_rotation_pages(data[img])
                    _migrate_kneel_sit_choices(data[img])
                    _migrate_ledge_sit_choices(data[img])
                    trees.migrate_elevation_wording(data[img]['state'])
                    trees.migrate_straddle_sit_wording(data[img]['state'])
                    trees.migrate_inner_thigh_wording(data[img]['state'])
                    trees.migrate_straddling_frog_wording(data[img]['state'])
                else:
                    data[img] = _default_image_record()
            self.folder, self.images, self.data = p, images, data
            self.history.clear()
            self._refresh_identity_captions_unlocked()
            # Loading and migrations are in-memory only; the next actual edit
            # snapshots and persists them. Avoid rewriting/backing up a possibly
            # multi-gigabyte workspace just to open or reboot the app.
            return self._get_summary_unlocked() if build_summary else None

    def _save_unlocked(self):
        if not self.folder:
            return
        ws_file = self.folder / ".pose_workspace.json"
        _require_not_missing(ws_file, self.folder, 'workspace', 'Workspace JSON')
        if ws_file.exists():
            previous, _ = _read_valid_json(ws_file, _workspace_valid, 'Workspace JSON', self.folder, 'workspace')
            _snapshot_json(self.folder, 'workspace', previous, _workspace_valid)
        raw = json.dumps(self.data, indent=2)
        _snapshot_json(self.folder, 'workspace', raw, _workspace_valid)
        _atomic_write(ws_file, raw)

    def save_group_module(self, stage, label, caption, pair_only, module_id='', counts=None, contexts=None, model_specific=None, singular='', plural='', parent_id=None, number_forms=None, pose_module=None, pose_text=None, pose_only=None):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder before editing custom modules')
            GROUP_MODULE_SETTINGS.save(stage, label, caption, pair_only, module_id, self.folder, counts, contexts, model_specific, singular, plural, parent_id, number_forms, pose_module, pose_text, pose_only)
            return self._get_summary_unlocked()

    def save_singleton_action(self, label, caption, second_caption='', module_id='', silent_name=None, clothing_items=None, body_parts=None):
        with self.lock:
            if not self.folder: raise ValueError('Load a folder before editing custom actions')
            GROUP_MODULE_SETTINGS.save_singleton_action(label, caption, second_caption, module_id, self.folder, silent_name, clothing_items, body_parts)
            return self._get_summary_unlocked()

    def save_group_action_v2(self, draft):
        if not isinstance(draft, dict): raise ValueError('Invalid action draft')
        label = draft.get('label', '')
        text1 = draft.get('actionText1', '')
        multiple = draft.get('hasMultiplicity', False)
        text2 = draft.get('actionText2', '') if multiple else ''
        pose = draft.get('pose_module', False)
        if not isinstance(pose, bool) or not isinstance(multiple, bool): raise ValueError('Invalid action settings')
        forms = {'one': {'caption': text1}, 'two': {'caption': text2}} if multiple else {}
        with self.lock:
            if not self.folder: raise ValueError('Load a folder before editing custom modules')
            GROUP_MODULE_SETTINGS.save('action_detail', label, text1, False, draft.get('id', ''), self.folder,
                draft.get('counts', []), draft.get('contexts', []), False, parent_id=draft.get('parent_id'),
                number_forms=forms, pose_module=pose, pose_text=label if pose else None, pose_only=False, v2=draft)
            return self._get_summary_unlocked()

    def action_v2_preview(self, text, actor, count, performers, target='each_other', quoted=None, words=None, sample=True, possessive=False, template=None, mode='one'):
        override = False
        if template is not None:
            if not isinstance(template, dict): raise ValueError('Invalid action template')
            text, override = group.v2_action_form(template, mode, count, performers)
            actor = template.get('actorScope')
            possessive = template.get('possessive', False)
        if not isinstance(text, str) or not isinstance(possessive, bool): raise ValueError('Invalid action text')
        result = group.resolve_v2_variants(text, quoted, words, sample=sample)
        result['compiled'] = group.compile_v2_action(result['resolved'], actor, count, performers, target, possessive=possessive, verbatim_multiple=override)
        result['template_text'] = text
        return result

    def action_v2_apply(self, images, stage, module_id, mode, performers, target, quoted, words, expected, detail_physical=None):
        if not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images) or stage not in ('action_detail', 'done') or mode not in ('one', 'two'):
            raise ValueError('Invalid action application')
        if detail_physical is not None and not isinstance(detail_physical, bool): raise ValueError('Invalid contact setting')
        with self.lock:
            if any(i not in self.data or not self.data[i]['state'].get('group_mode') or group.step(self.data[i]['state']) != stage for i in images):
                raise ValueError('Select Group images at the same action step')
            module = next((m for m in GROUP_MODULE_SETTINGS.get()['action_detail'] if m['id'] == module_id and m.get('schemaVersion') == 2), None)
            if not module: raise ValueError('Custom action no longer exists')
            updates = []
            for image in dict.fromkeys(images):
                rec = self.data[image]; macro = copy.deepcopy(rec['state']['group_macro']); count = macro['count']
                entries = copy.deepcopy(group.action_detail_entries(macro))
                existing = next((e for e in entries if e['id'] == module_id), None)
                template = existing.get('v2_template') if existing and existing.get('v2_template') else module
                if not group.custom_count_fits(template, count) or not group.custom_context_fits(template, macro): raise ValueError('Action does not fit the selected images')
                if not isinstance(expected, dict) or any(template.get(key, default) != expected.get(key, default) for key, default in (('actorScope', None), ('actionText1', ''), ('actionText2', ''), ('hasMultiplicity', False), ('possessive', False), ('pluralText1', ''), ('pluralText2', ''))):
                    raise ValueError('This action changed or selected images have different saved templates; choose again')
                result = self.action_v2_preview('', template['actorScope'], count, performers, target, quoted, words, sample=False, template=template, mode=mode)
                entry = {'id':module_id, 'label':template['label'], 'pose_module_name':template['label'], 'caption':result['compiled'], 'counts':copy.deepcopy(template.get('counts', [])), 'pair_only': bool(template.get('pair_only')), 'physical':detail_physical, 'schemaVersion':2, 'v2_count':count, 'v2_template':copy.deepcopy(template)}
                if template.get('pose_module'):
                    entry.update(pose_module=True, pose_text=template['label'], pose_text_from_label=True, pose_module_name=template['label'])
                if existing:
                    # Explicit designation affects selected snapshots independently of later library edits.
                    for key in ('pose_module', 'pose_text', 'pose_text_from_label', 'pose_only', 'pose_module_name'):
                        entry.pop(key, None)
                        if key in existing: entry[key] = copy.deepcopy(existing[key])
                    if existing.get('caption', '').strip(): entry['physical'] = existing.get('physical')
                if not entry['caption'].strip(): entry['physical'] = False
                entries = [entry if e['id'] == module_id else e for e in entries] if existing else entries + [entry]
                macro['action_details'] = entries
                for field in ('action_detail', 'action_detail_custom', 'action_detail_physical'): macro.pop(field, None)
                updates.append((rec, macro))
            if any(rec['state']['group_macro'] != macro for rec, macro in updates):
                self._push_history_unlocked()
                for rec, macro in updates: rec['state']['group_macro'] = macro
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_group_pose_module(self, module_id, enabled, images):
        if not isinstance(images, list) or any(not isinstance(i, str) for i in images) or not isinstance(enabled, bool):
            raise ValueError('Invalid pose module selection')
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder before editing custom modules')
            if any(i not in self.data or not self.data[i]['state'].get('group_mode') for i in images):
                raise ValueError('Select Group images')
            changes = []
            for image in dict.fromkeys(images):
                rec = self.data[image]
                macro = copy.deepcopy(rec['state'].get('group_macro'))
                if not isinstance(macro, dict):
                    continue
                entries = copy.deepcopy(group.action_detail_entries(macro))
                entry = next((e for e in entries if e['id'] == module_id), None)
                if entry is None:
                    continue
                if enabled:
                    entry['pose_module_name'] = entry.get('pose_module_name') or entry.get('v2_template', {}).get('label') or entry['label']
                    entry['pose_text'] = entry['pose_module_name']
                    entry['pose_text_from_label'] = True
                    if isinstance(entry.get('_slash_templates'), dict):
                        entry['_slash_templates'].pop('pose_text', None)
                        if not entry['_slash_templates']: entry.pop('_slash_templates')
                    entry.pop('pose_text_from_caption', None)
                    entry.pop('pose_only', None)
                    entry['pose_module'] = True
                else:
                    if not entry.get('caption', '').strip():
                        raise ValueError('Remove the pose-only snapshot before disabling the pose module')
                    entry.pop('pose_module', None)
                    entry.pop('pose_only', None)
                    entry.pop('pose_text_from_label', None)
                if entries != group.action_detail_entries(macro):
                    macro['action_details'] = entries
                    for field in ('action_detail', 'action_detail_custom', 'action_detail_physical'):
                        macro.pop(field, None)
                    changes.append((rec, macro))
            GROUP_MODULE_SETTINGS.set_pose_only(module_id, enabled, self.folder)
            if changes:
                self._push_history_unlocked()
                for rec, macro in changes: rec['state']['group_macro'] = macro
                self._save_unlocked()
            return self._get_summary_unlocked()

    def delete_group_module(self, stage, module_id):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder before editing custom modules')
            GROUP_MODULE_SETTINGS.delete(stage, module_id, self.folder)
            return self._get_summary_unlocked()

    def set_builtin_action_deleted(self, option_id, deleted):
        with self.lock:
            if not self.folder: raise ValueError('Load a folder before editing action plates')
            GROUP_MODULE_SETTINGS.set_builtin_action_deleted(option_id, deleted, self.folder)
            return self._get_summary_unlocked()

    def preview_group_workshop(self, image, draft, performers=None, number_mode='one'):
        if not isinstance(image, str) or not isinstance(draft, dict) or number_mode not in ('one', 'two'):
            raise ValueError('Invalid workshop preview')
        with self.lock:
            if image:
                rec = self.data.get(image)
                if not rec or not rec['state'].get('group_mode') or not isinstance(rec['state'].get('group_macro'), dict):
                    raise ValueError('Select a Group image with a saved configuration')
                state = copy.deepcopy(rec['state'])
            else:
                state = {'group_mode': True, 'group_macro': {'count': 2, 'root': 'standing', 'cohesion': 'face_to_face'}}
            macro = state['group_macro']
            count = macro.get('count')
            if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
                raise ValueError('Select a Group image with a model count')
            allowed = draft.get('counts', [])
            if not isinstance(allowed, list) or any(not isinstance(n, int) or isinstance(n, bool) or not 2 <= n <= 12 for n in allowed):
                raise ValueError('Invalid model count')
            if allowed and count not in allowed:
                raise ValueError('This plate is not available for the preview image model count')
            contexts = draft.get('contexts', [])
            if not isinstance(contexts, list) or any(c not in ('standing', 'sitting', 'kneeling', 'reclining', 'mixed_level') for c in contexts):
                raise ValueError('Invalid posture context')
            if contexts and group.context_for(macro) not in contexts:
                raise ValueError('This plate is not available for the preview image posture')
            model_specific = draft.get('model_specific', False)
            pose_module = draft.get('pose_module', False)
            pose_only = draft.get('pose_only', False)
            if not isinstance(model_specific, bool) or not isinstance(pose_module, bool) or not isinstance(pose_only, bool) or (pose_only and not pose_module): raise ValueError('Invalid plate settings')
            def preview_text(value, label):
                return group._text(value, label, 300)
            detail = {'id': draft.get('id') or 'custom_workshop_preview',
                      'label': preview_text(draft.get('label', ''), 'Plate name') or 'Preview',
                      'caption': preview_text(draft.get('caption', ''), 'Interaction text'), 'physical': draft.get('physical', True)}
            if not isinstance(detail['physical'], bool): raise ValueError('Invalid contact classification')
            if not isinstance(detail['id'], str) or len(detail['id']) > 100: raise ValueError('Invalid plate ID')
            if pose_module:
                detail.update(pose_module=True, pose_text=preview_text(draft.get('pose_text', ''), 'Pose integration text'))
                if pose_only: detail['pose_only'] = True
            forms = draft.get('number_forms') or {}
            if not isinstance(forms, dict): raise ValueError('Invalid action forms')
            selected = forms.get(number_mode, {})
            if not isinstance(selected, dict): raise ValueError('Invalid action form')
            if forms:
                detail['caption'] = preview_text(selected.get('caption', ''), 'Interaction text')
            if model_specific:
                detail.update(model_specific=True,
                              singular=preview_text(selected.get('singular', '') if forms else draft.get('singular', ''), 'Individual phrase'),
                              plural=preview_text(selected.get('plural', '') if forms else draft.get('plural', ''), 'All-models phrase'),
                              performers=group.validate_action_performers(performers, count))
            entries = copy.deepcopy(group.action_detail_entries(macro))
            entries = [e for e in entries if e.get('id') != detail['id']]
            # Even an empty draft should render the existing compiled caption.
            if detail['caption']:
                entries.append(detail)
            macro['action_details'] = entries
            return trees.compile_all_fields(state)

    def update_action_groups(self, stage, operation, group_id='', label='', color='', plate_id=''):
        with self.lock:
            if not self.folder:
                raise ValueError('Load a folder before editing action groups')
            GROUP_MODULE_SETTINGS.update_action_groups(stage, operation, group_id, label, color, plate_id, self.folder)
            return self._get_summary_unlocked()

    def _push_history_unlocked(self):
        self.history.append(copy.deepcopy(self.data))
        if len(self.history) > 40:
            self.history.pop(0)

    def undo(self) -> dict:
        with self.lock:
            if self.history:
                self.data = self.history.pop()
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_pose_action_tags(self, images, option_id='', operation='add', singleton_mode=None, variant_choices=None, inspect_variants=False, clothing_item=None, inspect_clothing=False, search_preview=False, search_expected=None, body_part=None, inspect_body_parts=False):
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or not isinstance(option_id, str) or operation not in ('add', 'remove', 'clear')):
            raise ValueError('Invalid action assignment')
        with self.lock:
            if any(i not in self.data for i in images):
                raise ValueError('Select valid Pose images')
            targets = [self.data[i] for i in dict.fromkeys(images)]
            if any(r['state'].get('group_mode') or
                   (r.get('reviews') and not (r['pose_node_id'] == 'pose_action' and set(r['reviews']) == {'pose'}))
                   for r in targets):
                raise ValueError('Select Pose images without an unrelated pending review')
            if operation == 'add':
                if singleton_mode is not None:
                    modules = GROUP_MODULE_SETTINGS.get()
                    candidate = next((m for m in _singleton_action_candidates(modules) if m['id'] == option_id and not m['hidden']), None)
                    if not candidate or not any(m['id'] == singleton_mode for m in candidate['modes']):
                        raise ValueError('That individual action is no longer available')
                    text = next(m['text'] for m in candidate['modes'] if m['id'] == singleton_mode)
                    new_item = {'id': option_id, 'label': candidate['label'], 'caption': text}
                    if candidate.get('silent_name') is True: new_item['silent_name'] = True
                    if inspect_variants and not inspect_clothing and not inspect_body_parts:
                        return _resolve_interaction_variants([new_item], variant_choices, inspect=True)
                    _resolve_interaction_variants([new_item], variant_choices)
                    clothing_options = candidate.get('clothing_items', [])
                    body_options = candidate.get('body_parts', [])
                    needs_clothing = bool(clothing_options and CLOTHING_PLACEHOLDER.search(new_item['caption']))
                    needs_body_part = bool(body_options and BODY_PART_PLACEHOLDER.search(new_item['caption']))
                    if inspect_variants:
                        return {'needs_clothing': needs_clothing, 'clothing_items': clothing_options if needs_clothing else [],
                                'needs_body_part': needs_body_part, 'body_parts': body_options if needs_body_part else []}
                    if needs_clothing and (not isinstance(clothing_item, str) or clothing_item not in clothing_options):
                        raise ValueError('Choose a clothing item for X.')
                    if needs_body_part and (not isinstance(body_part, str) or body_part not in body_options):
                        raise ValueError('Choose a body part for Y.')
                    substitutions = {'X': clothing_item if needs_clothing else 'X',
                                     'Y': body_part if needs_body_part else 'Y'}
                    new_item['caption'] = re.sub(r'(?<![\w-])[XY](?![\w-])',
                                                 lambda match: substitutions[match.group(0)], new_item['caption'])
                    if _SINGLETON_PAIR_TEXT.search(new_item['caption']):
                        raise ValueError('This wording describes more than one person; choose an individual alternative')
                    new_item.pop('_slash_templates', None)
                else:
                    node = get_tab_node('pose', 'pose_action', {})
                    opt = next((o for o in node['options'] if o['id'] == option_id and o['id'] not in ('none', 'continue_actions')), None)
                    if not opt: raise ValueError('That action is no longer available')
                    new_item = {'id': opt['id'], 'label': opt['label'], 'caption': opt['updates']['pose_action_text']}
            if search_preview or search_expected is not None:
                if len(images) != 1 or operation != 'add': raise ValueError('Search applies one action to one image')
                rec = targets[0]; field = 'ACTION'
                raw = rec['state'].get('suggestion_locks', {})
                locks = raw.get(field, []) if isinstance(raw, dict) else []
                if not isinstance(locks, list) or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) or not isinstance(x.get('source'), str) for x in locks):
                    raise ValueError('Action locks need review before applying this choice')
                text = trees._compile_pose_action({'pose_actions':[new_item]})
                expected = [{'text':x['text'], 'source':x['source']} for x in locks]
                conflicts = [x['text'] for x in locks if caption_schema.suggestions_conflict(field, text, x['text'])]
                if search_preview: return {'text':text, 'field':field, 'locks':expected, 'conflicts':conflicts}
                if not isinstance(search_expected, dict) or search_expected.get('folder') != str(self.folder) or search_expected.get('locks') != expected or search_expected.get('text') != text or search_expected.get('replace') != conflicts:
                    raise ValueError('Action locks changed. Review and try again.')
                if locks:
                    if not conflicts and any(caption_schema.normalize_value(part) == caption_schema.normalize_value(text)
                                             for x in locks for part in re.split(r',\s*', x['text'])):
                        return self._get_summary_unlocked()
                    update = self._suggestion_lock_update(images[0], field, text, 'manual', replace=conflicts)
                    if update:
                        history = list(self.history); self._push_history_unlocked()
                        try:
                            target, key, saved = update
                            target['state'][key] = saved
                            self._save_unlocked()
                        except Exception:
                            self.data = self.history[-1]; self.history = history; raise
                    return self._get_summary_unlocked()
            updates = []
            for rec in targets:
                entries = copy.deepcopy(trees.pose_action_entries(rec['state']))
                # Recover the user's original custom plate name when upgrading a legacy selection.
                old = rec.get('choices', {}).get('pose', {}).get('pose_action', {})
                if 'pose_actions' not in rec['state'] and entries and old.get('option_id') == entries[0]['id']:
                    entries[0]['label'] = old.get('label') or entries[0]['label']
                if operation == 'clear': entries = []
                elif operation == 'remove': entries = [item for item in entries if item['id'] != option_id]
                elif not any(item['id'] == option_id for item in entries): entries.append(copy.deepcopy(new_item))
                elif singleton_mode is not None and candidate.get('clothing_items'):
                    # Reapplying a clothing template changes its chosen wording/item
                    # in place, without duplicating the action or disturbing others.
                    entries = [copy.deepcopy(new_item) if item['id'] == option_id else item for item in entries]
                updates.append(entries)
            if any(trees.pose_action_entries(rec['state']) != entries for rec, entries in zip(targets, updates)):
                self._push_history_unlocked()
                for rec, entries in zip(targets, updates):
                    state = rec['state']
                    state['pose_actions'] = entries
                    state.pop('pose_action_id', None); state.pop('pose_action_text', None)
                    # Completed images can be edited without rerouting unrelated steps.
                    if rec['pose_node_id'] != 'pose_action':
                        rec.setdefault('choices', {}).setdefault('pose', {})['pose_action'] = {
                            'node_id': 'pose_action', 'title': 'Action Detail (optional)', 'option_id': 'continue_actions',
                            'label': ', '.join(x.get('label', x['caption']) for x in entries) or 'None / Skip',
                            'updates': {'pose_actions': copy.deepcopy(entries)}}
                self._save_unlocked()
            return self._get_summary_unlocked()

    def copy_image_tags(self, folder, source, images):
        """Give other images the Pose Actions tags of one image, as a single undo step.

        Each kind of tag the source has replaces that kind on the target. Kinds the
        source does not have are left alone, so copying never just wipes a tag.
        """
        if not isinstance(source, str) or not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images):
            raise ValueError('Drag one image onto another to copy its tags')
        with self.lock:
            targets = [i for i in dict.fromkeys(images) if i != source]
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in [source, *targets]):
                raise ValueError('The loaded folder or images changed.')
            origin = self.data[source]
            if not targets or any(self.data[i]['state'].get('group_mode') for i in [source, *targets]):
                raise ValueError('Tags can only be copied between single-person images')
            state = origin['state']
            actions = _pose_action_display(origin)
            shot = state.get('camera_shot_modifier')
            race = state.get('subject_race')
            tags = {key: value for key, value in (state.get('beauty_tags') or {}).items()
                    if key in appearance.BY_ID and isinstance(value, list) and value}
            if not (actions or shot or race or tags):
                raise ValueError(f'{source} has no tags to copy. Drag the tagged image onto the untagged one.')
            if actions and any(rec.get('reviews') and not (rec['pose_node_id'] == 'pose_action' and set(rec['reviews']) == {'pose'})
                               for rec in (self.data[i] for i in targets)):
                raise ValueError('Finish the pending review on the target image before copying actions to it')
            skipped, changes = set(), {}
            for name in targets:
                rec = copy.deepcopy(self.data[name])
                target = rec['state']
                if race: target['subject_race'] = race
                if shot: target['camera_shot_modifier'] = shot
                if tags:
                    merged = target.setdefault('beauty_tags', {})
                    for group_id, values in tags.items():
                        if group_id == 'nipple_areola':
                            allowed = piercing_labels_for_state(target)
                            wrong = {v for v in values if v in appearance.PIERCING_SIDE_LABELS and v not in allowed}
                            if wrong:
                                skipped.update(wrong)
                                values = [v for v in values if v not in wrong]
                                if not values: continue
                        for value in values: appearance.apply_makeup_exclusions(merged, group_id, value)
                        merged[group_id] = list(values)
                        for extra in ('beauty_y', 'beauty_z'):
                            saved = {k: v for k, v in (state.get(extra) or {}).get(group_id, {}).items() if k in values}
                            if saved: target.setdefault(extra, {})[group_id] = saved
                            elif isinstance(target.get(extra), dict): target[extra].pop(group_id, None)
                    # A hairless amount and a hair shape cannot both survive.
                    hairless = 'Shaved / hairless' in merged.get('pubic_hair_amount', [])
                    details = ('pubic_hair_shape', 'pubic_hair_distribution')
                    if hairless and 'pubic_hair_amount' in tags:
                        for key in details: merged.pop(key, None)
                    elif hairless and any(key in tags for key in details):
                        merged.pop('pubic_hair_amount', None)
                    if not merged: target.pop('beauty_tags', None)
                if actions and actions != _pose_action_display(rec):
                    target['pose_actions'] = copy.deepcopy(actions)
                    target.pop('pose_action_id', None); target.pop('pose_action_text', None)
                    if rec['pose_node_id'] != 'pose_action':
                        rec.setdefault('choices', {}).setdefault('pose', {})['pose_action'] = {
                            'node_id': 'pose_action', 'title': 'Action Detail (optional)', 'option_id': 'continue_actions',
                            'label': ', '.join(x.get('label', x['caption']) for x in actions),
                            'updates': {'pose_actions': copy.deepcopy(actions)}}
                if rec != self.data[name]: changes[name] = rec
            if changes:
                history = list(self.history); self._push_history_unlocked()
                try:
                    self.data.update(changes)
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]; self.history = history; raise
            return {'state': self._get_summary_unlocked(), 'changed': len(changes), 'skipped': sorted(skipped)}

    def set_pose_action_batch(self, images, option_id):
        # Retain the earlier API while adopting additive modifier semantics.
        return self.set_pose_action_tags(images, option_id, 'clear' if option_id == 'none' else 'add')

    def apply_option(self, tab: str, node_id: str, option_id: str, images: list[str], surface_text: str | None = None) -> dict:
        if tab == 'pose' and node_id == 'pose_action' and option_id not in ('none', 'continue_actions'):
            return self.set_pose_action_tags(images, option_id)
        if tab == "production":
            return self.apply_production(node_id, option_id, images)
        if tab == "pose" and option_id in _SITTING_EXITS:
            return self._move_out_of_sitting(node_id, _SITTING_EXITS[option_id], images)
        with self.lock:
            if not self.folder or not images:
                return self._get_summary_unlocked()
            if tab == "pose" and any(self.data.get(img, {}).get("state", {}).get("group_mode") for img in images):
                raise ValueError("Group images must be returned to Pose before editing the single-subject workflow")
            node_key = "camera_node_id" if tab == "camera" else "pose_node_id"
            # Validate the entire batch before mutating any image.
            # A combination must be valid for every selected image, even if
            # their crop/visibility differs from the sample shown in the UI.
            if tab == "pose" and node_id in ("standing_split_bend", "standing_cross_tier", "standing_thigh_contact", "standing_generic_detail", "standing_generic_side", "standing_flush_knee_bend", "torso_side_support", "torso_support_type", "torso_support_object", "torso_support_arm_count", "torso_support_arm_part", "torso_support_arm_target", "standing_generic_forward_degree", "standing_generic_both_knee_bend"):
                for img in images:
                    rec = self.data.get(img)
                    if rec and rec[node_key] == node_id:
                        node = _get_tab_node_readonly(tab, node_id, rec["state"])
                        if not any(o["id"] == option_id for o in _node_choices(node)):
                            if node_id in ("standing_cross_tier", "standing_thigh_contact"):
                                raise ValueError("Choose a thigh-contact or crossing option only when both thighs are visible in every selected image.")
                            if node_id in ("standing_generic_detail", "standing_generic_side"):
                                raise ValueError("Choose a leg detail or side visible in every selected image.")
                            if node_id in ("standing_generic_forward_degree", "standing_generic_both_knee_bend"):
                                raise ValueError("Choose a thigh angle or knee bend visible in every selected image.")
                            if node_id == "torso_side_support":
                                raise ValueError("Choose hand support visible in every selected image.")
                            if node_id.startswith("torso_support_"):
                                raise ValueError("Choose a support option available and visible in every selected image.")
                            raise ValueError("Choose bends only for knees visible in every selected image.")
            if (tab == "pose" and node_id in ("standing_foot_stance", "footwear", "torso_pitch", "torso_lateral_and_arch", "torso_slouch_arch", "arm_configuration", "arm_limb_holding")
                    and any(trees._walking_active(self.data.get(img, {}).get("state", {})) for img in images if img in self.data)):
                for img in images:
                    rec = self.data.get(img)
                    if rec and rec[node_key] == node_id and not any(o['id'] == option_id for o in _node_choices(_get_tab_node_readonly(tab, node_id, rec['state']))):
                        raise ValueError("Choose an option available for every selected walking image.")
            if tab == 'pose' and seated_leg_tiers.parse(node_id):
                contexts = set()
                tier_id_sets = set()
                origin, depth = seated_leg_tiers.parse(node_id)
                for img in images:
                    rec = self.data.get(img)
                    if rec and rec[node_key] == node_id:
                        contexts.add(tuple(rec['state'].get(seated_leg_tiers.key(origin, i)) for i in range(depth)))
                        side = _get_tab_node_readonly(tab, node_id, rec['state'])
                        tier_id_sets.add(tuple(o['id'] for o in side.get('ui_buckets', side.get('buckets', []))))
                        if not any(o['id'] == option_id for o in _node_choices(side)):
                            raise ValueError(
                                'Choose a pelvis option available for every selected image.'
                                if origin == 'pelvis_orientation'
                                else 'Choose a leg option available for every selected image.'
                            )
                if len(tier_id_sets) > 1 or (not str(option_id).startswith('seated_group__') and len(contexts) > 1):
                    raise ValueError(
                        'Choose images with the same earlier pelvis selections.'
                        if origin == 'pelvis_orientation'
                        else 'Choose images with the same earlier leg selections.'
                    )
            if tab == "pose" and (node_id == "standing_archetype" or node_id.endswith("_leg_details")):
                for img in images:
                    rec = self.data.get(img)
                    if rec and rec[node_key] == node_id and not any(
                            o['id'] == option_id for o in _node_choices(_get_tab_node_readonly(tab, node_id, rec['state']))):
                        raise ValueError("Choose a leg configuration available for every selected image's visibility.")
            if tab == "pose" and node_id == "leg_side__standing_leg_details" and option_id == "leg_anchor_both":
                for img in images:
                    rec = self.data.get(img)
                    if rec and rec[node_key] == node_id and not any(o["id"] == option_id for o in _node_choices(_get_tab_node_readonly(tab, node_id, rec["state"]))):
                        raise ValueError("Choose both only when both thighs are visible in every selected image.")
            if tab == "pose" and node_id in ("standing_distal_orientation", "leg_side__standing_distal_orientation"):
                for img in images:
                    rec = self.data.get(img)
                    if not rec or rec[node_key] != node_id:
                        continue
                    node = _get_tab_node_readonly(tab, node_id, rec["state"])
                    opt = next((o for o in _node_choices(node) if o["id"] == option_id), None)
                    if opt and "standing_toes_propped" in opt.get("updates", {}):
                        _validate_foot_lift_and_toes(trees._standing_effective_lifted_foot(rec["state"]), opt["updates"]["standing_toes_propped"])
                        if option_id.startswith("distal_independent_side__"):
                            direction, prop = option_id.split("__")[1:]
                            hidden = trees._secondary_hidden_leg_parts(rec["state"], "foot")
                            if direction in hidden or prop in hidden:
                                raise ValueError("Choose a visible foot for direction and toe support.")
                        if node.get("simple_distal") and option_id.startswith("leg_anchor_"):
                            spec = node["simple_distal"]
                            if option_id.removeprefix("leg_anchor_") in spec["disabled_sides"][spec["active_row"]]:
                                raise ValueError("Choose a visible, grounded side for this detail.")
            if option_id == "custom_surface" and (node_id in ("sitting_surface", "torso_support_object", "torso_support_arm_target") or trees._surface_any_node_origin(node_id)):
                if node_id == "torso_support_object":
                    _normalize_support_object_phrase(surface_text)
                elif node_id == "torso_support_arm_target":
                    _normalize_support_arm_phrase(surface_text)
                else:
                    _custom_surface_value(surface_text)
                if any(not self.data.get(img) or self.data[img][node_key] != node_id for img in images):
                    raise ValueError("Select images at the same support-surface step.")
            self._push_history_unlocked()
            applied_archetypes = 0

            for img in images:
                rec = self.data.get(img)
                if not rec:
                    continue
                cur_node = rec[node_key]
                if cur_node != node_id:
                    continue
                node_def = _get_tab_node_readonly(tab, cur_node, rec["state"])
                opt = next((o for o in _node_choices(node_def) if o["id"] == option_id), None)
                if not opt:
                    continue
                opt = _customize_surface_option(cur_node, option_id, opt, surface_text)
                if tab == 'pose' and cur_node == 'pose_action' and option_id == 'none':
                    opt = copy.deepcopy(opt)
                    opt['updates'] = {'pose_actions': [], 'pose_action_id': None, 'pose_action_text': ''}
                if tab == 'pose' and cur_node == 'pose_action' and option_id == 'continue_actions':
                    opt = copy.deepcopy(opt)
                    entries = copy.deepcopy(trees.pose_action_entries(rec['state']))
                    opt['label'] = ', '.join(x.get('label', x['caption']) for x in entries) or 'None / Skip'
                    if 'pose_actions' in rec['state']:
                        opt['updates'] = {'pose_actions': entries}
                    else:
                        opt['updates'] = {k: rec['state'][k] for k in ('pose_action_id', 'pose_action_text') if k in rec['state']}
                if tab == "pose" and (cur_node == "standing_lift_height" or
                        (cur_node == "standing_leg_details" and rec["state"].get("standing_mode") in ("leg_lift", "knee_lift"))):
                    opt = copy.deepcopy(opt)
                    opt.setdefault("updates", {})["standing_wall_braced"] = bool(rec["state"].get("standing_wall_braced"))
                    for key in ("standing_lift_thigh", "standing_lift_knee_bend"):
                        opt["updates"][key] = rec["state"].get(key, "")
                if tab == "pose" and cur_node == "sitting_crossed_module":
                    opt = copy.deepcopy(opt)
                    opt.setdefault("updates", {}).setdefault("sitting_crossed_under_thigh", bool(rec["state"].get("sitting_crossed_under_thigh")))
                # A camera visibility choice can change a completed pose's
                # route. Snapshot it before applying the choice and send any
                # incompatible choices to the cross-tab review mechanism.
                visibility_choice = tab == "camera" and (
                    cur_node in ("hip_up_leg_visibility", "foreshortened_extent") or option_id == "upper_body"
                    or (trees._secondary_node_id(cur_node) or (None,))[0] == "source"
                    or (cur_node == "primary_framing" and (option_id == "lower_body" or rec["state"].get("primary_framing") == "Lower-body framing")))
                old_visibility = trees.compute_visibility_flags(rec["state"]) if visibility_choice else None
                pose_snapshot = _review_snapshot(rec, "pose") if visibility_choice and not rec.get("reviews", {}).get("pose") else {}
                pose_pending = rec["pose_node_id"]
                changed = [key for key, value in opt.get("updates", {}).items() if rec["state"].get(key, object()) != value]
                if tab == "pose" and cur_node == "sitting_archetype":
                    rec["state"].pop("sitting_quarantined", None)
                rec["state"].update(copy.deepcopy(opt.get("updates", {})))
                if tab == "camera" and "primary_framing" in opt.get("updates", {}):
                    rec["state"].pop("framing_occluded", None)
                    if self.framing_wording.enabled:
                        rec["state"]["framing_cropped"] = True
                    else:
                        rec["state"].pop("framing_cropped", None)
                if tab == "camera" and cur_node == "camera_azimuth_bracket":
                    rec["state"].pop("camera_vertical", None)
                rec.setdefault("choices", {}).setdefault(tab, {})[cur_node] = _choice_entry(node_def, opt)
                if _is_ranked_node(tab, cur_node):
                    applied_archetypes += 1
                rec[node_key] = advance_tab_node(tab, cur_node, rec["state"])
                review = rec.get("reviews", {}).get(tab)
                if review:
                    review["visited"].append(cur_node)
                    review["protected"] = list(set(review.get("protected", [])) | set(opt.get("updates", {})))
                    review["changed"] = list(set(review.get("changed", [])) | set(changed))
                    _continue_review(rec, tab, rec[node_key])
                if pose_snapshot and old_visibility != trees.compute_visibility_flags(rec["state"]):
                    rec.setdefault("reviews", {})["pose"] = {
                        "old": pose_snapshot, "visited": [], "protected": list(opt.get("updates", {})),
                        "changed": changed, "cross_tab": True, "original_pending": pose_pending}
                    _continue_review(rec, "pose", POSE_START)

            self._save_unlocked()
            if applied_archetypes > 0:
                self._record_archetype_frequency(node_id, option_id, applied_archetypes)
            return self._get_summary_unlocked()

    def _move_out_of_sitting(self, node_id: str, target: str, images: list[str]) -> dict:
        """Refile images sorted into Sitting by mistake, as if the target had been chosen."""
        if node_id != "sitting_archetype":
            raise ValueError("Images can only be sent elsewhere from the Sitting pose page")
        with self.lock:
            records = [self.data[img] for img in dict.fromkeys(images) if img in self.data]
            records = [rec for rec in records
                       if rec.get("pose_node_id") == node_id and not rec["state"].get("group_mode")]
            if any(rec.get("reviews") for rec in records):
                raise ValueError("Finish the affected review steps before moving these images")
            if not records:
                return self._get_summary_unlocked()
            self._push_history_unlocked()
            for rec in records:
                state = rec["state"]
                for key in list(state):
                    if key.startswith("sitting_") or key == "pose_archetype":
                        state.pop(key)
                node = _get_tab_node_readonly("pose", POSE_START, state)
                opt = next(o for o in _node_choices(node) if o["id"] == target)
                state.update(copy.deepcopy(opt.get("updates", {})))
                rec.setdefault("choices", {})["pose"] = {POSE_START: _choice_entry(node, opt)}
                rec["pose_node_id"] = advance_tab_node("pose", POSE_START, state)
            self._save_unlocked()
            return self._get_summary_unlocked()

    def set_pose_motion(self, images: list[str], key: str, enabled: bool, editing: bool = False, node_id: str = "standing_archetype") -> dict:
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or key not in ("pose_dance", "pose_locomotion") or not isinstance(enabled, bool)
                or not isinstance(editing, bool) or node_id != "standing_archetype"):
            raise ValueError("Invalid pose modifier request")
        with self.lock:
            if editing and len(set(images)) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec or rec["state"].get("group_mode") or rec.get("reviews"):
                    raise ValueError("Finish the affected review before changing this pose modifier")
                if editing:
                    if not any(c["node_id"] == node_id for c in _choice_path(rec, "pose")):
                        raise ValueError("This pose choice is no longer available for editing")
                elif rec["pose_node_id"] != node_id:
                    raise ValueError("Select images at the same pose selection step")
                records.append(rec)
            if not any(bool(r["state"].get(key)) != enabled for r in records):
                return self._get_summary_unlocked()
            snapshots = [_review_snapshot(r, "pose") if editing and key == "pose_locomotion" else {} for r in records]
            self._push_history_unlocked()
            for rec, snapshot in zip(records, snapshots):
                if enabled:
                    rec["state"][key] = True
                else:
                    rec["state"].pop(key, None)
                if editing and key == "pose_locomotion":
                    rec.setdefault("reviews", {})["pose"] = {"old": snapshot, "visited": [], "protected": [key],
                        "changed": [key], "cross_tab": True, "original_pending": rec["pose_node_id"]}
                    _continue_review(rec, "pose", POSE_START)
            self._save_unlocked()
            return self._get_summary_unlocked()

    def set_sitting_quarantine(self, images: list[str], enabled: bool) -> dict:
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or not isinstance(enabled, bool)):
            raise ValueError("Invalid quarantine request")
        with self.lock:
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec or rec["state"].get("group_mode"):
                    raise ValueError("Select non-group images on Sitting Archetype")
                if rec.get("pose_node_id") != "sitting_archetype":
                    raise ValueError("Quarantine is only available on Sitting Archetype")
                records.append(rec)
            if not any(bool(r["state"].get("sitting_quarantined")) != enabled for r in records):
                return self._get_summary_unlocked()
            self._push_history_unlocked()
            for rec in records:
                if enabled:
                    rec["state"]["sitting_quarantined"] = True
                else:
                    rec["state"].pop("sitting_quarantined", None)
            self._save_unlocked()
            return self._get_summary_unlocked()

    def set_camera_shot(self, folder, images, shot, require_visible=False):
        """Set or clear one independent, image-wide shot modifier atomically."""
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or len(set(images)) != len(images) or not isinstance(shot, str)
                or (shot and shot not in trees.CAMERA_SHOT_MODIFIERS) or not isinstance(require_visible, bool)):
            raise ValueError('Select valid images and a valid camera shot modifier.')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(img not in self.data for img in images):
                raise ValueError('The loaded folder or images changed.')
            records = [self.data[img] for img in images]
            if require_visible and shot:
                for rec in records:
                    state = rec['state']
                    locks = state.get('group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks', {})
                    if isinstance(locks, dict) and locks.get('CAMERA DETAILS'):
                        raise ValueError('CAMERA DETAILS is locked. Unlock it in Head Start before applying a shot modifier here.')
            if any(rec['state'].get('camera_shot_modifier', '') != shot for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if shot: rec['state']['camera_shot_modifier'] = shot
                    else: rec['state'].pop('camera_shot_modifier', None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_torso_bent_laterally(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        if not isinstance(enabled, bool) or not isinstance(editing, bool) or not isinstance(images, list) or not images:
            raise ValueError("Invalid torso modifier request")
        with self.lock:
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec or rec["state"].get("group_mode") or rec.get("reviews"):
                    raise ValueError("Finish the affected review before changing this torso modifier")
                if editing:
                    if not any(c["node_id"] == "torso_pitch" or c["node_id"].startswith("seated_leg_tier__torso_pitch__") for c in _choice_path(rec, "pose")):
                        raise ValueError("This torso choice is not available for editing")
                elif rec["pose_node_id"] != "torso_pitch" and not rec["pose_node_id"].startswith("seated_leg_tier__torso_pitch__"):
                    raise ValueError("Images must be at the torso orientation step")
                records.append(rec)
            if any(bool(rec["state"].get("torso_bent_laterally")) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["torso_bent_laterally"] = True
                    else:
                        rec["state"].pop("torso_bent_laterally", None)
                self._save_unlocked()
            return self._get_summary_unlocked()
    def set_torso_support_arm_bent(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        if not isinstance(enabled, bool) or not isinstance(editing, bool) or not isinstance(images, list) or not images:
            raise ValueError("Invalid arm-support modifier request")
        with self.lock:
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec or rec["state"].get("group_mode") or rec.get("reviews"):
                    raise ValueError("Finish the affected review before changing this arm-support modifier")
                if editing:
                    if not any(choice.get("node_id") == "torso_support_arm_part" for choice in _choice_path(rec, "pose")):
                        raise ValueError("This arm-support choice is not available for editing")
                elif rec.get("pose_node_id") != "torso_support_arm_part":
                    raise ValueError("Images must be at the arm-support bracing-contact step")
                records.append(rec)
            if any(bool(rec["state"].get("torso_support_arm_bent")) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["torso_support_arm_bent"] = True
                    else:
                        rec["state"].pop("torso_support_arm_bent", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_pelvis_side_sway(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        """Set an independent pose modifier without choosing or advancing pelvis."""
        if not isinstance(enabled, bool) or not isinstance(editing, bool) or not isinstance(images, list):
            raise ValueError("Invalid modifier request")
        with self.lock:
            if not self.folder or not images or any(not isinstance(img, str) for img in images):
                raise ValueError("Select at least one image")
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(_is_pelvis_node(c["node_id"]) for c in _choice_path(rec, "pose")):
                        raise ValueError("This pelvis choice is not available for editing")
                elif not _is_pelvis_node(rec["pose_node_id"]):
                    raise ValueError("Images must be at the pelvis orientation step")
                records.append(rec)
            if any(bool(rec["state"].get("pelvis_side_sway", False)) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    rec["state"]["pelvis_side_sway"] = enabled
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_head_tilt(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        """Set head tilt independently of the chosen shoulder direction."""
        if not isinstance(enabled, bool) or not isinstance(editing, bool) or not isinstance(images, list):
            raise ValueError("Invalid head tilt request")
        with self.lock:
            if not self.folder or not images or any(not isinstance(img, str) for img in images):
                raise ValueError("Select at least one image")
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(c["node_id"] == "shoulder_tilt" for c in _choice_path(rec, "pose")):
                        raise ValueError("This shoulder choice is not available for editing")
                elif rec["pose_node_id"] != "shoulder_tilt":
                    raise ValueError("Images must be at the shoulder tilt step")
                records.append(rec)
            if any(bool(rec["state"].get("head_tilted", False)) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["head_tilted"] = True
                    else:
                        rec["state"].pop("head_tilted", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_shoulder_rotation(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        """Set a subtle shoulder rotation without changing the tilt choice."""
        if not isinstance(enabled, bool) or not isinstance(editing, bool) or not isinstance(images, list):
            raise ValueError("Invalid shoulder rotation request")
        with self.lock:
            if not self.folder or not images or any(not isinstance(img, str) for img in images):
                raise ValueError("Select at least one image")
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(c["node_id"] == "shoulder_tilt" for c in _choice_path(rec, "pose")):
                        raise ValueError("This shoulder choice is not available for editing")
                elif rec["pose_node_id"] != "shoulder_tilt":
                    raise ValueError("Images must be at the shoulder tilt and rotation step")
                if not trees._needs_shoulder_tilt(rec["state"]):
                    raise ValueError("Shoulders must be visible in every selected image")
                records.append(rec)
            if any(bool(rec["state"].get("shoulder_rotated", False)) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["shoulder_rotated"] = True
                    else:
                        rec["state"].pop("shoulder_rotated", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_standing_lift_mechanics(self, images: list[str], key: str, value: str,
                                    editing: bool = False, node_id: str = "standing_lift_height") -> dict:
        allowed = {"standing_lift_thigh": ("", "forward", "level", "drawn_up"),
                   "standing_lift_knee_bend": ("", "slightly", "moderately", "sharply")}
        if (not isinstance(images, list) or not images or any(not isinstance(x, str) for x in images)
                or key not in allowed or value not in allowed[key] or not isinstance(editing, bool)
                or node_id not in ("standing_lift_height", "standing_leg_details")):
            raise ValueError("Invalid lift detail")
        with self.lock:
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(c["node_id"] == node_id for c in _choice_path(rec, "pose")):
                        raise ValueError("This lift choice is not available for editing")
                elif rec["pose_node_id"] != node_id:
                    raise ValueError("Images must be at the same lift step")
                node = get_tab_node("pose", node_id, rec["state"])
                if not any(c["key"] == key for c in node.get("lift_mechanics_controls", [])):
                    raise ValueError("That leg detail is not visible for every image")
                part = "knee" if key == "standing_lift_knee_bend" else "thigh"
                if node_id == "standing_lift_height" and trees._standing_lift_target(rec["state"], part) == "none":
                    raise ValueError("That part of the lifted leg must be visible")
                records.append(rec)
            if any(r["state"].get(key, "") != value for r in records):
                self._push_history_unlocked()
                for rec in records:
                    rec["state"][key] = value
                    entry = rec.get("choices", {}).get("pose", {}).get(node_id)
                    if isinstance(entry, dict):
                        entry.setdefault("updates", {})[key] = value
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_knee_up_knees_visible(self, images: list[str], enabled: bool, editing: bool = False,
                                  node_id: str = "standing_leg_details") -> dict:
        """Set a framing-specific visibility override, atomically and undoably."""
        if (not isinstance(images, list) or not images or not isinstance(enabled, bool)
                or not isinstance(editing, bool) or not isinstance(node_id, str)):
            raise ValueError("Invalid knee visibility request")
        with self.lock:
            if editing and len(set(images)) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec or rec['state'].get('primary_framing') != 'Knee-up framing':
                    raise ValueError("Knee visibility applies only to knee-up framing")
                if rec.get('reviews'):
                    raise ValueError("Finish the affected review steps or undo before changing knee visibility")
                if editing:
                    if not any(c['node_id'] == node_id for c in _choice_path(rec, 'pose')):
                        raise ValueError("This choice is not available for editing")
                elif rec.get('pose_node_id') != node_id:
                    raise ValueError("Select images at the same leg configuration step")
                node = get_tab_node('pose', node_id, rec['state'])
                if not any(m['id'] == 'knee_up_knees_visible' for m in node.get('modifiers', [])):
                    raise ValueError("Knee visibility is not available on this step")
                records.append(rec)
            if not any(r['state'].get('knee_up_knees_visible', True) is not enabled for r in records):
                return self._get_summary_unlocked()
            snapshots = [_review_snapshot(r, 'pose') if editing else {} for r in records]
            self._push_history_unlocked()
            for rec, snapshot in zip(records, snapshots):
                state = rec['state']
                state['knee_up_knees_visible'] = enabled
                if editing:
                    rec.setdefault('reviews', {})['pose'] = {
                        'old': snapshot, 'visited': [], 'protected': ['knee_up_knees_visible'],
                        'changed': ['knee_up_knees_visible'], 'cross_tab': True,
                        'original_pending': rec['pose_node_id']}
                    _continue_review(rec, 'pose', POSE_START)
                elif node_id == 'standing_leg_details' and state.get('root_posture', 'standing') == 'standing':
                    # The cropped and knee-visible archetypes sometimes use
                    # different leg-mode IDs. Preserve the selected pose when
                    # it exists in both cascades; otherwise ask for a new pose.
                    archetypes = get_tab_node('pose', 'standing_archetype', state)['options']
                    match = next((o for o in archetypes if o.get('updates', {}).get('pose_archetype') == state.get('pose_archetype')
                                  and o.get('id') != '__silent_default__'), None)
                    if match:
                        state['standing_mode'] = match['updates'].get('standing_mode', state.get('standing_mode'))
                    elif state.get('pose_archetype') != 'standing_standard':
                        rec['pose_node_id'] = 'standing_archetype'
            self._save_unlocked()
            return self._get_summary_unlocked()

    def set_standing_wall_braced(self, images: list[str], enabled: bool, editing: bool = False,
                                 node_id: str = "standing_lift_height") -> dict:
        if (not isinstance(images, list) or not images or not isinstance(enabled, bool)
                or not isinstance(editing, bool) or node_id not in ("standing_lift_height", "standing_leg_details")):
            raise ValueError("Invalid wall-braced lift request")
        with self.lock:
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(c["node_id"] == node_id for c in _choice_path(rec, "pose")):
                        raise ValueError("This lift choice is not available for editing")
                elif rec["pose_node_id"] != node_id:
                    raise ValueError("Images must be at the lift step")
                node = get_tab_node("pose", node_id, rec["state"])
                if not any(m["id"] == "standing_wall_braced" for m in node.get("modifiers", [])):
                    raise ValueError("A visible raised foot is required")
                if node_id == "standing_lift_height" and not trees._needs_standing_lift_height(rec["state"]):
                    raise ValueError("A visible raised foot is required")
                records.append(rec)
            if any(bool(r["state"].get("standing_wall_braced")) != enabled for r in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["standing_wall_braced"] = True
                    else:
                        rec["state"].pop("standing_wall_braced", None)
                    entry = rec.get("choices", {}).get("pose", {}).get(node_id)
                    if isinstance(entry, dict):
                        entry.setdefault("updates", {})["standing_wall_braced"] = enabled
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_sitting_hip_sit_edge(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        if not isinstance(images, list) or not images or not isinstance(enabled, bool) or not isinstance(editing, bool):
            raise ValueError("Invalid hip-sit edge modifier request")
        with self.lock:
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec or rec["state"].get("pose_archetype") != "sitting_hip_sit" or rec.get("reviews"):
                    raise ValueError("Edge sit is available only for a completed hip-sit choice")
                if editing:
                    if not any(c["node_id"] == "sitting_hip_sit_detail" for c in _choice_path(rec, "pose")):
                        raise ValueError("The hip-sit choice is not available for editing")
                elif rec["pose_node_id"] != "sitting_hip_sit_detail":
                    raise ValueError("Images must be at the hip-sit leg configuration step")
                records.append(rec)
            if any(bool(rec["state"].get("sitting_hip_sit_edge")) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if enabled:
                        rec["state"]["sitting_hip_sit_edge"] = True
                    else:
                        rec["state"].pop("sitting_hip_sit_edge", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_crouch_glute_shelf(self, images: list[str], enabled: bool, editing: bool = False) -> dict:
        """The one crouching checkbox: the glutes form a shelf."""
        if not isinstance(images, list) or not images or not isinstance(enabled, bool) or not isinstance(editing, bool):
            raise ValueError("Invalid glute-shelf request")
        nodes = ("crouching_archetype", "crouching_thigh_angle")
        with self.lock:
            if editing and len(set(images)) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec or rec["state"].get("root_posture") != "crouching" or rec.get("reviews"):
                    raise ValueError("Glute-shelf applies only to crouching poses")
                if editing:
                    if not any(c["node_id"] in nodes for c in _choice_path(rec, "pose")):
                        raise ValueError("This choice is not available for editing")
                elif rec.get("pose_node_id") not in nodes:
                    raise ValueError("Select images at a crouching pose step")
                records.append(rec)
            if any(bool(rec["state"].get("crouch_glute_shelf")) != enabled for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    rec["state"]["crouch_glute_shelf"] = enabled
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_sitting_crossed_under_thigh(self, images: list[str], enabled: bool, editing: bool = False,
                                        node_id: str = "sitting_crossed_module") -> dict:
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or not isinstance(enabled, bool) or not isinstance(editing, bool)
                or node_id not in ("sitting_crossed_module", "sitting_crossed_recline")):
            raise ValueError("Invalid under-thigh modifier request")
        with self.lock:
            if not self.folder:
                raise ValueError("Select at least one image")
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for image in dict.fromkeys(images):
                rec = self.data.get(image)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    if rec.get("reviews") or not any(c["node_id"] == node_id for c in _choice_path(rec, "pose")):
                        raise ValueError("This crossed-leg choice is not available for editing")
                elif rec["pose_node_id"] != node_id:
                    raise ValueError("Images must be at the crossed-leg module or recline step")
                records.append(rec)
            if node_id == "sitting_crossed_recline" and all(
                trees._split_sitting_crossed_module(r["state"].get("sitting_crossed_module", ""))[0] == "under-thigh cross"
                for r in records
            ):
                raise ValueError("Under-thigh cross already exposes the under-thigh; choose another module to combine it.")
            eligible = [
                r for r in records
                if not (
                    node_id == "sitting_crossed_recline"
                    and trees._split_sitting_crossed_module(r["state"].get("sitting_crossed_module", ""))[0] == "under-thigh cross"
                )
            ]
            if any(bool(r["state"].get("sitting_crossed_under_thigh")) != enabled for r in eligible):
                self._push_history_unlocked()
                for rec in eligible:
                    if enabled:
                        rec["state"]["sitting_crossed_under_thigh"] = True
                    else:
                        rec["state"].pop("sitting_crossed_under_thigh", None)
                    entry = rec.get("choices", {}).get("pose", {}).get("sitting_crossed_module")
                    if isinstance(entry, dict):
                        entry.setdefault("updates", {})["sitting_crossed_under_thigh"] = enabled
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_standing_foot_lift(self, images: list[str], value: str, editing: bool = False,
                               node_id: str = "standing_distal_orientation") -> dict:
        """Select a lift independently on the generic detail or direction page."""
        if (not isinstance(images, list) or not isinstance(value, str) or not isinstance(editing, bool)
                or node_id not in ("standing_generic_detail", "standing_distal_orientation")):
            raise ValueError("Invalid lifted-foot request")
        with self.lock:
            if not self.folder or not images or any(not isinstance(img, str) for img in images):
                raise ValueError("Select at least one image")
            if editing and len(images) != 1:
                raise ValueError("Edit one image at a time")
            records = []
            for img in dict.fromkeys(images):
                rec = self.data.get(img)
                if not rec:
                    raise ValueError("Image not found")
                if editing:
                    path = _choice_path(rec, "pose")
                    if rec.get("reviews") or not any(c["node_id"] == node_id for c in path):
                        raise ValueError("This lift choice is not available for editing")
                    _validate_foot_lift_and_toes(value, rec["state"].get("standing_toes_propped", "none"))
                elif rec["pose_node_id"] != node_id:
                    raise ValueError("Images must be at the same standing lift selection step")
                node = get_tab_node("pose", node_id, rec["state"])
                if value not in {x["id"] for x in node.get("foot_lift_choices", [])}:
                    raise ValueError("That foot is not available or visible for every selected image")
                records.append(rec)
            def needs_change(rec):
                st = rec["state"]
                return (st.get("standing_lifted_foot", "none") != value or
                        (value != "none" and not st.get("standing_lift_height_active", False)))

            if any(needs_change(rec) for rec in records):
                self._push_history_unlocked()
                for rec in records:
                    if not needs_change(rec):
                        continue
                    path = _choice_path(rec, "pose") if editing else []
                    snapshot = _review_snapshot(rec, "pose") if editing else {}
                    pending = rec["pose_node_id"]
                    rec["state"].pop("standing_wall_braced", None)
                    rec["state"].pop("standing_lift_thigh", None)
                    rec["state"].pop("standing_lift_knee_bend", None)
                    rec["state"].update({"standing_lifted_foot": value,
                                         "standing_lift_height_active": value != "none",
                                         "standing_lift_height": ""})
                    # The generic and distal controls edit the same lift. Keep
                    # the earlier recorded choice in sync for upstream replay.
                    if node_id == "standing_distal_orientation":
                        generic = rec.get("choices", {}).get("pose", {}).get("standing_generic_detail")
                        if isinstance(generic, dict):
                            generic.setdefault("updates", {}).update({"standing_lifted_foot": value,
                                                                     "standing_lift_height_active": value != "none"})
                    if editing:
                        owner = (next((c for c in path if c["node_id"] == "leg_side__standing_distal_orientation"), None)
                                 if node_id == "standing_distal_orientation" else None)
                        owner = owner or next(c for c in path if c["node_id"] == node_id)
                        entry = rec.setdefault("choices", {}).setdefault("pose", {}).setdefault(owner["node_id"], owner)
                        entry.setdefault("updates", {}).update({"standing_lifted_foot": value,
                                                                 "standing_lift_height_active": value != "none"})
                        path_ids = [c["node_id"] for c in path]
                        rec.setdefault("reviews", {})["pose"] = {
                            "old": snapshot, "visited": path_ids[:path_ids.index(owner["node_id"]) + 1],
                            "protected": ["standing_lifted_foot", "standing_lift_height_active", "standing_lift_height"],
                            "changed": ["standing_lifted_foot", "standing_lift_height_active", "standing_lift_height"],
                            "original_pending": pending,
                        }
                        _continue_review(rec, "pose", advance_tab_node("pose", owner["node_id"], rec["state"]))
                self._save_unlocked()
            result = self._get_summary_unlocked()
            if editing:
                result["edit_review"] = list(records[0].get("reviews", {}))
            return result

    def apply_production(self, node_id: str, option_id: str, images: list[str]) -> dict:
        if not isinstance(images, list) or any(not isinstance(img, str) for img in images):
            raise ValueError("Invalid image selection")
        node = production.node(node_id)
        opt = next((o for o in node["options"] if o["id"] == option_id), None)
        if not opt:
            raise ValueError("Unknown photo production option")
        with self.lock:
            targets = [self.data[img] for img in dict.fromkeys(images)
                       if img in self.data and self.data[img].get("production_node_id", production.HARDWARE) == node_id]
            if not targets:
                return self._get_summary_unlocked()
            self._push_history_unlocked()
            for rec in targets:
                rec["state"].update(copy.deepcopy(opt["updates"]))
                rec.setdefault("choices", {}).setdefault("production", {})[node_id] = _choice_entry(node, opt)
                rec["production_node_id"] = production.SHOOT if node_id == production.HARDWARE else "DONE"
            self._save_unlocked()
            return self._get_summary_unlocked()

    def edit_production(self, image: str, node_id: str, option_id: str) -> dict:
        node = production.node(node_id)
        opt = next((o for o in node["options"] if o["id"] == option_id), None)
        if not opt:
            raise ValueError("Unknown photo production option")
        with self.lock:
            rec = self.data.get(image)
            if not rec or node_id not in rec.get("choices", {}).get("production", {}):
                raise ValueError("This choice is not available for editing")
            if rec.get("reviews"):
                raise ValueError("Finish the affected review steps or undo before editing another choice")
            self._push_history_unlocked()
            rec["state"].update(copy.deepcopy(opt["updates"]))
            rec["choices"]["production"][node_id] = _choice_entry(node, opt)
            self._save_unlocked()
            result = self._get_summary_unlocked()
            result["edit_review"] = []
            return result

    def reset_production(self, images: list[str]) -> dict:
        if not isinstance(images, list) or any(not isinstance(img, str) for img in images):
            raise ValueError("Invalid image selection")
        with self.lock:
            targets = [self.data[img] for img in dict.fromkeys(images) if img in self.data]
            if any(rec.get("reviews") for rec in targets):
                raise ValueError("Finish the affected review steps or undo before resetting these images")
            if targets:
                self._push_history_unlocked()
                for rec in targets:
                    for key in production.ORDER:
                        rec["state"].pop(key, None)
                    rec.get("choices", {}).pop("production", None)
                    rec["production_node_id"] = production.HARDWARE
                self._save_unlocked()
            return self._get_summary_unlocked()

    def return_to_previous_selection(self, image: str, tab: str, node_id: str) -> dict:
        """Reopen the immediately preceding staged choice for one image.

        Unlike a whole-tab reset, this preserves independent answers and any
        in-progress edit review. The move itself is saved and undoable.
        """
        if tab not in ("pose", "camera") or not isinstance(image, str) or not isinstance(node_id, str):
            raise ValueError("Invalid previous-selection request")
        parsed_tier = seated_leg_tiers.parse(node_id) if tab == "pose" else None
        if parsed_tier:
            base_origin, depth = parsed_tier
            origin = base_origin if depth == 1 else seated_leg_tiers.node_id(base_origin, depth - 1)
            choice_key = seated_leg_tiers.key(base_origin, depth - 1)
            expect_dict = False
        elif node_id.startswith("leg_side__"):
            origin = node_id.removeprefix("leg_side__")
            choice_key = _leg_pair_key(origin)
            expect_dict = True
        elif node_id.startswith(limb_counts.COUNT_PREFIX):
            origin = node_id.removeprefix(limb_counts.COUNT_PREFIX)
            choice_key = limb_counts.key(origin)
            expect_dict = True
        else:
            raise ValueError("This step has no staged previous selection")
        if not origin:
            raise ValueError("This step has no staged previous selection")
        with self.lock:
            rec = self.data.get(image)
            val = rec["state"].get(choice_key) if rec else None
            valid_choice = isinstance(val, dict) if expect_dict else (isinstance(val, str) and bool(val))
            if (not rec or rec.get(tab + "_node_id") != node_id
                    or (tab == "pose" and rec["state"].get("group_mode"))
                    or not valid_choice):
                raise ValueError("This image is no longer at that selection")
            # A seated side choice may have been staged by a deeper tier.
            if node_id.startswith('leg_side__'):
                path = _choice_path(rec, tab)
                parent = path[-1]['node_id'] if path else ''
                parsed = seated_leg_tiers.parse(parent)
                if parsed and parsed[0] == origin:
                    origin = parent
            # Only return to a real preceding step in the same workflow.
            get_tab_node(tab, origin, rec["state"])
            if advance_tab_node(tab, origin, rec["state"]) != node_id:
                raise ValueError("The previous selection is no longer valid")
            self._push_history_unlocked()
            rec[tab + "_node_id"] = origin
            review = rec.get("reviews", {}).get(tab)
            if review and origin in review.get("visited", []):
                review["visited"] = review["visited"][:review["visited"].index(origin)]
            self._save_unlocked()
            return self._get_summary_unlocked()

    def replace_staged_previous(self, folder, image, tab, node_id, option_id):
        """Replace the immediate parent of a staged side/count step in one undoable action."""
        if tab not in ("pose", "camera") or not all(isinstance(v, str) for v in (folder, image, node_id, option_id)):
            raise ValueError("Invalid previous-tier request")
        with self.lock:
            rec = self.data.get(image)
            if not self.folder or str(self.folder) != folder or not rec:
                raise ValueError("The loaded folder or image changed")
            pending = rec.get(tab + "_node_id", "")
            parsed_tier = seated_leg_tiers.parse(pending) if tab == "pose" else None
            if parsed_tier:
                base_origin, depth = parsed_tier
                origin = base_origin if depth == 1 else seated_leg_tiers.node_id(base_origin, depth - 1)
                key = seated_leg_tiers.key(base_origin, depth - 1)
                expect_dict = False
            elif pending.startswith("leg_side__"):
                origin = pending.removeprefix("leg_side__")
                key = _leg_pair_key(origin)
                expect_dict = True
            elif tab == "pose" and trees._surface_group_node_origin(pending):
                surf_origin = trees._surface_group_node_origin(pending)
                origin = (
                    "sitting_surface"
                    if surf_origin == "sitting_surface" and rec["state"].get("_direct_sitting_surface")
                    else "support_surface__" + surf_origin
                )
                key = trees._surface_category_key(surf_origin)
                expect_dict = False
            elif tab == "pose" and trees._surface_detail_node_origin(pending):
                surf_origin = trees._surface_detail_node_origin(pending)
                origin = (
                    "sitting_surface"
                    if surf_origin == "sitting_surface" and rec["state"].get("_direct_sitting_surface")
                    else surf_origin
                    if surf_origin == "straddling_archetype" and rec["state"].get("_direct_straddle_surface")
                    else "support_surface__" + surf_origin
                )
                if rec["state"].get(trees._surface_category_key(surf_origin)):
                    origin = "support_surface_group__" + surf_origin
                key = trees._surface_group_key(surf_origin)
                expect_dict = False
            elif pending.startswith(limb_counts.COUNT_PREFIX):
                origin = pending.removeprefix(limb_counts.COUNT_PREFIX)
                key = limb_counts.key(origin)
                expect_dict = True
            else:
                raise ValueError("This image is no longer at a staged choice")
            if pending.startswith('leg_side__'):
                path = _choice_path(rec, tab)
                parent = path[-1]['node_id'] if path else ''
                parsed = seated_leg_tiers.parse(parent)
                if parsed and parsed[0] == origin:
                    origin = parent
            val = rec['state'].get(key)
            valid_choice = isinstance(val, dict) if expect_dict else (isinstance(val, str) and bool(val))
            if (origin != node_id or not valid_choice
                    or (tab == 'pose' and rec['state'].get('group_mode'))
                    or any(t != tab for t in rec.get('reviews', {}))
                    or advance_tab_node(tab, origin, rec['state']) != pending):
                raise ValueError("The previous tier changed; review it again")
            node = get_tab_node(tab, origin, rec['state'])
            opt = next((o for o in _node_choices(node) if o['id'] == option_id), None)
            if not opt:
                raise ValueError("This choice is no longer available")
            opt = _customize_surface_option(origin, option_id, opt, None)
            if tab == 'pose' and origin == 'standing_leg_details' and rec['state'].get('standing_mode') in ('leg_lift', 'knee_lift'):
                opt = copy.deepcopy(opt)
                opt.setdefault('updates', {})['standing_wall_braced'] = bool(rec['state'].get('standing_wall_braced'))
                for field in ('standing_lift_thigh', 'standing_lift_knee_bend'):
                    opt['updates'][field] = rec['state'].get(field, '')
            if tab == 'pose' and origin == 'sitting_crossed_module':
                opt = copy.deepcopy(opt)
                opt.setdefault('updates', {}).setdefault('sitting_crossed_under_thigh', bool(rec['state'].get('sitting_crossed_under_thigh')))
            old_history = list(self.history)
            self._push_history_unlocked()
            try:
                review = rec.get('reviews', {}).get(tab)
                if review and origin in review.get('visited', []):
                    review['visited'] = review['visited'][:review['visited'].index(origin)]
                updates = opt.get('updates', {})
                changed = [k for k, v in updates.items() if rec['state'].get(k, object()) != v]
                rec['state'].update(copy.deepcopy(updates))
                rec.setdefault('choices', {}).setdefault(tab, {})[origin] = _choice_entry(node, opt)
                rec[tab + '_node_id'] = advance_tab_node(tab, origin, rec['state'])
                if review:
                    review['visited'].append(origin)
                    review['protected'] = list(set(review.get('protected', [])) | set(updates))
                    review['changed'] = list(set(review.get('changed', [])) | set(changed))
                    _continue_review(rec, tab, rec[tab + '_node_id'])
                self._save_unlocked()
            except Exception:
                self.data = self.history[-1]
                self.history = old_history
                raise
            return self._get_summary_unlocked()

    def _suggestion_caption_unlocked(self, image, include_base=True):
        rec = self.data.get(image)
        if not rec: raise ValueError('Select a valid image')
        state = _caption_state(rec)
        base = dict(state); base.pop('suggestion_locks', None); base.pop('group_suggestion_locks', None)
        lock_key = 'group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks'
        locks = copy.deepcopy(state.get(lock_key, {}))
        if not isinstance(locks, dict): locks = {}
        for field, entries in locks.items():
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict):
                        entry['exclusive'] = caption_schema.exclusive_choices(field, entry.get('text'))
                        entry['side_flip'] = caption_schema.flip_sided_phrase(entry.get('text'), state)
        review = rec.get('reviews', {})
        parts = [
            {'name': 'Camera', 'complete': rec['camera_node_id'] == 'DONE' and 'camera' not in review},
            {'name': 'Group' if state.get('group_mode') else 'Pose',
             'complete': group.step(state) == 'done' if state.get('group_mode') else rec['pose_node_id'] == 'DONE' and 'pose' not in review},
            {'name': 'Photo & Shoot', 'complete': rec.get('production_node_id', production.HARDWARE) == 'DONE'},
        ]
        return {'image': image, 'folder': str(self.folder),
                'fields': list(caption_schema.fields_for_state(state)),
                'base': trees.compile_all_fields(base) if include_base else None,
                'caption': trees.compile_all_fields(state),
                'locks': locks, 'lexical_triggers': _lexical_triggers_for_record(rec), 'workflow_progress': parts,
                'group_mode': bool(state.get('group_mode'))}

    def suggestion_caption(self, image):
        with self.lock:
            return self._suggestion_caption_unlocked(image)

    def suggestion_captions(self, images, folder):
        if not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images) or len(set(images)) != len(images):
            raise ValueError('Select different images')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed')
            return {'folder': folder, 'items': [self._suggestion_caption_unlocked(image, include_base=False) for image in images]}

    def predict_suggestions(self, image, model_path):
        if not isinstance(model_path, str) or not model_path.strip():
            raise ValueError('Enter a trained model path')
        with self.lock:
            if image not in self.data or not self.folder: raise ValueError('Select a valid image')
            folder = str(self.folder)
            path = str(self.folder / image)
            is_group = bool(self.data[image]['state'].get('group_mode'))
        result = SUGGESTER.request({'operation': 'predict', 'model_path': model_path.strip(), 'image_path': path})
        return {'image': image, 'folder': folder, 'model_path': model_path.strip(),
                'fields': caption_schema.route_predictions(result.get('predictions'), is_group),
                'sources': result.get('sources', []), 'warnings': result.get('warnings', [])}

    def prepare_headstart_vectors(self, images, source, model_path, folder, job_id):
        if source not in ('pose', 'dino', 'siglip') or not isinstance(job_id, str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,100}', job_id):
            raise ValueError('Invalid Head Start source or job')
        if not isinstance(model_path, str) or not model_path.strip(): raise ValueError('Enter a trained model path')
        if not isinstance(images, list) or not 1 <= len(images) <= 4 or any(not isinstance(i, str) for i in images) or len(set(images)) != len(images):
            raise ValueError('Head Start processes batches of up to four different images')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed. Run predictions again.')
            paths = [str(self.folder / image) for image in images]
        result = SUGGESTER.request({'operation': 'prepare_headstart_vectors', 'source': source, 'job_id': job_id,
                                    'model_path': model_path.strip(), 'images': paths})
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed. Run predictions again.')
        items = result.get('items')
        if not isinstance(items, list) or len(items) != len(images) or any(item.get('image_path') != path for item, path in zip(items, paths)):
            raise ValueError('Invalid vector batch returned by the worker')
        return {'folder': folder, 'source': source, 'vector_stats': result.get('vector_stats', {}),
                'items': [{'image': image, 'warnings': item.get('warnings', [])} for image, item in zip(images, items)]}

    @staticmethod
    def _limit_headstart_fields(fields):
        # Keep a bounded ranked reserve for each source, so a whole-folder
        # run does not retain the complete vocabulary for every image.
        limited = {}
        for field, entries in fields.items():
            counts, seen, kept = {}, set(), []
            for entry in entries:
                source, text = entry['source'], entry['text']
                key = (source, text.casefold())
                if key in seen or counts.get(source, 0) >= 20: continue
                seen.add(key); counts[source] = counts.get(source, 0) + 1
                kept.append({**{key: entry[key] for key in ('text', 'score', 'source')},
                             'exclusive': caption_schema.exclusive_choices(field, text)})
            limited[field] = kept
        return limited

    @staticmethod
    def _prediction_cache_key(digest, group_mode, model_version):
        return learning_pool.suggestion_cache_key('prediction', [caption_schema.PARSER_VERSION, digest, bool(group_mode), model_version])

    def saved_headstart_predictions(self, images, model_path, folder):
        if not isinstance(images, list) or not 1 <= len(images) <= 32 or any(not isinstance(i, str) for i in images) or len(set(images)) != len(images):
            raise ValueError('Select up to 32 different images')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed')
            snapshots = [(i, str(self.folder / i), bool(self.data[i]['state'].get('group_mode'))) for i in images]
        version = learning_pool.model_identity(model_path)
        if not version: return {'folder':folder, 'model_version':None, 'items':[], 'warning':'Saved predictions require the trained model file.'}
        lookups = []
        for image, path, group_mode in snapshots:
            try: digest = learning_pool.image_digest(path)
            except (OSError, ValueError): continue
            lookups.append((image, group_mode, self._prediction_cache_key(digest, group_mode, version)))
        cache = learning_pool.read_suggestion_cache([key for _,_,key in lookups], 'prediction')
        if learning_pool.model_identity(model_path) != version:
            return {'folder':folder, 'model_version':None, 'items':[], 'warning':'The model changed while restoring suggestions.'}
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data or bool(self.data[i]['state'].get('group_mode')) != group for i,_,group in snapshots):
                raise ValueError('The loaded folder or images changed')
        items = []
        for image, group, key in lookups:
            value = cache.get(key)
            if not isinstance(value, dict) or not isinstance(value.get('fields'), dict) or not isinstance(value.get('warnings'), list): continue
            items.append({'image':image, 'group_mode':group, 'fields':value['fields'], 'warnings':value['warnings'], 'model_version':version})
        return {'folder':folder, 'model_version':version, 'items':items}

    def predict_suggestions_batch(self, images, model_path, folder, job_id=None):
        if not isinstance(model_path, str) or not model_path.strip(): raise ValueError('Enter a trained model path')
        if not isinstance(images, list) or not 1 <= len(images) <= 4 or any(not isinstance(i, str) for i in images) or len(set(images)) != len(images):
            raise ValueError('Head Start processes batches of up to four different images')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed. Run predictions again.')
            paths = [str(self.folder / image) for image in images]
        # Keep the cache content-addressed and reject an image changed during inference.
        digests = []
        for path in paths:
            try: digests.append(learning_pool.image_digest(path))
            except (OSError, ValueError): digests.append(None)
        if job_id is not None and (not isinstance(job_id, str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,100}', job_id)): raise ValueError('Invalid Head Start job')
        result = SUGGESTER.request({'operation': 'predict_batch', 'model_path': model_path.strip(), 'images': paths, 'job_id': job_id})
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed. Run predictions again.')
            items = result.get('items')
            if not isinstance(items, list) or len(items) != len(images) or any(item.get('image_path') != path for item, path in zip(items, paths)):
                raise ValueError('Invalid prediction batch returned by the worker')
            routed = [{'image': image, 'group_mode': bool(self.data[image]['state'].get('group_mode')),
                 'fields': self._limit_headstart_fields(caption_schema.route_predictions(item.get('predictions'), bool(self.data[image]['state'].get('group_mode')))),
                 'warnings': item.get('warnings', [])} for image, item in zip(images, items)]
        version = result.get('model_version'); cache = {}; save_warning = ''
        if version and learning_pool.model_identity(model_path) == version:
            for item, path, digest in zip(routed, paths, digests):
                try: unchanged = digest and learning_pool.image_digest(path) == digest
                except (OSError, ValueError): unchanged = False
                if not unchanged:
                    item['fields'] = {}; item['warnings'] = list(item['warnings']) + ['Image changed during prediction; run again.']
                else:
                    key = self._prediction_cache_key(digest,item['group_mode'],version)
                    cache[key] = {'fields':item['fields'],'warnings':item['warnings']}
            if learning_pool.model_identity(model_path) == version:
                try: learning_pool.write_suggestion_cache('prediction',cache)
                except Exception as exc: save_warning = 'Suggestions could not be saved: '+str(exc)
            else: save_warning = 'The model changed; suggestions were not saved.'
        elif version:
            save_warning = 'The model file changed or is unavailable; suggestions were not saved.'
        return {'folder':folder, 'model_version':version, 'vector_stats':result.get('vector_stats', {}), 'items':routed, 'save_warning':save_warning}

    def _suggestion_lock_update(self, image, field, text, source, remove=False, replace=None):
        # Called with the workspace lock held. Compute the whole update before
        # changing anything, allowing a batch to commit as one undoable action.
        if (not isinstance(image, str) or not isinstance(field, str) or not isinstance(text, str)
                or not isinstance(source, str) or not isinstance(remove, bool)
                or source not in ('pose', 'dino', 'siglip', 'lexical', 'manual')
                or not text.strip() or len(text) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in text)):
            raise ValueError('Invalid suggestion')
        if replace is None: replace = []
        if not isinstance(replace, list) or any(not isinstance(x, str) for x in replace) or len(set(replace)) != len(replace) or (remove and replace):
            raise ValueError('Invalid replacement list')
        text = text.strip()
        rec = self.data.get(image)
        if not rec or field not in caption_schema.fields_for_state(rec['state']):
            raise ValueError(f'{image}: caption field is not available')
        if source == 'pose' and (rec['state'].get('group_mode') or field not in caption_schema.POSE_FIELDS):
            raise ValueError(f'{image}: Pose suggestions are not available for this field')
        if (not remove and field == 'COMPOSITION' and rec['state'].get('secondary_figure_mode') == 'rule_b'
                and any(match[0] == 'composition-placement' and match[2] == 'centered'
                        for match in suggestion_tiers.matches(field, text))):
            raise ValueError(f'{image}: secondary figure rule B requires an off-center placement')
        lock_key = 'group_suggestion_locks' if rec['state'].get('group_mode') else 'suggestion_locks'
        saved = rec['state'].get(lock_key, {})
        saved = copy.deepcopy(saved) if isinstance(saved, dict) else {}
        entries = saved.get(field, []) if isinstance(saved.get(field, []), list) else []
        if remove:
            new_entries = [entry for entry in entries if not isinstance(entry, dict) or entry.get('text') != text]
        else:
            if replace:
                conflicts = []
                for entry in entries:
                    if not isinstance(entry, dict) or not isinstance(entry.get('text'), str): continue
                    if caption_schema.suggestions_conflict(field, text, entry['text']):
                        conflicts.append(entry['text'])
                if set(conflicts) != set(replace):
                    raise ValueError(f'{image}: locked alternatives changed. Review and try again.')
            kept = [entry for entry in entries if not isinstance(entry, dict) or entry.get('text') not in replace]
            if any(isinstance(entry, dict) and entry.get('text', '').casefold() == text.casefold() for entry in kept):
                new_entries = kept
            else:
                if len(kept) >= 100: raise ValueError(f'{image}: too many locked suggestions for this field')
                new_entries = kept + [{'text': text, 'source': source}]
        if new_entries != entries:
            if new_entries: saved[field] = new_entries
            else: saved.pop(field, None)
            return rec, lock_key, saved
        return None

    def _check_expected_suggestion_locks(self, item):
        if not isinstance(item.get('image'), str):
            raise ValueError('Select a valid image')
        rec = self.data.get(item['image'])
        if not rec or not isinstance(item.get('field'), str):
            raise ValueError('The selected images or fields changed')
        lock_key = 'group_suggestion_locks' if rec['state'].get('group_mode') else 'suggestion_locks'
        saved = rec['state'].get(lock_key, {})
        entries = saved.get(item['field'], []) if isinstance(saved, dict) else []
        current = [{'text': entry.get('text'), 'source': entry.get('source')} for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
        if item.get('expected_locks') != current:
            raise ValueError(f"{item['image']}: locks changed. Review and try again.")

    def update_suggestion_lock(self, image, field, text, source, remove=False, replace=None, folder=None, expected_locks=None, expected_trigger=None):
        with self.lock:
            if folder is not None and (not self.folder or str(self.folder) != folder):
                raise ValueError('The loaded folder changed')
            if expected_locks is not None:
                self._check_expected_suggestion_locks({'image':image, 'field':field, 'expected_locks':expected_locks})
            if expected_trigger is not None:
                if not isinstance(expected_trigger, dict): raise ValueError('Invalid lexical trigger')
                if 'triggers' in expected_trigger:
                    rec = self.data.get(image)
                    trigger_field = expected_trigger.get('field')
                    if not rec or not isinstance(trigger_field, str) or expected_trigger['triggers'] != _lexical_triggers_for_record(rec).get(trigger_field, []):
                        raise ValueError(f'{image}: lexical trigger changed. Review and try again.')
                else:
                    self._check_expected_suggestion_locks({'image':image, 'field':expected_trigger.get('field'), 'expected_locks':expected_trigger.get('locks')})
            update = self._suggestion_lock_update(image, field, text, source, remove, replace)
            if update:
                old_history = list(self.history)
                self._push_history_unlocked()
                try:
                    rec, lock_key, saved = update
                    if saved: rec['state'][lock_key] = saved
                    else: rec['state'].pop(lock_key, None)
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]
                    self.history = old_history
                    raise
            return self._get_summary_unlocked()

    def update_suggestion_locks_batch(self, folder, updates):
        if not isinstance(updates, list) or not updates or any(not isinstance(x, dict) for x in updates):
            raise ValueError('Invalid batch suggestions')
        images = [item.get('image') for item in updates]
        if any(not isinstance(image, str) for image in images) or len(set(images)) != len(images):
            raise ValueError('Select different images')
        with self.lock:
            if not self.folder or str(self.folder) != folder:
                raise ValueError('The loaded folder changed')
            for item in updates:
                self._check_expected_suggestion_locks(item)
            prepared = [self._suggestion_lock_update(item.get('image'), item.get('field'), item.get('text'),
                        item.get('source'), item.get('remove', False), item.get('replace')) for item in updates]
            prepared = [item for item in prepared if item]
            if prepared:
                old_history = list(self.history)
                self._push_history_unlocked()
                try:
                    for rec, lock_key, saved in prepared:
                        if saved: rec['state'][lock_key] = saved
                        else: rec['state'].pop(lock_key, None)
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]
                    self.history = old_history
                    raise
            return self._get_summary_unlocked()

    def flip_suggestion_side(self, folder, image, field, text, expected_locks):
        if not isinstance(image, str) or not isinstance(field, str) or not isinstance(text, str):
            raise ValueError('Invalid sided suggestion')
        with self.lock:
            if not self.folder or str(self.folder) != folder:
                raise ValueError('The loaded folder changed')
            self._check_expected_suggestion_locks({'image': image, 'field': field, 'expected_locks': expected_locks})
            rec = self.data.get(image)
            if not rec or field not in caption_schema.fields_for_state(rec['state']):
                raise ValueError('The selected image or field changed')
            key = 'group_suggestion_locks' if rec['state'].get('group_mode') else 'suggestion_locks'
            saved = rec['state'].get(key, {})
            saved = copy.deepcopy(saved) if isinstance(saved, dict) else {}
            entries = saved.get(field, []) if isinstance(saved.get(field, []), list) else []
            indexes = [i for i, entry in enumerate(entries) if isinstance(entry, dict) and entry.get('text') == text]
            if len(indexes) != 1:
                raise ValueError('That exact suggestion must be locked once on this image before it can be flipped')
            flipped = caption_schema.flip_sided_phrase(text, rec['state'])
            if not flipped:
                raise ValueError('The side in this phrase is ambiguous or cannot safely be flipped')
            others = [entry for i, entry in enumerate(entries) if i != indexes[0] and isinstance(entry, dict)]
            if any(isinstance(entry.get('text'), str) and entry['text'].casefold() == flipped.casefold() for entry in others):
                raise ValueError('The opposite phrase is already locked on this image')
            for entry in others:
                if caption_schema.suggestions_conflict(field, flipped, entry.get('text')):
                    raise ValueError('The flipped phrase conflicts with another locked choice; review it first')
            entries[indexes[0]]['text'] = flipped
            saved[field] = entries
            old_history = list(self.history)
            self._push_history_unlocked()
            try:
                rec['state'][key] = saved
                self._save_unlocked()
            except Exception:
                self.data = self.history[-1]
                self.history = old_history
                raise
            return {'state': self._get_summary_unlocked(), 'image': image, 'field': field,
                    'before': text, 'after': flipped}

    def get_image_choices(self, image: str) -> dict:
        with self.lock:
            rec = self.data.get(image)
            if not rec:
                raise ValueError("Image not found")
            if rec.get('identity_ids'):
                # Catch up on assignments made since the folder was opened (or undone).
                self._apply_identity_races_unlocked(rec['identity_ids'])
            return {"race_note": self._identity_race_note_unlocked(rec),
                    "formatted_text": trees.compile_all_fields(_caption_state(rec))["formatted_text"],
                    "choices": {**{tab: ([] if tab == "pose" and rec["state"].get("group_mode") else _choice_path(rec, tab)) for tab in ("camera", "pose")},
                                "production": [copy.deepcopy(rec.get("choices", {}).get("production", {})[key])
                                               for key in production.ORDER if key in rec.get("choices", {}).get("production", {})]},
                    "review_pending": [tab for tab in rec.get("reviews", {}) if tab != "pose" or not rec["state"].get("group_mode")],
                    "identities": self._identity_data_unlocked(image)}

    @staticmethod
    def _lexical_cache_key(revision, path, digest, group_mode, locks, model_version):
        return learning_pool.suggestion_cache_key('lexical', [8, revision, path, digest, bool(group_mode), locks, model_version])

    def lexical_suggestions(self, folder, image, model_path=None, model_version=None):
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed')
            state = self.data[image]['state']
            group_mode = bool(state.get('group_mode'))
            locks = copy.deepcopy(state.get('group_suggestion_locks' if group_mode else 'suggestion_locks', {}))
            if not isinstance(locks, dict): locks = {}
            triggers = _lexical_triggers_for_record(self.data[image])
            path = str(self.folder / image)
        # Exclude the target image and registered identical images, so the
        # target's own saved caption cannot leak the answer into a suggestion.
        try: target_digest = learning_pool.image_digest(path) if triggers else None
        except (OSError, ValueError): target_digest = None
        # Cached correlations depend on the exact caption snapshot revision,
        # trigger set, image identity, model identity and group route.
        revision = learning_pool.caption_revision()
        usable_model = not model_version or learning_pool.model_identity(model_path) == model_version
        cache_key = self._lexical_cache_key(revision,path,target_digest,group_mode,triggers,model_version) if target_digest and usable_model else None
        cached = learning_pool.read_suggestion_cache([cache_key], 'lexical').get(cache_key) if cache_key else None
        if isinstance(cached, dict) and isinstance(cached.get('groups'), list) and learning_pool.caption_revision() == revision:
            with self.lock:
                if not self.folder or str(self.folder) != folder or image not in self.data:
                    raise ValueError('The loaded folder or image changed')
                current = self.data[image]['state']
                if bool(current.get('group_mode')) != group_mode or _lexical_triggers_for_record(self.data[image]) != triggers:
                    raise ValueError('Choices changed; refresh lexical suggestions')
            cached['folder'], cached['image'], cached['locks'], cached['triggers'], cached['cached'] = folder, image, locks, triggers, True
            return cached
        result = lexical_correlation.correlate(triggers, group_mode, path, target_digest)
        result['folder'], result['image'], result['locks'], result['triggers'], result['cached'] = folder, image, locks, triggers, False
        result['ranking_warning'] = ''
        if triggers and not target_digest:
            result['cache_warning'] = 'Lexical suggestions could not be saved because the image could not be read.'
        ranking_failed = False
        # A fresh cache-only classifier query retrieves all tags, rather than
        # relying on the top-20 UI reserve. It does not run feature extraction.
        if result['groups'] and isinstance(model_path, str) and model_path.strip() and model_version:
            # Reuse a single classifier worker across the sequential queue.
            job = 'lexical-cache'
            try:
                pred = SUGGESTER.request({'operation':'predict_batch', 'model_path':model_path.strip(), 'images':[path], 'job_id':job})
                if pred.get('model_version') != model_version:
                    raise ValueError('The model changed; run suggestions again')
                items = pred.get('items', [])
                if len(items) != 1 or items[0].get('image_path') != path:
                    raise ValueError('Invalid classifier response')
                targets = {(g['field'], o['text']) for g in result['groups'] for o in g['options']}
                filtered = {}
                for source, pairs in (items[0].get('predictions') or {}).items():
                    if not isinstance(pairs, list): continue
                    filtered[source] = [pair for pair in pairs if isinstance(pair, (tuple, list)) and len(pair) == 2
                        and isinstance(pair[0], str) and ':' in pair[0]
                        and (caption_schema.match_field(pair[0].split(':', 1)[0], caption_schema.fields_for_state({'group_mode':group_mode})),
                             caption_schema.normalize_value(pair[0].split(':', 1)[1])) in targets]
                fields = caption_schema.route_predictions(filtered, group_mode)
                scores = {(field, caption_schema.normalize_value(e['text']), e['source']):e['score']
                          for field, entries in fields.items() for e in entries}
                for group in result['groups']:
                    for option in group['options']:
                        option['scores'] = {source:scores[(group['field'], option['text'], source)]
                            for source in ('pose','dino','siglip') if (group['field'], option['text'], source) in scores}
                if items[0].get('warnings'): result['ranking_warning'] = '; '.join(items[0]['warnings'])
            except Exception as exc:
                ranking_failed = True
                result['ranking_warning'] = 'Image ranking unavailable: ' + str(exc)
                result['cache_warning'] = 'Lexical ranking was not saved; retry when the classifier is available.'
        elif result['groups']:
            result['ranking_warning'] = 'No image ranking yet; run suggestions for this image.'
        if result.get('truncated'):
            result['ranking_warning'] = (result['ranking_warning'] + ' ' if result['ranking_warning'] else '') + 'Only the top 12 lexical groups per field are shown.'
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed')
            current = self.data[image]['state']
            if bool(current.get('group_mode')) != group_mode or _lexical_triggers_for_record(self.data[image]) != triggers:
                raise ValueError('Choices changed; refresh lexical suggestions')
        # Truncation and missing-vector warnings are useful cached results;
        # a failed classifier request should be retried rather than persisted.
        if cache_key and not ranking_failed and learning_pool.caption_revision() == revision and (not model_version or learning_pool.model_identity(model_path) == model_version):
            try: learning_pool.write_suggestion_cache('lexical', {cache_key:result})
            except Exception as exc: result['cache_warning'] = 'Lexical suggestions could not be saved: '+str(exc)
        return result

    def library_add_side_sway(self, folder, image, expected_locks):
        """Apply a side-sway module to a known pose without guessing a route."""
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            rec = self.data[image]
            if rec['state'].get('group_mode'):
                raise ValueError('Side-sway here is for a single Pose image, not a Group image.')
            field = 'POSE DESCRIPTION'
            self._check_expected_suggestion_locks({'image':image, 'field':field, 'expected_locks':expected_locks})
            state = rec['state']
            raw = state.get('suggestion_locks', {})
            saved = copy.deepcopy(raw) if isinstance(raw, dict) else {}
            entries = saved.get(field, [])
            if not isinstance(entries, list): raise ValueError('The pose locks need review before applying this module.')
            updated = copy.deepcopy(entries)
            candidates = [(i, node_library.add_side_sway_to_lock(item.get('text'))) for i,item in enumerate(entries) if isinstance(item, dict)]
            candidates = [(i, text) for i,text in candidates if text is not None]
            if entries and len(candidates) != 1:
                raise ValueError('Could not identify exactly one compatible locked pose phrase. Review the pose before applying side-sway.')
            structured = not rec.get('reviews') and (_is_pelvis_node(rec.get('pose_node_id', '')) or
                         any(_is_pelvis_node(c.get('node_id', '')) for c in _choice_path(rec, 'pose')))
            if not entries and not structured:
                raise ValueError('This image needs a pose description or an available pelvis workflow choice first.')
            before = after = ''
            if entries:
                index, after = candidates[0]; before = entries[index]['text']
                updated[index]['text'] = after
                saved[field] = updated
            changed = (updated != entries) or (structured and not state.get('pelvis_side_sway', False))
            if changed:
                old_history = list(self.history); self._push_history_unlocked()
                try:
                    if entries: state['suggestion_locks'] = saved
                    if structured: state['pelvis_side_sway'] = True
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]; self.history = old_history
                    raise
            return {'state':self._get_summary_unlocked(), 'image':image, 'before':before, 'after':after,
                    'structured':bool(structured), 'changed':bool(changed)}

    def pose_workflow_suggestions(self, folder, image, node_id, editing=False, include_lexical=True, model_path=None, tab="pose"):
        """Use existing cached predictions and correlations without changing choices."""
        if tab not in ('pose', 'camera', 'beauty', 'race', 'pose-actions'): raise ValueError('Invalid workflow')
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed')
            rec = copy.deepcopy(self.data[image])
            tag_tab = tab in ('beauty', 'race', 'pose-actions')
            if rec['state'].get('group_mode') and tab in ('pose', 'beauty', 'race', 'pose-actions'):
                return {'items': [], 'available': [], 'warning': 'These suggestions are for single-person images; group labels must be assigned explicitly.'}
            if tag_tab:
                if editing: raise ValueError('Tag suggestions do not support workflow editing')
                actions = _singleton_action_candidates(GROUP_MODULE_SETTINGS.get()) if tab == 'pose-actions' else []
                if tab == 'pose-actions' and node_id != 'all': raise ValueError('Unknown Pose Actions page')
                options = tag_suggestions.candidates(tab, node_id, rec['state'], actions, piercing_labels_for_state(rec['state']))
                tag_warnings = []
                if tab == 'pose-actions' and rec.get('reviews') and not (rec.get('pose_node_id') == 'pose_action' and set(rec['reviews']) == {'pose'}):
                    options = []; tag_warnings.append('Finish the pending workflow review before applying actions.')
                locks = rec['state'].get('suggestion_locks', {})
                if isinstance(locks, dict):
                    masked = {field for field, values in locks.items() if isinstance(values, list) and values}
                    if masked:
                        unmasked = [o for o in options if not any(field in masked for field, _ in tag_suggestions.signatures(o))]
                        if len(unmasked) != len(options): tag_warnings.append('Locked caption fields hide their structured tags; unlock them to see those suggestions.')
                        options = unmasked
            else:
                if not editing and rec.get(tab + '_node_id') != node_id:
                    raise ValueError('This image is not at that workflow step')
                node = _get_tab_node_readonly(tab, node_id, rec['state'])
            snapshot = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        model = model_path or str(learning_pool.database_model())
        if not isinstance(model, str): raise ValueError('Invalid model path')
        version = learning_pool.model_identity(model)
        predictions = {}; warnings = list(tag_warnings) if tag_tab else []
        if version:
            saved = self.saved_headstart_predictions([image], model, folder)
            if saved['items']:
                predictions = saved['items'][0]['fields']
                warnings.extend(saved['items'][0].get('warnings', []))
            else:
                try:
                    result = self.predict_suggestions_batch([image], model, folder)
                    if result.get('model_version') != version: raise ValueError('The model changed; retry suggestions.')
                    predictions = result['items'][0]['fields']; warnings.extend(result['items'][0].get('warnings', []))
                except Exception as exc:
                    warnings.append('Image predictions unavailable: ' + str(exc))
        else:
            warnings.append('No trained model found. Train a model in Head Start for image predictions.')
        groups = []
        if include_lexical:
            try:
                lexical = self.lexical_suggestions(folder, image, model if version else None, version)
                groups = lexical.get('groups', [])
            except Exception as exc:
                warnings.append('Caption correlations unavailable: ' + str(exc))
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data or hashlib.sha256(json.dumps(self.data[image], sort_keys=True, ensure_ascii=False).encode()).hexdigest() != snapshot:
                raise ValueError('Image choices changed; refresh workflow suggestions.')
        if tag_tab:
            if tab == 'pose-actions' and actions != _singleton_action_candidates(GROUP_MODULE_SETTINGS.get()):
                raise ValueError('Action plates changed; refresh workflow suggestions.')
            ranked = tag_suggestions.rank(options, predictions, groups)
            available = [x['id'] for x in options]
        else:
            ranked = pose_suggestions.rank(node_id, node, rec['state'], predictions, groups, trees.compile_all_fields, limit=1000, tab=tab, node_loader=_get_tab_node_readonly, advance=advance_tab_node)
            available = [x.get('id') for x in node.get('ui_buckets', node.get('buckets', node.get('options', [])))]
            shot_locks = rec['state'].get('group_suggestion_locks' if rec['state'].get('group_mode') else 'suggestion_locks', {})
            shot_masked = isinstance(shot_locks, dict) and bool(shot_locks.get('CAMERA DETAILS'))
            if tab == 'camera' and not editing and not shot_masked:
                shot_options = [{'id': 'camera_shot__' + ident, 'updates': {'camera_shot_phrase': label}}
                                for ident, label in trees.CAMERA_SHOT_MODIFIERS.items()
                                if rec['state'].get('camera_shot_modifier') != ident]
                ranked += pose_suggestions.rank(node_id, {'options': shot_options}, rec['state'], predictions, groups,
                                                trees.compile_all_fields, limit=1000, tab='camera')
                ranked.sort(key=lambda item: -item['score'])
                available.extend(x['id'] for x in shot_options)
        return {'items': ranked, 'available': available,
                'warning': ' '.join(warnings), 'image': image, 'node_id': node_id}

    def pose_workflow_suggestions_batch(self, folder, images, node_id, editing=False, model_path=None, tab="pose"):
        if (not isinstance(images, list) or not 1 <= len(images) <= 32 or
                any(not isinstance(i, str) for i in images) or len(set(images)) != len(images) or
                not isinstance(node_id, str) or not node_id or tab not in ('pose', 'camera', 'beauty', 'race', 'pose-actions') or (editing and len(images) != 1)):
            raise ValueError('Select up to 32 different images at the same workflow step.')
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(i not in self.data for i in images):
                raise ValueError('The loaded folder or images changed')
            snapshot = copy.deepcopy({i:self.data[i] for i in images})
        results = [self.pose_workflow_suggestions(folder, image, node_id, editing, len(images) == 1, model_path, tab) for image in images]
        with self.lock:
            if not self.folder or str(self.folder) != folder or any(self.data.get(i) != snapshot[i] for i in images):
                raise ValueError('Image choices changed; refresh workflow suggestions.')
        common = set(results[0].get('available', []))
        for result in results[1:]: common.intersection_update(result.get('available', []))
        totals = {}
        for result in results:
            for item in result['items']:
                if item['id'] not in common: continue
                if item['id'] not in totals: totals[item['id']] = {**item, 'score':0, 'count':0}
                totals[item['id']]['score'] += item['score'] / len(images)
                totals[item['id']]['count'] += 1
        ranked = sorted(totals.values(), key=lambda x:(-x['score'], -x['count'], x['id']))[:4]
        warnings = list(dict.fromkeys(r.get('warning', '') for r in results if r.get('warning')))
        return {'items':ranked, 'warning':' '.join(warnings), 'images':images, 'node_id':node_id}

    def headstart_leg_workflow(self, folder, image, steps, signature=None, apply=False):
        """Replay explicit workflow choices in scratch state; save only the leg caption."""
        if not isinstance(steps, list) or len(steps) > 40 or not isinstance(apply, bool):
            raise ValueError('Invalid leg workflow choices.')
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            rec = self.data[image]
            current = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            if signature is not None and signature != current:
                raise ValueError('The image or pose changed. Reopen the leg workflow.')
            if apply and not signature: raise ValueError('Review the leg choices before applying them.')
            scratch, origin, pose, first_filter = _headstart_leg_context(rec)
            # A caption lock is not an editable scratch workflow field.
            scratch.pop('suggestion_locks', None); scratch.pop('group_suggestion_locks', None)
            # Restart the leg branch, not a previously selected side/count page.
            for key in list(scratch):
                if key.startswith(('_leg_pair_choice_', '_seated_leg_tier_', limb_counts.KEY_PREFIX)):
                    scratch.pop(key, None)
            node_id = advance_tab_node('pose', origin, scratch)
            choices = 0
            for step in steps:
                if not isinstance(step, dict) or step.get('node') != node_id or not _headstart_leg_node(node_id):
                    raise ValueError('The leg workflow changed. Start again.')
                hs_state = {**scratch, '_seated_leg_bypass': True} if (first_filter and choices == 0 and node_id == 'standing_leg_details') else scratch
                node = get_tab_node('pose', node_id, hs_state)
                if 'control' in step:
                    control = next((c for c in node.get('lift_mechanics_controls', []) if c.get('key') == step.get('control')), None)
                    if not control or step.get('value') not in [c['id'] for c in control['choices']]:
                        raise ValueError('That leg detail is not available here.')
                    scratch[control['key']] = step['value']; continue
                selected = step.get('option')
                visible = {x['id'] for x in _headstart_leg_options(node, scratch, first_filter if choices == 0 else None)}
                option = next((o for o in _node_choices(node) if o.get('id') == selected and selected in visible), None)
                if option is None: raise ValueError('That leg choice is not available here.')
                option = _customize_surface_option(node_id, selected, option, step.get('surface'))
                scratch.update(copy.deepcopy(option.get('updates', {})))
                if not trees._surface_any_node_origin(node_id) and node_id not in ('sitting_surface', 'sitting_seat_height', 'standing_propped_surface', 'standing_split_torso_direction'):
                    choices += 1
                node_id = advance_tab_node('pose', node_id, scratch)
            complete = not _headstart_leg_node(node_id)
            hs_final_state = {**scratch, '_seated_leg_bypass': True} if (first_filter and choices == 0 and node_id == 'standing_leg_details') else scratch
            node = None if complete else get_tab_node('pose', node_id, hs_final_state)
            controls = [] if not node else [{**control, 'value':scratch.get(control['key'], '')}
                                             for control in node.get('lift_mechanics_controls', [])]
            result = {'signature':current, 'pose':pose, 'complete':complete, 'chosen':choices,
                      'node':None if complete else {'id':node_id, 'title':node.get('title', ''),
                          'display_title':node.get('display_title'), 'prompt':node.get('prompt', ''),
                          'display_prompt':node.get('display_prompt'),
                          'options':_headstart_leg_options(node, scratch, first_filter if choices == 0 else None), 'controls':controls},
                      'caption':trees.compile_all_fields(scratch).get('LEG CONFIGURATION') or '',
                      'locks':copy.deepcopy((state_locks if isinstance(state_locks := rec['state'].get('suggestion_locks', {}), dict) else {}).get('LEG CONFIGURATION', []))}
            if not apply: return result
            if not complete or not choices or not result['caption'].strip(): raise ValueError('Finish the leg workflow before applying it.')
            saved = copy.deepcopy(state_locks) if isinstance(state_locks, dict) else {}
            saved['LEG CONFIGURATION'] = [{'text':result['caption'], 'source':'manual'}]
            if saved == state_locks: return self._get_summary_unlocked()
            history = list(self.history); self._push_history_unlocked()
            try:
                rec['state']['suggestion_locks'] = saved; self._save_unlocked()
            except Exception:
                self.data = self.history[-1]; self.history = history; raise
            return self._get_summary_unlocked()

    def headstart_remove_side_sway(self, folder, image, expected_locks):
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            rec = self.data[image]; state = rec['state']
            if state.get('group_mode'): raise ValueError('This modifier is for single-person images.')
            self._check_expected_suggestion_locks({'image':image, 'field':'POSE DESCRIPTION', 'expected_locks':expected_locks})
            locks = copy.deepcopy(state.get('suggestion_locks', {}))
            if not isinstance(locks, dict): raise ValueError('The pose locks need review.')
            entries = locks.get('POSE DESCRIPTION', [])
            matches = [(i, node_library.remove_side_sway_from_lock(item.get('text')))
                       for i, item in enumerate(entries) if isinstance(item, dict)] if isinstance(entries, list) else []
            matches = [(i, text) for i, text in matches if text is not None]
            if len(matches) > 1: raise ValueError('Multiple side-sway locks need review before removal.')
            if not matches and not state.get('pelvis_side_sway'): raise ValueError('The side-sway choice changed. Try again.')
            if matches:
                index, text = matches[0]; entries[index]['text'] = text
            history = list(self.history); self._push_history_unlocked()
            try:
                if matches: state['suggestion_locks'] = locks
                state.pop('pelvis_side_sway', None)
                self._save_unlocked()
            except Exception:
                self.data = self.history[-1]; self.history = history; raise
            return self._get_summary_unlocked()

    def headstart_search_archetype(self, folder, image, node, option_id, preview=False, expected=None):
        """Apply a pose archetype and its explicit posture prerequisite together."""
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            root = node_library.ARCHETYPE_ROOTS.get(node)
            if not root or not isinstance(option_id, str): raise ValueError('Invalid pose choice')
            rec = self.data[image]
            if rec['state'].get('group_mode'): raise ValueError('This is a single-person pose; use the Group workflow for group images.')
            if rec.get('reviews'): raise ValueError('Finish the existing workflow review or undo it before changing the pose.')
            signature = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            candidate = copy.deepcopy(rec)
            state = candidate['state']
            profile_node = build_entry_profile_node()
            profile = next((o for o in profile_node['options'] if o['id'] == root), None)
            if not profile: raise ValueError('The posture is no longer available')
            # Preserve the real camera/crop state when checking available plates.
            state.update(copy.deepcopy(profile['updates']))
            prerequisite = None
            if node == 'straddling_archetype':
                prerequisite_node = get_tab_node('pose', 'sitting_archetype', state)
                prerequisite = next(o for o in _node_choices(prerequisite_node) if o['id'] == 'sit_straddling')
                state.update(copy.deepcopy(prerequisite['updates']))
                if advance_tab_node('pose', 'sitting_archetype', state) != node:
                    raise ValueError('The selected pose is not available in this context')
            elif advance_tab_node('pose', POSE_START, state) != node:
                raise ValueError('The selected pose is not available in this context')
            actual_node = get_tab_node('pose', node, state)
            option = next((o for o in _node_choices(actual_node) if o.get('id') == option_id), None)
            if not option: raise ValueError('This pose is not available with the image’s current camera and visibility choices.')
            if not option.get('updates', {}).get('pose_archetype'):
                raise ValueError('This choice needs additional workflow details before its pose is known.')
            previous = rec.get('choices', {}).get('pose', {}).get(node, {})
            same_choice = (rec['state'].get('root_posture') == root and isinstance(previous, dict)
                           and previous.get('option_id') == option_id
                           and rec['state'].get('pose_archetype') == option['updates']['pose_archetype'])
            if same_choice:
                # Re-selecting the same pose must not clear later limb details.
                candidate = copy.deepcopy(rec); state = candidate['state']
            else:
                old_snapshot = _review_snapshot(rec, 'pose')
                initial_pending = rec['pose_node_id']
                changes = dict(profile['updates']); changes.update(option.get('updates', {}))
                changed = [key for key, value in changes.items() if rec['state'].get(key, object()) != value]
                state.update(copy.deepcopy(option['updates']))
                ledger = candidate.setdefault('choices', {}).setdefault('pose', {})
                for entry in _choice_path(rec, 'pose'): ledger[entry['node_id']] = entry
                ledger[POSE_START] = _choice_entry(profile_node, profile)
                if prerequisite:
                    ledger['sitting_archetype'] = _choice_entry(prerequisite_node, prerequisite)
                ledger[node] = _choice_entry(actual_node, option)
                next_node = advance_tab_node('pose', node, state)
                if old_snapshot:
                    visited = [POSE_START] + (['sitting_archetype'] if prerequisite else []) + [node]
                    candidate.setdefault('reviews', {})['pose'] = {'old':old_snapshot, 'visited':visited,
                        'protected':list(changes), 'changed':changed, 'original_pending':initial_pending}
                    _continue_review(candidate, 'pose', next_node)
                else:
                    candidate['pose_node_id'] = next_node
            before = self._suggestion_caption_unlocked(image)
            saved = state.get('suggestion_locks', {})
            if not isinstance(saved, dict): raise ValueError('Pose caption locks need review first')
            locks = saved.get('POSE DESCRIPTION', [])
            if not isinstance(locks, list) or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) or not isinstance(x.get('source'), str) for x in locks):
                raise ValueError('Pose caption locks need review first')
            # A field lock masks the structured result. Replace it only after
            # the user has reviewed its entire existing text in the preview.
            unlocked = copy.deepcopy(_caption_state(candidate)); unlocked.pop('suggestion_locks', None)
            new_pose = trees.compile_all_fields(unlocked).get('POSE DESCRIPTION')
            if not isinstance(new_pose, str) or not new_pose.strip(): raise ValueError('This pose needs additional choices before it can be captioned.')
            if locks:
                saved = copy.deepcopy(saved); saved['POSE DESCRIPTION'] = [{'text':new_pose, 'source':'manual', '_headstart_search_pose':new_pose}]
                state['suggestion_locks'] = saved
            after = trees.compile_all_fields(_caption_state(candidate))
            field_changes = [{'field':field, 'before':before['caption'].get(field) or '', 'after':after.get(field) or ''}
                for field in before['fields'] if (before['caption'].get(field) or '') != (after.get(field) or '')]
            existing = bool(rec['state'].get('root_posture') or _choice_path(rec,'pose') or locks)
            result = {'signature':signature, 'root':root, 'label':option['label'], 'pose':new_pose,
                      'changes':field_changes, 'replaced_locks':[x['text'] for x in locks],
                      'review_required':bool(candidate.get('reviews',{}).get('pose')), 'confirm':existing and candidate != rec}
            if preview: return result
            if not isinstance(expected, dict) or expected != result:
                raise ValueError('The image or pose choices changed. Review and try again.')
            if candidate == rec: return self._get_summary_unlocked()
            history = list(self.history); self._push_history_unlocked()
            try:
                self.data[image] = candidate; self._save_unlocked()
            except Exception:
                self.data = self.history[-1]; self.history = history; raise
            if not same_choice:
                if prerequisite and rec.get('choices', {}).get('pose', {}).get('sitting_archetype', {}).get('option_id') != 'sit_straddling':
                    self._record_archetype_frequency('sitting_archetype', 'sit_straddling', 1)
                self._record_archetype_frequency(node, option_id, 1)
            return self._get_summary_unlocked()

    def headstart_remove_archetype(self, folder, image, archetype, preview=False, expected=None):
        """Remove the chosen archetype without resetting unrelated image tags."""
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            rec = self.data[image]
            choice = _headstart_archetype_choice(rec)
            if not choice or rec['state'].get('pose_archetype') != archetype:
                raise ValueError('The pose choice changed. Try again.')
            node, entry = choice
            signature = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            candidate = copy.deepcopy(rec); state = candidate['state']
            ledger = candidate.get('choices', {}).get('pose', {})
            path = _choice_path(rec, 'pose')
            later = [item for item in path if item['node_id'] not in (POSE_START, node)]
            # A subsequent decision or the camera may own a shared value.
            protected = {key for item in later for key in item.get('updates', {})}
            protected.update(key for item in candidate.get('choices', {}).get('camera', {}).values()
                             if isinstance(item, dict) for key in item.get('updates', {}))
            for key, value in entry['updates'].items():
                if key not in protected and state.get(key, object()) == value:
                    state.pop(key, None)
            # The archetype itself is always the value being removed.
            state.pop('pose_archetype', None)
            ledger.pop(node, None)
            lock = _headstart_archetype_lock(rec, entry)
            if lock:
                state['suggestion_locks'].pop('POSE DESCRIPTION', None)
            candidate['pose_node_id'] = node
            # Keep saved downstream choices for subsequent review instead of
            # deleting other annotations when this upstream choice is removed.
            review = candidate.get('reviews', {}).get('pose')
            if review:
                review['visited'] = [item for item in review.get('visited', []) if item != node]
                review.get('old', {}).pop(node, None)
            before = trees.compile_all_fields(_caption_state(rec))
            after = trees.compile_all_fields(_caption_state(candidate))
            fields = caption_schema.fields_for_state(state)
            changes = [{'field':field, 'before':before.get(field) or '', 'after':after.get(field) or ''}
                       for field in fields if (before.get(field) or '') != (after.get(field) or '')]
            result = {'signature':signature, 'changes':changes, 'removed_lock':lock['text'] if lock else '',
                      'lock_has_modifier':bool(lock and node_library.remove_side_sway_from_lock(lock['text']) is not None),
                      'review_required':bool(later or review)}
            if preview: return result
            if expected != result: raise ValueError('The image or pose choices changed. Review and try again.')
            history = list(self.history); self._push_history_unlocked()
            try:
                self.data[image] = candidate; self._save_unlocked()
            except Exception:
                self.data = self.history[-1]; self.history = history; raise
            return self._get_summary_unlocked()

    def headstart_search_composition(self, folder, image, node, option_id, preview=False, expected=None):
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            if node not in ('primary_framing', 'composition_placement'): raise ValueError('Invalid composition field')
            state=self.data[image]['state']
            option=next((o for o in trees.get_node(node, copy.deepcopy(state)).get('options', []) if o.get('id')==option_id and o.get('id')!='__silent_default__'), None)
            if not option: raise ValueError('This choice is not available in this image context')
            key='group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks'
            saved=copy.deepcopy(state.get(key, {}))
            if not isinstance(saved, dict): raise ValueError('Composition locks need review')
            locks=saved.get('COMPOSITION', [])
            if not isinstance(locks, list) or len(locks)>1 or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) or not isinstance(x.get('source'), str) for x in locks):
                raise ValueError('Multiple or invalid composition locks; review them before applying this choice.')
            snapshot=[{'text':x['text'], 'source':x['source']} for x in locks]
            before=locks[0]['text'] if locks else (trees.compile_all_fields(state).get('COMPOSITION') or '')
            after=node_library.composition_choice_caption(before,node,option)
            if node == 'primary_framing' and self.framing_wording.enabled:
                after = after.replace('-up framing', '-cropped framing')
            if preview: return {'before':before,'after':after,'locks':snapshot}
            if not isinstance(expected, dict) or expected.get('before')!=before or expected.get('after')!=after or expected.get('locks')!=snapshot:
                raise ValueError('Composition changed. Review and try again.')
            if caption_schema.normalize_value(after)==caption_schema.normalize_value(before): return self._get_summary_unlocked()
            saved['COMPOSITION']=[{'text':after,'source':'manual'}]
            history=list(self.history);self._push_history_unlocked()
            try:
                state[key]=saved;self._save_unlocked()
            except Exception:
                self.data=self.history[-1];self.history=history;raise
            return self._get_summary_unlocked()

    def headstart_search_production(self, folder, image, node, option_id, preview=False, expected=None):
        """Apply an explicit production choice as a manual caption lock."""
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            if node not in production.ORDER: raise ValueError('Invalid production field')
            option = next((o for o in production.NODES[node]['options'] if o['id'] == option_id), None)
            if not option: raise ValueError('That production choice is no longer available')
            field = 'PHOTO HARDWARE' if node == production.HARDWARE else 'SHOOT TYPE'
            text = option.get('caption', option['label']); state = self.data[image]['state']
            key = 'group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks'
            saved = copy.deepcopy(state.get(key, {}))
            if not isinstance(saved, dict): raise ValueError('Caption locks need review')
            locks = saved.get(field, [])
            if not isinstance(locks, list) or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) or not isinstance(x.get('source'), str) for x in locks):
                raise ValueError('Production locks need review')
            snapshot = [{'text':x['text'], 'source':x['source']} for x in locks]
            conflicts = [x['text'] for x in locks if caption_schema.normalize_value(x['text']) != caption_schema.normalize_value(text)]
            if preview: return {'field':field, 'text':text, 'locks':snapshot, 'conflicts':conflicts}
            if not isinstance(expected, dict) or expected.get('locks') != snapshot or expected.get('text') != text or expected.get('replace') != conflicts:
                raise ValueError('Production locks changed. Review and try again.')
            if not conflicts and locks: return self._get_summary_unlocked()
            saved[field] = [{'text':text, 'source':'manual'}]
            history = list(self.history); self._push_history_unlocked()
            try:
                state[key] = saved; self._save_unlocked()
            except Exception:
                self.data = self.history[-1]; self.history = history; raise
            return self._get_summary_unlocked()

    def library_apply_dutch_angle(self, folder, image, node, expected_locks):
        """Apply one explicit tilt to the displayed composition without altering its workflow."""
        with self.lock:
            if not self.folder or str(self.folder) != folder or image not in self.data:
                raise ValueError('The loaded folder or image changed. Try again.')
            field = 'COMPOSITION'
            self._check_expected_suggestion_locks({'image':image, 'field':field, 'expected_locks':expected_locks})
            rec = self.data[image]; state = rec['state']
            key = 'group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks'
            saved = copy.deepcopy(state.get(key, {}))
            if not isinstance(saved, dict): raise ValueError('Composition locks need review.')
            entries = saved.get(field, [])
            if not isinstance(entries, list) or len(entries) > 1 or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) for x in entries):
                raise ValueError('Multiple or invalid composition locks; review them before applying a Dutch angle.')
            before = entries[0]['text'] if entries else (trees.compile_all_fields(state).get(field) or '')
            after = node_library.dutch_angle_caption(before, node)
            # Modified wording is manual, not an image or lexical prediction.
            new = {'text':after, 'source':'manual'}
            changed = not entries or after != before
            if changed:
                saved[field] = [new]; old_history = list(self.history); self._push_history_unlocked()
                try:
                    state[key] = saved
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]; self.history = old_history
                    raise
            return {'state':self._get_summary_unlocked(), 'image':image, 'before':before, 'after':after, 'changed':changed}

    def get_inline_catalog(self, image: str) -> dict:
        """Search only the selected image's completed route and pending steps."""
        with self.lock:
            rec = self.data.get(image)
            if not rec:
                raise ValueError("Image not found")
            items = []
            for tab in ("camera", "pose", "production"):
                if tab == "pose" and rec['state'].get('group_mode'):
                    continue
                entries = (_choice_path(rec, tab) if tab != "production" else
                    [copy.deepcopy(rec.get('choices', {}).get('production', {})[k])
                     for k in production.ORDER if k in rec.get('choices', {}).get('production', {})])
                pending = rec.get(tab + '_node_id', 'DONE')
                if pending != 'DONE' and not any(e['node_id'] == pending for e in entries):
                    entries.append({'node_id': pending, 'option_id': None, 'label': '', 'pending': True})
                previous_node_id = None
                for entry in entries:
                    nid = entry['node_id']
                    try:
                        node = get_tab_node(tab, nid, rec['state'])
                    except (ValueError, KeyError):
                        continue
                    branch, aliases = _inline_branch(tab, nid)
                    labels = [o.get('label', '') for o in node.get('options', []) if o.get('id') != '__silent_default__']
                    # Once a pose module is selected, searches stay within
                    # that route instead of matching every unrelated archetype.
                    if tab == 'pose' and nid in _POSE_ARCHETYPE_NODES and not entry.get('pending'):
                        labels = [entry.get('label', '')]
                    modifiers = [m.get('label', '') + ' ' + m.get('description', '') for m in node.get('modifiers', [])]
                    extras = [c.get('label', '') + ' ' + ' '.join(v.get('label', '') for v in c.get('choices', []))
                              for c in node.get('lift_mechanics_controls', [])]
                    items.append({'tab':tab, 'node_id':nid, 'title':node.get('title', nid),
                        'option_id':entry.get('option_id'), 'label':entry.get('label', ''),
                        'inferred':entry.get('inferred', False), 'pending':entry.get('pending', False),
                        'previous_node_id':previous_node_id,
                        'branch':branch, 'aliases':aliases, 'modifiers':' '.join(modifiers),
                        'terms':' '.join([node.get('prompt', ''), *labels, *modifiers, *extras])})
                    previous_node_id = nid
            return {'image':image, 'items':items, 'review_pending':list(rec.get('reviews', {}))}

    def edit_choice(self, image: str, tab: str, node_id: str, option_id: str, surface_text: str | None = None) -> dict:
        if tab == 'pose' and node_id == 'pose_action':
            result = self.set_pose_action_tags([image], option_id, 'clear' if option_id == 'none' else 'add')
            result['edit_review'] = []
            return result
        if tab == "production":
            return self.edit_production(image, node_id, option_id)
        with self.lock:
            if tab not in ("camera", "pose") or image not in self.data:
                raise ValueError("Image or workflow not found")
            rec = self.data[image]
            if tab == "pose" and rec["state"].get("group_mode"):
                raise ValueError("Return this image to Pose before editing its single-subject choices")
            if any(t != "pose" or not rec["state"].get("group_mode") for t in rec.get("reviews", {})):
                raise ValueError("Finish the affected review steps or undo before editing another choice")
            original_pending = {t: rec[t + "_node_id"] for t in ("camera", "pose")}
            paths = {t: _choice_path(rec, t) for t in ("camera", "pose")}
            if node_id not in [c["node_id"] for c in paths[tab]]:
                raise ValueError("This choice is no longer available for editing")
            node = get_tab_node(tab, node_id, rec["state"])
            opt = next((o for o in _node_choices(node) if o["id"] == option_id), None)
            if not opt:
                raise ValueError("This option is no longer available")
            opt = _customize_surface_option(node_id, option_id, opt, surface_text)
            if tab == "pose" and (node_id == "standing_lift_height" or
                    (node_id == "standing_leg_details" and rec["state"].get("standing_mode") in ("leg_lift", "knee_lift"))):
                opt = copy.deepcopy(opt)
                opt.setdefault("updates", {})["standing_wall_braced"] = bool(rec["state"].get("standing_wall_braced"))
                for key in ("standing_lift_thigh", "standing_lift_knee_bend"):
                    opt["updates"][key] = rec["state"].get(key, "")
            if tab == "pose" and node_id == "sitting_crossed_module":
                opt = copy.deepcopy(opt)
                opt.setdefault("updates", {}).setdefault("sitting_crossed_under_thigh", bool(rec["state"].get("sitting_crossed_under_thigh")))
            if tab == "pose" and node_id in ("standing_distal_orientation", "leg_side__standing_distal_orientation") and "standing_toes_propped" in opt.get("updates", {}):
                _validate_foot_lift_and_toes(trees._standing_effective_lifted_foot(rec["state"]), opt["updates"]["standing_toes_propped"])
                if option_id.startswith("distal_independent_side__"):
                    direction, prop = option_id.split("__")[1:]
                    hidden = trees._secondary_hidden_leg_parts(rec["state"], "foot")
                    if direction in hidden or prop in hidden:
                        raise ValueError("Choose a visible foot for direction and toe support.")
                if node.get("simple_distal") and option_id.startswith("leg_anchor_"):
                    spec = node["simple_distal"]
                    if option_id.removeprefix("leg_anchor_") in spec["disabled_sides"][spec["active_row"]]:
                        raise ValueError("Choose a visible, grounded side for this detail.")
            if node_id == limb_counts.COUNT_PREFIX + "arm_configuration":
                # Changing one/both does not change the selected support object.
                # Keep its identity and source signature when the action's
                # support context remains the same.
                updates = opt.get("updates", {})
                context_key = trees._surface_context_key("arm_configuration")
                if updates.get(context_key) == rec["state"].get(context_key):
                    opt = copy.deepcopy(opt)
                    for key in (
                        trees._surface_object_key("arm_configuration"),
                        trees._surface_group_key("arm_configuration"),
                        trees._surface_detail_key("arm_configuration"),
                        "_surface_source_arm_configuration",
                    ):
                        if key in rec["state"] and key in opt["updates"]:
                            opt["updates"][key] = copy.deepcopy(rec["state"][key])
            prior_choice = next(c for c in paths[tab] if c["node_id"] == node_id)
            if prior_choice.get("option_id") == option_id:
                # Re-confirming an old pelvis choice must establish the new
                # authoritative module even if the bucket ID is unchanged.
                updates = opt.get("updates", {})
                surf_origin = trees._surface_node_origin(node_id)
                reopen_surface_detail = (
                    tab == "pose"
                    and bool(surf_origin)
                    and not rec["state"].get(trees._surface_group_key(surf_origin))
                    and bool(updates.get(trees._surface_group_key(surf_origin)))
                )
                pelvis_keys = ("pelvis_sagittal", "pelvis_lateral_tilt", "pelvis_tilt_strength",
                               "pelvis_lateral_hike", "pelvis_pose_module", "pelvis_hip_cocked", "pelvis_degree_v2")
                degree_keys = ("standing_leg_degree_v2", "standing_bend_degree_v2",
                               "standing_step_distance_v2", "standing_base_lift_degree_v2",
                               "standing_distal_degree_v2", "standing_lift_degree_v2")
                degree_changed = (any(key in updates and rec["state"].get(key) != updates[key]
                                      for key in degree_keys)
                                  or (node_id == "standing_step_knee_bend"
                                      and rec["state"].get("standing_step_knee_bend") != updates.get("standing_step_knee_bend")))
                reopen_hip_up_visibility = (tab == "camera" and node_id == "primary_framing"
                                            and option_id == "hip_up" and not rec["state"].get("hip_up_ask_legs"))
                reopen_both_forward = (tab == "pose" and node_id == "limb_count__standing_generic_detail"
                                       and option_id == "both" and not rec["state"].get("standing_generic_both_forward_flow")
                                       and updates.get("standing_generic_both_forward_flow") is True)
                reopen_side_support = (tab == "pose" and node_id == "torso_pitch"
                                       and not rec["state"].get("torso_side_support_flow")
                                       and updates.get("torso_side_support_flow") is True)
                reopen_torso_support = (
                    tab == "pose"
                    and (
                        (node_id == "torso_pitch" and not rec["state"].get("torso_pitch_support_flow") and updates.get("torso_pitch_support_flow") is True)
                        or (node_id == "torso_lateral_and_arch" and not rec["state"].get("torso_lateral_support_flow") and updates.get("torso_lateral_support_flow") is True)
                    )
                )
                reopen_knee_feet = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                    and rec["state"].get("root_posture", "standing") == "standing"
                                    and rec["state"].get("pose_archetype") in ("standing_knee_cross", "standing_knee_cross_hip_tilt")
                                    and rec["state"].get("skip_standing_foot_stance") is True
                                    and updates.get("pose_archetype") == "standing_knee_cross"
                                    and updates.get("skip_standing_foot_stance") is False)
                reopen_knee_pop_thigh = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                         and not rec["state"].get("standing_knee_pop_thigh_active")
                                         and updates.get("standing_knee_pop_thigh_active") is True
                                         and bool(trees._standing_knee_pop_thigh_target(rec["state"])))
                reopen_cross_tier = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                     and not rec["state"].get("standing_cross_tier_active")
                                     and updates.get("standing_cross_tier_active") is True
                                     and bool(trees._standing_cross_tier_context({**rec["state"], **updates})[0]))
                reopen_thigh_cross_knee = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                          and not rec["state"].get("standing_thigh_cross_knee_active")
                                          and updates.get("standing_thigh_cross_knee_active") is True
                                          and bool(trees._standing_thigh_cross_knee_target({**rec["state"], **updates})))
                reopen_torso_slouch_arch = (tab == "pose" and node_id == "torso_lateral_and_arch"
                                            and not rec["state"].get("torso_slouch_arch_active")
                                            and updates.get("torso_slouch_arch_active") is True)
                reopen_shoulder_tilt = (tab == "pose" and node_id == "torso_chest_and_twist"
                                        and not rec["state"].get("shoulder_tilt_active")
                                        and updates.get("shoulder_tilt_active") is True
                                        and trees._shoulder_tilt_available(rec["state"]))
                reopen_stagger = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                  and not rec["state"].get("standing_stagger_active")
                                  and updates.get("standing_stagger_active") is True
                                  and trees._standing_stagger_visible(rec["state"]))
                reopen_thigh_contact = (tab == "pose" and node_id in ("standing_leg_details", "leg_side__standing_leg_details")
                                        and not rec["state"].get("standing_thigh_contact_active")
                                        and updates.get("standing_thigh_contact_active") is True
                                        and trees._standing_thigh_contact_visible({**rec["state"], **updates}))
                if reopen_knee_feet or reopen_knee_pop_thigh or reopen_stagger or reopen_thigh_cross_knee or reopen_cross_tier or reopen_thigh_contact:
                    # Preserve saved geometry and independent choices while
                    # making a newly added layer available to older records.
                    opt = copy.deepcopy(opt)
                    if (reopen_stagger or reopen_thigh_cross_knee or reopen_cross_tier or reopen_thigh_contact) and not (reopen_knee_feet or reopen_knee_pop_thigh):
                        for key in opt["updates"]:
                            if not ((reopen_stagger and key.startswith("standing_stagger_")) or
                                    (reopen_thigh_cross_knee and key.startswith("standing_thigh_cross_knee_")) or
                                    (reopen_cross_tier and key.startswith("standing_cross_tier")) or
                                    (reopen_thigh_contact and key.startswith("standing_thigh_contact"))) and key in rec["state"]:
                                opt["updates"][key] = copy.deepcopy(rec["state"][key])
                    opt["updates"]["standing_leg_clause"] = rec["state"].get("standing_leg_clause", opt["updates"]["standing_leg_clause"])
                    # Reopening a new dependent layer is not an edit to the
                    # old geometry or its wording.
                    for key in degree_keys:
                        if key in opt["updates"]:
                            default = "" if key in ("standing_bend_degree_v2", "standing_step_distance_v2") else False
                            opt["updates"][key] = copy.deepcopy(rec["state"].get(key, default))
                elif not reopen_surface_detail and not reopen_hip_up_visibility and not reopen_side_support and not reopen_torso_support and not reopen_torso_slouch_arch and not reopen_both_forward and (node_id != "pose_action" or all(rec["state"].get(k) == v for k, v in updates.items())) and (option_id != "custom_surface" or all(rec["state"].get(k) == v for k, v in updates.items())) and (not option_id.startswith("limb_count_group__") or rec["state"].get(limb_counts.key(node_id)) == updates.get(limb_counts.key(node_id))) and (option_id not in _GRAB_PLATE_IDS or rec["state"].get("structural_arm_rule_bc") == updates.get("structural_arm_rule_bc")) and not reopen_shoulder_tilt and not degree_changed and (not _is_pelvis_node(node_id) or all(
                    key not in updates or rec["state"].get(key, "__missing__") == updates[key]
                    for key in pelvis_keys
                )):
                    return self._get_summary_unlocked()
            snapshots = {t: _review_snapshot(rec, t) for t in ("camera", "pose")}
            self._push_history_unlocked()
            for t in ("camera", "pose"):
                ledger = rec.setdefault("choices", {}).setdefault(t, {})
                for entry in paths[t]:
                    ledger[entry["node_id"]] = entry
            changed = [key for key, value in opt.get("updates", {}).items() if rec["state"].get(key, object()) != value]
            rec["state"].update(copy.deepcopy(opt.get("updates", {})))
            rec["choices"][tab][node_id] = _choice_entry(node, opt)
            path_ids = [c["node_id"] for c in paths[tab]]
            prior = path_ids[:path_ids.index(node_id) + 1]
            rec.setdefault("reviews", {})[tab] = {"old": snapshots[tab], "visited": prior,
                                                   "protected": list(opt.get("updates", {})), "changed": changed,
                                                   "original_pending": original_pending[tab]}
            _continue_review(rec, tab, advance_tab_node(tab, node_id, rec["state"]))
            # Camera/pose share framing, visibility and anchoring state. Check
            # the other path too, but leave untouched paths with no history.
            other = "pose" if tab == "camera" else "camera"
            if snapshots[other] and not (other == "pose" and rec["state"].get("group_mode") and rec.get("reviews", {}).get("pose")):
                rec.setdefault("reviews", {})[other] = {"old": snapshots[other], "visited": [],
                                                          "protected": list(opt.get("updates", {})), "changed": changed,
                                                          "cross_tab": True, "original_pending": original_pending[other]}
                _continue_review(rec, other, CAMERA_START if other == "camera" else POSE_START)
            self._save_unlocked()
            if _is_ranked_node(tab, node_id) and prior_choice.get("option_id") != option_id:
                self._record_archetype_frequency(node_id, option_id, 1)
            result = self._get_summary_unlocked()
            result["edit_review"] = [t for t in rec.get("reviews", {}) if t != "pose" or not rec["state"].get("group_mode")]
            return result

    def reset_images(self, tab: str, images: list[str], target_node: str | None = None) -> dict:
        if tab == "production":
            return self.reset_production(images)
        with self.lock:
            if not self.folder or not images:
                return self._get_summary_unlocked()
            if tab == "pose" and any(self.data.get(img, {}).get("state", {}).get("group_mode") for img in images):
                raise ValueError("Return group images to Pose before resetting single-subject choices")
            if any(self.data.get(img, {}).get("reviews") for img in images):
                raise ValueError("Finish the affected review steps or undo before resetting these images")
            self._push_history_unlocked()
            for img in images:
                if img not in self.data:
                    continue
                self.data[img].get("reviews", {}).pop(tab, None)
                self.data[img].get("choices", {}).pop(tab, None)
                # A reset must not resurrect a previously chosen pair if the
                # image later reaches the same page under a different context.
                for key in list(self.data[img]["state"]):
                    prefix = next((p for p in ("_leg_pair_choice_", limb_counts.KEY_PREFIX) if key.startswith(p)), None)
                    if not prefix:
                        continue
                    origin = key[len(prefix):]
                    is_camera = origin in CAMERA_FLOW or bool(trees._secondary_node_id(origin))
                    if (tab == "camera") == is_camera:
                        self.data[img]["state"].pop(key, None)
                if tab == "camera":
                    self.data[img]["state"].pop("camera_shot_modifier", None)
                    self.data[img]["state"].pop("side_lying_facing", None)
                if tab == "pose":
                    self.data[img]["state"].pop("pelvis_side_stack", None)
                    self.data[img]["state"].pop("pose_dance", None)
                    self.data[img]["state"].pop("pose_locomotion", None)
                    self.data[img]["state"].pop("pose_actions", None)
                    self.data[img]["state"].pop("pose_action_id", None)
                    self.data[img]["state"].pop("pose_action_text", None)
                    self.data[img]["state"].pop("standing_wall_braced", None)
                    self.data[img]["state"].pop("sitting_crossed_under_thigh", None)
                    self.data[img]["state"].pop("standing_lift_thigh", None)
                    self.data[img]["state"].pop("standing_lift_knee_bend", None)
                    self.data[img]["state"].pop("standing_lifted_foot", None)
                    self.data[img]["state"].pop("standing_lift_height_active", None)
                    self.data[img]["state"].pop("standing_lift_height", None)
                    self.data[img]["state"].pop("standing_base_lift_tier", None)
                    self.data[img]["state"].pop("standing_split_tier", None)
                    self.data[img]["state"].pop("standing_split_bend_active", None)
                    self.data[img]["state"].pop("standing_split_bend", None)
                    self.data[img]["state"].pop("standing_split_raised_bend", None)
                    self.data[img]["state"].pop("standing_split_torso_active", None)
                    self.data[img]["state"].pop("standing_split_torso_direction", None)
                    self.data[img]["state"].pop("standing_step_knee_active", None)
                    self.data[img]["state"].pop("standing_pelvis_posthoc", None)
                    self.data[img]["state"].pop("standing_step_knee_bend", None)
                    self.data[img]["state"].pop("standing_thigh_cross_knee_active", None)
                    self.data[img]["state"].pop("standing_thigh_cross_knee_bend", None)
                    self.data[img]["state"].pop("standing_cross_tier_active", None)
                    self.data[img]["state"].pop("standing_cross_tier", None)
                    self.data[img]["state"].pop("standing_thigh_contact_active", None)
                    self.data[img]["state"].pop("standing_thigh_contact", None)
                    for key in ("standing_generic_flow", "standing_generic_width", "standing_generic_spread", "standing_generic_detail",
                                "standing_generic_shift_degree", "standing_generic_bend_degree", "standing_generic_side", "standing_generic_both_forward_flow",
                                "standing_generic_forward_degree", "standing_generic_both_knee_bend"):
                        self.data[img]["state"].pop(key, None)
                    self.data[img]["state"].pop("standing_step_thigh_active", None)
                    self.data[img]["state"].pop("standing_step_thigh_orientation", None)
                    self.data[img]["state"].pop("standing_knee_pop_thigh_active", None)
                    self.data[img]["state"].pop("standing_knee_pop_thigh_orientation", None)
                    self.data[img]["state"].pop("torso_side_support_flow", None)
                    self.data[img]["state"].pop("torso_side_support_target", None)
                    for key in (
                        "torso_pitch_support_flow",
                        "torso_lateral_support_flow",
                        "torso_lateral_support",
                        "torso_support_mode",
                        "torso_support_object",
                        "torso_support_object_text",
                        "torso_support_arm_count",
                        "torso_support_arm_part",
                        "torso_support_arm_target",
                        "torso_support_arm_target_text",
                    ):
                        self.data[img]["state"].pop(key, None)
                    self.data[img]["state"].pop("standing_flush_knee_bend", None)
                    self.data[img]["state"].pop("standing_side_sway_flow", None)
                    self.data[img]["state"].pop("standing_side_sway_shift_side", None)
                    self.data[img]["state"].pop("standing_stagger_active", None)
                    self.data[img]["state"].pop("standing_stagger_tier", None)
                    self.data[img]["state"].pop("standing_stagger_side", None)
                    self.data[img]["state"].pop("sitting_stagger_tier", None)
                    self.data[img]["state"].pop("sitting_stagger_side", None)
                    self.data[img]["state"].pop("sitting_lower_cross_tier", None)
                    self.data[img]["state"].pop("shoulder_tilt_active", None)
                    self.data[img]["state"].pop("shoulder_tilt_side", None)
                    self.data[img]["state"].pop("shoulder_rotated", None)
                    self.data[img]["state"].pop("shoulder_rotation_direction", None)
                    self.data[img]["state"].pop("shoulder_rotation_degree", None)
                    self.data[img]["state"].pop("head_tilted", None)
                    self.data[img]["state"].pop("sitting_quarantined", None)
                    for key in list(self.data[img]["state"]):
                        if key.startswith("_seated_leg_tier_"):
                            self.data[img]["state"].pop(key, None)
                if target_node:
                    key = "camera_node_id" if tab == "camera" else "pose_node_id"
                    self.data[img][key] = target_node
                else:
                    if tab == "camera":
                        self.data[img]["camera_node_id"] = CAMERA_START
                    else:
                        self.data[img]["pose_node_id"] = POSE_START
                        self.data[img]["state"].pop("pelvis_side_sway", None)
            self._save_unlocked()
            return self._get_summary_unlocked()

    def send_back(self, tab: str, images: list[str]) -> dict:
        """Send selected images back one level to their immediately preceding workflow step."""
        if tab not in ("camera", "pose", "production", "group"):
            raise ValueError("Send Back is available on Camera Orientation, Pose, Photo & Shoot, and Group.")
        if not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images):
            raise ValueError("Invalid send_back request")
        with self.lock:
            targets = [img for img in dict.fromkeys(images) if img in self.data]
            if not targets:
                raise ValueError("Select at least one image to send back.")
            if tab == "pose" and any(self.data[img]["state"].get("group_mode") for img in targets):
                raise ValueError("Return group images to Pose before sending them back.")
            if tab == "group" and any(not self.data[img]["state"].get("group_mode") for img in targets):
                raise ValueError("Select Group images to send back.")

            movable: list[str] = []
            for img in targets:
                rec = self.data[img]
                if tab == "camera" and rec.get("camera_node_id", CAMERA_START) != CAMERA_START:
                    movable.append(img)
                elif tab == "pose" and rec.get("pose_node_id", POSE_START) != POSE_START:
                    movable.append(img)
                elif tab == "production" and rec.get("production_node_id", production.HARDWARE) != production.HARDWARE:
                    movable.append(img)
                elif tab == "group" and group.step(rec["state"]) != "count":
                    movable.append(img)

            if not movable:
                return self._get_summary_unlocked()

            self._push_history_unlocked()
            for img in movable:
                rec = self.data[img]
                if tab == "production":
                    cur = rec.get("production_node_id", production.HARDWARE)
                    if cur == "DONE":
                        rec["state"].pop("shoot_type", None)
                        rec.get("choices", {}).get("production", {}).pop(production.SHOOT, None)
                        rec["production_node_id"] = production.SHOOT
                    elif cur == production.SHOOT:
                        rec["state"].pop("photo_hardware", None)
                        rec.get("choices", {}).get("production", {}).pop(production.HARDWARE, None)
                        rec["production_node_id"] = production.HARDWARE
                    continue

                if tab == "group":
                    cur = group.step(rec["state"])
                    idx = max(0, group.STEPS.index(cur) - 1)
                    prev_step = group.STEPS[idx]
                    count = (rec["state"].get("group_macro") or {}).get("count", 0)
                    if prev_step == "male_position" and not (2 <= count <= 4):
                        prev_step = "count"
                    rec["state"]["group_step"] = prev_step
                    continue

                node_field = "camera_node_id" if tab == "camera" else "pose_node_id"
                start_node = CAMERA_START if tab == "camera" else POSE_START
                path = _choice_path(rec, tab)
                if path:
                    prev_entry = path[-1]
                    prev_node = prev_entry["node_id"]
                    earlier = path[:-1]
                else:
                    saved = rec.get("choices", {}).get(tab, {})
                    walked: list[dict] = []
                    nid = start_node
                    seen: set[str] = set()
                    while nid and nid != "DONE" and nid != rec.get(node_field) and nid not in seen and nid in saved:
                        seen.add(nid)
                        entry = saved[nid]
                        walked.append({"node_id": nid, "updates": entry.get("updates", {}) if isinstance(entry, dict) else {}})
                        nid = advance_tab_node(tab, nid, rec["state"])
                    if walked:
                        prev_entry = walked[-1]
                        prev_node = prev_entry["node_id"]
                        earlier = walked[:-1]
                    else:
                        prev_node = start_node
                        raw = saved.get(start_node)
                        prev_entry = {"node_id": start_node, "updates": raw.get("updates", {}) if isinstance(raw, dict) else {}}
                        earlier = []

                earlier_values: dict[str, object] = {}
                for item in earlier:
                    for k, v in item.get("updates", {}).items():
                        earlier_values[k] = v
                other_protected: set[str] = set()
                for other_tab in ("camera", "pose", "production"):
                    if other_tab == tab:
                        continue
                    for item in rec.get("choices", {}).get(other_tab, {}).values():
                        if isinstance(item, dict):
                            other_protected.update(item.get("updates", {}))

                for k, v in prev_entry.get("updates", {}).items():
                    if k in earlier_values:
                        rec["state"][k] = copy.deepcopy(earlier_values[k])
                    elif k not in other_protected and rec["state"].get(k, object()) == v:
                        rec["state"].pop(k, None)

                if tab == "pose":
                    if rec.get("pose_node_id") == "sitting_archetype":
                        rec["state"].pop("sitting_quarantined", None)
                    parsed_tier = seated_leg_tiers.parse(prev_node)
                    if parsed_tier:
                        rec["state"].pop(seated_leg_tiers.key(parsed_tier[0], parsed_tier[1]), None)
                    elif prev_node in seated_leg_tiers.ORIGINS:
                        rec["state"].pop(seated_leg_tiers.key(prev_node, 0), None)
                rec["state"].pop(_leg_pair_key(prev_node), None)
                rec["state"].pop(limb_counts.key(prev_node), None)
                rec.get("choices", {}).get(tab, {}).pop(prev_node, None)
                rec[node_field] = prev_node

                review = rec.get("reviews", {}).get(tab)
                if review and prev_node in review.get("visited", []):
                    review["visited"] = review["visited"][:review["visited"].index(prev_node)]

            self._save_unlocked()
            return self._get_summary_unlocked()

    def set_subject_label(self, tab: str, group: str, label: str, images: list[str], remove: bool = False, search_preview=False, search_expected=None, y_value=None, z_value=None) -> dict:
        """Apply only user-selected labels, atomically and with undo support."""
        if tab not in ("race", "beauty") or not isinstance(images, list) or any(not isinstance(i, str) for i in images):
            raise ValueError("Invalid subject label request")
        if tab == "race" and group in appearance.RACE_SKIN_GROUPS:
            # Keep the on-disk key and caption field unchanged for existing tags.
            tab = "beauty"
        if tab == "race":
            if group != "race" or (label not in appearance.RACES and not (remove and not label)):
                raise ValueError("Unknown race choice")
        elif group not in appearance.BY_ID or (label not in appearance.BY_ID[group]["options"] and not (remove and not label)):
            raise ValueError("Unknown appearance choice")
        if tab == "beauty" and not remove:
            wording = appearance.custom_wording().get(group, {}).get(label, label)
            requires_y = bool(re.search(r"(?<![A-Za-z0-9])Y(?![A-Za-z0-9])", wording))
            if requires_y and (not isinstance(y_value, str) or not y_value.strip() or len(y_value.strip()) > 80):
                raise ValueError("Enter a body part for Y (up to 80 characters)")
            requires_z = bool(re.search(r"(?<![A-Za-z0-9])Z(?![A-Za-z0-9])", wording))
            if requires_z and (not isinstance(z_value, str) or not z_value.strip() or len(z_value.strip()) > 80):
                raise ValueError("Choose a magnitude for Z (up to 80 characters)")
            if not requires_y: y_value = None
            if not requires_z: z_value = None
        with self.lock:
            targets = [self.data[i] for i in dict.fromkeys(images) if i in self.data]
            if not targets:
                return self._get_summary_unlocked()
            if group == "nipple_areola" and not remove and label in appearance.PIERCING_SIDE_LABELS:
                if any(label not in piercing_labels_for_state(rec['state']) for rec in targets):
                    raise ValueError("The piercing side does not match the camera/pose context for every image. Set camera details or choose a matching side; no images were changed.")
            if group in ("pubic_hair_shape", "pubic_hair_distribution") and not remove:
                for rec in targets:
                    tags = rec.get("state", {}).get("beauty_tags")
                    amounts = tags.get("pubic_hair_amount", []) if isinstance(tags, dict) else []
                    if isinstance(amounts, list) and "Shaved / hairless" in amounts:
                        detail = "shape" if group == "pubic_hair_shape" else "distribution"
                        raise ValueError(f"A {detail} cannot be assigned to a shaved / hairless image. Change or clear its hair amount first; no images were changed.")
            if group == "skin_tone" and not remove:
                conflicts = [rec.get("state", {}).get("subject_race") for rec in targets
                             if label in appearance.SKIN_TONE_RESTRICTIONS.get(rec.get("state", {}).get("subject_race"), ())]
                if conflicts:
                    raise ValueError("This skin tone is filtered for one or more selected race groups. Existing tags are not changed.")
            if search_preview or search_expected is not None:
                if len(images) != 1 or remove or targets[0]['state'].get('group_mode'):
                    raise ValueError('This search choice requires a single-person image')
                state = targets[0]['state']
                sample = {'subject_race':label} if tab == 'race' else {'beauty_tags':{group:[label]}}
                fragments = [(field, text) for field, text in appearance.caption_fields(sample) if text]
                if len(fragments) != 1:
                    raise ValueError('This choice needs additional workflow context before it can be added')
                field, text = fragments[0]
                raw = state.get('suggestion_locks', {})
                locks = raw.get(field, []) if isinstance(raw, dict) else []
                if not isinstance(locks, list) or any(not isinstance(x, dict) or not isinstance(x.get('text'), str) or not isinstance(x.get('source'), str) for x in locks):
                    raise ValueError('The caption locks need review before applying this choice')
                expected = [{'text':x['text'], 'source':x['source']} for x in locks]
                conflicts = [x['text'] for x in locks if caption_schema.suggestions_conflict(field, text, x['text'])]
                if search_preview: return {'text':text, 'field':field, 'locks':expected, 'conflicts':conflicts}
                if not isinstance(search_expected, dict) or search_expected.get('folder') != str(self.folder) or search_expected.get('field') != field or search_expected.get('text') != text or search_expected.get('locks') != expected or search_expected.get('replace') != conflicts:
                    raise ValueError('Caption locks changed. Review and try again.')
                if locks:
                    if not conflicts and any(caption_schema.normalize_value(part) == caption_schema.normalize_value(text)
                                             for x in locks for part in re.split(r',\s*', x['text'])):
                        return self._get_summary_unlocked()
                    update = self._suggestion_lock_update(images[0], field, text, 'manual', replace=conflicts)
                    if update:
                        history = list(self.history); self._push_history_unlocked()
                        try:
                            target, key, saved = update
                            target['state'][key] = saved
                            self._save_unlocked()
                        except Exception:
                            self.data = self.history[-1]; self.history = history; raise
                    return self._get_summary_unlocked()
            self._push_history_unlocked()
            for rec in targets:
                state = rec["state"]
                if tab == "race":
                    if remove:
                        if not label or state.get("subject_race") == label:
                            state.pop("subject_race", None)
                    else:
                        state["subject_race"] = label
                else:
                    tags = state.setdefault("beauty_tags", {})
                    if not remove and y_value is not None:
                        if not isinstance(y_value, str) or not y_value.strip() or len(y_value.strip()) > 80:
                            raise ValueError("Enter a body part for Y (up to 80 characters)")
                        state.setdefault("beauty_y", {}).setdefault(group, {})[label] = y_value.strip()
                    if remove:
                        state.get("beauty_y", {}).get(group, {}).pop(label, None)
                        state.get("beauty_z", {}).get(group, {}).pop(label, None)
                    if not remove and z_value is not None:
                        state.setdefault("beauty_z", {}).setdefault(group, {})[label] = z_value.strip()
                    if not remove: appearance.apply_makeup_exclusions(tags, group, label)
                    values = tags.get(group, [])
                    values = values if isinstance(values, list) else []
                    if remove:
                        values = [value for value in values if label and value != label]
                    elif appearance.BY_ID[group].get("single"):
                        values = [label]
                    else:
                        # A plate can define selective conflicts, or be fully exclusive by default.
                        for plate in appearance.BY_ID[group].get("segmented", []):
                            choices = [choice["label"] for choice in plate["choices"]] + plate.get("legacy_choices", [])
                            if label in choices:
                                conflicts = plate.get("conflicts", {}).get(label, []) if "conflicts" in plate else choices
                                values = [value for value in values if value not in conflicts]
                                break
                        if label not in values:
                            values = values + [label]
                    if group == "pubic_hair_amount" and not remove and label == "Shaved / hairless":
                        tags.pop("pubic_hair_shape", None)
                        tags.pop("pubic_hair_distribution", None)
                    if values:
                        tags[group] = values
                    else:
                        tags.pop(group, None)
                    if not tags:
                        state.pop("beauty_tags", None)
            self._save_unlocked()
            return self._get_summary_unlocked()

    @staticmethod
    def _group_beauty_edit(item, field, label, remove=False):
        """Apply the same independent, single-choice and segmented rules per person."""
        tags = item.setdefault('beauty_tags', {})
        if not remove: appearance.apply_makeup_exclusions(tags, field, label)
        spec = appearance.BY_ID[field]
        values = tags.get(field, [])
        values = list(values) if isinstance(values, list) else []
        if not remove and field in ('pubic_hair_shape', 'pubic_hair_distribution') and 'Shaved / hairless' in tags.get('pubic_hair_amount', []):
            detail = 'shape' if field == 'pubic_hair_shape' else 'distribution'
            raise ValueError(f'A {detail} cannot be assigned to a shaved / hairless model.')
        if remove:
            values = [value for value in values if label and value != label]
        elif spec.get('single'):
            values = [label]
        else:
            for plate in spec.get('segmented', []):
                choices = [choice['label'] for choice in plate['choices']] + plate.get('legacy_choices', [])
                if label in choices:
                    conflicts = plate.get('conflicts', {}).get(label, []) if 'conflicts' in plate else choices
                    values = [value for value in values if value not in conflicts]
                    break
            if label not in values: values.append(label)
        if field == 'pubic_hair_amount' and not remove and label == 'Shaved / hairless':
            tags.pop('pubic_hair_shape', None)
            tags.pop('pubic_hair_distribution', None)
        if values: tags[field] = values
        else: tags.pop(field, None)
        if not tags: item.pop('beauty_tags', None)

    @staticmethod
    def _validate_group_appearance_counts(data, capacity):
        counts = data.get('beauty_counts', {})
        for key, values in counts.items():
            spec = appearance.BY_ID[key]
            used = sum(values.values()) if spec.get('single') else max(values.values(), default=0)
            if used > capacity: raise ValueError('The assigned counts plus the man cannot exceed the group size. Reduce a count first.')
            for plate in spec.get('segmented', []):
                choices = [choice['label'] for choice in plate['choices']] + plate.get('legacy_choices', [])
                if 'conflicts' not in plate:
                    if sum(values.get(label, 0) for label in choices) > capacity:
                        raise ValueError('Conflicting choices cannot exceed the group size.')
                else:
                    for label, conflicts in plate['conflicts'].items():
                        for other in conflicts:
                            if label != other and values.get(label, 0) + values.get(other, 0) > capacity:
                                raise ValueError('Conflicting choices cannot exceed the group size.')
        no_makeup = counts.get('makeup_base', {}).get('No makeup', 0)
        for field in appearance.MAKEUP_GROUPS[1:]:
            if no_makeup + max(counts.get(field, {}).values(), default=0) > capacity:
                raise ValueError('No makeup and makeup details cannot describe the same model. Reduce a count first.')
        shaved = counts.get('pubic_hair_amount', {}).get('Shaved / hairless', 0)
        for field in ('pubic_hair_shape', 'pubic_hair_distribution'):
            if shaved + max(counts.get(field, {}).values(), default=0) > capacity:
                detail = 'shape' if field == 'pubic_hair_shape' else 'distribution'
                raise ValueError(f'A pubic hair {detail} cannot be assigned to a shaved / hairless model.')

    @staticmethod
    def _reserve_group_man(data, count, male):
        """Move universally counted labels onto a newly identified man."""
        for field, values in data.get('counts', {}).items():
            for label, amount in list(values.items()):
                if amount != count: continue
                values[label] = count - 1
                if field in ('skin_tone', 'skin_undertone'):
                    current = male.get(field, [])
                    selected = [current] if isinstance(current, str) else list(current) if isinstance(current, list) else []
                    if label not in selected: selected.append(label)
                    male[field] = selected if field == 'skin_undertone' or len(selected) > 1 else selected[0]
                else:
                    male[field] = label
        for field, values in data.get('beauty_counts', {}).items():
            for label, amount in list(values.items()):
                if amount != count: continue
                values[label] = count - 1
                Workspace._group_beauty_edit(male, field, label)

    def group_race_skin(self, image, operation, slot='', field='', label='', axis='', confirmed=False, amount=None, expected_count=None):
        if not isinstance(image, str) or operation not in ('set', 'remove', 'man', 'axis', 'clear', 'count', 'count_clear', 'man_label', 'man_remove', 'all_race', 'all_label', 'all_clear') or not isinstance(confirmed, bool):
            raise ValueError('Invalid group Race & Skin request')
        with self.lock:
            rec = self.data.get(image)
            if not rec or not rec['state'].get('group_mode'):
                raise ValueError('Select a group image')
            state = rec['state']
            if field == 'nipple_areola' and operation in ('set', 'count', 'man_label', 'all_label') and not (operation == 'count' and amount == 0) and label in appearance.PIERCING_SIDE_LABELS:
                if label not in piercing_labels_for_state(state):
                    raise ValueError('The piercing side does not match the camera/pose context. Set camera details or choose a matching side.')
            count = (state.get('group_macro') or {}).get('count')
            current = state.get('group_race_skin')
            if expected_count is not None and (not isinstance(current, dict) or current.get('count') != expected_count):
                raise ValueError('The saved group assignments changed. Try again.')
            removing = operation in ('remove', 'man_remove') or (operation == 'count' and amount == 0)
            if current and (not isinstance(current, dict) or current.get('count') != count) and operation != 'clear':
                if removing and isinstance(current, dict) and expected_count == current.get('count'):
                    count = current['count']
                else:
                    raise ValueError('The group count changed. Clear the saved group Race & Skin slots before reassigning them.')
            slots = appearance.group_race_slots(count)
            if not slots and operation != 'clear': raise ValueError('Choose the group model count first')
            pair = group.mixed_pair(state.get('group_macro') or {})
            data = copy.deepcopy(current) if isinstance(current, dict) else {'count': count, 'axis': pair['axis'] if pair else 'left_right', 'slots': {}}
            beauty_field = field in appearance.BY_ID and field not in appearance.RACE_SKIN_GROUPS
            if operation in ('all_label', 'all_clear'):
                if not beauty_field and field not in appearance.RACE_SKIN_GROUPS: raise ValueError('Invalid group label')
                if operation == 'all_label' and label not in appearance.BY_ID[field]['options']: raise ValueError('Unknown group label')
                remove = operation == 'all_clear'
                if count <= 3:
                    for name in slots:
                        item = data['slots'].setdefault(name, {})
                        if beauty_field:
                            self._group_beauty_edit(item, field, label, remove)
                        else:
                            if field == 'skin_tone' and not remove and label in appearance.SKIN_TONE_RESTRICTIONS.get(item.get('race'), ()):
                                raise ValueError('This skin tone is filtered for one or more model races. Existing tags are not changed.')
                            values = item.get(field, [])
                            values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
                            if remove: item.pop(field, None)
                            else:
                                if label not in values: values.append(label)
                                item[field] = values if field == 'skin_undertone' or len(values) > 1 else values[0]
                        if not item: data['slots'].pop(name, None)
                else:
                    male = data.get('man_labels') or {}
                    if field == 'skin_tone' and not remove and label in appearance.SKIN_TONE_RESTRICTIONS.get(male.get('race'), ()):
                        raise ValueError('This skin tone is filtered for the man. Existing tags are not changed.')
                    if beauty_field and field in ('pubic_hair_shape', 'pubic_hair_distribution') and not remove and data.get('beauty_counts', {}).get('pubic_hair_amount', {}).get('Shaved / hairless', 0):
                        detail = 'shape' if field == 'pubic_hair_shape' else 'distribution'
                        raise ValueError(f'A {detail} cannot be assigned to a shaved / hairless model.')
                    if male:
                        if beauty_field: self._group_beauty_edit(male, field, label, remove)
                        else:
                            values = male.get(field, [])
                            values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
                            if remove: male.pop(field, None)
                            else:
                                if label not in values: values.append(label)
                                male[field] = values if field == 'skin_undertone' or len(values) > 1 else values[0]
                    key = 'beauty_counts' if beauty_field else 'counts'
                    counts = data.setdefault(key, {})
                    if not remove and field in appearance.MAKEUP_GROUPS:
                        if field == 'makeup_base' and label == 'No makeup':
                            for other in appearance.MAKEUP_GROUPS[1:]: counts.pop(other, None)
                        else:
                            base = counts.get('makeup_base', {})
                            base.pop('No makeup', None)
                            if not base: counts.pop('makeup_base', None)
                    if remove: counts.pop(field, None)
                    else:
                        spec = appearance.BY_ID[field]
                        values = counts.setdefault(field, {})
                        if spec.get('single'): values.clear()
                        for plate in spec.get('segmented', []):
                            choices = [choice['label'] for choice in plate['choices']] + plate.get('legacy_choices', [])
                            if label in choices:
                                conflicts = plate.get('conflicts', {}).get(label, []) if 'conflicts' in plate else choices
                                for value in conflicts: values.pop(value, None)
                                break
                        n = count - bool(male)
                        if n: values[label] = n
                        else: values.pop(label, None)
                        if beauty_field and field == 'pubic_hair_amount' and label == 'Shaved / hairless':
                            counts.pop('pubic_hair_shape', None); counts.pop('pubic_hair_distribution', None)
                        if not values: counts.pop(field, None)
                    if not counts: data.pop(key, None)
                    if 'man_labels' in data and not data['man_labels']: data.pop('man_labels', None)
            elif operation == 'count_clear':
                if count < 4 or (field != 'race' and field not in appearance.BY_ID): raise ValueError('Invalid group count field')
                key = 'beauty_counts' if beauty_field else 'counts'
                if isinstance(data.get(key), dict):
                    data[key].pop(field, None)
                    if not data[key]: data.pop(key, None)
            elif operation in ('set', 'remove', 'count', 'man_label', 'man_remove') and beauty_field:
                spec = appearance.BY_ID[field]
                if label and label not in spec['options']: raise ValueError('Unknown appearance label')
                if operation in ('set', 'count', 'man_label') and not label: raise ValueError('Choose a label')
                if operation in ('set', 'remove'):
                    if count > 3 or slot not in slots: raise ValueError('Invalid group slot')
                    item = data['slots'].setdefault(slot, {})
                    self._group_beauty_edit(item, field, label, operation == 'remove')
                    if not item: data['slots'].pop(slot, None)
                elif operation in ('man_label', 'man_remove'):
                    if count < 4: raise ValueError('Invalid man slot')
                    male = data.setdefault('man_labels', {})
                    # A previously all-model race count must continue to include this man.
                    if operation == 'man_label' and not male:
                        self._reserve_group_man(data, count, male)
                    self._group_beauty_edit(male, field, label, operation == 'man_remove')
                else:
                    if count < 4 or not isinstance(amount, int) or isinstance(amount, bool) or not 0 <= amount <= count:
                        raise ValueError('Choose a valid label and number of models')
                    values = data.setdefault('beauty_counts', {}).setdefault(field, {})
                    if amount: values[label] = amount
                    else: values.pop(label, None)
                    if not values: data['beauty_counts'].pop(field, None)
                    if not data['beauty_counts']: data.pop('beauty_counts', None)
                capacity = count - bool(data.get('man_labels'))
                if not removing: self._validate_group_appearance_counts(data, capacity)
                if not removing and any((max(values.values(), default=0) if key in ('skin_tone', 'skin_undertone') else sum(values.values())) > capacity
                       for key, values in data.get('counts', {}).items()):
                    raise ValueError('The assigned counts plus the man cannot exceed the group size. Reduce a count first.')
            elif operation == 'all_race':
                if label not in appearance.RACES: raise ValueError('Unknown race choice')
                if count <= 3:
                    for name in slots:
                        data['slots'].setdefault(name, {})['race'] = label
                else:
                    # Counts exclude a separately identified man, but skin counts
                    # and his existing skin tone are independent and untouched.
                    male = data.get('man_labels') or {}
                    data.setdefault('counts', {})['race'] = {label: count - bool(male)}
                    if male: male['race'] = label
            elif operation in ('count', 'man_label', 'man_remove'):
                if count < 4 or field not in ('race', 'skin_tone', 'skin_undertone'): raise ValueError('Invalid group count assignment')
                options = appearance.RACES if field == 'race' else appearance.BY_ID[field]['options']
                if operation == 'count':
                    if label not in options or not isinstance(amount, int) or isinstance(amount, bool) or not 0 <= amount <= count:
                        raise ValueError('Choose a valid label and number of models')
                    values = data.setdefault('counts', {}).setdefault(field, {})
                    if amount: values[label] = amount
                    else: values.pop(label, None)
                else:
                    if label and label not in options: raise ValueError('Unknown Race & Skin label')
                    male = data.setdefault('man_labels', {})
                    if operation == 'man_label' and label and not male:
                        self._reserve_group_man(data, count, male)
                    if operation == 'man_label' and field == 'skin_tone' and label in appearance.SKIN_TONE_RESTRICTIONS.get(male.get('race'), ()):
                        raise ValueError('This skin tone is filtered for this race. Existing tags are not changed.')
                    if field in ('skin_tone', 'skin_undertone'):
                        values = male.get(field, [])
                        values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
                        if operation == 'man_remove':
                            values = [value for value in values if label and value != label]
                        elif label and label not in values:
                            values.append(label)
                        elif not label:
                            values = []
                        if values: male[field] = values if field == 'skin_undertone' or len(values) > 1 else values[0]
                        else: male.pop(field, None)
                    elif operation == 'man_remove':
                        if not label or male.get(field) == label: male.pop(field, None)
                    elif label: male[field] = label
                    else: male.pop(field, None)
                capacity = count - (1 if data.get('man_labels') else 0)
                if not removing and any((max(values.values(), default=0) if key in ('skin_tone', 'skin_undertone') else sum(values.values())) > capacity
                       for key, values in data.get('counts', {}).items()):
                    raise ValueError('The assigned counts plus the man cannot exceed the group size. Reduce a count first.')
                if not removing: self._validate_group_appearance_counts(data, capacity)
            elif operation in ('set', 'remove'):
                if count > 3 or slot not in slots or field not in ('race', 'skin_tone', 'skin_undertone'): raise ValueError('Invalid group slot or label')
                options = appearance.RACES if field == 'race' else appearance.BY_ID[field]['options']
                if operation == 'set' and label not in options: raise ValueError('Unknown Race & Skin label')
                item = data['slots'].setdefault(slot, {})
                if operation == 'set':
                    if field == 'skin_tone' and label in appearance.SKIN_TONE_RESTRICTIONS.get(item.get('race'), ()):
                        raise ValueError('This skin tone is filtered for this race. Existing tags are not changed.')
                    if field in ('skin_tone', 'skin_undertone'):
                        values = item.get(field, [])
                        values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
                        if label not in values: values.append(label)
                        item[field] = values if field == 'skin_undertone' or len(values) > 1 else values[0]
                    else:
                        item[field] = label
                else:
                    if field in ('skin_tone', 'skin_undertone'):
                        values = item.get(field, [])
                        values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
                        values = [value for value in values if label and value != label]
                        if values: item[field] = values if field == 'skin_undertone' or len(values) > 1 else values[0]
                        else: item.pop(field, None)
                    elif not label or item.get(field) == label: item.pop(field, None)
                    if not item: data['slots'].pop(slot, None)
            elif operation == 'man':
                if count > 3 or slot and slot not in slots: raise ValueError('Invalid man slot')
                data['man'] = slot
            elif operation == 'axis':
                if count > 3 or axis not in appearance.GROUP_RACE_AXES: raise ValueError('Invalid group orientation')
                if data['axis'] != axis and (data['slots'] or data.get('man')) and not confirmed:
                    raise ValueError('Confirm how the existing slots correspond to the new orientation')
                if data['axis'] != axis and data['slots'] and 'man' not in data:
                    male = group.male_positions(state.get('group_macro') or {})
                    positions = appearance.GROUP_RACE_AXES[data['axis']]
                    positions = (positions[0], positions[-1]) if count == 2 else positions
                    if male['axis'] == data['axis'] and len(male['positions']) == 1 and male['positions'][0] in positions:
                        data['man'] = slots[positions.index(male['positions'][0])]
                data['axis'] = axis
            elif operation == 'clear':
                data = None
            clear_legacy_race = operation == 'all_race' and 'subject_race' in state
            if data != current or clear_legacy_race:
                history = list(self.history); self._push_history_unlocked()
                try:
                    if data is None: state.pop('group_race_skin', None)
                    else: state['group_race_skin'] = data
                    if clear_legacy_race: state.pop('subject_race', None)
                    self._save_unlocked()
                except Exception:
                    self.data = self.history[-1]; self.history = history; raise
            return self._get_summary_unlocked()

    def reset_subject_labels(self, tab: str, images: list[str]) -> dict:
        if tab not in ("race", "beauty") or not isinstance(images, list):
            raise ValueError("Invalid subject reset")
        with self.lock:
            targets = [self.data[i] for i in dict.fromkeys(images) if isinstance(i, str) and i in self.data]
            if targets:
                self._push_history_unlocked()
                for rec in targets:
                    state = rec["state"]
                    if tab == "race":
                        state.pop("subject_race", None)
                    data = state.get('group_race_skin')
                    if isinstance(data, dict):
                        if tab == 'race':
                            for item in list((data.get('slots') or {}).values()) + [data.get('man_labels')]:
                                if isinstance(item, dict):
                                    for key in ('race', 'skin_tone', 'skin_undertone'): item.pop(key, None)
                            data.pop('counts', None)
                        else:
                            for item in list((data.get('slots') or {}).values()) + [data.get('man_labels')]:
                                if isinstance(item, dict): item.pop('beauty_tags', None)
                            data.pop('beauty_counts', None)
                        data['slots'] = {key: item for key, item in (data.get('slots') or {}).items() if item}
                        if not data.get('man_labels'): data.pop('man_labels', None)
                        if not data['slots'] and not data.get('man_labels') and not data.get('counts') and not data.get('beauty_counts'):
                            state.pop('group_race_skin', None)
                    tags = state.get("beauty_tags")
                    if isinstance(tags, dict):
                        for key in list(tags):
                            if (key in appearance.RACE_SKIN_GROUPS) == (tab == "race"):
                                tags.pop(key, None)
                        if not tags:
                            state.pop("beauty_tags", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def route_group(self, images: list[str], enabled: bool) -> dict:
        if not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images) or not isinstance(enabled, bool):
            raise ValueError("Select images to move")
        with self.lock:
            if any(i not in self.data for i in images):
                raise ValueError("Image not found")
            targets = [self.data[i] for i in dict.fromkeys(images)]
            if any(bool(r["state"].get("group_mode")) != enabled for r in targets):
                self._push_history_unlocked()
                for rec in targets:
                    if enabled:
                        rec["state"]["group_mode"] = True
                        rec["state"].pop("sitting_quarantined", None)
                    else:
                        rec["state"].pop("group_mode", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def save_group(self, image: str, details: dict) -> dict:
        data = group.validate(details)
        with self.lock:
            rec = self.data.get(image)
            if not rec or not rec["state"].get("group_mode"):
                raise ValueError("Select a group image")
            if rec["state"].get("group_caption") != data:
                self._push_history_unlocked()
                rec["state"]["group_caption"] = data
                self._save_unlocked()
            return self._get_summary_unlocked()

    def reset_group(self, images: list[str]) -> dict:
        if not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images):
            raise ValueError("Select group images")
        with self.lock:
            if any(i not in self.data or not self.data[i]["state"].get("group_mode") for i in images):
                raise ValueError("Select group images")
            targets = [self.data[i] for i in dict.fromkeys(images)]
            if any(any(k in r["state"] for k in ("group_caption", "group_macro", "group_step")) for r in targets):
                self._push_history_unlocked()
                for r in targets:
                    r["state"].pop("group_caption", None)
                    r["state"].pop("group_macro", None)
                    r["state"].pop("group_step", None)
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_group_male_positions(self, images, stage, operation, axis='', position='', allow_reaxis=False):
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or stage not in group.STEPS or operation not in ('add', 'remove', 'clear')
                or not isinstance(axis, str) or not isinstance(position, str) or not isinstance(allow_reaxis, bool)):
            raise ValueError('Invalid male position assignment')
        if operation == 'add' and (axis not in group.MALE_POSITION_AXES or position not in group.MALE_POSITION_AXES[axis]):
            raise ValueError('Choose a camera-relative male position')
        if operation == 'remove' and position not in group.MALE_POSITION_SENTENCES:
            raise ValueError('Choose a valid male position')
        with self.lock:
            if any(i not in self.data or not self.data[i]['state'].get('group_mode') for i in images):
                raise ValueError('Select Group images')
            targets = [self.data[i] for i in dict.fromkeys(images)]
            updates = []
            for rec in targets:
                state = rec['state']; macro = copy.deepcopy(state.get('group_macro'))
                if group.step(state) != stage or not isinstance(macro, dict):
                    raise ValueError('Select Group images at the same step and choose a model count first')
                count = macro.get('count')
                if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 4:
                    raise ValueError('Male position selection is available for groups of 2–4 models')
                saved = group.male_positions(macro)
                positions = saved['positions']; old_axis = saved['axis']
                if operation == 'add':
                    if old_axis and old_axis != axis and position != 'middle' and any(p != 'middle' for p in positions):
                        if not allow_reaxis:
                            raise ValueError('Changing the position axis will clear other male positions; confirm first')
                        positions = [p for p in positions if p == 'middle']
                    if position not in positions:
                        if len(positions) >= count:
                            raise ValueError('Male positions cannot exceed the model count')
                        positions.append(position)
                    # Middle is shared; adding it never silently changes the existing axis.
                    current_axis = old_axis if position == 'middle' and old_axis else axis
                    if position != 'middle': current_axis = axis
                    macro['male_positions'] = {'axis': current_axis, 'positions': positions}
                else:
                    positions = [p for p in positions if p != position] if operation == 'remove' else []
                    if positions:
                        macro['male_positions'] = {'axis': old_axis, 'positions': positions}
                    else:
                        macro.pop('male_positions', None)
                if macro.get('formation') == 'surrounded_man' and len(group.male_positions(macro)['positions']) > 1:
                    raise ValueError('A man surrounded by women conflicts with multiple saved male positions. Change the formation first.')
                if macro.get('mixed_pair') and (not group.mixed_pair(macro) or macro.get('male_positions') != state['group_macro'].get('male_positions')): macro.pop('mixed_pair', None)
                updates.append(macro)
            if any(rec['state']['group_macro'] != macro for rec, macro in zip(targets, updates)):
                self._push_history_unlocked()
                for rec, macro in zip(targets, updates): rec['state']['group_macro'] = macro
                self._save_unlocked()
            return self._get_summary_unlocked()

    def set_group_action_detail_tags(self, images, stage, option_id='', operation='add', detail_physical=None, performers=None, number_mode=None, variant_choices=None, inspect_variants=False):
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or stage not in ('action_detail', 'done') or operation not in ('add', 'remove', 'clear')
                or not isinstance(option_id, str) or number_mode not in (None, 'one', 'two') or not isinstance(inspect_variants, bool) or (detail_physical is not None and not isinstance(detail_physical, bool))):
            raise ValueError('Invalid group action assignment')
        with self.lock:
            if any(i not in self.data or not self.data[i]['state'].get('group_mode') for i in images):
                raise ValueError('Select Group images')
            targets = [self.data[i] for i in dict.fromkeys(images)]
            if any(group.step(rec['state']) != stage or not isinstance(rec['state'].get('group_macro'), dict) for rec in targets):
                raise ValueError('Select Group images at the same action step')
            library = GROUP_MODULE_SETTINGS.get() if operation == 'add' else {}
            custom_library = library.get('action_detail', [])
            if operation == 'add' and option_id in library.get('deleted_action_details', []):
                raise ValueError('This action plate was deleted')
            updates = []
            variant_entries = []
            for rec in targets:
                macro = copy.deepcopy(rec['state']['group_macro']); count = macro.get('count')
                entries = copy.deepcopy(group.action_detail_entries(macro))
                if operation == 'add':
                    opt = group.option_for('action_detail', count, option_id)
                    custom = None
                    if not opt:
                        custom = next((m for m in custom_library if m['id'] == option_id and group.custom_count_fits(m, count) and group.custom_context_fits(m, macro)), None)
                        opt = custom
                    if not opt or (not opt.get('caption') and not group.custom_pose_module_label(opt)) or opt.get('variant_only') or (opt.get('contexts') and not group.custom_context_fits(opt, macro)):
                        raise ValueError('That detail is not available for every selected model count; choose a variation if required')
                    if opt.get('exclusive_variants'):
                        siblings = {o['id'] for o in group.MACRO_OPTIONS['action_detail']
                                    if o.get('exclusive_variants') and o.get('parent_id') == opt.get('parent_id')}
                        entries = [e for e in entries if e['id'] not in siblings or e['id'] == option_id]
                    existing = next((e for e in entries if e['id'] == option_id), None)
                    if number_mode and not ((existing or {}).get('number_forms') or opt.get('number_forms')):
                        raise ValueError('This action has no singular/plural mode')
                    if existing:
                        # Reapplying a plate asks again from its original per-image
                        # template, without replacing it with later library edits.
                        for field, text in existing.get('_slash_templates', {}).items():
                            if field in _SLASH_FIELDS and isinstance(text, str): existing[field] = text
                        if existing.get('model_specific'):
                            existing['performers'] = group.validate_action_performers(performers, count)
                        if number_mode:
                            if not existing.get('number_forms'):
                                existing['number_forms'] = copy.deepcopy(opt['number_forms'])
                            form = existing['number_forms'][number_mode]
                            existing.update({k: form[k] for k in ('label', 'caption', 'singular', 'plural') if k in form})
                            existing['number_mode'] = number_mode
                        if existing.get('pose_text_from_caption'): existing['pose_text'] = existing['caption']
                    else:
                        entry = {'id': opt['id'], 'label': opt['label'], 'caption': opt['caption'],
                                 'counts': copy.deepcopy(opt.get('counts', [])),
                                 'pair_only': bool(opt.get('pair_only')),
                                 'physical': (detail_physical if custom else opt.get('physical', True))}
                        if custom: entry['pose_module_name'] = opt['label']
                        if opt.get('pose_text'):
                            entry['pose_text'] = opt['pose_text']
                            if opt.get('pose_text_from_caption'): entry['pose_text_from_caption'] = True
                            if opt.get('pose_text_from_label'): entry['pose_text_from_label'] = True
                        if opt.get('pose_module'):
                            entry['pose_module'] = True
                            if opt.get('pose_only'): entry['pose_only'] = True
                        if opt.get('model_specific'):
                            entry.update(model_specific=True, singular=opt['singular'], plural=opt['plural'],
                                         performers=group.validate_action_performers(performers, count))
                        if opt.get('number_forms') and number_mode:
                            entry['number_forms'] = copy.deepcopy(opt['number_forms'])
                            entry['number_mode'] = number_mode
                            entry.update({k: opt['number_forms'][number_mode][k] for k in ('label', 'caption', 'singular', 'plural') if k in opt['number_forms'][number_mode]})
                            if entry.get('pose_text_from_caption'): entry['pose_text'] = entry['caption']
                        entries.append(entry)
                    selected_entry = existing or entry
                    if custom: variant_entries.append(selected_entry)
                elif operation == 'remove': entries = [e for e in entries if e['id'] != option_id]
                else: entries = []
                updates.append((macro, entries))
            variant_result = _resolve_interaction_variants(variant_entries, variant_choices, inspect_variants)
            if inspect_variants: return variant_result
            if any(group.action_detail_entries(rec['state']['group_macro']) != entries for rec, (_, entries) in zip(targets, updates)):
                self._push_history_unlocked()
                for rec, (macro, entries) in zip(targets, updates):
                    macro['action_details'] = entries
                    for field in ('action_detail', 'action_detail_custom', 'action_detail_physical'):
                        macro.pop(field, None)
                    rec['state']['group_macro'] = macro
                self._save_unlocked()
            return self._get_summary_unlocked()

    def group_batch(self, images: list[str], stage: str, operation: str, value=None,
                    scope: str = "", index=None, key: str = "", allow_truncate=False, show_all=False, detail_physical=None, detail_classifications=None, simple_caption=False, variant_choices=None, inspect_variants=False) -> dict:
        if (not isinstance(images, list) or not images or any(not isinstance(i, str) for i in images)
                or stage not in group.STEPS or operation not in ("count", "choose", "configure", "reopen", "restore_legacy", "continue")
                or (operation == "configure" and (stage != "formation" or scope not in ("formation", "cohesion")))
                or not isinstance(allow_truncate, bool) or not isinstance(show_all, bool) or not isinstance(simple_caption, bool) or not isinstance(inspect_variants, bool)
                or (detail_physical is not None and not isinstance(detail_physical, bool))
                or (detail_classifications is not None and (not isinstance(detail_classifications, dict) or any(not isinstance(k, str) or not isinstance(v, bool) for k, v in detail_classifications.items())))):
            raise ValueError("Invalid group batch")
        with self.lock:
            if any(i not in self.data or not self.data[i]["state"].get("group_mode") for i in images):
                raise ValueError("Select group images")
            targets = [self.data[i] for i in dict.fromkeys(images)]
            if any(group.step(r["state"]) != stage and not (stage == "formation" and group.step(r["state"]) == "cohesion") for r in targets):
                raise ValueError("Selected images must be at the same Group step")
            # Validate the whole selection against one library snapshot before changing any image.
            choice_stage = scope if operation == 'configure' else stage
            library = (GROUP_MODULE_SETTINGS.get()
                       if operation in ('choose', 'configure') and choice_stage in GROUP_MODULE_SETTINGS.STAGES else {})
            custom_library = library.get(choice_stage, [])
            if choice_stage == 'action_detail' and value in library.get('deleted_action_details', []):
                raise ValueError('This action plate was deleted')
            updates = []
            variant_entries = []
            for rec in targets:
                state = rec["state"]
                macro = copy.deepcopy(state.get("group_macro"))
                if operation == "count":
                    if stage != "count" or not isinstance(value, int) or isinstance(value, bool) or not 2 <= value <= 12:
                        raise ValueError("Choose between 2 and 12 models at the count step")
                    macro = macro or {}
                    if simple_caption and not macro:
                        macro['caption_style'] = 'pose_only_v1'
                    invalid = [field for field in group.MACRO_OPTIONS
                               if not group.saved_macro_choice_valid(macro, field, value)]
                    invalid_details = [e for e in group.action_detail_entries(macro) if not group.action_detail_count_fits(e, value)]
                    if invalid_details and 'action_detail' not in invalid: invalid.append('action_details')
                    males = group.male_positions(macro)['positions']
                    if males and (value > 4 or len(males) > value): invalid.append('male_positions')
                    if macro.get('mixed_pair') and value != 2: invalid.append('mixed_pair')
                    if macro.get('structure') and not group.option_for('formation', value, macro['structure']):
                        invalid.append('structure')
                    if invalid and not allow_truncate:
                        raise ValueError("Saved choices do not fit this count; confirm to clear them")
                    for field in invalid:
                        if field == 'action_details':
                            macro['action_details'] = [e for e in group.action_detail_entries(macro) if group.action_detail_count_fits(e, value)]
                            continue
                        macro.pop(field, None)
                        macro.pop(field + '_custom', None)
                        if field == 'action_detail': macro.pop('action_detail_physical', None)
                    macro["count"] = value
                    updates.append((macro, group.next_step("count", macro)))
                elif operation == "choose" and stage == 'male_position':
                    if not macro or not isinstance(macro.get('count'), int) or isinstance(macro.get('count'), bool) or not 2 <= macro['count'] <= 4:
                        raise ValueError('Male position selection is available for groups of 2–4 models')
                    saved = group.male_positions(macro)['positions']
                    if len(saved) > 1 and value != 'keep' and not allow_truncate:
                        raise ValueError('Multiple male positions are saved; confirm replacing them')
                    if value == 'keep':
                        pass
                    elif value == 'none':
                        macro.pop('male_positions', None); macro.pop('mixed_pair', None)
                    elif isinstance(value, str) and (value in group.MALE_POSITION_SENTENCES or value.startswith('mixed_')):
                        is_pair = value.startswith('mixed_')
                        position = value.removeprefix('mixed_') if is_pair else value
                        if position not in group.MALE_POSITION_SENTENCES or (is_pair and (macro['count'] != 2 or position == 'middle')):
                            raise ValueError('A male–female pair needs two models and a valid position for each')
                        axis = {'left': 'left_right', 'right': 'left_right', 'middle': 'left_right',
                                'upper': 'upper_lower', 'lower': 'upper_lower', 'front': 'front_back', 'back': 'front_back'}[position]
                        macro['male_positions'] = {'axis': axis, 'positions': [position]}
                        if is_pair: macro['mixed_pair'] = True
                        else: macro.pop('mixed_pair', None)
                    else:
                        raise ValueError('Choose No or a valid camera-relative male position')
                    updates.append((macro, 'root'))
                elif operation in ("choose", "configure"):
                    if choice_stage not in group.MACRO_OPTIONS or not macro:
                        raise ValueError("Choose the model count first")
                    option = group.option_for(choice_stage, macro.get("count"), value)
                    if choice_stage == 'formation' and value == 'clear_structure':
                        option = {'id': value}
                    custom = None
                    if option is None and choice_stage in GROUP_MODULE_SETTINGS.STAGES:
                        custom = next((m for m in custom_library
                                       if m['id'] == value and group.custom_count_fits(m, macro.get('count'))
                                       and (choice_stage != 'action_detail' or group.action_detail_count_fits(m, macro.get('count')))
                                       and (choice_stage == 'macro_interaction' or group.custom_context_fits(m, macro))), None)
                        option = custom
                    if choice_stage == 'formation' and value == 'surrounded_man' and len(group.male_positions(macro)['positions']) > 1:
                        raise ValueError('A man surrounded by women conflicts with multiple saved male positions. Clear the extra male positions first.')
                    if choice_stage == 'action_detail' and option and option.get('contexts') and not group.custom_context_fits(option, macro):
                        raise ValueError('That choice is not available for this posture')
                    if choice_stage == 'action_detail' and option and option.get('variant_only'):
                        raise ValueError('Choose a specific action variation')
                    if option is None or (custom is None and not show_all and not (group.configuration_option_fits(choice_stage, option, macro) if operation == 'configure' else group.option_fits(choice_stage, option, macro))):
                        raise ValueError("That choice is not available for every selected context and model count")
                    if (operation == 'configure' and option.get('relative') and option.get('requires_formations')
                            and (macro.get('structure') or macro.get('formation')) not in option['requires_formations']):
                        raise ValueError('That relative-facing choice requires a compatible structural configuration')
                    if operation == 'configure':
                        previous = macro
                        macro = group.configuration_base(macro, choice_stage, option)
                        existing = [field for field in ('formation', 'structure', 'cohesion')
                                    if previous.get(field) and previous.get(field) != 'unspecified']
                        removed = [field for field in existing if field not in macro]
                        if len(existing) > 1 and removed and not allow_truncate:
                            raise ValueError('Replacing this combined configuration clears saved choices; confirm first')
                    invalid = group.choice_invalidations(choice_stage, value, macro)
                    if invalid and not allow_truncate:
                        raise ValueError("The new choice conflicts with saved details; confirm clearing them")
                    for field in invalid:
                        macro.pop(field, None)
                        macro.pop(field + '_custom', None)
                    if choice_stage == 'formation' and value == 'clear_structure':
                        macro.pop('structure', None)
                    elif choice_stage == 'formation' and option.get('pose_text'):
                        macro['structure'] = option['id']
                    else:
                        macro[choice_stage] = option['id']
                    if choice_stage == 'macro_interaction' and value == 'no_contact' and group.custom_snapshot(macro, 'action_detail') and not isinstance(macro.get('action_detail_physical'), bool):
                        legacy = group.custom_snapshot(macro, 'action_detail')
                        legacy_key = group.action_detail_classification_key(legacy)
                        if legacy_key in (detail_classifications or {}): macro['action_detail_physical'] = detail_classifications[legacy_key]
                    if choice_stage == 'macro_interaction' and value == 'no_contact' and isinstance(macro.get('action_details'), list):
                        for detail in macro['action_details']:
                            key = group.action_detail_classification_key(detail)
                            if detail.get('physical') is None and key in (detail_classifications or {}):
                                detail['physical'] = detail_classifications[key]
                    if choice_stage == 'action_detail':
                        macro.pop('action_details', None)
                        if custom is not None and detail_physical is not None:
                            macro['action_detail_physical'] = detail_physical
                        else:
                            macro.pop('action_detail_physical', None)
                    elif choice_stage == 'macro_interaction' and value == 'no_contact' and detail_physical is not None and group.custom_snapshot(macro, 'action_detail') and not isinstance(macro.get('action_detail_physical'), bool):
                        macro['action_detail_physical'] = detail_physical
                    if custom is not None:
                        macro[choice_stage + '_custom'] = copy.deepcopy(custom)
                        if choice_stage in ('macro_interaction', 'action_detail'):
                            variant_entries.append(macro[choice_stage + '_custom'])
                    else:
                        macro.pop(choice_stage + '_custom', None)
                    updates.append((macro, 'action_detail' if operation == 'configure' else group.next_step(choice_stage, macro)))
                elif operation == "continue":
                    if stage not in ('formation', 'action_detail') or not macro:
                        raise ValueError('Choose a valid Group step')
                    updates.append((macro, 'action_detail' if stage == 'formation' else 'done'))
                elif operation == "reopen":
                    if (value not in group.STEPS[:-1] or (value != "count" and not macro)
                            or (value == "male_position" and not 2 <= macro.get("count", 0) <= 4)):
                        raise ValueError("Choose a valid Group step; start with count for older group captions")
                    updates.append((macro, value))
                else:
                    if not state.get("group_caption", {}).get("subjects"):
                        raise ValueError("There is no previous individual group caption for every selected image")
                    updates.append((None, "done"))
            variant_result = _resolve_interaction_variants(variant_entries, variant_choices, inspect_variants)
            if inspect_variants: return variant_result
            if any(rec["state"].get("group_macro") != macro or group.step(rec["state"]) != next_step
                   for rec, (macro, next_step) in zip(targets, updates)):
                self._push_history_unlocked()
                for rec, (macro, next_step) in zip(targets, updates):
                    if macro is None:
                        rec["state"].pop("group_macro", None)
                    else:
                        rec["state"]["group_macro"] = macro
                    rec["state"]["group_step"] = next_step
                self._save_unlocked()
            return self._get_summary_unlocked()

    def preview_duplicate_names(self) -> dict:
        with self.lock:
            if not self.folder: raise ValueError('Load an image folder first.')
            preview = duplicate_names.plan(self.folder, self.images)
            return {key: preview[key] for key in ('groups', 'blocked', 'renames', 'token')}

    def rename_duplicate_names(self, token: str) -> dict:
        if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token):
            raise ValueError('Preview duplicate names before renaming.')
        with self.lock:
            if not self.folder: raise ValueError('Load an image folder first.')
            preview = duplicate_names.plan(self.folder, self.images)
            if preview['token'] != token:
                raise ValueError('The folder or learning database changed. Review the duplicate names again.')
            if not preview['renames']:
                raise ValueError('There are no safe duplicate names to repair.')
            before = copy.deepcopy(self.data)
            mapping = {item['old']: item['new'] for item in preview['renames']}
            after = duplicate_names._remap(before, mapping)
            def save_workspace():
                self.data = after
                self._save_unlocked()
            try:
                duplicate_names.execute(self.folder, preview, before, after, save_workspace)
            except Exception:
                self.data = before
                if (self.folder / duplicate_names.JOURNAL).exists():
                    # Stop subsequent operations until the journal can be
                    # recovered; never save an inconsistent in-memory mapping.
                    self.folder = None; self.images = []; self.data = {}; self.history.clear()
                raise
            self.images = sorted(mapping.get(name, name) for name in self.images)
            self.data = after
            # Undo still applies earlier edits to the same physical images,
            # but intentionally does not rename files back on disk.
            self.history = [duplicate_names._remap(snapshot, mapping) for snapshot in self.history]
            return {**self._get_summary_unlocked(), 'renamed': preview['renames'], 'blocked': preview['blocked']}

    def export_txt(self) -> dict:
        with self.lock:
            if not self.folder:
                raise ValueError("No folder loaded.")
            if any(
                not _is_sitting_quarantined(rec)
                and any(tab != "pose" or not rec["state"].get("group_mode") for tab in rec.get("reviews", {}))
                for rec in self.data.values()
            ):
                raise ValueError("Finish affected choice reviews or undo the edits before exporting; previews may still contain previous values.")
            # Caption sidecars use the image stem, so two formats with the
            # same name would otherwise overwrite each other's captions.
            # Check the whole batch before writing anything (including on
            # case-insensitive filesystems) and keep the established naming
            # convention used by the learning tools.
            captions = {}
            for img, rec in self.data.items():
                if _is_sitting_quarantined(rec):
                    continue
                caption_name = f"{Path(img).stem}.txt"
                captions.setdefault(caption_name.casefold(), []).append(img)
            conflicts = [images for images in captions.values() if len(images) > 1]
            if conflicts:
                examples = "; ".join(", ".join(images) for images in conflicts[:5])
                raise ValueError(f"Cannot export: images share a caption filename ({examples}). Rename the images so each has a unique name before its extension.")
            count = 0
            skipped_quarantined = 0
            for img, rec in self.data.items():
                if _is_sitting_quarantined(rec):
                    skipped_quarantined += 1
                    continue
                compiled = trees.compile_all_fields(_caption_state(rec))
                txt_path = self.folder / f"{Path(img).stem}.txt"
                txt_path.write_text(compiled["formatted_text"] + "\n", encoding="utf-8")
                count += 1
            return {"exported": count, "skipped_quarantined": skipped_quarantined, "folder": str(self.folder)}

    @staticmethod
    def _derived_record_summary_fields(rec: dict) -> dict:
        try:
            rec_sig = json.dumps(rec, sort_keys=True, ensure_ascii=False)
        except (TypeError, ValueError):
            rec_sig = None
        if rec_sig is not None:
            with _TAB_NODE_CACHE_LOCK:
                cached = _RECORD_SUMMARY_CACHE.get(rec_sig)
                if cached is not None:
                    _RECORD_SUMMARY_CACHE.move_to_end(rec_sig)
                    return copy.deepcopy(cached)
        prod_id, prod_lbl = production.filter_group(rec.get("production_node_id", production.HARDWARE), rec["state"])
        raw_step = group.step(rec["state"])
        arch_choice = _headstart_archetype_choice(rec)
        derived = {
            "production_node_id": rec.get("production_node_id", production.HARDWARE),
            "production_group_id": prod_id,
            "production_group_label": prod_lbl,
            "group_step": "formation" if raw_step == "cohesion" else raw_step,
            "group_count": group.macro_count(rec["state"]),
            "group_invalidations": group.all_choice_invalidations(rec["state"].get("group_macro")),
            "group_action_details": group.action_detail_entries(rec['state'].get('group_macro') or {}),
            "group_male_positions": group.male_positions(rec['state'].get('group_macro') or {}),
            "pose_actions": _pose_action_display(rec),
            "side_sway_lock_removable": _headstart_side_sway_lock_removable(rec),
            "lexical_triggers": _lexical_triggers_for_record(rec),
            "pose_archetype_choice": (arch_choice or (None, {}))[1].get('label', ''),
            "pose_archetype_lock": bool(arch_choice and _headstart_archetype_lock(rec, arch_choice[1])),
            "review_pending": [tab for tab in rec.get("reviews", {}) if tab != "pose" or not rec["state"].get("group_mode")],
            "piercing_sides": list(trees.get_leg_pair_labels(rec["state"])) if rec["state"].get("camera_azimuth") else [],
        }
        if rec_sig is not None:
            with _TAB_NODE_CACHE_LOCK:
                _RECORD_SUMMARY_CACHE[rec_sig] = copy.deepcopy(derived)
                _RECORD_SUMMARY_CACHE.move_to_end(rec_sig)
                while len(_RECORD_SUMMARY_CACHE) > _RECORD_SUMMARY_CACHE_MAX:
                    _RECORD_SUMMARY_CACHE.popitem(last=False)
        return derived

    def _get_summary_unlocked(self) -> dict:
        cam_ByNode: dict[str, list[tuple[str, dict]]] = {}
        pose_ByNode: dict[str, list[tuple[str, dict]]] = {}
        for img in self.images:
            rec = self.data[img]
            cam_ByNode.setdefault(rec["camera_node_id"], []).append((img, rec["state"]))
            if not rec["state"].get("group_mode"):
                pose_ByNode.setdefault(rec["pose_node_id"], []).append((img, rec["state"]))

        cam_groups: dict[str, tuple[str, str]] = {}
        for nid, entries in cam_ByNode.items():
            cam_groups.update(_compute_node_filter_groups(nid, "camera", entries))

        pose_groups: dict[str, tuple[str, str]] = {}
        for nid, entries in pose_ByNode.items():
            pose_groups.update(_compute_node_filter_groups(nid, "pose", entries))

        items = {}
        for img in self.images:
            rec = self.data[img]
            cg_id, cg_lbl = cam_groups.get(img, ("all", "All"))
            pg_id, pg_lbl = pose_groups.get(img, ("all", "All"))
            derived = self._derived_record_summary_fields(rec)
            items[img] = {
                "camera_node_id": rec["camera_node_id"],
                "pose_node_id": rec["pose_node_id"],
                **derived,
                "camera_group_id": cg_id,
                "camera_group_label": cg_lbl,
                "pose_group_id": pg_id,
                "pose_group_label": pg_lbl,
                "identity_ids": list(rec.get('identity_ids', [])),
                "state": rec["state"],
            }
        custom_modules = GROUP_MODULE_SETTINGS.get()
        return {
            "folder": str(self.folder) if self.folder else "",
            "images": self.images,
            "items": items,
            "identity_status": {**identity.REGISTRY.dataset_status(self.folder, self.images),
                                "review": len(identity.REGISTRY.burst_reviews(self.folder, self.images))} if self.folder else {"recurring": 0, "identities": 0},
            "can_undo": len(self.history) > 0,
            "group_simple_interaction_captions": group.SIMPLE_INTERACTION_CAPTIONS,
            "group_macro_options": {stage: {str(n): group.macro_options(stage, n) for n in range(2, 13)}
                                    for stage in group.MACRO_OPTIONS},
            "group_pair_action_suggestions": group.PAIR_ACTION_SUGGESTIONS,
            "group_pair_posture_conflicts": group.PAIR_POSTURE_CONFLICTS,
            "group_custom_modules": custom_modules,
            "singleton_actions": _singleton_action_candidates(custom_modules),
            "camera_shot_modifiers": trees.CAMERA_SHOT_MODIFIERS,
            "group_custom_module_reference": group.custom_module_reference(),
            "appearance_schema": {"races": appearance.RACES, "groups": appearance.GROUPS,
                                  "tabs": appearance.TABS, "colors": appearance.GROUP_COLORS,
                                  "custom_wording": appearance.custom_wording(),
                                  "custom_labels": appearance.custom_display_labels(),
                                  "custom_y_choices": appearance.custom_y_choices(),
                                  "custom_z_choices": appearance.custom_z_choices(),
                                  "race_skin_groups": appearance.RACE_SKIN_GROUPS,
                                  "skin_tone_restrictions": appearance.SKIN_TONE_RESTRICTIONS},
        }

    def get_node_options(self, tab: str, node_id: str, sample: str, images: list[str], editing: bool = False) -> dict:
        """Return the preceding plate, once per distinct selected label."""
        with self.lock:
            is_seated_tier = tab == "pose" and bool(seated_leg_tiers.parse(node_id))
            key = "camera_node_id" if tab == "camera" else "pose_node_id"
            rec = self.data.get(sample, _default_image_record())
            if is_seated_tier and not editing and rec.get(key) != node_id:
                match = next((self.data[img] for img in dict.fromkeys(images)
                              if isinstance(img, str) and img in self.data and self.data[img].get(key) == node_id), None)
                if match is None:
                    match = next((r for r in self.data.values() if r.get(key) == node_id), None)
                if match is not None:
                    rec = match
            node = get_tab_node(tab, node_id, rec["state"])
            if _is_ranked_node(tab, node_id):
                node = _apply_archetype_frequency_order(node, node_id, self.archetype_frequencies)
            if tab == "pose" and node_id == "sitting_archetype" and not editing:
                # Added after ordering, so this exit plate always stays at the bottom.
                node["ui_buckets"] = [*node.get("ui_buckets", node.get("buckets", [])), *(dict(plate) for plate in _SITTING_EXIT_PLATES)]
            if tab == "camera" and node_id == "primary_framing":
                if self.framing_wording.enabled:
                    node = _cropped_framing_options(node)
                node = {**node, "cropped_wording": self.framing_wording.enabled}
            if not node_id.startswith(("leg_side__", limb_counts.COUNT_PREFIX)) and not is_seated_tier and node_id != "standing_split_bend":
                return node
            selected = [img for img in dict.fromkeys(images) if isinstance(img, str) and img in self.data]
            if not editing:
                selected = [img for img in selected if self.data[img].get(key) == node_id]
            if not selected and sample in self.data and (editing or self.data[sample].get(key) == node_id):
                selected = [sample]
            contexts = {}
            cache = {}
            control_signatures = set()
            for img in selected:
                state = self.data[img]["state"]
                state_key = json.dumps(state, sort_keys=True, ensure_ascii=False)
                if state_key not in cache:
                    side = _get_tab_node_readonly(tab, node_id, state)
                    tier_ids = [o["id"] for o in side.get("ui_buckets", side.get("buckets", []))] if is_seated_tier else None
                    cache[state_key] = (side.get("side_context", {}).get("selected_template"),
                                        json.dumps([side.get("independent_distal"), side.get("simple_distal"), side.get("split_bend_controls"), tier_ids], sort_keys=True))
                label, controls = cache[state_key]
                control_signatures.add(controls)
                if label is not None:
                    contexts.setdefault(label, []).append(img)
            node["side_contexts"] = [{"selected_template": label, "images": names}
                                     for label, names in contexts.items()]
            node["mixed_side_controls"] = len(control_signatures) > 1
            return node

    def get_summary(self) -> dict:
        with self.lock:
            return self._get_summary_unlocked()


WORKSPACE = Workspace(archetype_frequencies=ARCHETYPE_FREQUENCY_SETTINGS)
WORKSPACE.framing_wording = FramingWordingSettings(Path(__file__).resolve().parent / ".convention_framing_wording.json")
NAME_GENERATION_QUEUE = name_generator.NameGenerationQueue(identity.REGISTRY)
# A fresh identifier lets the browser distinguish the restarted server from
# the old one even if the listening port comes back immediately.
INSTANCE_ID = uuid.uuid4().hex
STARTUP_ERROR = ""
_REBOOT_FOLDER_ENV = "CAPTIONX_REBOOT_FOLDER"
_REBOOT_UPDATE_ENV = "CAPTIONX_REBOOT_UPDATE"
UPDATE_INFO = None  # Installed version and the outcome of the last reboot's update.


SUGGESTER = suggester_client.SuggesterClient()


class LearningProgress:
    """Thread-safe status for one active long-running learning operation."""
    def __init__(self):
        self.lock = threading.Lock()
        self.state = None

    def begin(self, progress_id, operation):
        with self.lock:
            if self.state and self.state['status'] == 'running':
                raise ValueError('A learning operation is already running. Wait for it to finish.')
            self.state = {'id': progress_id, 'status': 'running', 'percent': 0,
                          'stage': 'Checking captions in the loaded folder', 'operation': operation}

    def update(self, event):
        if not isinstance(event, dict): return
        percent, stage = event.get('percent'), event.get('stage')
        if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not isinstance(stage, str): return
        with self.lock:
            if self.state and self.state['status'] == 'running':
                self.state['percent'] = max(self.state['percent'], min(99, max(0, percent)))
                self.state['stage'] = stage[:300]

    def finish(self, error=None):
        with self.lock:
            if self.state:
                self.state['status'] = 'failed' if error else 'finished'
                self.state['stage'] = str(error) if error else 'Complete'
                if not error: self.state['percent'] = 100

    def snapshot(self, progress_id):
        with self.lock:
            if self.state and self.state['id'] == progress_id:
                return dict(self.state)
            return {'id': progress_id, 'status': 'pending', 'percent': 0, 'stage': 'Starting'}


LEARNING_PROGRESS = LearningProgress()


def run_learning_job(body, operation, action):
    progress_id = body.get('progress_id') or uuid.uuid4().hex
    if not isinstance(progress_id, str) or len(progress_id) > 100:
        raise ValueError('Invalid learning progress ID')
    LEARNING_PROGRESS.begin(progress_id, operation)
    try:
        result = action(LEARNING_PROGRESS.update)
    except Exception as exc:
        LEARNING_PROGRESS.finish(str(exc) or type(exc).__name__)
        raise
    LEARNING_PROGRESS.finish()
    return result

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>CaptionX — Batch Pose & Camera Sorter</title>
<style>
  :root {
    --bg: #111318;
    --panel: #181b22;
    --border: #262b36;
    --accent: #3b82f6;
    --accent-hover: #2563eb;
    --text: #e5e7eb;
    --muted: #9ca3af;
    --done: #10b981;
    --filter: #8b5cf6;
    --thumb: 190px;
  }
  * { box-sizing: border-box; user-select: none; }
  body {
    margin: 0; font-family: system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--text);
    display: flex; flex-direction: column; height: 100vh; overflow: hidden;
  }
  header {
    display: flex; align-items: center; gap: 10px; padding: 8px 14px;
    background: var(--panel); border-bottom: 1px solid var(--border);
  }
  header input[type="text"] {
    flex: 1; background: #0d0f14; color: var(--text);
    border: 1px solid var(--border); padding: 6px 10px; border-radius: 5px;
    user-select: text;
  }
  button {
    background: #242936; color: var(--text); border: 1px solid var(--border);
    padding: 6px 12px; border-radius: 5px; cursor: pointer; font-size: 13px;
  }
  button:hover { background: #2e3446; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  button.primary:hover { background: var(--accent-hover); }
  button.tab-btn { font-weight: 600; padding: 6px 14px; }
  button.tab-btn.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.tab-btn.review-needed { outline: 2px solid #fbbf24; outline-offset: -2px; }
  .workflow-count { margin-left: 6px; padding: 1px 5px; border-radius: 9px; background: #24436c; color: #dbeafe; font-size: 10px; white-space: nowrap; }
  .workflow-count.review-needed { background: #7c460c; color: #fff1c2; }
  @media (max-width: 1500px) { header { flex-wrap: wrap; } header input[type="text"] { min-width: 180px; } }

  .node-bar {
    display: flex; gap: 6px; padding: 8px 14px; overflow-x: auto;
    background: #14171f; border-bottom: 1px solid var(--border); align-items: center;
  }
  .node-pill {
    padding: 5px 10px; border-radius: 999px; font-size: 12px; cursor: pointer;
    background: #1f2430; border: 1px solid var(--border); white-space: nowrap;
  }
  .node-pill.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  .node-pill.done { border-color: var(--done); color: #6ee7b7; }
  .node-pill.quarantined-only { border-color: #b45309; background: #261b0b; color: #fcd34d; opacity: 0.88; }
  .node-pill.quarantined-only.active { background: #92400e; border-color: #fbbf24; color: #fffbeb; opacity: 1; }
  .node-pill.review-needed { border-color: #fbbf24; box-shadow: inset 0 0 0 1px #fbbf24; }
  .node-review-count { color: #fde68a; font-weight: 700; }

  .filter-bar {
    display: none; gap: 6px; padding: 7px 14px; overflow-x: auto;
    background: #171524; border-bottom: 1px solid #2e294e; align-items: center;
  }
  .filter-bar.visible { display: flex; }
  .filter-label {
    font-size: 11px; font-weight: 700; text-transform: uppercase;
    letter-spacing: 0.05em; color: #c4b5fd; margin-right: 4px; white-space: nowrap;
  }
  .filter-pill {
    padding: 4px 11px; border-radius: 6px; font-size: 12px; cursor: pointer;
    background: #221f35; border: 1px solid #3b335e; color: #ddd6fe; white-space: nowrap;
  }
  .filter-pill:hover { background: #2d2847; }
  .filter-pill.active {
    background: var(--filter); border-color: #a78bfa; color: #fff; font-weight: 600;
  }

  .workspace { display: flex; flex: 1; overflow: hidden; position: relative; }
  .sidebar {
    width: 350px; background: var(--panel); border-right: 1px solid var(--border);
    display: flex; flex-direction: column; overflow: hidden;
  }
  .sidebar-header {
    padding: 17px 18px 15px; border-bottom: 1px solid #d5dbe4;
    border-left: 4px solid #376caa; background: #fff;
    box-shadow: 0 2px 7px rgba(10, 18, 30, 0.12);
  }
  .sidebar-title-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
  .sidebar-header h3 {
    flex: 1; margin: 0 0 8px; color: #111827; font-family: Georgia, 'Times New Roman', serif;
    font-size: 21px; line-height: 1.24; font-weight: 700; letter-spacing: -0.025em;
    text-wrap: pretty;
  }
  .node-speech-toggle {
    flex: 0 0 auto; border: 1px solid #cbd5e1; border-radius: 7px; background: #f8fafc;
    color: #334155; padding: 5px 7px; font: 11px/1.2 system-ui, sans-serif; cursor: pointer;
  }
  .node-speech-toggle[aria-pressed="true"] { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; }
  .node-speech-rate { flex: 0 0 auto; padding: 5px 4px; border: 1px solid #cbd5e1; border-radius: 7px; background: #fff; color: #334155; font: 11px system-ui, sans-serif; }
  .core-module-badge { display:inline-flex; align-items:center; margin:3px 0 0 7px; padding:3px 7px; border:1px solid #9b83b2; border-radius:999px; background:#342b40; color:#f1e8fa; font-size:11px; font-weight:600; line-height:1.25; vertical-align:middle; white-space:normal; }
  .node-speech-rate { max-width: 78px; }
  .torso-sideways-drop-target { border-style: dashed !important; border-width: 2px !important; }
  .torso-sideways-drop-target.torso-sideways-drop-active { border-color: #2563eb !important; background: #eff6ff !important; box-shadow: 0 0 0 2px #93c5fd; }
  .torso-sideways-drag-source { cursor: grab; }

  .sidebar-header p { margin: 0; color: #4b5563; font: 13px/1.5 system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }
  .bucket-list {
    flex: 1; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 7px;
    overflow-anchor: none;
  }
  .bucket-list.loading-options { pointer-events: none; }
  .camera-shot-modifiers { flex: 0 0 auto; padding: 8px 12px; border-bottom: 1px solid var(--border); }
  .camera-shot-modifiers[hidden] { display: none; }
  .camera-shot-modifiers h4 { margin: 0 0 4px; font-size: 12px; }
  .camera-shot-modifiers p { margin: 0 0 5px; font-size: 11px; color: var(--muted); }
  .camera-shot-row { display: flex; gap: 4px; }
  .camera-shot-row .bucket { flex: 1; min-width: 0; margin: 0; font-size: 11px; padding: 6px 3px; }
  .camera-shot-row .bucket[aria-pressed="true"] { outline: 2px solid #8fb8de; }
  .camera-shot-row .bucket[aria-pressed="mixed"] { outline: 2px dashed #8fb8de; }
  .workflow-suggestions { flex: 0 0 auto; max-height: 30vh; overflow-y: auto; padding: 9px; border-bottom: 1px solid #6f8ab3; background: #202c3c; font: 12px/1.4 system-ui, sans-serif; }
  .workflow-suggestions[hidden] { display:none; }
  .pose-suggested { padding: 0; }
  .pose-suggested h4 { margin: 0 0 5px; }
  .pose-suggested-note { font-size: 11px; color: #cbd5e1; margin: 4px 0 7px; }
  .pose-suggested .bucket { display: block; width: 100%; margin: 4px 0; }

  .bucket {
    padding: 11px 13px; background: #1f2430; border: 1px solid var(--border);
    border-radius: 0; cursor: pointer; font-family: Arial, Helvetica, sans-serif;
    font-size: 14px; line-height: 1.5; letter-spacing: 0.01em;
    transition: border-color 0.1s, background 0.1s;
  }
  .bucket:hover, .bucket.drag-over {
    background: #273042; border-color: var(--accent);
  }
  /* One shared label, two independently focusable/clickable/drop targets. */
  .bucket { flex-shrink: 0; text-align: left; color: inherit; position: relative; }
  .bucket.bucket-target.pose-archetype-plate { font-size: 17px; line-height: 1.5; font-weight: 600; }
  .bucket.bucket-target.pose-archetype-plate.has-usage-count {
    display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
  }
  .pose-archetype-count {
    flex-shrink: 0; font-size: 11px; font-weight: 600; padding: 1px 6px;
    border-radius: 999px; background: rgba(15, 23, 42, 0.35); color: inherit; opacity: 0.85;
  }
  .framing-wording-toggle {
    display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13px;
    padding: 6px 10px; border: 1px solid #334155; border-radius: 6px; background: #18202d;
  }
  .archetype-order-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 10px; border: 1px solid #334155; border-radius: 6px; background: #18202d;
  }
  .archetype-order-status { font-size: 11px; color: #94a3b8; line-height: 1.3; }
  .reset-archetype-order-btn { flex-shrink: 0; font-size: 12px; padding: 4px 10px; }
  .reset-archetype-order-btn:disabled { opacity: 0.45; cursor: not-allowed; }
  /* Keep descriptions available to assistive technology without affecting layout. */
  .pose-archetype-detail { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
    overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
  .pose-hover-label { position: fixed; z-index: 9998; box-sizing: border-box; width: max-content;
    max-width: min(360px, calc(100vw - 16px)); padding: 9px 11px;
    color: #f8fafc; background: #111827; border: 1px solid #94a3b8;
    border-radius: 6px; box-shadow: 0 4px 18px #0009; font-size: 13px;
    line-height: 1.4; font-weight: 400; overflow-wrap: anywhere; pointer-events: none; }
  .action-variant-row { position: relative; display: flex; }
  .action-plate-body { position: relative; flex: 1 1 0; min-width: 0; }
  .action-plate-body > .bucket { width: 100%; padding-right: 34px; }
  .action-variant-row.has-variation-control:not(.has-pose-designation) .action-plate-body > .bucket { padding-right: 65px; }
  .action-plate-delete { position: absolute; right: 4px; top: 2px; z-index: 3; width: 20px; height: 20px; padding: 0; line-height: 17px; font-size: 15px; border-radius: 4px; cursor: pointer; }
  .action-variant-row.has-variation-control:not(.has-pose-designation) .action-plate-delete { right: 34px; }
  .action-number-toggle { position: absolute; left: 4px; top: 50%; transform: translateY(-50%); z-index: 2; padding: 2px 6px; font-size: 12px; }
  .action-plate-body.has-number > .bucket { padding-left: 48px; }
  .action-variant-toggle { position: absolute; right: 4px; top: 50%; transform: translateY(-50%); z-index: 2;
    padding: 2px 7px; font-size: 14px; line-height: 1.3; }
  .action-variant-list { display: flex; flex-direction: column; gap: 7px; margin-left: 20px;
    padding-left: 9px; border-left: 2px solid var(--border); }
  .action-variant-list > .bucket { width: 100%; }
  .action-variant-add { align-self: flex-start; }
  .bucket.last-used::after {
    content: ""; position: absolute; inset: 0; border: 3px solid #39ff14;
    border-radius: inherit; pointer-events: none; z-index: 5;
  }
  /* The first pass is color-coded by pose family, not by left/right. */
  .bucket[data-pose-class] { color: #fff; font-weight: 600; }
  .bucket[data-pose-class="knee-cross"] { background: #713b78; border-color: #be84c3; }
  .bucket[data-pose-class="cross-step"] { background: #28557c; border-color: #75a7d0; }
  .bucket[data-pose-class="scissor"], .bucket[data-pose-class="crossed"] { background: #534785; border-color: #aaa0df; }
  .bucket[data-pose-class="side-step"] { background: #315e91; border-color: #86acd3; }
  .bucket[data-pose-class="side-sway"] { background: #386a62; border-color: #8bbeb1; }
  .bucket[data-pose-class="front-step"] { background: #346a4b; border-color: #8abd99; }
  .bucket[data-pose-class="front-brace"] { background: #366b72; border-color: #8cc1c8; }
  .bucket[data-pose-class="knee-pop"] { background: #86512d; border-color: #d4a176; }
  .bucket[data-pose-class="thigh-squeeze"] { background: #813b58; border-color: #d58faa; }
  .bucket[data-pose-class="standing-l-split"] { background: #426c7b; border-color: #8fc1d1; }
  .bucket[data-pose-class="standing-split"] { background: #725279; border-color: #c3a2cf; }
  .bucket[data-pose-class="leg-lift"] { background: #765532; border-color: #c6a67e; }
  .bucket[data-pose-class="foot-lift"] { background: #28527d; border-color: #8fb8de; }
  .bucket[data-pose-class="general"] { background: #3e4c61; border-color: #8395ad; }
  .bucket[data-pose-class]:hover, .bucket[data-pose-class].drag-over { filter: brightness(1.2); }
  /* Direction groups on Standing — Direction & Toe Support. */
  .bucket[data-direction-class] { color: #fff; font-weight: 600; }
  .bucket[data-direction-class="parallel"] { background: #475569; border-color: #a7b5c8; }
  .bucket[data-direction-class="inward-one"] { background: #12635e; border-color: #79c4ba; }
  .bucket[data-direction-class="inward-both"] { background: #28527d; border-color: #8fb8de; }
  .bucket[data-direction-class="outward-one"] { background: #854326; border-color: #e4a888; }
  .bucket[data-direction-class="outward-both"] { background: #713b78; border-color: #c997ce; }
  .bucket[data-direction-class="opposed"] { background: #38613b; border-color: #a2cda3; }
  .bucket[data-direction-class="splayed"] { background: #775514; border-color: #d5bc7c; }
  .bucket[data-direction-class]:hover, .bucket[data-direction-class].drag-over { filter: brightness(1.2); }
  /* Rule A bracing groups are independent of the selected pose family. */
  .bucket[data-brace-class] { color: #fff; font-weight: 600; }
  .bucket[data-brace-class="none"] { background: #475569; border-color: #a7b5c8; }
  .bucket[data-brace-class="ground"] { background: #38613b; border-color: #a2cda3; }
  .bucket[data-brace-class="raised"] { background: #28527d; border-color: #8fb8de; }
  .bucket[data-brace-class="surface"] { background: #12635e; border-color: #79c4ba; }
  .bucket[data-brace-class="behind"] { background: #713b78; border-color: #c997ce; }
  .bucket[data-brace-class="vertical"] { background: #854326; border-color: #e4a888; }
  .bucket[data-brace-class="body"] { background: #804056; border-color: #df9fb3; }
  .bucket[data-brace-class="figure"] { background: #81443b; border-color: #d9a49e; }
  .bucket[data-brace-class="head"] { background: #775514; border-color: #d5bc7c; }
  .bucket[data-brace-class="propped"] { background: #4c4885; border-color: #a9a3de; }
  .bucket[data-brace-class]:hover, .bucket[data-brace-class].drag-over { filter: brightness(1.2); }
  /* Consistent semantic groups for every other phase. Labels remain the
     source of meaning; color never changes the selection or caption. */
  .bucket[data-color-slot] { color: #fff; font-weight: 600; }
  .bucket[data-color-slot="0"] { background: #475569; border-color: #a7b5c8; }
  .bucket[data-color-slot="1"] { background: #31565d; border-color: #8fc2c7; }
  .bucket[data-color-slot="2"] { background: #38613b; border-color: #a2cda3; }
  .bucket[data-color-slot="3"] { background: #28527d; border-color: #8fb8de; }
  .bucket[data-color-slot="4"] { background: #12635e; border-color: #79c4ba; }
  .bucket[data-color-slot="5"] { background: #713b78; border-color: #c997ce; }
  .bucket[data-color-slot="6"] { background: #854326; border-color: #e4a888; }
  .bucket[data-color-slot="7"] { background: #4c4885; border-color: #a9a3de; }
  .bucket[data-color-slot="8"] { background: #804056; border-color: #df9fb3; }
  .bucket[data-color-slot="9"] { background: #775514; border-color: #d5bc7c; }
  .bucket[data-color-slot="10"] { background: #365d73; border-color: #96c0d4; }
  .bucket[data-color-slot="11"] { background: #81443b; border-color: #d9a49e; }
  .bucket[data-color-slot="12"] { background: #634b35; border-color: #cbb095; }
  .bucket[data-color-slot="13"] { background: #424e80; border-color: #a6b1e3; }
  .bucket[data-color-slot="14"] { background: #3f6239; border-color: #a6c99b; }
  .bucket[data-color-slot="15"] { background: #73502a; border-color: #d1b083; }
  .bucket[data-color-slot="16"] { background: #5d4377; border-color: #bc9bd0; }
  .bucket[data-color-slot="17"] { background: #2c6355; border-color: #8bc7b3; }
  .bucket[data-color-slot="18"] { background: #714859; border-color: #ca9ead; }
  .bucket[data-color-slot="19"] { background: #3c536c; border-color: #9db3cc; }
  .bucket[data-color-slot="20"] { background: #6b513e; border-color: #cbb09a; }
  .bucket[data-color-slot]:hover, .bucket[data-color-slot].drag-over { filter: brightness(1.2); }
  .bucket.custom-module-plate { background: #facc15; border-color: #a16207; color: #000; font-weight: 600; }
  .bucket.custom-module-plate:hover, .bucket.custom-module-plate.drag-over { background: #fde047; color: #000; filter: none; }
  .grab-plate { padding: 10px; border: 1px solid #798a9c; border-radius: 6px; background: #202a38; }
  .grab-plate-heading { font-weight: 700; margin-bottom: 7px; overflow-wrap: anywhere; }
  .grab-plate-note { font-size: 11px; color: #b9c5d4; margin: 5px 0; }
  .grab-plate-input { box-sizing: border-box; width: 100%; margin: 5px 0; padding: 7px; background: #141923; color: white; border: 1px solid #71859a; border-radius: 4px; }
  .grab-plate-actions { display: flex; gap: 6px; }
  .grab-plate-actions .bucket { flex: 1; text-align: center; }
  .grab-plate-config { padding: 6px 9px; border: 1px solid #71859a; border-radius: 4px; background: #253345; color: white; cursor: pointer; }
  .group-copy-examples { display: block; margin: 10px 0 4px; }
  .side-template-panel { padding: 10px; margin: 0 0 10px; border: 1px solid #64748b; border-radius: 6px; background: #202a38; color: #e5e7eb; font-size: 12px; line-height: 1.4; user-select: text; }
  .side-template-panel.multiple-contexts { max-height: 360px; overflow-y: auto; }
  .side-template-heading { font-weight: 700; color: #f8fafc; }
  .shared-clause-banner { padding: 10px; margin: 0 0 10px; border: 1px solid #38bdf8; border-radius: 6px; background: #162a3a; color: #e0f2fe; font-size: 12.5px; line-height: 1.45; user-select: text; }
  .shared-clause-text { margin-top: 4px; color: #f8fafc; font-weight: 600; }
  .independent-row { margin: 8px 0; padding: 8px; border: 1px solid #64748b; border-radius: 5px; }
  .independent-heading { font-size: 12px; margin-bottom: 6px; }
  .independent-choice { margin: 2px; padding: 7px; background: #253345; color: white; border: 1px solid #71859a; border-radius: 4px; cursor: pointer; }
  .independent-choice[aria-pressed="true"]:not(:disabled) { background: #62518a; border-color: #e2d1ff; }
  .independent-choice[data-side-group="first"]:not(:disabled) { background: #f97316; border-color: #ffbb80; color: #111; }
  .independent-choice[data-side-group="second"]:not(:disabled) { background: #facc15; border-color: #ffe783; color: #111; }
  .independent-choice[aria-pressed="true"]:not(:disabled) { outline: 3px solid #fff; outline-offset: -3px; }
  .independent-choice:disabled { background: #34383d; color: #8b9299; border-color: #51565b; cursor: not-allowed; }
  .side-template-images { color: #cbd5e1; margin-top: 3px; font-size: 11px; }
  .side-template-selected { display: block; width: 100%; margin-top: 5px; padding: 7px 9px; overflow-wrap: anywhere;
    text-align: left; font: inherit; color: #e5e7eb; background: #303e51; border: 1px solid #7c91ac; border-radius: 4px; cursor: pointer; }
  .side-template-selected:hover:not(:disabled), .side-template-selected:focus-visible { border-color: #93c5fd; background: #3a4c63; }
  .side-template-selected:disabled { opacity: .65; cursor: not-allowed; }
  .foot-lift-group { padding: 10px; margin: 0 0 10px; border: 1px solid #7255a5; border-radius: 6px; background: #211d30; }
  .foot-lift-heading { font-size: 12px; font-weight: 600; margin-bottom: 7px; }
  .lift-mechanics-select { display: block; width: 100%; margin: 3px 0 9px; padding: 6px;
    background: #1f2937; border: 1px solid #64748b; border-radius: 4px; color: #fff; font: inherit; }
  .foot-lift-choice { border: 1px solid #7255a5; border-radius: 4px; background: #282038; color: #fff; cursor: pointer; padding: 7px; margin: 2px; }
  .foot-lift-choice[aria-pressed="true"] { background: #624b8b; border-color: #d6c4ff; }
  .foot-lift-choice[data-side-group="first"]:not(:disabled) { background: #f97316; color: #111; border-color: #ffbb80; }
  .foot-lift-choice[data-side-group="second"]:not(:disabled) { background: #facc15; color: #111; border-color: #ffe783; }
  .foot-lift-choice[aria-pressed="true"]:not(:disabled) { outline: 3px solid white; outline-offset: -3px; }
  .foot-lift-choice:disabled { opacity: .65; cursor: default; }
  .independent-apply { background: #28527d; border-color: #8fb8de; color: white; }
  .modifier-bucket { border-color: #7255a5; background: #282038; }
  .modifier-bucket[aria-pressed="true"] { border-color: #a78bfa; background: #493769; }
  .modifier-bucket[aria-pressed="mixed"], .modifier-bucket[aria-checked="mixed"] { border-color: #a78bfa; background: #382b50; }
  .modifier-bucket[aria-checked="true"] { border-color: #a78bfa; background: #493769; }
  .modifier-bucket[data-opt-id="torso_support_arm_bent"][aria-checked="true"] { border-color: #4ade80; background: #166534; color: #f0fdf4; }
  .modifier-bucket[data-opt-id="torso_support_arm_bent"][aria-checked="true"] .modifier-note { color: #dcfce7; }
  .modifier-bucket[data-opt-id="torso_support_arm_bent"][aria-checked="true"]::before { background: #16a34a; border-color: #86efac; }
  /* Same height ticked or not, so nothing below moves. */
  .modifier-bucket[role="checkbox"] { display: flex; align-items: center; }
  .modifier-bucket[role="checkbox"]::before { content: ""; display: inline-flex; justify-content: center; align-items: center; width: 15px; height: 15px; margin-right: 8px; flex-shrink: 0; border: 1px solid #e5dcf7; border-radius: 3px; }
  .modifier-bucket[aria-checked="true"]::before { content: "✓"; }
  .modifier-bucket[aria-checked="mixed"]::before { content: "−"; }
  .bucket[data-opt-id="move_to_crouching"], .bucket[data-opt-id="move_to_kneeling"] { background: #b91c1c !important; border-color: #fca5a5 !important; color: #fff !important; margin-top: 18px; }
  .modifier-bucket[data-opt-id="sitting_quarantined"] { border-color: #d97706; background: #2b1e0a; color: #fef3c7; }
  .modifier-bucket[data-opt-id="sitting_quarantined"]::before { border-color: #fcd34d; }
  .modifier-bucket[data-opt-id="sitting_quarantined"] .modifier-note { color: #fde68a; }
  .modifier-bucket[data-opt-id="sitting_quarantined"][aria-checked="true"] { border-color: #fbbf24; background: #78350f; }
  .modifier-bucket[data-opt-id="sitting_quarantined"][aria-checked="mixed"] { border-color: #f59e0b; background: #452408; }
  .modifier-bucket:disabled { opacity: .65; cursor: default; }
  .modifier-note { display: none; margin-top: 3px; color: #c4b5fd; font-size: 11px; font-weight: 400; }
  .bucket.leg-first { background: #f97316; color: #000; }
  .bucket.leg-second { background: #facc15; color: #000; }

  .grid-wrap {
    flex: 1; overflow-y: auto; padding: 14px; position: relative;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(var(--thumb), 1fr));
    grid-auto-rows: max-content;
    align-items: start;
    gap: 12px;
  }
  .card {
    display: block; background: var(--panel); border: 2px solid var(--border);
    border-radius: 7px; overflow: hidden; cursor: pointer; position: relative;
  }
  .card.selected {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(59,130,246,0.45);
  }
  .card.quarantined {
    border-color: #f59e0b;
    background: #281d0d;
    box-shadow: 0 0 0 1px rgba(245, 158, 11, 0.35);
  }
  .card.quarantined img {
    opacity: 0.72;
  }
  .card.quarantined .card-footer {
    background: #281d0d;
    color: #fde68a;
    border-top-color: #92400e;
  }
  .card.quarantined.selected {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(59,130,246,0.55), inset 0 0 0 2px #f59e0b;
  }
  .card-quarantine-badge {
    position: absolute; top: 6px; right: 6px; z-index: 3; padding: 2px 7px;
    background: rgba(120, 53, 15, 0.94); border: 1px solid #fbbf24;
    color: #fef3c7; border-radius: 4px; font-size: 10px; font-weight: 700;
    letter-spacing: 0.03em; text-transform: uppercase; pointer-events: none;
  }
  .card img {
    display: block; width: 100%; height: calc(var(--thumb) * 1.35);
    object-fit: contain; background: #0b0d11; pointer-events: none;
  }
  .card-footer {
    padding: 5px 7px; font-size: 11px; color: var(--muted);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    border-top: 1px solid var(--border); background: var(--panel);
  }
  .card-resolution { position: absolute; top: 6px; right: 6px; padding: 2px 5px; background: rgba(17, 19, 24, 0.88); border: 1px solid #71859a; color: #f8fafc; border-radius: 4px; font-size: 10px; line-height: 1.4; pointer-events: none; }
  .card-badge {
    position: absolute; top: 6px; left: 6px; padding: 2px 6px;
    background: rgba(17, 19, 24, 0.82); border: 1px solid #3b335e;
    color: #c4b5fd; border-radius: 4px; font-size: 10px; pointer-events: none;
  }

  .inspector {
    width: 330px; background: var(--panel); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; overflow: hidden;
  }
  .inspector-header {
    padding: 10px 14px; border-bottom: 1px solid var(--border);
    font-size: 13px; font-weight: 600; display: flex; justify-content: space-between; align-items: center;
  }
  .secondary-panel-picker { display: block; padding: 3px 10px; border-bottom: 1px solid var(--border); font: 12px system-ui, sans-serif; }
  .secondary-panel-picker[hidden], .secondary-panel[hidden], .inspector-body[hidden], .inline-search[hidden] { display: none; }
  .secondary-panel-picker select { display: block; width: 100%; margin-top: 2px; padding: 3px 5px; color: var(--text); background: #1f2937; border: 1px solid #64748b; }
  .secondary-panel { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
  .secondary-panel h3 { margin: 0; font-size: 14px; }
  .secondary-panel p { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
  .inspector-body {
    flex: 1; padding: 12px; overflow-y: auto; font-family: ui-monospace, monospace;
    font-size: 12px; line-height: 1.5; white-space: pre-wrap; user-select: text;
    color: #d1d5db;
  }

  .inline-search { flex: 0 0 auto; padding: 6px 10px; border-top: 1px solid var(--border); font: 12px/1.4 system-ui, sans-serif; }
  .inline-search summary { cursor: pointer; font-weight: 600; }
  .inspector-collapsible { flex: 0 0 auto; margin: 0 10px 6px; border-top: 1px solid var(--border); font: 12px/1.4 system-ui, sans-serif; }
  .inspector-collapsible > summary { padding: 5px 0; cursor: pointer; font-weight: 600; }
  .inspector-collapsible-content { max-height: 34vh; overflow-y: auto; padding: 0 0 6px; }
  .inline-search input { width: 100%; background: #0d0f14; color: var(--text); border: 1px solid #475569; border-radius: 5px; padding: 7px; user-select: text; }
  .inline-search-hint { color: var(--muted); margin: 4px 0; }
  .inline-search-results { max-height: 46vh; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; }
  .inline-result { width: 100%; text-align: left; padding: 7px; }
  .inline-current-tier, .inline-previous-tier { margin-top: 8px; }
  .inline-node { border: 1px solid var(--border); border-radius: 6px; background: #181e29; padding: 8px; }
  .inline-node h4 { margin: 0 0 4px; color: #93c5fd; }
  .inline-node .bucket { width: 100%; margin: 3px 0; }
  .inline-node .modifier-bucket[role="checkbox"] { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .inline-node .modifier-bucket[role="checkbox"]::before { content: ""; width: 14px; height: 14px; border: 1px solid #94a3b8; border-radius: 3px; }
  .inline-node .modifier-bucket[role="checkbox"][aria-checked="true"]::before { content: "✓"; background: #2563eb; text-align: center; line-height: 14px; }
  .inline-node .modifier-bucket[data-opt-id="torso_support_arm_bent"][aria-checked="true"]::before { background: #16a34a; border-color: #86efac; }
  .inline-node .modifier-note { width: 100%; }
  .inline-node .current-choice { outline: 2px solid #60a5fa; }
  .inline-node .inline-match:not(.current-choice) { border-color: #d5a540; }
  .caption-preview { white-space: pre-wrap; user-select: text; -webkit-user-select: text; }
  .identity-launcher-row { display:flex; justify-content:flex-end; padding:5px 14px; border-bottom:1px solid var(--border); background:#14171f; }
  .identity-library-tab { margin-left:auto; padding:8px 14px; border:1px solid #b69cff; border-radius:999px; background:linear-gradient(135deg,#6338a5,#9b4d89); color:#fff; font-weight:750; box-shadow:0 3px 12px #0004; }
  body.headstart-mode .identity-launcher-row { display:none; }
  #identity-library-page { position:fixed; inset:0 330px 0 0; z-index:100; overflow:auto; padding:clamp(14px,3vw,32px); background:var(--bg); color:var(--text); border-right:1px solid #465166; }
  #identity-library-page[hidden] { display:none !important; }
  .identity-library-header { display:flex; align-items:center; gap:16px; border-bottom:1px solid #465166; padding-bottom:16px; margin-bottom:18px; }
  .identity-library-header h1 { margin:0; font-size:24px; }
  .identity-library-header p { margin:4px 0 0; color:var(--muted); }
  #identity-scan-btn { margin-left:auto; }
  .identity-gallery-layout { display:grid; grid-template-columns:minmax(180px,250px) minmax(0,1fr); gap:18px; align-items:start; }
  .identity-race-sidebar { position:sticky; top:12px; display:flex; flex-direction:column; gap:7px; max-height:calc(100vh - 170px); overflow:auto; padding:12px; border:1px solid #465166; border-radius:12px; background:#151b25; }
  .identity-race-sidebar h2 { margin:0 0 4px; font-size:16px; }
  .identity-race-plate { width:100%; text-align:left; padding:9px 11px; border:1px solid #556276; border-radius:8px; background:#202a39; color:var(--text); cursor:copy; }
  .identity-race-plate:hover,.identity-race-plate.drag-over { border-color:#b69cff; background:#382d50; }
  .identity-gallery-grid { position:relative; min-width:0; }
  .identity-card { position:absolute; display:block; margin:0; padding:0; border:0; border-radius:0; overflow:hidden; background:#0c111a; cursor:grab; line-height:1.2; text-align:left; }
  .identity-card img { display:block; width:100%; height:100%; }
  .identity-card:hover img { filter:brightness(1.12); }
  .identity-card:focus-visible { outline:3px solid #b69cff; outline-offset:-3px; z-index:1; }
  .identity-card-plate { display:block; padding:3px 6px; background:#1a2230; border:1px solid #465166; color:var(--text); text-align:center; }
  .identity-card-name, .identity-card-count { display:block; overflow:hidden; line-height:14px; }
  .identity-card-name { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; height:28px; font-size:11px; font-weight:700; overflow-wrap:anywhere; }
  .identity-card-count { height:14px; white-space:nowrap; font-size:10px; color:var(--muted); }
  .identity-face-error { color:var(--muted); font-size:10px; text-align:center; }
  .identity-subtabs { display:flex; gap:6px; margin-bottom:10px; }
  .identity-subtabs button { padding:6px 14px; border:1px solid #556276; border-radius:999px; background:#202a39; color:var(--text); cursor:pointer; }
  .identity-subtabs button[aria-pressed="true"] { background:#6338a5; border-color:#b69cff; font-weight:700; }
  .identity-gallery-layout.grouped { grid-template-columns:minmax(0,1fr); }
  .identity-gallery-layout.grouped .identity-race-sidebar, .identity-gallery-layout.assigned .identity-sorting-plate { display:none; }
  .identity-tools { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; margin-bottom:10px; }
  .identity-tools .identity-subtabs { margin:0; }
  .identity-review { display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px; padding:9px 12px; border:1px solid #e0a84a; border-radius:8px; background:#33270f; }
  .identity-review span { flex:1 1 220px; }
  .identity-card.selected::after { content:''; position:absolute; inset:0; border:4px solid #b69cff; pointer-events:none; }
  .identity-set h3 { margin:14px 0 6px; padding:6px 10px; font-size:13px; border:1px solid #465166; border-radius:8px; background:#1a2230; }
  .identity-set .identity-set { margin-left:22px; }
  .drag-over { outline:2px dashed #b69cff; }
  #identity-hover { position:fixed; top:12px; right:12px; width:306px; max-height:calc(100vh - 24px); overflow:hidden; z-index:200; padding:10px; pointer-events:none; background:#151b25; color:var(--text); border:1px solid #b69cff; border-radius:10px; box-shadow:0 10px 30px #000a; }
  #identity-hover[hidden] { display:none; }
  .identity-hover-picture { position:relative; width:fit-content; margin:0 auto 8px; }
  .identity-hover-picture img { display:block; max-width:100%; max-height:55vh; }
  .identity-hover-face { position:absolute; border:2px solid #b69cff; box-shadow:0 0 0 1px #000; }
  #identity-hover dl { display:grid; grid-template-columns:auto 1fr; gap:3px 10px; margin:0; font-size:12px; }
  #identity-hover dt { color:var(--muted); }
  #identity-hover dd { margin:0; overflow-wrap:anywhere; }
  .identity-name-editor { display:flex; align-items:center; gap:8px; max-width:720px; margin:12px 0 20px; padding:12px; border:1px solid #465166; border-radius:10px; background:#1a2230; }
  .identity-name-editor input { flex:1; min-width:120px; }
  #identity-detail-title { overflow-wrap:anywhere; }
  #identity-page-status { min-height:1.2em; color:#d7c8ff; }
  @media(max-width:700px) { .identity-library-header { align-items:flex-start; flex-wrap:wrap; } #identity-scan-btn { margin-left:0; } .identity-gallery-layout { grid-template-columns:1fr; } .identity-race-sidebar { position:static; max-height:220px; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); } .identity-race-sidebar h2,.identity-race-sidebar p { grid-column:1/-1; } }
  .caption-field-title { color: #00bfff; font-weight: 750; }
  .caption-field-value { color: #39ff14; }
  .workflow-statuses { display: grid; gap: 5px; margin-bottom: 12px; font: 12px/1.35 system-ui, sans-serif; }
  .workflow-status { text-align: left; width: 100%; padding: 6px 8px; border-color: #56739a; }
  .workflow-status.review-needed { border-color: #fbbf24; background: #513717; color: #ffedbc; }
  .workflow-status.complete { border-color: #398569; color: #9ce5c4; cursor: default; }
  .workflow-review-badge { display: block; padding: 3px 7px; color: #ffedbc; background: #513717; font-size: 11px; font-weight: 600; }
  .choice-heading { margin: 18px 0 8px; font: 600 13px system-ui, sans-serif; color: var(--text); }
  .choice-hint { margin: 0 0 8px; color: var(--muted); font: 12px/1.4 system-ui, sans-serif; }
  .choice-section { margin: 12px 0 5px; color: #93c5fd; font: 600 12px system-ui, sans-serif; }
  .choice-link { display: block; width: 100%; text-align: left; margin: 5px 0; padding: 8px;
    border: 1px solid var(--border); border-radius: 6px; background: #202632; color: var(--text);
    font: 12px/1.4 system-ui, sans-serif; cursor: pointer; }
  .choice-link:hover, .choice-link:focus-visible { border-color: var(--accent); }
  .choice-link strong { display: block; color: #93c5fd; margin-bottom: 3px; }
  .edit-banner { margin-top: 8px; color: #93c5fd; font-size: 12px; line-height: 1.4; }
  .edit-cancel { margin-top: 7px; }
  .bucket-target.current-choice { outline: 2px solid #60a5fa; outline-offset: -3px; }
  #marquee {
    position: fixed; border: 1px solid #60a5fa; background: rgba(59, 130, 246, 0.22);
    pointer-events: none; display: none; z-index: 9999;
  }
  #drag-ghost {
    position: fixed; padding: 6px 12px; background: var(--accent); color: #fff;
    font-size: 12px; font-weight: 600; border-radius: 999px;
    pointer-events: none; display: none; z-index: 10000;
    box-shadow: 0 4px 12px rgba(0,0,0,0.4);
  }
  .beauty-search { padding: 5px; background: #202a38; cursor: default; }
  .beauty-search input { display: block; box-sizing: border-box; width: 100%; min-width: 0; padding: 5px 6px; font: 12px system-ui, sans-serif; color: #f8fafc; background: #111827; border: 1px solid #64748b; border-radius: 4px; }
  .beauty-search-results { display: flex; flex-direction: column; max-height: 210px; overflow-y: auto; gap: 3px; margin-top: 4px; }
  .beauty-search-results:empty { display: none; }
  .beauty-search-row { display: flex; align-items: stretch; gap: 3px; min-width: 0; }
  .beauty-search-result { flex: 1; min-width: 0; border: 1px solid #64748b; border-radius: 4px; padding: 5px; text-align: left; color: #f8fafc; background: #263548; cursor: pointer; font: 12px system-ui, sans-serif; overflow-wrap: anywhere; }
  .beauty-search-result:hover, .beauty-search-result:focus-visible { border-color: #93c5fd; background: #355270; }
  .beauty-search-result.stacked, .beauty-search-result.stacked:hover { border-color: #facc15; background: #6b5510; box-shadow: 0 0 0 1px #facc15; }
  .beauty-search-stack { margin: 3px 0; padding: 4px 6px; border: 1px solid #facc15; border-radius: 4px; color: #fef9c3; background: #3f3410; font-size: 11px; }
  .beauty-search-result small { display: block; color: #cbd5e1; font-size: 10px; }
  .beauty-search-select { width: 68px; min-width: 0; border: 1px solid #64748b; border-radius: 4px; color: #fff; background: #1f2937; font-size: 11px; }
  .beauty-search-empty { color: #cbd5e1; font-size: 11px; padding: 4px; }
  .group-race-control { padding: 6px; background: #1e293b; font-size: 11px; }
  .group-race-control select { max-width: 100%; margin-bottom: 5px; }
  .group-race-slots { display: flex; flex-wrap: wrap; gap: 4px; }
  .group-race-slot { flex: 1 1 55px; min-width: 55px; padding: 4px; border: 1px dashed #94a3b8; border-radius: 4px; display: flex; flex-direction: column; gap: 3px; }
  .group-race-slot strong { font-size: 13px; }
  .group-race-man { white-space: nowrap; }
  .race-filter-warning { padding: 5px 7px; font-size: 11px; color: #ffe0a3; background: #49371a; }
  .subject-stickers { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 2px; padding: 2px; background: #202a38; }
  .subject-sticker { display: inline-flex; gap: 1px; align-items: center; min-width: 0; max-width: 100%; overflow-wrap: anywhere; background: #544575; border: 1px solid #a99acb; border-radius: 0; padding: 1px 2px; font-size: 11px; line-height: 1.15; color: #fff; }
  .subject-sticker button { flex: none; min-width: 14px; border: 0; border-radius: 0; background: transparent; color: white; cursor: pointer; padding: 0; font-size: 14px; line-height: 1; }
  .subject-sticker button:focus-visible { outline: 2px solid #fff; outline-offset: -2px; }
  .card.subject-drop { outline: 3px solid #a78bfa; outline-offset: 1px; }
  #update-info { font-size:11px; color:var(--muted); align-self:center; margin-left:14px; }
  #update-info.update-new { color:#6ee7b7; }
  #update-info.update-failed { color:#fbbf24; }
  .card.tag-copy-drop { outline: 3px solid #6ee7b7; outline-offset: 1px; }
  .card img.group-race-image { pointer-events: auto; }
  .card img.group-race-image.subject-drop { outline: 3px solid #a78bfa; outline-offset: -3px; }
  .model-action-indicator { display: inline-block; font-size: 10px; font-weight: 600; margin-left: 8px; padding: 1px 5px; border: 1px solid currentColor; border-radius: 8px; opacity: .9; }
  .group-performers, .action-group-filter { position: relative; }
  .group-performers > summary, .action-group-filter > summary { cursor: pointer; list-style: none; border: 1px solid #657589; border-radius: 6px; padding: 7px 9px; font-weight: 650; background: var(--panel); }
  .group-performers > summary::-webkit-details-marker, .action-group-filter > summary::-webkit-details-marker { display: none; }
  .group-performers > summary::after, .action-group-filter > summary::after { content: '▾'; float: right; margin-left: 8px; }
  .group-performers[open] > summary::after, .action-group-filter[open] > summary::after { content: '▴'; }
  .group-performer-content, .action-group-filter > .action-group-tabs { position: static; margin-top: 3px; padding: 8px; border: 1px solid #657589; border-radius: 6px; background: #202a38; }
  .action-group-filter { z-index: 16; }
  .group-performers { z-index: 15; }
  .action-group-filter > .action-group-tabs { display: flex; flex-direction: column; align-items: stretch; gap: 5px; max-height: 45vh; overflow-y: auto; }
  .action-group-filter .action-group-tab { text-align: left; white-space: normal; }
  .group-performer-options { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 6px; }
  .group-performer-options button { flex: 1; min-width: 65px; padding: 6px; }
  .group-performer-options button[aria-pressed="true"] { background: #315e92; border-color: #93c5fd; outline: 1px solid #93c5fd; }
  .group-male-stickers .subject-sticker { background: #31565d; }
  .action-group-tabs { display: flex; gap: 5px; align-items: center; overflow-x: auto; flex-shrink: 0;
    position: sticky; top: -10px; z-index: 12; padding: 6px 2px; background: var(--panel); }
  .action-group-tab { flex: none; white-space: nowrap; border: 1px solid #8a98ad; border-radius: 6px; padding: 5px 9px; font-size: 12px; font-weight: 650; }
  .action-group-tab[aria-pressed="true"] { outline: 2px solid #fff; outline-offset: 1px; }
  .action-group-tab.action-group-drop { outline: 3px solid #fff; outline-offset: 2px; }
  .action-group-manager { padding: 8px; border: 1px solid var(--border); border-radius: 6px; }
  .action-group-manager > summary { cursor: pointer; font-weight: 650; }
  .action-group-editor { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-top: 7px; }
  .action-group-editor input[type="text"] { flex: 1; min-width: 110px; }
  .action-group-list { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; margin-top: 6px; }
  .custom-module-toolbar { display: flex; align-items: center; gap: 6px; }
  .pose-action-menu { position: relative; }
  .pose-action-menu summary { cursor: pointer; list-style: none; padding: 4px 10px; border: 1px solid #697385; border-radius: 5px; }
  .pose-action-menu-content { position: absolute; z-index: 20; right: 0; min-width: 240px; max-height: 50vh; overflow: auto; padding: 8px; background: #202a38; border: 1px solid #697385; border-radius: 6px; }
  .pose-action-menu-content .group-custom-controls { display: flex; align-items: center; gap: 5px; margin: 4px 0; }

  .subject-option[draggable="true"] { cursor: grab; }
  .subject-group { display: flex; flex-direction: column; gap: 6px; margin-bottom: 14px; }
  .subject-group-heading { margin: 0; font-size: 12px; font-weight: 700; color: #f1f5f9; padding: 7px 9px; border-left: 4px solid var(--subject-border); background: #202632; border-radius: 3px; }
  .subject-group-note { margin: 0; font-size: 11px; color: #cbd5e1; line-height: 1.4; }
  .subject-group[data-subject-color] .bucket, .subject-sticker[data-subject-color] { background: var(--subject-bg); border-color: var(--subject-border); color: #fff; }
  .subject-group .bucket:hover { filter: brightness(1.22); }
  [data-subject-color="teal"] { --subject-bg: #235b58; --subject-border: #79c4ba; }
  [data-subject-color="blue"] { --subject-bg: #315780; --subject-border: #8fb8de; }
  [data-subject-color="violet"] { --subject-bg: #624577; --subject-border: #c7a3da; }
  [data-subject-color="amber"] { --subject-bg: #705126; --subject-border: #e2bb78; }
  [data-subject-color="rose"] { --subject-bg: #803b57; --subject-border: #e0a1bd; }
  [data-subject-color="green"] { --subject-bg: #38613b; --subject-border: #a2cda3; }
  [data-subject-color="slate"] { --subject-bg: #465669; --subject-border: #a9bfd2; }
  [data-subject-color="indigo"] { --subject-bg: #454080; --subject-border: #b3aff4; }
  .subject-segmented { border: 1px solid var(--subject-border); background: var(--subject-bg); border-radius: 6px; overflow: hidden; }
  .subject-segmented-title { display: block; padding: 8px 10px 3px; font-size: 13px; font-weight: 600; }
  .subject-segmented-choices { display: flex; padding: 5px; gap: 4px; }
  .subject-group .subject-segmented .bucket { flex: 1 1 0; min-width: 0; margin: 0; padding: 7px 3px; text-align: center; background: #0006; }
  .subject-segmented .bucket[aria-pressed="true"],
  .subject-group[data-group="pubic_hair_amount"] .bucket[aria-pressed="true"],
  .subject-group[data-group="pubic_hair_shape"] .bucket[aria-pressed="true"],
  .subject-group[data-group="pubic_hair_distribution"] .bucket[aria-pressed="true"] { background: var(--subject-border); color: #1a1820; font-weight: 700; outline: 2px solid white; outline-offset: -3px; }
  .subject-segmented .bucket[aria-pressed="mixed"],
  .subject-group[data-group="pubic_hair_amount"] .bucket[aria-pressed="mixed"],
  .subject-group[data-group="pubic_hair_shape"] .bucket[aria-pressed="mixed"],
  .subject-group[data-group="pubic_hair_distribution"] .bucket[aria-pressed="mixed"] { outline: 2px dashed white; outline-offset: -3px; }
  #tab-group.group-drop { outline: 3px solid #a78bfa; background: #593e83; }
  .interaction-variants-dialog { width: min(580px, calc(100vw - 40px)); max-height: 80vh; overflow: auto; color: var(--text); background: #202632; border: 1px solid #71859a; border-radius: 8px; padding: 20px; }
  .interaction-variants-dialog::backdrop { background: #000a; }
  .v2-action-dialog { width:min(720px, calc(100vw - 40px)); }
  .v2-action-dialog form { display:grid; gap:10px; }
  .v2-action-dialog .v2-field { display:grid; gap:5px; }
  .v2-action-dialog input[type=text], .v2-action-dialog select { width:100%; box-sizing:border-box; padding:8px; }
  .v2-action-dialog fieldset { display:flex; flex-wrap:wrap; gap:10px; }
  .v2-action-dialog fieldset label, .v2-action-dialog .v2-check { display:inline-flex; align-items:center; gap:5px; margin-right:12px; }
  .v2-action-dialog .v2-preview, .v2-action-dialog .v2-warning { padding:10px; border-radius:5px; background:#303a49; white-space:pre-wrap; overflow-wrap:anywhere; }
  .v2-action-dialog .v2-warning { border:1px solid #d4a14c; }
  .v2-action-dialog .v2-legacy { white-space:pre-wrap; overflow-wrap:anywhere; max-height:280px; overflow:auto; }
  .v2-action-dialog [hidden] { display:none !important; }
  .group-search-target button { margin: 5px 6px 5px 0; }
  .group-search-target label { display: block; margin: 10px 0 4px; }

  .interaction-variants-dialog fieldset { margin: 12px 0; border: 1px solid #71859a; border-radius: 5px; }
  .interaction-variants-dialog label { display: inline-flex; align-items: center; gap: 5px; margin: 5px 12px 5px 0; }
  .interaction-variants-dialog .variant-context { white-space: pre-wrap; overflow-wrap: anywhere; color: #cbd5e1; }
  .interaction-variants-dialog .variant-buttons { display: flex; justify-content: flex-end; gap: 8px; }
  .quick-group-detail { margin: 8px 0; padding: 10px; border: 1px solid #71859a; border-radius: 6px; }
  .quick-group-detail label { display: block; margin: 7px 0; }
  .quick-group-detail input { display: block; box-sizing: border-box; width: 100%; margin-top: 4px; padding: 7px; color: var(--text); background: #141923; border: 1px solid #71859a; border-radius: 4px; }
  .quick-group-detail .choice-hint { margin: 6px 0; }
  .custom-save-notice { border-left: 3px solid #86efac; padding-left: 8px; }
  .pose-module-indicator { background: #644579; color: white; }
  .pose-designation { position: static; flex: 0 0 auto; align-self: center; margin-right: 40px; border: 1px solid #b9a4ce; border-radius: 5px; background: #2a2636; color: white; padding: 5px 7px; font-size: 11px; cursor: pointer; }
  .pose-designation[aria-pressed="true"] { background: #644579; }
  .group-heading { margin: 14px 0 4px; color: #dbeafe; }
  .group-model { border: 1px solid #475569; border-radius: 6px; padding: 8px; margin: 6px 0; }
  .group-field { display: block; font-size: 12px; margin: 6px 0; color: #cbd5e1; }
  .group-field select, .group-field input { display: block; width: 100%; margin-top: 3px; padding: 6px; background: #141923; color: white; border: 1px solid #71859a; border-radius: 4px; user-select: text; }
  .group-check { display: flex; gap: 6px; align-items: center; margin-top: 8px; font-size: 12px; }
  .group-save { width: 100%; margin: 12px 0; }
  .group-text-row { display: flex; gap: 6px; align-items: center; }
  .group-text-row input { flex: 1; min-width: 0; }
  .group-text-row button { margin-top: 3px; }
  .subject-option-label { display: block; }
  .subject-option-detail { display: block; font-size: 11px; opacity: .85; margin-top: 3px; }
  .subject-checkbox-label { display: flex; align-items: center; gap: 8px; }
  .subject-checkmark { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px; border: 1px solid #f1f5f9; border-radius: 3px; font-size: 13px; line-height: 1; }
  body.headstart-mode .workspace, body.headstart-mode #node-bar, body.headstart-mode #filter-bar { display:none !important; }
  body.headstart-mode header button[onclick="selectAllVisible()"], body.headstart-mode header button[onclick="clearSelection()"],
  body.headstart-mode header button[onclick="sendBackSelected()"], body.headstart-mode header button[onclick="resetSelected()"] { display:none; }
  #headstart-panel { flex:1; min-height:0; display:flex; flex-direction:column; }
  #headstart-panel[hidden] { display:none; }
  .hs-toolbar { display:flex; align-items:center; flex-wrap:wrap; gap:8px; padding:10px 14px; background:#181d27; border-bottom:1px solid #374151; }
  .hs-toolbar input, .hs-toolbar select { color:var(--text); background:#10151d; border:1px solid #71859a; padding:6px 8px; border-radius:5px; user-select:text; }
  .hs-toolbar .hs-model-path { flex:1; min-width:250px; }
  .hs-toolbar label { display:flex; align-items:center; gap:6px; font-size:12px; }
  #hs-status { padding:7px 14px; font-size:12px; color:#cbd5e1; background:#202633; }
  #hs-progress { position:relative; width:100%; height:34px; overflow:hidden; background:#1c2930; border-bottom:1px solid #397754; }
  #hs-progress[hidden] { display:none; }
  #hs-progress-fill { position:absolute; inset:0 auto 0 0; width:0; background:#16864b; transition:width .25s ease; }
  #hs-progress-label { position:relative; display:block; padding:8px 14px; color:#fff; font-size:12px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .hs-layout { flex:1; min-height:0; display:grid; grid-template-columns:minmax(300px, 1fr) minmax(400px, 43%); }
  .hs-image-column { min-width:0; overflow:auto; padding:14px; border-right:1px solid #374151; background:#141923; }
  .hs-card-status { padding:4px 7px; color:#aebaca; font-size:11px; }
  .hs-card-status.warning { color:#f6c86c; }
  .hs-card-feedback { padding:5px 7px; background:#155c41; color:#effff6; font-size:11px; font-weight:700; overflow-wrap:anywhere; }
  .hs-card-feedback.error { background:#812c30; color:#fff; }
  .hs-card-feedback[hidden], .hs-card-stickers[hidden] { display:none; }
  .hs-card-sticker { background:#255746; border-color:#75c5a1; }
  .hs-card-sticker button { min-width:22px; min-height:22px; margin-left:3px; border-left:1px solid #ffffff66; font-size:18px; font-weight:700; }
  .hs-card-sticker button:hover { background:#ffffff33; }
  .hs-card-sticker.hs-structured-sticker:not([data-subject-color]) { background:#544575; border-color:#a99acb; }
  .hs-card-sticker.hs-masked-sticker { border-style:dashed; }
  .hs-card-sticker small { font-size:9px; color:#fcd98f; }
  #hs-grid.hs-dragging .card.selected { box-shadow:0 0 0 2px #6ee7b7; }
  #hs-grid.hs-dragging .card:not(.selected) { opacity:.65; }
  .hs-assignable { cursor:grab; }
  .hs-field-heading { display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .hs-leg-toggle { flex:none; padding:5px 9px; border:1px solid #8aabcf; border-radius:4px; color:#e6f1ff; background:#263d58; cursor:pointer; font-size:11px; }
  .hs-leg-toggle[aria-pressed="true"] { background:#315d79; border-color:#8de6cd; }
  .hs-leg-toggle:disabled { opacity:.5; cursor:not-allowed; }
  .hs-leg-workflow { margin-top:8px; padding:10px; border:1px solid #6986a1; background:#1d2b3b; border-radius:4px; }
  .hs-leg-workflow h4 { margin:10px 0 4px; color:#e3efff; }
  .hs-leg-workflow p { margin:5px 0; font-size:12px; }
  .hs-leg-note, .hs-leg-prompt { color:#b6c9df; }
  .hs-leg-error { color:#ffb4ae; white-space:pre-wrap; }
  .hs-leg-preview { background:#152534; border-left:3px solid #78d7b3; padding:7px; color:#e7fff4; }
  .hs-leg-options { display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }
  .hs-leg-options button { max-width:100%; white-space:normal; text-align:left; }
  .hs-leg-actions { display:flex; gap:8px; margin-top:10px; }
  .hs-leg-actions button, .hs-leg-workflow > button { padding:5px 9px; }
  .hs-leg-workflow label { display:block; margin:6px 0; }
  .hs-leg-workflow select { color:var(--text); background:#10151d; border:1px solid #71859a; padding:4px; }

  #hs-active { flex-basis:100%; padding:7px 10px; margin:4px 0; background:#16475d; color:#fff; border:1px solid #7dd3fc; border-radius:5px; font-size:12px; overflow-wrap:anywhere; }
  #hs-active[hidden] { display:none; }
  #hs-active button { margin-left:8px; padding:2px 7px; }
  .hs-plate .hs-activate, .hs-locked .hs-activate { flex:none; padding:3px 7px; border-left:1px solid #ffffff55 !important; font-size:18px; line-height:1; }
  .hs-activate[aria-pressed='true'] { background:#facc15 !important; color:#111827 !important; }
  .hs-activate:focus-visible { outline:2px solid #fff; outline-offset:-2px; }
  .hs-match-count { font-size:10px; opacity:.85; white-space:nowrap; }
  #hs-image-name { color:#cbd5e1; font-size:12px; overflow-wrap:anywhere; }
  .hs-template { min-width:0; overflow:auto; padding:10px 16px 30px; }
  #hs-completion { margin:8px 0; color:#dbeafe; font-size:12px; }
  #hs-completion-bar { height:8px; background:#303a49; border-radius:5px; overflow:hidden; margin-top:5px; }
  #hs-completion-fill { height:100%; background:#55b793; width:0; }
  #hs-completion-detail { margin:5px 0; }
  .hs-view-controls { display:flex; align-items:center; flex-wrap:wrap; gap:8px; position:sticky; top:-10px; z-index:2; padding:10px 0; background:var(--bg); }
  #hs-mode { min-width:80px; text-align:center; font-weight:700; color:#dbeafe; }
  .hs-field { border:1px solid #374151; border-left:5px solid var(--hs-color); border-radius:7px; margin:9px 0; padding:10px; background:#191e28; }
  .hs-field h3 { margin:0 0 5px; font-size:12px; letter-spacing:.05em; color:#dbeafe; }
  .hs-current { margin:4px 0 9px; white-space:pre-wrap; overflow-wrap:anywhere; user-select:text; color:#f1f5f9; }
  .hs-current.hs-current-locked { color:#ffe34d; font-weight:700; }
  #hs-fields.hs-fields-loading { opacity:.65; }
  #hs-lexical-notice { position:fixed; right:12px; bottom:12px; z-index:30; max-width:min(28rem, 85vw); padding:8px 12px; background:#182630; border:1px solid #85c3ab; border-radius:6px; box-shadow:0 2px 8px #0008; }
  #hs-lexical-notice p { margin:0; }
  .hs-lock-hint, .hs-empty { font-size:11px; color:#aebaca; }
  .hs-plates { display:flex; flex-wrap:wrap; gap:6px; margin:5px 0; }
  .hs-plate, .hs-locked { display:inline-flex; align-items:stretch; border:1px solid #9aabc1; border-radius:6px; overflow:hidden; background:var(--hs-color); max-width:100%; }
  .hs-plate.hs-alternative { background:#8c2530; border-color:#f19da3; }
  .hs-plate button, .hs-locked button { background:transparent; border:0; border-radius:0; color:#fff; }
  .hs-plate button:hover, .hs-locked button:hover { background:#ffffff22; }
  .hs-choose { text-align:left; white-space:normal; overflow-wrap:anywhere; }
  .hs-plate:not(.hs-lexical) > .hs-choose { min-width:0; }
  /* Keep lexical cards compact: metadata and navigation wrap underneath the text. */
  .hs-suggestions { align-items:flex-start; }
  .hs-plate.hs-lexical { display:flex; flex-direction:column; flex:0 1 18rem; min-width:0; max-width:min(18rem, 100%); background:#45e86a; border-color:#91ffac; color:#082b12; }
  .hs-plate.hs-lexical.hs-alternative { border:2px solid #f87171; box-shadow:inset 0 0 0 1px #9f1239; }
  .hs-plate.hs-lexical button { color:#082b12; }
  .hs-plate.hs-lexical button:hover { background:#087c3033; }
  .hs-plate.hs-lexical button:focus-visible { outline:2px solid #082b12; outline-offset:-2px; }
  .hs-lexical .hs-choose { width:100%; min-width:0; }
  .hs-lexical-controls { display:flex; flex-wrap:wrap; align-items:center; gap:3px; padding:0 6px 4px; }
  .hs-plate .hs-lexical-controls button { flex:0 0 auto; padding:2px 7px; border:1px solid #14632e; border-radius:4px; line-height:1.2; }
  .hs-lexical-conflict { display:block; padding:4px 8px 0; color:#780b1b; font-size:11px; font-weight:700; }
  .hs-tier-controls { display:inline-flex; flex:none; align-self:center; }
  .hs-plate .hs-tier-controls button { padding:4px 6px; border-left:1px solid #ffffff55; }
  .hs-dismiss, .hs-locked button { flex:none; border-left:1px solid #ffffff55 !important; font-size:17px; padding:3px 8px; }
  .hs-locked { align-items:center; background:#255746; font-size:12px; }
  .hs-locked .hs-lock-apply { flex:1 1 auto; min-width:0; border-left:0 !important; font-size:12px; padding:6px 8px; text-align:left; overflow-wrap:anywhere; }
  .hs-locked .hs-lock-apply:disabled { opacity:1; color:#e5f4ee; cursor:default; }
  .hs-locked.hs-flippable { cursor:grab; }
  .hs-flip-grip { padding:0 4px; color:#c0f4e0; font-weight:bold; }
  #hs-grid .card.hs-flip-over { outline:3px solid #6ee7b7; outline-offset:-3px; }

  #hs-training-log { white-space:pre-wrap; user-select:text; font-size:11px; }
  @media (max-width:800px) { .hs-layout { grid-template-columns:1fr; grid-template-rows:minmax(200px, 45%) 1fr; } }
</style>
</head>
<body>

<header>
  <input type="text" id="folder-input" placeholder="Paste dataset folder path (e.g. C:\path\to\images)...">
  <button class="primary" onclick="loadFolder()">Load Folder</button>
  <button id="reboot-btn" onclick="rebootApp()" title="Restart the application and reopen the current folder">Reboot</button>
  <span id="reboot-status" role="status" aria-live="polite" style="font-size:12px;color:var(--muted)"></span>
  <button class="tab-btn active" id="tab-camera" onclick="setTab('camera')">CO</button>
  <button class="tab-btn" id="tab-pose" onclick="setTab('pose')">Pose</button>
  <button class="tab-btn" id="tab-headstart" onclick="setTab('headstart')">Head Start</button>
  <button class="tab-btn" id="tab-pose-actions" onclick="setTab('pose-actions')">Pose Actions</button>
  <button id="open-image-viewer" type="button" onclick="openImageViewer()" hidden>Open image viewer</button>
  <span id="image-viewer-status" role="status" aria-live="polite" hidden></span>
  <button class="tab-btn" id="tab-group" onclick="setTab('group')" title="Drag selected Pose images here">Group</button>
  <button id="move-group-btn" onclick="routeSelectedGroup(true)" hidden>Move to Group</button>
  <button class="tab-btn" id="tab-beauty" onclick="setTab('beauty')">3. Beauty</button>
  <button class="tab-btn" id="tab-race" onclick="setTab('race')">4. Race &amp; Skin</button>
  <button class="tab-btn" id="tab-production" onclick="setTab('production')">5. Photo &amp; Shoot</button>
  <button onclick="selectAllVisible()">Select All</button>
  <button onclick="clearSelection()">Clear</button>
  <button type="button" id="send-back-btn" onclick="sendBackSelected()" title="Send selected images back to the previous level" disabled>Send Back</button>
  <button onclick="resetSelected()">Reset Selected</button>
  <button onclick="undoAction()" id="undo-btn" disabled>Undo (Ctrl+Z)</button>
  <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:5px;">
    Size <input type="range" min="120" max="340" value="190" oninput="setThumbSize(this.value)">
  </label>
  <button type="button" id="duplicate-names-btn" onclick="previewDuplicateNames()">Find duplicate names</button>
  <button class="primary" onclick="exportTxt()">Export .txt</button>
</header>

<div class="node-bar" id="node-bar"></div>
  <div class="filter-bar" id="filter-bar"></div>
  <div class="identity-launcher-row"><span id="update-info" role="status" hidden></span><button type="button" id="identity-library-tab" class="identity-library-tab" onclick="openIdentityLibrary()">Recurring identities · 0</button></div>

  <div class="workspace">
  <div class="sidebar">
    <div class="sidebar-header">
      <div class="sidebar-title-row">
        <h3 id="node-title">No Node Selected</h3>
        <button type="button" id="node-speech-toggle" class="node-speech-toggle" aria-pressed="false"
                aria-label="Speak node prompts is off" title="Use the browser's built-in speech to announce each new node prompt">🔇 Prompts off</button>
        <select id="node-speech-rate" class="node-speech-rate" aria-label="Node prompt speech speed" title="Speech speed">
          <option value="1">1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option>
          <option value="1.75">1.75×</option><option value="2">2×</option>
        </select>
      </div>
      <p id="node-prompt">Load a folder to begin sorting.</p>
    </div>
    <section id="camera-shot-modifiers" class="camera-shot-modifiers" aria-label="Camera shot modifiers" hidden></section>
    <div class="bucket-list" id="bucket-list"></div>
  </div>

  <div class="grid-wrap" id="grid-wrap">
    <div class="grid" id="grid"></div>
  </div>

  <div class="inspector">
    <div class="inspector-header">
      <span id="inspector-title">Compiled Caption Preview</span>
      <span id="sel-count" style="color:var(--muted);font-weight:400;">0 selected</span>
    </div>
    <label class="secondary-panel-picker" id="secondary-picker" hidden>Right panel
      <select id="secondary-view" aria-label="Right panel view"></select>
    </label>
    <label class="secondary-panel-picker" id="caption-mode-picker" hidden>Caption view
      <select id="caption-mode" aria-label="Caption preview or suggestions">
        <option value="preview">Caption preview</option>
        <option value="suggestions">Suggestions</option>
      </select>
    </label>
    <div class="secondary-panel" id="secondary-panel" hidden>
      <div class="sidebar-header"><h3 id="secondary-title"></h3><p id="secondary-prompt"></p></div>
      <div class="bucket-list" id="secondary-list"></div>
    </div>
    <div id="workflow-suggestions" class="workflow-suggestions" aria-live="polite" hidden></div>
    <div class="inspector-body" id="inspector-body">Select an image to preview its compiled 6-field T5 caption.</div>
    <details class="inline-search" id="inline-search">
      <summary>Find a previous choice</summary>
      <label for="inline-query">Search choices</label>
      <input id="inline-query" type="search" placeholder="Search choices, or /branch" autocomplete="off" disabled>
      <div class="inline-search-hint" id="inline-search-hint">Select exactly one image.</div>
      <div class="inline-search-results" id="inline-search-results" aria-live="polite"></div>
    </details>
  </div>
</div>

<div id="headstart-panel" hidden>
  <div class="hs-toolbar">
    <label class="hs-model-path">Trusted model <input class="hs-model-path" id="hs-model" type="text" aria-label="Trained model path"></label>
    <button type="button" class="primary" id="hs-predict">Get suggestions for all images</button>
    <button type="button" id="hs-open-library">Open node library</button>
    <span id="hs-cache-status" class="hs-empty" role="status"></span>
    <button type="button" id="hs-stop" hidden>Stop after current batch</button>
    <label>Min examples <input id="hs-min-count" type="number" min="2" max="100" value="3" style="width:60px"></label>
    <button type="button" id="hs-add-folder">Add captioned folder</button>
    <button type="button" id="hs-generate-vectors">Generate folder vectors</button>
    <button type="button" id="hs-import-cache">Import old caches</button>
    <button type="button" id="hs-train">Retrain pooled model</button>
  </div>
  <div id="hs-status" role="status">Select an image and request suggestions. Only trust model files you created or trust.</div>
  <div id="hs-progress" role="progressbar" aria-label="Learning progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" title="Progress is based on completed stages, not elapsed time" hidden>
    <div id="hs-progress-fill"></div><span id="hs-progress-label">Starting — 0%</span>
  </div>
  <div class="hs-layout">
    <div class="hs-image-column"><div class="grid" id="hs-grid" aria-label="Head Start images"></div>
      <p class="choice-hint">Click an image; Ctrl-click or, with no active plate, Shift-click to toggle individual images. Drag a box to select a batch. With an active plate, Shift-click an image to apply it without changing the selection. Pose is not used on group images.</p>
      <details><summary>Training log</summary><pre id="hs-training-log"></pre></details>
    </div>
    <div class="hs-template">
      <div class="hs-view-controls"><strong>Suggestions</strong>
        <button type="button" id="hs-prev-mode" aria-label="Previous suggestion model">◀</button>
        <span id="hs-mode" aria-live="polite">Pose</span>
        <button type="button" id="hs-next-mode" aria-label="Next suggestion model">▶</button>
        <button type="button" id="hs-restore">Restore dismissed</button>
        <span class="hs-empty">Click to lock · activate ○ then Shift-click images · drag a locked ↔ to flip · red marks an alternative</span>
        <div id="hs-active" hidden role="status"><span id="hs-active-label"></span><button type="button" id="hs-deactivate">Deactivate</button></div>
      </div>
      <p id="hs-image-name"></p>
      <div id="hs-completion" hidden><strong id="hs-completion-label"></strong>
        <div id="hs-completion-bar" role="progressbar" aria-label="Required workflow completion" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div id="hs-completion-fill"></div></div>
        <p class="hs-empty" id="hs-completion-detail"></p>
      </div>
      <p class="choice-hint" id="hs-image-warning"></p>
      <div id="hs-lexical-notice" hidden><p class="choice-hint" id="hs-lexical-status" role="status"></p><button type="button" id="hs-lexical-retry" hidden>Retry lexical update</button></div>
      <div id="hs-fields"></div>
    </div>
  </div>
</div>

<section id="identity-library-page" hidden aria-label="Identity library">
  <header class="identity-library-header">
    <button type="button" id="identity-back" onclick="identityBack()">← Back to app</button>
    <div><h1>Identity Library</h1><p id="identity-page-count">0 recurring · 0 detected in this dataset</p></div>
    <button type="button" id="identity-scan-btn">Scan loaded dataset</button>
    <button type="button" onclick="openImageViewer()">Open image viewer</button>
  </header>
  <p id="identity-page-status" role="status" aria-live="polite"></p>
  <div id="identity-gallery-view">
    <div id="identity-reviews"></div>
    <div class="identity-tools">
    <div class="identity-subtabs">
      <button type="button" id="identity-tab-unassigned" aria-pressed="true" onclick="setIdentityTab('unassigned')">Unassigned</button>
      <button type="button" id="identity-tab-assigned" aria-pressed="false" onclick="setIdentityTab('assigned')">Assigned</button>
      <button type="button" id="identity-tab-group" aria-pressed="false" onclick="setIdentityTab('group')">Group</button>
    </div>
    <label>Show <select id="identity-min" onchange="setIdentityMinimum(this.value)">
      <option value="2">everyone (2+ images)</option><option value="3">3+ images</option><option value="4">4+ images</option>
      <option value="5">5+ images</option><option value="10">10+ images</option><option value="20">20+ images</option>
    </select></label>
    </div>
    <div class="identity-gallery-layout">
      <aside class="identity-race-sidebar" id="identity-race-plates" aria-label="Race categories">
      </aside>
      <div>
        <div id="identity-gallery-cards" class="identity-gallery-grid"></div>
        <p id="identity-gallery-empty" class="choice-hint" hidden>No recurring identities in this dataset yet. Scan to find identities appearing in at least two images.</p>
      </div>
    </div>
  </div>
  <section id="identity-detail-view" hidden>
    <h2 id="identity-detail-title"></h2>
    <p id="identity-detail-label" class="choice-hint"></p>
    <button type="button" id="identity-burst-shoot">Mark as Burst Shoot</button>
    <button type="button" id="identity-ungroup" hidden>Ungroup</button>
    <div id="identity-detail-layout" class="identity-gallery-layout">
      <aside class="identity-race-sidebar" id="identity-sort-plates" aria-label="Sort this identity's images"></aside>
      <div id="identity-occurrence-grid"></div>
    </div>
  </section>
  <aside id="identity-hover" hidden aria-hidden="true"></aside>
</section>
<div id="marquee"></div>
<div id="drag-ghost"></div>
<div id="pose-hover-label" class="pose-hover-label" hidden aria-hidden="true"></div>

<script src="/suggestion-tiers.js"></script>
<script src="/headstart.js"></script>
<script>
let initialWorkspaceReady = Promise.resolve();
let rebooting = false;
let state = {
  folder: "",
  images: [],
  items: {},
  tab: "camera",
  activeNode: null,
  activeFilter: null,
  selected: new Set(),
  canUndo: false,
  groupMacroOptions: {},
  groupSimpleInteractionCaptions: {},
  groupPairActionSuggestions: {},
  groupPairPostureConflicts: {},
  groupCustomModules: {cohesion: [], macro_interaction: [], action_detail: []},
  groupCustomModuleReference: '',
  appearanceSchema: {races: [], groups: [], tabs: [], colors: {}, race_skin_groups: [], skin_tone_restrictions: {}},
  cameraShotModifiers: {},
};

// The viewer is user-opened and reused; clicks never move, resize or focus it.
let imageViewerWindow = null, viewerImage = '';
function sendViewerImage() {
  if (!imageViewerWindow || imageViewerWindow.closed) return;
  imageViewerWindow.postMessage({type: 'convention-viewer-image', image: viewerImage,
    cache: imageCacheToken}, location.origin);
}
function openImageViewer() {
  // The toolbar status line is covered while the identity library is open.
  const status = document.getElementById(document.getElementById('identity-library-page').hidden ? 'image-viewer-status' : 'identity-page-status');
  if (imageViewerWindow && !imageViewerWindow.closed) {
    sendViewerImage(); imageViewerWindow.focus(); return;
  }
  imageViewerWindow = window.open('/image-viewer', 'convention-image-viewer', 'popup,width=600,height=900');
  if (!imageViewerWindow) { status.textContent = 'Allow pop-ups to open the image viewer.'; return; }
  status.textContent = '';
  // The viewer requests the most recent image after its page finishes loading.
}
window.addEventListener('message', event => {
  if (event.origin === location.origin && event.source === imageViewerWindow &&
      event.data?.type === 'convention-viewer-ready') sendViewerImage();
});
function showClickedImageInViewer(image) {
  viewerImage = image;
  sendViewerImage();
}

// A group is sorted as one macro object; each selected plate advances a batch.
let groupDirty = false, groupDraft = null, groupDraftImage = null, groupDraftFolder = null;
let groupBatchPending = false;
const GROUP_STEPS = ['count', 'male_position', 'root', 'formation', 'macro_interaction', 'action_detail', 'density', 'done'];
const GROUP_LABELS = {count: 'Model count', male_position: 'Male model?', root: 'Group posture / context', formation: 'Group configuration', macro_interaction: 'Interaction (optional)', action_detail: 'Action Detail (optional)', density: 'Density (optional)', done: 'Completed'};
let groupShowAllActions = false;
let groupShowDetailedPlates = false;
let groupShowAllConfigurations = false;
function confirmGroupDiscard() { return true; }
function groupImages() { return Array.from(state.selected).filter(img => isImageVisible(img)); }
function groupCounts() {
  const counts = {};
  for (const img of state.images) {
    const item = state.items[img];
    if (item.state.group_mode) counts[item.group_step] = (counts[item.group_step] || 0) + 1;
  }
  return counts;
}
function groupDefaultStep() { const counts = groupCounts(); return GROUP_STEPS.find(step => counts[step]) || 'count'; }
async function groupBatch(operation, extra = {}, images = groupImages()) {
  if (!images.length || groupBatchPending) return;
  groupBatchPending = true;
  const list = document.getElementById('bucket-list'); list.classList.add('loading-options');
  try {
    const data = await api('/api/group_batch', {images, stage: state.activeNode, operation, ...extra});
    for (const image of images) state.selected.delete(image);
    syncState(data);
  } catch (_) { list.classList.remove('loading-options'); }
  finally { groupBatchPending = false; }
}
function groupButton(list, label, id, fn, description = '', color = null) {
  const b = document.createElement('button'); b.type = 'button'; b.className = 'bucket bucket-target'; b.dataset.optId = id;
  if (color !== null) b.dataset.colorSlot = String(color);
  const name = document.createElement('strong'); name.textContent = label; b.appendChild(name);
  if (description) { const d = document.createElement('span'); d.className = 'bucket-desc'; d.textContent = description; b.appendChild(d); }
  b.onclick = fn; list.appendChild(b); return b;
}
function groupOptionHoverText(stage, opt) {
  if (opt.id.startsWith('custom_')) return opt.caption;
  if (stage === 'macro_interaction') {
    const images = groupImages();
    const simple = images.length && images.every(img => state.items[img].state.group_macro?.caption_style === 'pose_only_v1');
    return (simple && state.groupSimpleInteractionCaptions[opt.id]) || opt.caption || opt.description;
  }
  return opt.pose_text || opt.description || opt.caption;
}
const expandedGroupInteractionVariations = new Set();
function renderGroupChoice(list, opt, index, children = []) {
  if (state.activeNode === 'macro_interaction' && opt.variant_only) {
    const row = document.createElement('div'); row.className = 'action-variant-row'; list.appendChild(row);
    const toggle = () => { if (expandedGroupInteractionVariations.has(opt.id)) expandedGroupInteractionVariations.delete(opt.id); else expandedGroupInteractionVariations.add(opt.id); renderBuckets(); };
    const button = groupButton(row, opt.label, `group-choice-${opt.id}`, toggle, '', index % 22);
    button.classList.remove('bucket-target');
    attachPlateHover(button, 'Choose hips or glutes', `group-choice-detail-${opt.id}`, opt.label);
    const arrow = document.createElement('button'); arrow.type = 'button'; arrow.className = 'action-variant-toggle';
    const expanded = expandedGroupInteractionVariations.has(opt.id); arrow.textContent = expanded ? '▴' : '▾';
    arrow.setAttribute('aria-label', `Variations of ${opt.label}`); arrow.setAttribute('aria-expanded', String(expanded)); arrow.onclick = toggle; row.appendChild(arrow);
    if (expanded) {
      const sub = document.createElement('div'); sub.className = 'action-variant-list'; list.appendChild(sub);
      for (const child of children) renderGroupChoice(sub, child, index);
    }
    return;
  }
  const custom = opt.id.startsWith('custom_');
  const button = groupButton(list, opt.label, `group-choice-${opt.id}`, () => chooseGroupOption(opt.id), '', index % 22);
  if (custom) button.classList.add('custom-module-plate');
  attachPlateHover(button, groupOptionHoverText(state.activeNode, opt), `group-choice-detail-${state.activeNode}-${opt.id}`, opt.label);
}
function groupContext(macro) {
  return ['kneel_front_toward', 'kneel_front_away'].includes(macro.root) ? 'mixed_level' : macro.root;
}
function groupOptionFits(stage, option, macro) {
  if (['formation', 'cohesion'].includes(stage) && option.contexts?.length && !option.contexts.includes(groupContext(macro))) return false;
  if (stage === 'cohesion') {
    const formation = macro.structure || macro.formation;
    if (option.requires_formations?.length && !option.requires_formations.includes(formation)) return false;
    if (option.exclude_formations?.includes(formation)) return false;
  }
  return true;
}
function groupConfigurationOptionFits(stage, option, macro) {
  if (stage === 'cohesion' && ['trio_flankers_facing_middle', 'trio_flankers_back_to_middle'].includes(option.id) && !macro.structure && !macro.formation) {
    return groupOptionFits(stage, {...option, requires_formations: []}, macro);
  }
  return groupOptionFits(stage, option, macro);
}
function renderGroupBuckets(titleEl, promptEl, listEl) {
  listEl.classList.remove('loading-options'); listEl.replaceChildren();
  const stage = state.activeNode || 'count'; titleEl.textContent = GROUP_LABELS[stage] || 'Group';
  promptEl.textContent = ['action_detail', 'done'].includes(stage) ? 'Add action details without changing the base Interaction. Camera and framing stay in Camera.' : 'Select images and click or drag them onto a group-level choice. Camera and framing stay in Camera.';
  const selected = groupImages();
  const note = document.createElement('p'); note.className = 'choice-hint';
  note.textContent = stage === 'action_detail' ? 'Add multiple details to images, then Continue.' : stage === 'done' ? 'Add or remove action details without reopening, or reopen a step below.' : selected.length ? `${selected.length} selected. A choice advances the whole batch.` : 'Select a batch, then choose a plate.';
  listEl.appendChild(note);
  if (!state.images.some(img => state.items[img].state.group_mode)) {
    const info = document.createElement('p'); info.className = 'choice-hint';
    info.textContent = 'Drag images from Pose onto Group, or use Move to Group.'; listEl.appendChild(info); return;
  }
  const back = document.createElement('button'); back.type = 'button'; back.textContent = 'Return selected to Pose'; back.disabled = !selected.length;
  back.onclick = () => routeSelectedGroup(false); listEl.appendChild(back);
  if (selected.some(img => state.items[img].state.group_caption?.subjects?.length)) {
    const legacy = document.createElement('p'); legacy.className = 'choice-hint';
    legacy.textContent = 'Previous individual Group annotations are retained. Starting macro sorting changes the displayed caption; you can restore the previous caption.';
    listEl.appendChild(legacy);
    if (selected.every(img => state.items[img].state.group_caption?.subjects?.length))
      groupButton(listEl, 'Restore previous individual Group caption', 'group-restore-legacy', restoreLegacyGroup);
  }
  if (stage === 'count') {
    const countHint = document.createElement('p'); countHint.className = 'choice-hint'; countHint.textContent = 'For 4+ models, select the exact count so captions remain accurate.'; listEl.appendChild(countHint);
    for (let n = 2; n <= 12; n++) groupButton(listEl, `${n} models`, `group-count-${n}`, () => assignGroupCount(n), '', (n - 2) % 22);
  } else if (stage === 'male_position') {
    promptEl.textContent = 'Is there a male model? Choose No or his camera-relative position.';
    const hint = document.createElement('p'); hint.className = 'choice-hint';
    hint.textContent = 'Choose the man’s position. In a two-model image, the other model is described as female. Front is closest to the camera and back is farthest.'; listEl.appendChild(hint);
    for (const [id, label] of [['none', 'No'], ['middle', 'Middle'], ['left', 'Left'], ['right', 'Right'], ['upper', 'Upper'], ['lower', 'Lower'], ['front', 'Front'], ['back', 'Back']])
      {
        const button = groupButton(listEl, label, `group-male-choice-${id}`, () => chooseGroupMale(id));
        button.draggable = true; button.ondragstart = e => { e.dataTransfer.setData('application/x-group-male-choice', id); e.dataTransfer.effectAllowed = 'copy'; };
      }
    if (selected.some(img => (state.items[img].group_male_positions?.positions || []).length > 1))
      groupButton(listEl, 'Keep existing male positions', 'group-male-choice-keep', () => chooseGroupMale('keep'));
  } else if (stage === 'formation') {
    renderGroupConfiguration(listEl, selected.length ? selected : visibleImages(), selected);
  } else if (stage !== 'done') {
    // Mixed counts show only choices valid for every selected/visible count.
    const images = selected.length ? selected : visibleImages();
    const counts = [...new Set(images.map(img => state.items[img].group_count))];
    const byCount = state.groupMacroOptions[stage] || {};
    const first = byCount[String(counts[0])] || [];
    const macros = images.map(img => state.items[img].state.group_macro || {});
    const simpleView = macros.length && macros.every(m => m.caption_style === 'pose_only_v1');
    let options = first.filter(o => !o.legacy_only && (!simpleView || groupShowDetailedPlates || !o.simple_hidden) && counts.every(n => (byCount[String(n)] || []).some(x => x.id === o.id)) &&
      (groupShowAllConfigurations && ['formation', 'cohesion'].includes(stage) || macros.every(m => groupOptionFits(stage, o, m))));
    if (stage === 'formation' || stage === 'cohesion') {
      const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'grab-plate-config';
      toggle.textContent = groupShowAllConfigurations ? 'Show context suggestions' : 'Other / Show All configurations';
      toggle.setAttribute('aria-pressed', String(groupShowAllConfigurations));
      toggle.onclick = () => { groupShowAllConfigurations = !groupShowAllConfigurations; renderBuckets(); }; listEl.appendChild(toggle);
    }
    if (stage === 'formation') {
      const hint = document.createElement('p'); hint.className = 'choice-hint';
      hint.textContent = 'Choose a floor plan or a structural configuration. They are saved separately: reopen this step to add or change the other.'; listEl.appendChild(hint);
      if (selected.some(img => !!state.items[img].state.group_macro?.structure))
        groupButton(listEl, 'Clear structural configuration', 'group-choice-clear_structure', () => chooseGroupOption('clear_structure'));
    }
    if (['cohesion', 'macro_interaction'].includes(stage)) {
      renderCustomGroupModuleControls(listEl, stage);
      const custom = (state.groupCustomModules[stage] || []).filter(module => images.every(img => {
        const item = state.items[img], counts = module.counts?.length ? module.counts : (module.pair_only ? [2] : []);
        return (!counts.length || counts.includes(item.group_count)) &&
          (stage === 'macro_interaction' && groupShowAllActions || !module.contexts?.length || module.contexts.includes(groupContext(item.state.group_macro || {})));
      }));
      options.push(...custom);
    }
    // Built-in and custom choices share one alphabetical list; keep Skip last.
    if (['cohesion', 'macro_interaction'].includes(stage)) options.sort((a, b) =>
      (a.id === 'unspecified' ? 1 : b.id === 'unspecified' ? -1 : a.label.localeCompare(b.label, undefined, {sensitivity: 'base'})));
    if (stage === 'macro_interaction') {
      if (simpleView) {
        const details = document.createElement('button'); details.type = 'button'; details.className = 'grab-plate-config';
        details.textContent = groupShowDetailedPlates ? 'Hide detailed plates' : 'Show detailed plates'; details.setAttribute('aria-pressed', String(groupShowDetailedPlates));
        details.onclick = () => { groupShowDetailedPlates = !groupShowDetailedPlates; renderBuckets(); }; listEl.appendChild(details);
      }
      const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'grab-plate-config';
      toggle.textContent = groupShowAllActions ? 'Show suggested for context' : 'Other / Show All';
      toggle.setAttribute('aria-pressed', String(groupShowAllActions));
      toggle.onclick = () => { groupShowAllActions = !groupShowAllActions; renderBuckets(); }; listEl.appendChild(toggle);
      if (!groupShowAllActions) options = options.filter(o => !o.contexts?.length || macros.every(m => o.contexts.includes(groupContext(m))));
      const orientations = [...new Set(macros.map(m => m.cohesion || ''))];
      const suggestions = orientations.map(id => state.groupPairActionSuggestions[id] || []);
      const recommended = options.filter(o => suggestions.length && suggestions.every(a => a.includes(o.id)));
      if (recommended.length) {
        const h = document.createElement('h4'); h.className = 'group-heading'; h.textContent = 'Suggested for this orientation'; listEl.appendChild(h);
        recommended.forEach((opt, i) => renderGroupChoice(listEl, opt, i));
      }
      const rest = document.createElement('h4'); rest.className = 'group-heading';
      rest.textContent = groupShowAllActions ? 'All interactions for this count' : 'Interactions for this context'; listEl.appendChild(rest);
      options.filter(o => !o.parent_id && !recommended.includes(o)).forEach((opt, i) => renderGroupChoice(listEl, opt, i, options.filter(child => child.parent_id === opt.id)));
    } else if (stage !== 'action_detail') options.forEach((opt, i) => renderGroupChoice(listEl, opt, i));
  } else {
    const info = document.createElement('p'); info.className = 'choice-hint'; info.textContent = 'Select images to revisit a step without clearing later choices.'; listEl.appendChild(info);
  }
  if (['action_detail', 'done'].includes(stage)) renderGroupActionDetails(listEl, selected.length ? selected : visibleImages(), stage);
  const eligible = selected.length && selected.every(img => !!state.items[img].state.group_macro);
  if (eligible) {
    const h = document.createElement('h4'); h.className = 'group-heading'; h.textContent = 'Reopen a step'; listEl.appendChild(h);
    for (const [id, label] of Object.entries(GROUP_LABELS)) {
      if (id !== 'done' && id !== stage && (id !== 'male_position' || selected.every(img => state.items[img].group_count <= 4))) groupButton(listEl, label, `group-reopen-${id}`, () => groupBatch('reopen', {value: id}));
    }
  } else if (stage === 'done' && selected.length) {
    groupButton(listEl, 'Start macro sorting', 'group-reopen-count', () => groupBatch('reopen', {value: 'count'}));
  }
}
function renderGroupConfiguration(list, images, selected) {
  const hint = document.createElement('p'); hint.className = 'choice-hint';
  hint.textContent = 'Choose one configuration. The image then moves to Action Detail, where you can add contact and other modifiers.';
  list.appendChild(hint);
  const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'grab-plate-config';
  toggle.textContent = groupShowAllConfigurations ? 'Show context suggestions' : 'Other / Show All configurations';
  toggle.setAttribute('aria-pressed', String(groupShowAllConfigurations));
  toggle.onclick = () => { groupShowAllConfigurations = !groupShowAllConfigurations; renderBuckets(); }; list.appendChild(toggle);
  renderCustomGroupModuleControls(list, 'cohesion');
  const macros = images.map(img => state.items[img].state.group_macro || {});
  const counts = [...new Set(images.map(img => state.items[img].group_count))];
  const choices = [];
  for (const scope of ['formation', 'cohesion']) {
    const byCount = state.groupMacroOptions[scope] || {};
    const first = byCount[String(counts[0])] || [];
    for (const opt of first) {
      if (opt.id === 'unspecified' || opt.legacy_only || !counts.every(n => (byCount[String(n)] || []).some(o => o.id === opt.id))) continue;
      if (opt.relative && opt.requires_formations?.length && !macros.every(m => opt.requires_formations.includes(m.structure || m.formation))) continue;
      if (!groupShowAllConfigurations && !macros.every(m => groupConfigurationOptionFits(scope, opt, m))) continue;
      choices.push({scope, opt});
    }
  }
  for (const opt of state.groupCustomModules.cohesion || []) {
    if (images.every(img => {
      const item = state.items[img], counts = opt.counts?.length ? opt.counts : (opt.pair_only ? [2] : []);
      return (!counts.length || counts.includes(item.group_count)) && (!opt.contexts?.length || opt.contexts.includes(groupContext(item.state.group_macro || {})));
    })) choices.push({scope:'cohesion', opt});
  }
  choices.sort((a,b) => a.opt.label.localeCompare(b.opt.label, undefined, {sensitivity:'base'}));
  for (const [index, {scope, opt}] of choices.entries()) {
    const custom = opt.id.startsWith('custom_');
    const button = groupButton(list, opt.label, `group-choice-${opt.id}`, () => chooseGroupConfiguration(scope, opt.id), '', index % 22);
    button.dataset.group = scope;
    button.draggable = true; button.ondragstart = e => { e.dataTransfer.setData('application/x-group-configuration', JSON.stringify({scope, value:opt.id})); e.dataTransfer.effectAllowed = 'copy'; };
    if (custom) button.classList.add('custom-module-plate');
    attachPlateHover(button, groupOptionHoverText(scope, opt), `group-choice-detail-${scope}-${opt.id}`, opt.label);
    const matches = selected.map(img => {
      const macro = state.items[img].state.group_macro || {};
      return scope === 'formation' && opt.pose_text ? macro.structure === opt.id : macro[scope] === opt.id;
    });
    if (matches.length) {
      const all = matches.every(Boolean), some = matches.some(Boolean);
      button.setAttribute('aria-pressed', some && !all ? 'mixed' : String(all));
      button.classList.toggle('current-choice', all);
    }
  }
  groupButton(list, 'Skip configuration', 'group-configuration-continue', () => groupBatch('continue'));
}
const GROUP_MALE_AXES = {left_right: ['left', 'middle', 'right'], front_back: ['front', 'middle', 'back'], upper_lower: ['upper', 'middle', 'lower']};
const GROUP_MALE_LABELS = {left: 'Left', middle: 'Middle', right: 'Right', front: 'Front', back: 'Back', upper: 'Upper', lower: 'Lower'};
function isGroupActionView() { return state.tab === 'group' && ['action_detail', 'done'].includes(state.activeNode); }
function askGroupContact(label) {
  const answer = prompt(`Does the custom detail "${label}" describe physical contact? Enter contact or non-contact.`);
  if (answer === null) return null;
  const kind = answer.trim().toLowerCase();
  if (!['contact', 'non-contact'].includes(kind)) { alert('Enter contact or non-contact. No choice was applied.'); return null; }
  return kind === 'contact';
}
let groupActionAxis = 'left_right', groupActionPerformers = [], groupPerformerMenuOpen = false, groupActionGroupMenuOpen = false;
const groupActionNumberModes = {};
function selectedGroupPerformers() {
  return groupActionPerformers.length ? {mode: 'positions', axis: groupActionAxis, positions: [...groupActionPerformers]} : {mode: 'all'};
}
function renderGroupPerformers(list) {
  const panel = document.createElement('details'); panel.className = 'group-performers'; panel.open = groupPerformerMenuOpen;
  panel.ontoggle = () => { if (panel.isConnected) groupPerformerMenuOpen = panel.open; };
  const heading = document.createElement('summary'); panel.appendChild(heading);
  function updateHeading() { heading.textContent = 'Model-specific actions — ' + (groupActionPerformers.length ? groupActionPerformers.map(p => GROUP_MALE_LABELS[p]).join(' + ') : 'All models'); }
  updateHeading();
  const content = document.createElement('div'); content.className = 'group-performer-content'; panel.appendChild(content);
  const label = document.createElement('label'); label.textContent = 'Position view: ';
  const select = document.createElement('select'); select.setAttribute('aria-label', 'Action performer view');
  for (const [value, text] of [['left_right','Left / right'], ['front_back','Front / back (camera depth)'], ['upper_lower','Upper / lower']]) {
    const option = document.createElement('option'); option.value = value; option.textContent = text; select.appendChild(option);
  }
  select.value = groupActionAxis;
  select.onchange = () => { groupActionAxis = select.value; groupActionPerformers = groupActionPerformers.filter(p => p === 'middle'); renderBuckets().then(() => document.querySelector('.group-performers select')?.focus({preventScroll:true})); };
  label.appendChild(select); content.appendChild(label);
  const controls = document.createElement('div'); controls.className = 'group-performer-options';
  for (const value of ['all', ...GROUP_MALE_AXES[groupActionAxis]]) {
    const button = document.createElement('button'); button.type = 'button'; button.dataset.performer = value;
    button.textContent = value === 'all' ? 'All models' : GROUP_MALE_LABELS[value];
    button.setAttribute('aria-pressed', String(value === 'all' ? !groupActionPerformers.length : groupActionPerformers.includes(value)));
    button.onclick = () => {
      if (value === 'all') groupActionPerformers = [];
      else if (groupActionPerformers.includes(value)) groupActionPerformers = groupActionPerformers.filter(p => p !== value);
      else groupActionPerformers.push(value);
      updateHeading();
      for (const choice of controls.querySelectorAll('button')) {
        const v = choice.dataset.performer;
        choice.setAttribute('aria-pressed', String(v === 'all' ? !groupActionPerformers.length : groupActionPerformers.includes(v)));
      }
    };
    controls.appendChild(button);
  }
  content.appendChild(controls); list.appendChild(panel);
}
function groupActionStickerLabel(action) {
  const name = action.label || action.caption;
  if (!action.model_specific) return name;
  const scope = action.performers || {mode:'all'};
  return name + ' · ' + (scope.mode === 'all' ? 'All models' : (scope.positions || []).map(p => GROUP_MALE_LABELS[p] || p).join(' + '));
}
// One modal per application: every slash group requires an explicit choice.
let interactionChoicePending = false;
function chooseInteractionVariants(groups, label) {
  return new Promise(resolve => {
    const dialog = document.createElement('dialog'); dialog.className = 'interaction-variants-dialog';
    dialog.setAttribute('aria-labelledby', 'interaction-variant-title');
    const title = document.createElement('h2'); title.id = 'interaction-variant-title'; title.textContent = 'Choose interaction variations'; dialog.appendChild(title);
    const intro = document.createElement('p'); intro.textContent = `Choose the wording for ${label}. The same choices apply to the selected images.`; dialog.appendChild(intro);
    const form = document.createElement('form');
    groups.forEach((group, index) => {
      const field = document.createElement('fieldset'), legend = document.createElement('legend'); legend.textContent = `${group.kind === 'sentence' ? 'Sentence' : 'Word'} choice ${index + 1}`; field.appendChild(legend);
      const context = document.createElement('p'); context.className = 'variant-context'; context.textContent = group.context; field.appendChild(context);
      group.options.forEach((option, choice) => {
        const label = document.createElement('label'), input = document.createElement('input'); input.type = 'radio'; input.name = `variant-${index}`; input.value = String(choice); input.required = true;
        label.append(input, document.createTextNode(option)); field.appendChild(label);
      });
      form.appendChild(field);
    });
    const controls = document.createElement('div'); controls.className = 'variant-buttons';
    const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel'; cancel.onclick = () => dialog.close('cancel');
    const apply = document.createElement('button'); apply.type = 'submit'; apply.className = 'primary'; apply.textContent = 'Use choices';
    controls.append(cancel, apply); form.appendChild(controls); dialog.appendChild(form);
    form.onsubmit = event => { event.preventDefault(); dialog.close('apply'); };
    dialog.onclose = () => {
      const result = dialog.returnValue === 'apply' ? groups.map((group, index) => ({...group, choice:Number(form.querySelector(`input[name="variant-${index}"]:checked`).value)})) : null;
      dialog.remove(); resolve(result);
    };
    document.body.appendChild(dialog); dialog.showModal();
  });
}
async function collectInteractionVariants(request, label) {
  let choices = [];
  let preview = await api('/api/group_variant_options', request);
  if (preview.variant_groups.length) {
    const selected = await chooseInteractionVariants(preview.variant_groups, label);
    if (selected === null) return null;
    choices.push(...selected);
  }
  if (preview.more_variants) {
    preview = await api('/api/group_variant_options', {...request, variant_choices:choices});
    if (preview.variant_groups.length) {
      const selected = await chooseInteractionVariants(preview.variant_groups, label);
      if (selected === null) return null;
      choices.push(...selected);
    }
  }
  return choices;
}
async function setGroupActionTags(images, id = '', operation = 'add') {
  if (!images.length) return;
  const stage = state.activeNode;
  let detail_physical = null;
  const custom = operation === 'add' && (state.groupCustomModules.action_detail || []).find(m => m.id === id);
  if (custom?.schemaVersion === 2) {
    if (interactionChoicePending) return;
    const needsContact = images.some(img => state.items[img].state.group_macro?.macro_interaction === 'no_contact' && !(state.items[img].group_action_details || []).some(d => d.id === id && d.caption?.trim()));
    interactionChoicePending = true;
    try { await applyCustomActionV2(images, custom, stage, needsContact); } catch (_) {} finally { interactionChoicePending = false; }
    return;
  }
  if (custom && images.some(img => state.items[img].state.group_macro?.macro_interaction === 'no_contact' && !(state.items[img].group_action_details || []).some(d => d.id === id))) {
    detail_physical = askGroupContact(custom.label); if (detail_physical === null) return;
  }
  const request = {images, stage, option_id:id, operation, detail_physical, performers:selectedGroupPerformers(), number_mode: operation === 'add' && (custom || groupShowDetailedPlates || images.some(img => state.items[img].state.group_macro?.caption_style !== 'pose_only_v1')) ? groupActionNumberModes[id] || null : null};
  if (custom && interactionChoicePending) return;
  if (custom) interactionChoicePending = true;
  try {
    if (custom) {
      const choices = await collectInteractionVariants({...request, kind:'action_detail'}, custom.label);
      if (choices === null) return;
      request.variant_choices = choices;
    }
    const data = await api('/api/group_action_detail_tag', request); syncState(data);
  } catch (_) {} finally { if (custom) interactionChoicePending = false; }
}
// Grouping is library organization only; image tag assignments are unchanged.
const actionGroupFilters = {pose_action: 'all', action_detail: null, singleton_action: 'ungrouped'};
function defaultActionGroupFilter(stage) { return stage === 'action_detail' ? (actionGroups(stage).find(g => g.label.toLowerCase() === 'gc')?.id || 'ungrouped') : stage === 'singleton_action' ? 'ungrouped' : 'all'; }
const expandedGroupActionVariations = new Set();
let groupCustomSaveNotice = null;
let groupQuickDraft = {open:false, name:'', caption:''};
let soloActionGroupMenuOpen = false;
function actionGroups(stage) { return state.groupCustomModules.action_groups?.[stage] || []; }
function actionGroupFor(stage, id) {
  if (stage === 'action_detail') {
    const variation = (state.groupCustomModules.action_detail || []).find(m => m.id === id) || Object.values(state.groupMacroOptions.action_detail || {}).flat().find(m => m.id === id);
    if (variation?.parent_id) id = variation.parent_id;
  }
  return actionGroups(stage).find(g => g.plates.includes(id));
}
function groupContrast(hex) {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
  return .2126*c[0] + .7152*c[1] + .0722*c[2] > .179 ? '#000000' : '#ffffff';
}
function paintActionGroup(element, group) {
  if (!group) return;
  element.style.backgroundColor = group.color; element.style.color = groupContrast(group.color);
  element.style.borderColor = group.color;
}
function organizedActionOptions(stage, options) {
  const groups = actionGroups(stage), filter = actionGroupFilters[stage];
  if (filter !== 'all' && filter !== 'ungrouped' && !groups.some(g => g.id === filter)) actionGroupFilters[stage] = defaultActionGroupFilter(stage);
  const remaining = options.filter(o => !actionGroupFor(stage, o.id));
  const byId = new Map(options.map(o => [o.id, o]));
  if (actionGroupFilters[stage] === 'ungrouped') return remaining;
  const inGroup = g => [
    ...g.plates.map(id => byId.get(id)).filter(Boolean),
    ...options.filter(o => o.parent_id && actionGroupFor(stage, o.id)?.id === g.id),
  ];
  if (actionGroupFilters[stage] !== 'all') {
    const group = groups.find(g => g.id === actionGroupFilters[stage]);
    return group ? inGroup(group) : [];
  }
  return [...remaining, ...groups.flatMap(inGroup)];
}
async function updateActionGroups(stage, operation, extra = {}) {
  try {
    const data = await api('/api/action_groups', {stage, operation, ...extra});
    if (stage === 'action_detail' && operation === 'assign' && extra.plate_id?.startsWith('custom_')) actionGroupFilters[stage] = extra.group_id || 'ungrouped';
    renderedBucketSignature = null; syncState(data);
  } catch (_) {}
}
function actionPlateDrag(e, stage, id) {
  e.dataTransfer.setData(stage === 'pose_action' || stage === 'singleton_action' ? 'application/x-pose-action' : 'application/x-group-action-detail', id);
  e.dataTransfer.setData('application/x-action-group-plate', JSON.stringify({stage, id}));
  e.dataTransfer.effectAllowed = 'copyMove';
}
function renderActionGroupTabs(list, stage, options, onFilterChange = null) {
  const groups = actionGroups(stage);
  if (actionGroupFilters[stage] !== 'all' && actionGroupFilters[stage] !== 'ungrouped' && !groups.some(g => g.id === actionGroupFilters[stage])) actionGroupFilters[stage] = defaultActionGroupFilter(stage);
  if (stage === 'action_detail' && actionGroupFilters[stage] === 'all') actionGroupFilters[stage] = defaultActionGroupFilter(stage);
  const tabs = document.createElement('div'); tabs.className = 'action-group-tabs'; tabs.setAttribute('aria-label', 'Action plate filters');
  let filterMenu = null;
  if (stage === 'action_detail' || stage === 'singleton_action') {
    const setMenuOpen = value => { if (stage === 'singleton_action') soloActionGroupMenuOpen = value; else groupActionGroupMenuOpen = value; };
    filterMenu = document.createElement('details'); filterMenu.className = 'action-group-filter'; filterMenu.open = stage === 'singleton_action' ? soloActionGroupMenuOpen : groupActionGroupMenuOpen;
    filterMenu.ontoggle = () => { if (filterMenu.isConnected) setMenuOpen(filterMenu.open); };
    const summary = document.createElement('summary');
    const selected = groups.find(g => g.id === actionGroupFilters[stage]);
    summary.textContent = `${stage === 'singleton_action' ? 'Pose actions' : 'Action details'} — ${selected?.label || 'Ungrouped'}`; paintActionGroup(summary, selected);
    summary.ondragover = e => { if (e.dataTransfer.types.includes('application/x-action-group-plate')) { e.preventDefault(); filterMenu.open = true; setMenuOpen(true); } };
    filterMenu.append(summary, tabs); list.appendChild(filterMenu);
  } else list.appendChild(tabs);
  for (const tab of (stage === 'action_detail' || stage === 'singleton_action' ? [...groups, {id:'ungrouped', label:'Ungrouped'}] : [{id:'all', label:'All'}, {id:'ungrouped', label:'Ungrouped'}, ...groups])) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'action-group-tab';
    button.textContent = tab.label; button.dataset.actionGroup = tab.id;
    button.setAttribute('aria-pressed', String(actionGroupFilters[stage] === tab.id)); paintActionGroup(button, tab.color ? tab : null);
    button.onclick = event => { actionGroupFilters[stage] = tab.id; if (filterMenu && stage !== 'singleton_action') { filterMenu.open = false; groupActionGroupMenuOpen = false; }
      if (onFilterChange) { onFilterChange(); return; }
      renderedBucketSignature = null; renderBuckets().then(() => { if (filterMenu && event.detail === 0) document.querySelector('.action-group-filter > summary')?.focus({preventScroll:true}); }); };
    if (tab.id !== 'all') {
      button.title = tab.id === 'ungrouped' ? 'Drop a plate here to remove it from its group' : `Drop an action plate into ${tab.label}`;
      button.ondragover = e => { if (e.dataTransfer.types.includes('application/x-action-group-plate')) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; button.classList.add('action-group-drop'); } };
      button.ondragleave = () => button.classList.remove('action-group-drop');
      button.ondrop = e => {
        if (!e.dataTransfer.types.includes('application/x-action-group-plate')) return;
        e.preventDefault(); button.classList.remove('action-group-drop');
        try { const plate = JSON.parse(e.dataTransfer.getData('application/x-action-group-plate'));
          if (plate.stage === stage) { if (filterMenu && stage !== 'singleton_action') { filterMenu.open = false; groupActionGroupMenuOpen = false; } updateActionGroups(stage, 'assign', {group_id: tab.id === 'ungrouped' ? '' : tab.id, plate_id: plate.id}); }
        } catch (_) {}
      };
    }
    tabs.appendChild(button);
  }
  const manager = document.createElement('details'); manager.className = 'action-group-manager';
  const summary = document.createElement('summary'); summary.textContent = 'Manage action groups'; manager.appendChild(summary);
  if (stage !== 'action_detail') { const note = document.createElement('p'); note.className = 'choice-hint'; note.textContent = 'Create a colored group, then drag plates onto its tab. Groups are shared across folders.'; manager.appendChild(note); }
  const form = document.createElement('form'); form.className = 'action-group-editor';
  const name = document.createElement('input'); name.type = 'text'; name.maxLength = 80; name.placeholder = 'Group name'; name.required = true; name.setAttribute('aria-label', 'Action group name');
  const color = document.createElement('input'); color.type = 'color'; color.value = '#38613b'; color.setAttribute('aria-label', 'Action group color');
  const save = document.createElement('button'); save.type = 'submit'; save.textContent = 'Create group';
  const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel'; cancel.hidden = true;
  let editing = '';
  function reset() { editing = ''; name.value = ''; color.value = '#38613b'; save.textContent = 'Create group'; cancel.hidden = true; }
  cancel.onclick = reset;
  form.onsubmit = e => { e.preventDefault(); updateActionGroups(stage, 'save', {group_id: editing, label: name.value, color: color.value}); };
  form.append(name, color, save, cancel); manager.appendChild(form);
  for (const group of groups) {
    const row = document.createElement('div'); row.className = 'action-group-list';
    const text = document.createElement('span'); text.textContent = group.label; row.appendChild(text);
    const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = 'Edit'; edit.setAttribute('aria-label', `Edit action group ${group.label}`);
    edit.onclick = () => { editing = group.id; name.value = group.label; color.value = group.color; save.textContent = 'Save group'; cancel.hidden = false; name.focus(); };
    const del = document.createElement('button'); del.type = 'button'; del.textContent = 'Delete'; del.setAttribute('aria-label', `Delete action group ${group.label}`);
    del.onclick = () => { if (confirm(`Delete the group "${group.label}"? Its plates will become ungrouped; image tags are unchanged.`)) updateActionGroups(stage, 'delete', {group_id: group.id}); };
    if (stage === 'action_detail' && group.label.toLowerCase() === 'gc') { edit.title = 'GC can be recolored but not renamed'; del.disabled = true; del.title = 'GC is the default group'; }
    row.append(edit, del); manager.appendChild(row);
  }
  // Accessible alternative to dragging, including moving a plate back to Ungrouped.
  if (groups.length && options.length) {
    const move = document.createElement('form'); move.className = 'action-group-editor';
    const plate = document.createElement('select'); plate.setAttribute('aria-label', 'Action plate to group');
    for (const option of options) { const o = document.createElement('option'); o.value = option.id; o.textContent = option.label; plate.appendChild(o); }
    const target = document.createElement('select'); target.setAttribute('aria-label', 'Destination action group');
    for (const g of [{id:'', label:'Ungrouped'}, ...groups]) { const o = document.createElement('option'); o.value = g.id; o.textContent = g.label; target.appendChild(o); }
    const button = document.createElement('button'); button.type = 'submit'; button.textContent = 'Move plate';
    move.onsubmit = e => { e.preventDefault(); updateActionGroups(stage, 'assign', {group_id: target.value, plate_id: plate.value}); };
    move.append(plate, target, button); manager.appendChild(move);
  }
  list.appendChild(manager);
}
function renderGroupActionDetails(list, images, stage) {
  const eligibleImages = images.filter(img => state.items[img].state.group_macro);
  if (!eligibleImages.length || eligibleImages.length !== images.length) return;
  const counts = [...new Set(eligibleImages.map(img => state.items[img].group_count))];
  const simpleView = eligibleImages.every(img => state.items[img].state.group_macro?.caption_style === 'pose_only_v1');
  const showDetailed = !simpleView || groupShowDetailedPlates;
  const byCount = state.groupMacroOptions.action_detail || {};
  const deleted = new Set(state.groupCustomModules.deleted_action_details || []);
  const choices = (byCount[String(counts[0])] || []).filter(o => !deleted.has(o.id) && o.id !== 'none' && (simpleView || !o.id.startsWith('simple_')) && (showDetailed || !o.simple_hidden) && counts.every(n => (byCount[String(n)] || []).some(x => x.id === o.id)) && eligibleImages.every(img => !o.contexts?.length || o.contexts.includes(groupContext(state.items[img].state.group_macro))));
  // Keep the entire custom library visible in its group, even when the
  // current images do not satisfy a plate's saved restrictions.
  const custom = state.groupCustomModules.action_detail || [];
  function customFits(m, img) {
    const item = state.items[img], n = item.group_count;
    return (!m.model_specific || n >= 2 && n <= 4) &&
      (m.counts?.length ? m.counts.includes(n) : !m.pair_only || n === 2) &&
      (!m.contexts?.length || m.contexts.includes(groupContext(item.state.group_macro)));
  }
  function unavailableReason(m) {
    const selected = groupImages();
    const compatible = eligibleImages.filter(img => customFits(m, img));
    if (selected.length ? compatible.length === eligibleImages.length : compatible.length > 0) return '';
    const count = m.counts?.length ? m.counts.join(', ') : m.pair_only ? '2' : m.model_specific ? '2–4' : 'any';
    const postures = m.contexts?.length ? m.contexts.join(', ').replaceAll('_', ' ') : 'any';
    return `Not available for ${selected.length ? 'the selected images' : 'the visible images'} (model counts: ${count}; postures: ${postures}${m.model_specific ? '; model-specific actions require 2–4 models' : ''}).`;
  }
  if (groupCustomSaveNotice && custom.some(m => m.id === groupCustomSaveNotice.id)) {
    const message = document.createElement('p'); message.className = 'choice-hint custom-save-notice'; message.setAttribute('role', 'status');
    message.textContent = `Saved “${groupCustomSaveNotice.label}” in ${groupCustomSaveNotice.group}. Click its plate to add it to selected images; saving the plate alone does not change captions.`;
    list.appendChild(message);
  }
  const parentIds = new Set([...choices, ...custom].filter(o => !o.parent_id).map(o => o.id));
  const parentChoices = [...choices.filter(o => !o.parent_id || !parentIds.has(o.parent_id)), ...custom.filter(o => !o.parent_id || !parentIds.has(o.parent_id))];
  renderActionGroupTabs(list, 'action_detail', parentChoices.filter(o => !o.parent_id));
  if (simpleView) {
    const details = document.createElement('button'); details.type = 'button'; details.className = 'grab-plate-config';
    details.textContent = groupShowDetailedPlates ? 'Hide detailed plates' : 'Show detailed plates'; details.setAttribute('aria-pressed', String(groupShowDetailedPlates));
    details.onclick = () => { groupShowDetailedPlates = !groupShowDetailedPlates; renderBuckets(); }; list.appendChild(details);
  }
  const activeGroup = actionGroupFilters.action_detail;
  if (showDetailed || custom.some(m => m.model_specific && !unavailableReason(m) && (actionGroupFor('action_detail', m.id)?.id || 'ungrouped') === activeGroup)) renderGroupPerformers(list);
  const controls = document.createElement('div'); controls.className = 'group-custom-controls';
  const quick = document.createElement('button'); quick.type = 'button'; quick.className = 'grab-plate-config'; quick.textContent = '+ Quick add custom detail'; controls.appendChild(quick);
  const add = document.createElement('button'); add.type = 'button'; add.className = 'grab-plate-config'; add.textContent = '+ Add custom action detail'; add.title = 'Advanced options: performers, counts and singular/plural'; add.onclick = () => editGroupModule('action_detail'); controls.appendChild(add);
  const menu = document.createElement('details'); menu.className = 'pose-action-menu';
  const summary = document.createElement('summary'); summary.textContent = '⋯'; summary.setAttribute('aria-label', 'Manage custom action details'); menu.appendChild(summary);
  const content = document.createElement('div'); content.className = 'pose-action-menu-content';
  for (const module of state.groupCustomModules.action_detail || []) {
    const row = document.createElement('div'); row.className = 'group-custom-controls';
    const name = document.createElement('span'); name.textContent = module.label; row.appendChild(name);
    const actions = [['Edit', () => editGroupModule('action_detail', module)], ['Restrictions', () => editGroupRestrictions(module)]];
    actions.push(['Delete', () => deleteGroupModule('action_detail', module)]);
    for (const [label, action] of actions) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'grab-plate-config'; button.textContent = label;
      button.setAttribute('aria-label', `${label} custom action detail ${module.label}`); button.onclick = action; row.appendChild(button);
    }
    content.appendChild(row);
  }
  if (!content.childNodes.length) content.textContent = 'No custom action details yet.';
  if (deleted.size) {
    const restore = document.createElement('details');
    const title = document.createElement('summary'); title.textContent = 'Restore built-in plates'; restore.appendChild(title);
    const options = Object.values(byCount).flat();
    for (const id of deleted) {
      const opt = options.find(o => o.id === id);
      const button = document.createElement('button'); button.type = 'button'; button.className = 'grab-plate-config';
      button.textContent = `Restore ${opt?.label || id}`;
      button.onclick = async () => { try { syncState(await api('/api/group_builtin_action_delete', {id, deleted:false})); } catch (_) {} };
      restore.appendChild(button);
    }
    content.appendChild(restore);
  }
  menu.appendChild(content); controls.appendChild(menu); list.appendChild(controls);
  const quickForm = document.createElement('form'); quickForm.className = 'quick-group-detail'; quickForm.hidden = !groupQuickDraft.open;
  quick.setAttribute('aria-expanded', String(groupQuickDraft.open));
  const nameLabel = document.createElement('label'); nameLabel.textContent = 'Plate name';
  const nameInput = document.createElement('input'); nameInput.required = true; nameInput.maxLength = 80; nameInput.setAttribute('aria-label', 'Custom detail name'); nameInput.value = groupQuickDraft.name; nameInput.oninput = () => { groupQuickDraft.name = nameInput.value; }; nameLabel.appendChild(nameInput);
  const textLabel = document.createElement('label'); textLabel.textContent = 'Interaction text';
  const textInput = document.createElement('input'); textInput.required = true; textInput.maxLength = 300; textInput.setAttribute('aria-label', 'Custom detail caption'); textInput.placeholder = 'e.g. pulling the table up/down/left/right'; textInput.value = groupQuickDraft.caption; textInput.oninput = () => { groupQuickDraft.caption = textInput.value; }; textLabel.appendChild(textInput);
  const save = document.createElement('button'); save.type = 'submit'; save.className = 'primary'; save.textContent = 'Save custom detail';
  const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel'; cancel.onclick = () => { groupQuickDraft = {open:false, name:'', caption:''}; nameInput.value = ''; textInput.value = ''; quickForm.hidden = true; quick.setAttribute('aria-expanded', 'false'); quick.focus(); };
  quickForm.append(nameLabel, textLabel, save, cancel); list.appendChild(quickForm);
  quick.onclick = () => { groupQuickDraft.open = !groupQuickDraft.open; quickForm.hidden = !groupQuickDraft.open; quick.setAttribute('aria-expanded', String(groupQuickDraft.open)); if (groupQuickDraft.open) nameInput.focus(); };
  quickForm.onsubmit = async event => {
    event.preventDefault();
    if (!nameInput.value.trim() || !textInput.value.trim()) return;
    save.disabled = true;
    try {
      const data = await api('/api/group_action_v2_save', {draft:{schemaVersion:2, label:nameInput.value, actorScope:'together', hasMultiplicity:false, actionText1:textInput.value, actionText2:'', pose_module:false, counts:[], contexts:[]}});
      const label = nameInput.value; groupQuickDraft = {open:false, name:'', caption:''};
      showSavedActionPlate(data, label);
    } catch (_) { save.disabled = false; }
  };
  if (eligibleImages.some(img => (state.items[img].group_action_details || []).some(a => a.model_specific && (incompleteModelActionPhrase(a.singular, true) || incompleteModelActionPhrase(a.plural))))) {
    const warning = document.createElement('p'); warning.className = 'choice-hint'; warning.setAttribute('role', 'alert');
    warning.textContent = 'An action has incomplete wording.';
    list.appendChild(warning);
  }
  // A variation is an independent action plate nested under its parent.
  // It inherits the parent's group/color and never replaces another sticker.
  const parents = parentChoices;
  function renderActionPlate(container, opt, inheritedGroup = null, isVariation = false) {
    if (isVariation) { const row = document.createElement('div'); row.className = 'action-variant-row'; container.appendChild(row); container = row; }
    const body = document.createElement('div'); body.className = 'action-plate-body'; container.appendChild(body);
    const showNumber = (showDetailed || opt.id.startsWith('custom_')) && !!opt.number_forms;
    if (showNumber) { body.classList.add('has-number'); groupActionNumberModes[opt.id] ||= 'one'; }
    const visibleLabel = ((showNumber && opt.number_forms?.[groupActionNumberModes[opt.id]]?.label) || opt.label) + (simpleView && opt.id === 'trio_low_wrap_detail' ? ' (detailed)' : '');
    const button = groupButton(body, visibleLabel, `group-action-tag-${opt.id}`, () => setGroupActionTags(groupImages(), opt.id), '', 18);
    const reason = opt.id.startsWith('custom_') ? unavailableReason(opt) : '';
    if (opt.id.startsWith('custom_')) button.classList.add('custom-module-plate');
    if (reason) { button.disabled = true; button.setAttribute('aria-label', `${visibleLabel} — unavailable`); }
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'action-plate-delete';
    remove.textContent = '×'; remove.setAttribute('aria-label', `Delete ${visibleLabel}`); remove.title = `Delete ${visibleLabel}`;
    remove.onclick = async event => {
      event.stopPropagation();
      if (opt.id.startsWith('custom_')) return deleteGroupModule('action_detail', opt);
      if (!confirm(`Delete "${opt.label}" from the action plates? Existing image captions and variations will be kept.`)) return;
      try { syncState(await api('/api/group_builtin_action_delete', {id:opt.id, deleted:true})); } catch (_) {}
    };
    body.appendChild(remove);
    const formCaption = showNumber && opt.number_forms?.[groupActionNumberModes[opt.id]]?.caption;
    attachPlateHover(button, opt.pose_only && !opt.id.startsWith('custom_') && opt.pose_text ? (opt.pose_text_from_caption && formCaption || opt.pose_text) : (formCaption || opt.caption), `group-action-detail-${opt.id}`, visibleLabel);
    if (reason) button.setAttribute('aria-label', `${visibleLabel} — unavailable`);
    if (opt.pose_module) {
      const badge = document.createElement('span'); badge.className = 'model-action-indicator pose-module-indicator'; badge.textContent = opt.pose_only && !opt.id.startsWith('custom_') ? 'Pose only' : 'Pose module'; badge.setAttribute('aria-hidden', 'true'); button.appendChild(badge);
    }
    if (opt.model_specific || opt.actorScope === 'per_model') {
      const badge = document.createElement('span'); badge.className = 'model-action-indicator'; badge.textContent = 'Model-specific'; badge.setAttribute('aria-hidden', 'true');
      button.appendChild(badge); if (!reason) button.setAttribute('aria-label', `${opt.label} — model-specific`);
    }
    paintActionGroup(button, inheritedGroup || actionGroupFor('action_detail', opt.id));
    if (opt.id.startsWith('custom_')) {
      container.classList.add('has-pose-designation');
      const pose = document.createElement('button'); pose.type = 'button'; pose.className = 'pose-designation';
      pose.textContent = opt.pose_module ? 'Pose module ✓' : 'Make pose module';
      pose.setAttribute('aria-label', `Pose module for ${opt.label}`); pose.setAttribute('aria-pressed', String(!!opt.pose_module));
      pose.title = opt.pose_module ? 'Remove this plate from Pose Description' : 'Add the plate name to Pose Description; keep its text in Interaction';
      pose.onclick = async () => {
        try {
          const data = await api('/api/group_pose_module', {id:opt.id, enabled:!opt.pose_module, images:groupImages()});
          syncState(data);
        } catch (_) {}
      };
      container.appendChild(pose);
    }
    if (showNumber) {
      const mode = groupActionNumberModes[opt.id];
      const number = document.createElement('button'); number.type = 'button'; number.className = 'action-number-toggle';
      number.textContent = mode === 'one' ? '1' : '2'; number.setAttribute('aria-label', `Singular or plural for ${opt.label}`);
      number.setAttribute('aria-pressed', String(mode === 'two')); number.title = mode === 'one' ? 'Singular — click for plural' : 'Plural — click for singular';
      number.onclick = () => { groupActionNumberModes[opt.id] = mode === 'one' ? 'two' : 'one'; renderBuckets(); };
      body.appendChild(number);
    }
    button.draggable = !reason;
    button.ondragstart = e => {
      if (isVariation || opt.parent_id) { e.dataTransfer.setData('application/x-group-action-detail', opt.id); e.dataTransfer.effectAllowed = 'copy'; }
      else actionPlateDrag(e, 'action_detail', opt.id);
    };
    return button;
  }
  for (const opt of organizedActionOptions('action_detail', parents)) {
    const row = document.createElement('div'); row.className = 'action-variant-row'; list.appendChild(row);
    const parentGroup = actionGroupFor('action_detail', opt.id);
    if (opt.parent_id) {
      // A filtered-out parent must not make an otherwise eligible custom variation disappear.
      renderActionPlate(row, opt, parentGroup, false);
      continue;
    }
    row.classList.add('has-variation-control');
    const parentButton = renderActionPlate(row, opt, parentGroup);
    const parentLabel = parentButton.querySelector('strong').textContent;
    if (opt.variant_only) {
      parentButton.classList.remove('bucket-target');
      parentButton.onclick = () => { if (expandedGroupActionVariations.has(opt.id)) expandedGroupActionVariations.delete(opt.id); else expandedGroupActionVariations.add(opt.id); renderBuckets(); };
      parentButton.ondragstart = e => { e.dataTransfer.setData('application/x-action-group-plate', JSON.stringify({stage:'action_detail', id:opt.id})); e.dataTransfer.effectAllowed = 'move'; };
    }
    const expanded = expandedGroupActionVariations.has(opt.id);
    const arrow = document.createElement('button'); arrow.type = 'button'; arrow.className = 'action-variant-toggle';
    arrow.textContent = expanded ? '▴' : '▾'; arrow.setAttribute('aria-label', `Variations of ${parentLabel}`);
    arrow.setAttribute('aria-expanded', String(expanded));
    arrow.onclick = () => { if (expandedGroupActionVariations.has(opt.id)) expandedGroupActionVariations.delete(opt.id); else expandedGroupActionVariations.add(opt.id); renderBuckets(); };
    row.appendChild(arrow);
    if (expanded) {
      const variations = document.createElement('div'); variations.className = 'action-variant-list';
      variations.setAttribute('aria-label', `Variations of ${parentLabel}`);
      for (const child of [...choices, ...custom].filter(m => m.parent_id === opt.id)) renderActionPlate(variations, child, parentGroup, true);
      const addVariation = document.createElement('button'); addVariation.type = 'button'; addVariation.className = 'grab-plate-config action-variant-add';
      addVariation.textContent = '+ Add variation'; addVariation.setAttribute('aria-label', `Add variation to ${parentLabel}`);
      addVariation.onclick = () => editGroupModule('action_detail', null, opt); variations.appendChild(addVariation);
      list.appendChild(variations);
    }
  }
  const clear = document.createElement('button'); clear.type = 'button'; clear.className = 'grab-plate-config'; clear.textContent = 'Clear action details for selected';
  clear.onclick = () => setGroupActionTags(groupImages(), '', 'clear'); list.appendChild(clear);
  if (stage === 'action_detail') groupButton(list, 'Continue (or skip if none)', 'group-action-continue', () => groupBatch('continue'));
  const copy = document.createElement('button'); copy.type = 'button'; copy.className = 'grab-plate-config group-copy-examples';
  copy.textContent = 'Copy examples to clipboard'; copy.onclick = () => copyGroupExamples(copy); list.appendChild(copy);
}
function renderCustomGroupModuleControls(list, stage) {
  const toolbar = document.createElement('div'); toolbar.className = 'custom-module-toolbar';
  const add = document.createElement('button'); add.type = 'button'; add.className = 'grab-plate-config';
  add.textContent = stage === 'cohesion' ? '+ Add custom orientation' : '+ Add custom interaction';
  add.onclick = () => editGroupModule(stage); toolbar.appendChild(add);
  const menu = document.createElement('details'); menu.className = 'pose-action-menu';
  const summary = document.createElement('summary'); summary.textContent = '⋯';
  summary.setAttribute('aria-label', stage === 'cohesion' ? 'Manage custom orientations' : 'Manage custom interactions'); menu.appendChild(summary);
  const content = document.createElement('div'); content.className = 'pose-action-menu-content';
  const modules = state.groupCustomModules[stage] || [];
  for (const module of modules) {
    const row = document.createElement('div'); row.className = 'group-custom-controls';
    const name = document.createElement('span'); name.textContent = module.label; row.appendChild(name);
    for (const [label, action] of [['Edit', () => editGroupModule(stage, module)], ['Delete', () => deleteGroupModule(stage, module)]]) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'grab-plate-config';
      button.textContent = label; button.setAttribute('aria-label', `${label} custom module ${module.label}`); button.onclick = action; row.appendChild(button);
    }
    content.appendChild(row);
  }
  if (!modules.length) content.textContent = 'No custom modules yet.';
  menu.appendChild(content); toolbar.appendChild(menu); list.appendChild(toolbar);
  const copy = document.createElement('button'); copy.type = 'button'; copy.className = 'grab-plate-config group-copy-examples';
  copy.textContent = 'Copy examples to clipboard';
  copy.title = 'Copy built-in orientation, interaction and action detail examples for an AI agent';
  copy.onclick = () => copyGroupExamples(copy); list.appendChild(copy);
}
async function copyGroupExamples(button) {
  const text = state.groupCustomModuleReference;
  if (!text) { alert('Examples are unavailable. Reload the folder and try again.'); return; }
  try {
    let copied = false;
    if (navigator.clipboard?.writeText) {
      try { await navigator.clipboard.writeText(text); copied = true; } catch (_) {}
    }
    if (!copied) {
      // Fallback for browsers without the Clipboard API, e.g. an HTTP local network URL.
      const area = document.createElement('textarea'); area.value = text; area.setAttribute('readonly', '');
      area.style.position = 'fixed'; area.style.left = '-9999px'; document.body.appendChild(area);
      try { area.select(); copied = document.execCommand('copy'); } finally { area.remove(); button.focus(); }
    }
    if (!copied) throw new Error('copy failed');
    button.textContent = 'Copied!';
    setTimeout(() => { if (button.isConnected) button.textContent = 'Copy examples to clipboard'; }, 2200);
  } catch (_) { alert('Could not copy to the clipboard. Check your browser clipboard permissions and try again.'); }
}
function incompleteModelActionPhrase(value, singular = false) {
  return typeof value !== 'string' || !value.trim() || /^(?:her|his|their|hers|theirs|\{possessive\})[.!?]*$/i.test(value.trim()) || /\{possessive\}\s*[.!?]*$/i.test(value.trim()) || (singular && /^(?:her|his|their|\{possessive\})(?:\s|$)/i.test(value.trim()));
}
function showSavedActionPlate(data, label) {
  const plate = (data.group_custom_modules?.action_detail || []).find(m => m.label.toLowerCase() === label.trim().toLowerCase());
  if (!plate) { syncState(data); return; }
  const groupId = plate.parent_id || plate.id;
  const category = (data.group_custom_modules.action_groups?.action_detail || []).find(g => g.plates.includes(groupId));
  actionGroupFilters.action_detail = category?.id || 'ungrouped';
  if (plate.parent_id) expandedGroupActionVariations.add(plate.parent_id);
  groupCustomSaveNotice = {id:plate.id, label:plate.label, group:category?.label || 'Ungrouped'};
  syncState(data);
  const button = document.querySelector(`[data-opt-id="group-action-tag-${plate.id}"]`);
  if (button) { button.scrollIntoView({block:'nearest'}); if (!button.disabled) button.focus({preventScroll:true}); }
}
// Custom Action Detail v2: modal authoring and apply-time choices.
function v2Element(tag, text, cls) {
  const el = document.createElement(tag); if (text != null) el.textContent = text; if (cls) el.className = cls; return el;
}
function v2Field(parent, title, element) {
  const label = v2Element('label', title, 'v2-field'); label.appendChild(element); parent.appendChild(label); return element;
}
function v2Input(value = '', max = 300) {
  const el = document.createElement('input'); el.type = 'text'; el.value = value || ''; el.maxLength = max; return el;
}
function v2Check(text, checked, parent) {
  const label = v2Element('label', null, 'v2-check'), input = document.createElement('input'); input.type = 'checkbox'; input.checked = !!checked;
  label.append(input, document.createTextNode(text)); parent.appendChild(label); return input;
}
function v2LegacyView(item) {
  const panel = v2Element('div', null, 'v2-legacy');
  function line(title, value) { if (value) panel.appendChild(v2Element('p', `${title}: ${value}`)); }
  line('Plate name', item.label); line('Interaction', item.caption);
  line('One performer', item.singular); line('All performers', item.plural);
  if (item.number_forms) for (const [mode, form] of Object.entries(item.number_forms)) {
    line(`${mode === 'one' ? '1' : '2'} action`, form.caption);
    line(`${mode === 'one' ? '1' : '2'} one performer`, form.singular);
    line(`${mode === 'one' ? '1' : '2'} all performers`, form.plural);
  }
  line('Previous pose text (not used)', item.pose_text); line('Model counts', item.counts?.join(', ') || (item.pair_only ? '2' : 'all'));
  line('Postures', item.contexts?.join(', ') || 'all');
  return panel;
}
function v2Dialog(title) {
  const dialog = v2Element('dialog', null, 'interaction-variants-dialog v2-action-dialog');
  const heading = v2Element('h2', title); dialog.appendChild(heading); dialog.setAttribute('aria-label', title);
  dialog.onclose = () => dialog.remove(); document.body.appendChild(dialog); dialog.showModal(); return dialog;
}
async function v2Preview(body) {
  const res = await fetch('/api/group_action_v2_preview', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  if (!res.ok) throw new Error(await res.text()); return await res.json();
}
function openCustomActionModal(existing = null, parent = null) {
  const dialog = v2Dialog(existing ? 'Edit custom action detail' : 'Add custom action detail');
  const legacy = existing && existing.schemaVersion !== 2;
  const wrap = v2Element('div'); dialog.appendChild(wrap);
  if (legacy) {
    wrap.appendChild(v2Element('p', 'This plate uses the legacy format and still works as saved; pose modules use the plate name. Click Convert to New Format to preview and upgrade it to the new editor.', 'v2-warning'));
    wrap.appendChild(v2LegacyView(existing));
    const convert = v2Element('button', 'Convert to New Format'); convert.type = 'button'; wrap.appendChild(convert);
    const cancel = v2Element('button', 'Close'); cancel.type = 'button'; cancel.onclick = () => dialog.close(); wrap.appendChild(cancel);
    convert.onclick = () => { wrap.replaceChildren(); buildEditor(); };
  } else buildEditor();
  function buildEditor() {
    const source = existing || parent || {};
    if (legacy) {
      wrap.appendChild(v2Element('p', 'Conversion is a draft. Review every field and preview before saving. Existing image annotations will not change.', 'v2-warning'));
      const original = v2Element('details'); original.append(v2Element('summary', 'Show original legacy wording'), v2LegacyView(existing)); wrap.appendChild(original);
    }
    const form = v2Element('form'); wrap.appendChild(form);
    const name = v2Field(form, 'Plate name', v2Input(existing?.label || '', 80)); name.required = true;
    const pose = v2Check('Designate as pose module (name in Pose Description)', source.pose_module, form);
    const who = v2Element('fieldset'); const legend = v2Element('legend', 'Who performs this action?'); who.appendChild(legend); form.appendChild(who);
    const together = v2Element('label'); const togetherInput = document.createElement('input'); togetherInput.type='radio'; togetherInput.name='actor-scope'; togetherInput.value='together';
    together.append(togetherInput, document.createTextNode(' Together (shared group action)')); who.appendChild(together);
    const per = v2Element('label'); const perInput = document.createElement('input'); perInput.type='radio'; perInput.name='actor-scope'; perInput.value='per_model';
    per.append(perInput, document.createTextNode(' Per selected model')); who.appendChild(per);
    perInput.checked = source.actorScope === 'per_model' || !!source.model_specific; togetherInput.checked = !perInput.checked;
    const multi = v2Check('Enable 1 / 2 button for this action', source.hasMultiplicity || !!source.number_forms, form);
    const possessive = v2Check('Possessive', source.possessive, form);
    possessive.title = 'Use their wording for multiple models; check the preview.';
    const legacyText = (s) => (s || '').replaceAll('{possessive}', 'her');
    const text1 = v2Field(form, 'Action text (1 — single limb / item)', v2Input(source.actionText1 || legacyText(source.model_specific ? source.singular : source.caption)));
    text1.required = !pose.checked;
    const text2Label = v2Element('label', 'Action text (2 — both / plural)', 'v2-field'); const text2 = v2Input(source.actionText2 || legacyText(source.number_forms?.two?.singular || source.number_forms?.two?.caption)); text2Label.appendChild(text2); form.appendChild(text2Label);
    const overrides = v2Element('details'); overrides.appendChild(v2Element('summary', 'Multiple models (optional)'));
    const plural1 = v2Field(overrides, 'Multiple models (1)', v2Input(source.pluralText1));
    const plural2 = v2Field(overrides, 'Multiple models (2)', v2Input(source.pluralText2));
    form.appendChild(overrides);
    const hint = v2Element('p', '', 'choice-hint'); form.appendChild(hint);
    form.appendChild(v2Element('p', 'Check the preview: automatic pronoun and article changes may need careful wording.', 'choice-hint'));
    const counts = v2Field(form, 'Model counts (all, or numbers 2–12 separated by commas)', v2Input(source.counts?.length ? source.counts.join(', ') : source.pair_only ? '2' : 'all', 80));
    const contexts = v2Element('fieldset'); contexts.appendChild(v2Element('legend', 'Posture contexts (none selected = all)')); form.appendChild(contexts);
    const contextChecks = {};
    for (const c of ['standing','sitting','kneeling','reclining','mixed_level']) contextChecks[c] = v2Check(c.replace('_',' '), source.contexts?.includes(c), contexts);
    const warning = v2Element('p', '', 'v2-warning'); warning.hidden = true; form.appendChild(warning);
    form.appendChild(v2Element('h3', 'Live compiler preview'));
    const preview = v2Element('div', 'Enter action text to see a preview.', 'v2-preview'); form.appendChild(preview);
    const buttons = v2Element('div', null, 'variant-buttons'); const cancel = v2Element('button', 'Cancel'); cancel.type='button'; cancel.onclick=()=>dialog.close();
    const save = v2Element('button', 'Save plate', 'primary'); save.type='submit'; buttons.append(cancel, save); form.appendChild(buttons);
    let timer, seq = 0;
    function refresh() {
      text1.required = !pose.checked; text2Label.hidden = !multi.checked; text2.required = multi.checked && !pose.checked;
      possessive.parentElement.hidden = !perInput.checked; overrides.hidden = !perInput.checked; plural2.parentElement.hidden = !multi.checked;
      text1.parentElement.firstChild.textContent = multi.checked ? 'Action text (1 — single limb / item)' : 'Action text';
      hint.textContent = perInput.checked ? 'Start with an -ing verb (e.g., lifting her arm). Refer to someone else as the other model or the other model’s. Use "quoted phrases", "like this" for full choices and word1/word2 for word choices.' : 'Use "quoted phrases", "like this" for full choices and word1/word2 for word choices.';
      const values = [text1.value, ...(multi.checked ? [text2.value] : [])];
      const phrases = [...values, ...(perInput.checked ? [plural1.value, ...(multi.checked ? [plural2.value] : [])] : [])].filter(Boolean).flatMap(value => { const found = [...value.matchAll(/"([^"\n]+)"|“([^”\n]+)”/g)].map(m=>m[1] || m[2]); return found.length >= 2 ? found : [value]; });
      const bad = perInput.checked && phrases.some(p => !/^(?:while\s+)?[a-z]+ing\b/i.test(p.trim()));
      warning.hidden = !bad; warning.textContent = "Warning: Per-model actions should start with an -ing verb (e.g., 'lifting her arm') so they compile cleanly after 'with the model in the middle...'.";
      clearTimeout(timer); const mine = ++seq; timer = setTimeout(async () => {
        const actor = perInput.checked ? 'per_model' : 'together'; const jobs = [];
        const template = {actorScope:actor, hasMultiplicity:multi.checked, actionText1:text1.value, actionText2:text2.value, possessive:possessive.checked, pluralText1:plural1.value, pluralText2:plural2.value};
        for (const [index,text] of values.entries()) {
          if (!text.trim()) continue;
          const mode = index ? 'two' : 'one';
          if (actor === 'together') jobs.push([`Together (${index+1})`, {template, mode, count:2}]);
          else {
            jobs.push([`1 model (${index+1})`, {template, mode, count:3, performers:{mode:'positions', axis:'left_right', positions:['middle']}}]);
            jobs.push([`2 models (${index+1})`, {template, mode, count:2, performers:{mode:'all'}}]);
          }
        }
        try { const results = await Promise.all(jobs.map(async ([title, body]) => [title, (await v2Preview(body)).compiled]));
          if (mine !== seq || !dialog.isConnected) return;
          preview.replaceChildren(); for (const [title, value] of results) preview.appendChild(v2Element('p', `${title}: ${value}`));
          if (!results.length) preview.textContent = pose.checked && name.value.trim() ? `Pose module: ${name.value.trim()}` : 'Enter action text to see a preview.';
        } catch (_) { if (mine === seq) preview.textContent = 'Preview unavailable; check the action text.'; }
      }, 200);
    }
    form.addEventListener('input', refresh); form.addEventListener('change', refresh); refresh();
    form.onsubmit = async e => {
      e.preventDefault(); const input = counts.value.trim().toLowerCase();
      const selectedCounts = input === 'all' ? [] : input.split(',').map(x => Number(x.trim()));
      if (!input || selectedCounts.some(n=>!Number.isInteger(n) || n<2 || n>12)) { counts.setCustomValidity('Enter all or numbers from 2 to 12'); counts.reportValidity(); counts.setCustomValidity(''); return; }
      const draft = {schemaVersion:2, id:existing?.id || '', parent_id:existing?.parent_id || parent?.id || null, label:name.value, actorScope:perInput.checked ? 'per_model' : 'together', hasMultiplicity:multi.checked, actionText1:text1.value, actionText2:multi.checked ? text2.value : '', possessive:possessive.checked, pluralText1:plural1.value, pluralText2:multi.checked ? plural2.value : '', pose_module:pose.checked, counts:selectedCounts, contexts:Object.keys(contextChecks).filter(k=>contextChecks[k].checked)};
      save.disabled=true;
      try { const data = await api('/api/group_action_v2_save', {draft}); dialog.close(); if (existing) syncState(data); else showSavedActionPlate(data, draft.label); }
      catch (_) { save.disabled=false; }
    };
  }
}
async function applyCustomActionV2(images, custom, stage, needsContact) {
  const counts = [...new Set(images.map(img=>state.items[img].state.group_macro?.count))];
  if (counts.length !== 1) { alert('Select images with the same model count to apply this action together.'); return; }
  const count=counts[0];
  const templates=images.map(img => state.items[img].group_action_details?.find(d=>d.id===custom.id)?.v2_template || custom);
  const template=templates[0], signature=t=>JSON.stringify([t.actorScope,t.hasMultiplicity,t.actionText1,t.actionText2,!!t.possessive,t.pluralText1 || '',t.pluralText2 || '']);
  if (templates.some(t=>signature(t)!==signature(template))) { alert('These images have different saved versions of this action. Apply them separately.'); return; }
  const expected={actorScope:template.actorScope, hasMultiplicity:template.hasMultiplicity, actionText1:template.actionText1, actionText2:template.actionText2, possessive:!!template.possessive, pluralText1:template.pluralText1 || '', pluralText2:template.pluralText2 || ''};
  let mode=groupActionNumberModes[custom.id] || 'one', performers={mode:'all'}, target='each_other', quoted=null, words=null, axis='left_right', detailPhysical=null;
  const doApply = async () => { const data=await api('/api/group_action_v2_apply',{images,stage,id:custom.id,mode,performers,target,quoted:quoted || [],words:words || [],expected,detail_physical:detailPhysical}); syncState(data); };
  const noInteraction = !template.hasMultiplicity && !template.actionText1.trim() && !(template.pluralText1 || '').trim();
  if (noInteraction) { quoted=[]; words=[]; await doApply(); return; }
  if (template.actorScope === 'together' && !template.hasMultiplicity && !needsContact) {
    const pre = await v2Preview({text:template.actionText1,actor:'together',count});
    if (!pre.quote_groups.length && !pre.word_groups.length) { quoted=[]; words=[]; await doApply(); return; }
  }
  return new Promise(resolve=>{
    const dialog=v2Dialog('Apply action detail'); let closed=false, seq=0;
    const form=v2Element('form'); dialog.appendChild(form); const actorBox=v2Element('fieldset'); const actionBox=v2Element('fieldset'); const targetBox=v2Element('fieldset'); const contactBox=v2Element('fieldset');
    const qBox=v2Element('fieldset'), wBox=v2Element('fieldset'); const preview=v2Element('p','', 'v2-preview');
    form.append(actorBox,targetBox,actionBox,qBox,wBox,contactBox,preview);
    const buttons=v2Element('div',null,'variant-buttons'); const cancel=v2Element('button','Cancel'); cancel.type='button'; cancel.onclick=()=>dialog.close();
    const apply=v2Element('button','Apply','primary'); apply.type='submit'; buttons.append(cancel,apply); form.appendChild(buttons);
    dialog.onclose=()=>{closed=true; dialog.remove(); resolve();};
    function radio(box, label, name, value, checked, handler) { const l=v2Element('label'); const i=document.createElement('input'); i.type='radio'; i.name=name; i.value=value; i.checked=checked; i.onchange=handler; l.append(i,document.createTextNode(' '+label)); box.appendChild(l); }
    contactBox.hidden=!needsContact;
    if (needsContact) {
      contactBox.appendChild(v2Element('legend','Does this action describe physical contact?'));
      for(const [value,label] of [['yes','Physical contact'],['no','No physical contact']]) radio(contactBox,label,'contact',value,false,()=>{detailPhysical=value==='yes';update();});
    }
    function buildActor() {
      actorBox.replaceChildren(); actorBox.hidden=template.actorScope!=='per_model'; if(actorBox.hidden) return;
      actorBox.appendChild(v2Element('legend','Select acting model(s)'));
      if(count>=4) {
        const select=document.createElement('select'); select.setAttribute('aria-label','Number of acting models');
        for(let n=1;n<=count;n++){const opt=document.createElement('option'); opt.value=String(n); opt.textContent=n===1?'One of the models':n===count?'All models':`${n} of the models`; select.appendChild(opt);}
        select.value=performers.mode==='all'?String(count):String(performers.count || 1);
        select.onchange=()=>{const n=Number(select.value); performers=n===count?{mode:'all'}:{mode:'count',count:n}; quoted=null; words=null; update();}; actorBox.appendChild(select);
      } else {
        const view=document.createElement('select'); view.setAttribute('aria-label','Acting model position view');
        for(const [value,label] of [['left_right','Left / right'],['front_back','Front / back (camera depth)'],['upper_lower','Upper / lower']]) { const o=document.createElement('option'); o.value=value; o.textContent=label; view.appendChild(o); }
        view.value=axis; view.onchange=()=>{axis=view.value; performers={mode:'all'};quoted=null;words=null;buildActor();update();}; actorBox.appendChild(view);
        const all=v2Check(count===2?'Both models':'All models', performers.mode==='all',actorBox);
        const row=v2Element('div'); actorBox.appendChild(row);
        const axes={left_right:['left','middle','right'],front_back:['front','middle','back'],upper_lower:['upper','middle','lower']};
        const positions=count===2?[axes[axis][0],axes[axis][2]]:axes[axis];
        const selected=performers.mode==='positions'?performers.positions:positions;
        for(const pos of positions){const check=v2Check(pos[0].toUpperCase()+pos.slice(1), selected.includes(pos),row); check.onchange=()=>{const chosen=[...row.querySelectorAll('input')].map((el,i)=>el.checked?positions[i]:null).filter(Boolean); performers=chosen.length===count?{mode:'all'}:{mode:'positions',axis,positions:chosen}; all.checked=performers.mode==='all'; quoted=null; words=null; update();};}
        all.onchange=()=>{performers=all.checked?{mode:'all'}:{mode:'positions',axis,positions:[]}; quoted=null; words=null; buildActor(); update();};
      }
    }
    function buildMode() {
      actionBox.replaceChildren(); actionBox.hidden=!template.hasMultiplicity; if(actionBox.hidden) return;
      actionBox.appendChild(v2Element('legend','Action multiplicity'));
      for(const [value,label] of [['one',`1 — ${template.actionText1 || 'Pose module only'}`],['two',`2 — ${template.actionText2 || 'Pose module only'}`]]) radio(actionBox,label,'action-mode',value,mode===value,()=>{mode=value; quoted=null; words=null; update();});
    }
    function groupChoices(box,groups,name,selected,changed) {
      box.replaceChildren(); box.hidden=!groups.length; if(box.hidden) return;
      box.appendChild(v2Element('legend', name==='q'?'Choose phrase':'Choose word(s)'));
      groups.forEach((g,index)=>{const section=v2Element('div',null,'v2-choice'); box.appendChild(section); g.options.forEach((option,i)=>radio(section,option,`${name}-${index}`,String(i),selected[index]===i,()=>changed(index,i)));});
    }
    async function update() {
      const mine=++seq; apply.disabled=true; const text=mode==='two'?template.actionText2:template.actionText1;
      try {
        const qSample=quoted && quoted.map(n=>n < 0 ? 0 : n), wSample=words && words.map(n=>n < 0 ? 0 : n);
        const data=await v2Preview({template,mode,count,performers,target,quoted:qSample,words:wSample}); if(closed||mine!==seq)return;
        if(quoted===null) quoted=data.quote_groups.map(()=>-1); if(words===null) words=data.word_groups.map(()=>-1);
        groupChoices(qBox,data.quote_groups,'q',quoted,(index,i)=>{quoted[index]=i;words=null;update();});
        groupChoices(wBox,data.word_groups,'w',words,(index,i)=>{words[index]=i;update();});
        targetBox.replaceChildren(); targetBox.hidden=!(template.actorScope==='per_model' && count>=3 && /\bthe other model\b/i.test(data.resolved));
        if(!targetBox.hidden){targetBox.appendChild(v2Element('legend','Select target model')); for(const [value,label] of [['each_other','Each other / leave as written'],['left','Left'],['middle','Middle'],['right','Right']]) radio(targetBox,label,'target',value,target===value,()=>{target=value;update();});}
        const hasInteraction = !!data.resolved.trim(); contactBox.hidden = !needsContact || !hasInteraction;
        preview.textContent=hasInteraction ? 'Output: '+data.compiled : 'Pose module only'; apply.disabled=quoted.some(n=>n<0) || words.some(n=>n<0) || (needsContact && hasInteraction && detailPhysical===null);
      } catch (_) { if(mine===seq) preview.textContent='Choose at least one acting model.'; }
    }
    buildActor(); buildMode(); update();
    form.onsubmit=async e=>{e.preventDefault();apply.disabled=true;try{await doApply();dialog.close();}catch(_){apply.disabled=false;}};
  });
}

async function editGroupModule(stage, existing = null, parent = null) {
  if (stage === 'action_detail') return openCustomActionModal(existing, parent);
  const label = prompt('Module name (the plate label):', existing?.label || '');
  if (label === null) return;
  const example = stage === 'pose_action' ? 'throwing a peace sign' : stage === 'cohesion' ? 'The models face toward camera left' : stage === 'action_detail' ? 'with a hand resting on the other model’s shoulder' : 'One model rests a hand on the other model’s shoulder';
  const explanation = stage === 'pose_action' ? 'Write a short action phrase for the ACTION line.' : stage === 'cohesion' ? 'Write a complete orientation sentence. It is appended to the pose description.' : stage === 'action_detail' ? 'Write the action detail exactly as it should appear after the interaction.' : 'Write the interaction text exactly as it should appear in INTERACTION.';
  const caption = prompt(`${explanation}\nExample: ${example}`, existing?.caption ?? parent?.caption ?? '');
  if (caption === null) return;
  let scope = 'all', counts = [], contexts = stage === 'action_detail' ? (existing?.contexts || parent?.contexts || []) : [];
  if (stage !== 'pose_action') {
    const range = prompt('Model counts: enter all, or a comma-separated list from 2 to 12.', existing ? (existing.counts?.length ? existing.counts.join(',') : existing.pair_only ? '2' : 'all') : (parent?.counts?.length === 1 ? String(parent.counts[0]) : parent?.pair_only || parent?.model_specific ? '2' : 'all'));
    if (range === null) return;
    scope = range.trim().toLowerCase();
    counts = scope === 'all' ? [] : scope.split(',').map(x => Number(x.trim()));
    if (scope !== 'all' && (counts.some(n => !Number.isInteger(n) || n < 2 || n > 12) || !scope.trim())) { alert('Enter all or counts from 2 to 12. No module was saved.'); return; }
    if (stage !== 'action_detail') {
      const oldContexts = existing?.contexts?.length ? existing.contexts.join(', ') : 'all';
      const contextInput = prompt('Contexts: enter all, or a comma-separated list of standing, sitting, kneeling, reclining, mixed.', oldContexts.replaceAll('mixed_level', 'mixed'));
      if (contextInput === null) return;
      const aliases = {standing:'standing', sitting:'sitting', kneeling:'kneeling', reclining:'reclining', mixed:'mixed_level', mixed_level:'mixed_level'};
      const input = contextInput.trim().toLowerCase();
      contexts = input === 'all' ? [] : input.split(',').map(v => aliases[v.trim()]);
      if (contexts.some(v => !v) || !input) { alert('Use all or a comma-separated list of the listed contexts. No module was saved.'); return; }
    }
  }
  let model_specific = null, singular = '', plural = '';
  if (stage === 'action_detail') {
    const answer = prompt('Can this action be assigned to individual models? Enter yes or no.', (existing ? existing.model_specific : parent?.model_specific) ? 'yes' : 'no');
    if (answer === null) return;
    const choice = answer.trim().toLowerCase();
    if (!['yes', 'no'].includes(choice)) { alert('Enter yes or no. No module was saved.'); return; }
    model_specific = choice === 'yes';
    if (model_specific) {
      singular = prompt('Enter the complete action after “with the model in the middle”, not just her/his. Example: lifting {possessive} arm', existing?.singular ?? parent?.singular ?? '');
      if (singular === null) return;
      if (incompleteModelActionPhrase(singular, true)) { alert('Enter a complete action, not just a pronoun. Example: lifting {possessive} arm. No plate was saved.'); return; }
      plural = prompt('Enter the complete action after “with both models”. Example: each lifting an arm', existing?.plural ?? parent?.plural ?? '');
      if (plural === null) return;
      if (incompleteModelActionPhrase(plural)) { alert('Enter a complete action, not just a pronoun. Example: each lifting an arm. No plate was saved.'); return; }
    }
  }
  // A variation of a pose module can retain or change the explicitly
  // authored integration, rather than silently becoming Interaction-only.
  let pose_module = null, pose_text = null, pose_only = null;
  if (stage === 'action_detail' && !existing && parent?.pose_module) {
    const answer = prompt('Should this variation also be a Pose Description module? Enter yes or no.', 'yes');
    if (answer === null) return;
    const choice = answer.trim().toLowerCase();
    if (!['yes', 'no'].includes(choice)) { alert('Enter yes or no. No plate was saved.'); return; }
    pose_module = choice === 'yes';
    if (pose_module) {
      if (parent.pose_text_from_label) pose_text = label;
      else pose_text = prompt('Pose integration text:', parent.pose_text || '');
      if (pose_text === null) return;
      if (parent.pose_only) {
        const only = prompt('Should this variation be Pose Description only, with no Interaction text? Enter yes or no.', 'yes');
        if (only === null) return;
        if (!['yes', 'no'].includes(only.trim().toLowerCase())) { alert('Enter yes or no. No plate was saved.'); return; }
        pose_only = only.trim().toLowerCase() === 'yes';
      }
    }
  }
  let number_forms = null;
  if (stage === 'action_detail') {
    const previous = existing?.number_forms || parent?.number_forms;
    const answer = prompt('Does this plate need a singular / plural toggle? Enter yes or no.', previous ? 'yes' : 'no');
    if (answer === null) return;
    if (!['yes', 'no'].includes(answer.trim().toLowerCase())) { alert('Enter yes or no. No plate was saved.'); return; }
    number_forms = {};
    if (answer.trim().toLowerCase() === 'yes') {
      const one = prompt('Caption for singular mode:', previous?.one?.caption ?? caption);
      if (one === null) return;
      const two = prompt('Caption for plural mode:', previous?.two?.caption ?? caption);
      if (two === null) return;
      number_forms = {one: {caption:one}, two:{caption:two}};
      if (model_specific) {
        for (const mode of ['one', 'two']) {
          const individual = prompt(`Complete ${mode === 'one' ? 'singular' : 'plural'} action after “with the model in the middle”:`, previous?.[mode]?.singular ?? singular);
          if (individual === null) return;
          const all = prompt(`Complete ${mode === 'one' ? 'singular' : 'plural'} action after “with both models”:`, previous?.[mode]?.plural ?? plural);
          if (all === null) return;
          number_forms[mode].singular = individual; number_forms[mode].plural = all;
        }
      }
    }
  }
  try {
    const data = await api('/api/group_module_save', {stage, label, caption, pair_only: counts.length === 1 && counts[0] === 2, counts, contexts, id: existing?.id || '', model_specific, singular, plural, parent_id: existing?.parent_id || parent?.id || null, number_forms, pose_module, pose_text, pose_only});
    if (stage === 'action_detail' && !existing) showSavedActionPlate(data, label);
    else syncState(data);
    if (stage === 'pose_action') { renderedBucketSignature = null; await renderBuckets(); }
  } catch (_) {}
}
async function editGroupRestrictions(module) {
  if (module.schemaVersion === 2) return openCustomActionModal(module);
  const rawCounts = prompt('Model counts: enter all, or a comma-separated list from 2 to 12.', module.counts?.length ? module.counts.join(',') : module.pair_only ? '2' : 'all');
  if (rawCounts === null) return;
  const countText = rawCounts.trim().toLowerCase();
  const counts = countText === 'all' ? [] : countText.split(',').map(x => Number(x.trim()));
  if (countText !== 'all' && (!countText || counts.some(n => !Number.isInteger(n) || n < 2 || n > 12))) { alert('Enter all or counts from 2 to 12.'); return; }
  const rawContexts = prompt('Postures: enter all, or a comma-separated list of standing, sitting, kneeling, reclining, mixed.', module.contexts?.length ? module.contexts.join(', ').replaceAll('mixed_level', 'mixed') : 'all');
  if (rawContexts === null) return;
  const text = rawContexts.trim().toLowerCase(), aliases = {standing:'standing', sitting:'sitting', kneeling:'kneeling', reclining:'reclining', mixed:'mixed_level', mixed_level:'mixed_level'};
  const contexts = text === 'all' ? [] : text.split(',').map(v => aliases[v.trim()]);
  if (!text || contexts.some(v => !v)) { alert('Enter all or the listed postures.'); return; }
  try {
    const data = await api('/api/group_module_save', {...module, stage:'action_detail', counts, contexts, pair_only:counts.length === 1 && counts[0] === 2});
    syncState(data);
  } catch (_) {}
}
async function deleteGroupModule(stage, module) {
  if (!confirm(`Delete "${module.label}" from the module library? Existing image captions will keep the saved text. This library change cannot be undone.`)) return;
  try { const data = await api('/api/group_module_delete', {stage, id: module.id}); syncState(data); if (stage === 'pose_action') { renderedBucketSignature = null; await renderBuckets(); } } catch (_) {}
}
function groupDetailClassificationKey(detail) {
  return detail.id + '\n' + detail.caption + (detail.model_specific ? '\n' + detail.singular + '\n' + detail.plural : '');
}
async function chooseGroupConfiguration(scope, value, images = groupImages()) {
  const fields = new Set(images.flatMap(img => (state.items[img].group_invalidations?.[scope]?.[value] || []).filter(field => field === 'root')));
  const combined = images.some(img => {
    const m = state.items[img].state.group_macro || {};
    const surrounded = ['surrounded', 'surrounded_man', 'surrounded_woman'];
    if (scope === 'formation' && surrounded.includes(value) && surrounded.includes(m.formation)) return false;
    return ['formation', 'structure', 'cohesion'].filter(k => m[k] && m[k] !== 'unspecified').length > 1;
  });
  if ((fields.size || combined) && !confirm('This replaces a saved combined configuration or conflicting posture. Continue? You can undo this.')) return;
  return groupBatch('configure', {scope, value, allow_truncate: fields.size > 0 || combined, show_all: groupShowAllConfigurations}, images);
}
async function chooseGroupOption(value) {
  const stage = state.activeNode, images = groupImages();
  const fields = new Set(images.flatMap(img => state.items[img].group_invalidations?.[stage]?.[value] || []));
  if (fields.size && !confirm(`This choice conflicts with saved ${Array.from(fields).join(', ')}. Clear only those conflicting choices and continue? You can undo this.`)) return;
  const detail_classifications = {};
  if (stage === 'macro_interaction' && value === 'no_contact') {
    const unknown = new Map();
    for (const img of images) for (const detail of (state.items[img].group_action_details || [])) {
      if (detail.id.startsWith('custom_') && detail.caption?.trim() && detail.physical == null) unknown.set(groupDetailClassificationKey(detail), detail.label || detail.caption);
    }
    for (const [id, label] of unknown) {
      const answer = askGroupContact(label); if (answer === null) return;
      detail_classifications[id] = answer;
    }
  }
  const extra = {value, allow_truncate: fields.size > 0, detail_classifications, show_all: groupShowAllConfigurations && ['formation', 'cohesion'].includes(stage)};
  const custom = stage === 'macro_interaction' && (state.groupCustomModules.macro_interaction || []).find(m => m.id === value);
  if (custom && images.length) {
    if (interactionChoicePending) return;
    interactionChoicePending = true;
    try {
      const choices = await collectInteractionVariants({kind:'macro_interaction', stage, images, option_id:value, allow_truncate:extra.allow_truncate, show_all:extra.show_all}, custom.label);
      if (choices === null) return;
      extra.variant_choices = choices;
      return await groupBatch('choose', extra, images);
    } catch (_) { return; } finally { interactionChoicePending = false; }
  }
  return groupBatch('choose', extra, images);
}

async function chooseGroupMale(value, images = groupImages()) {
  const replacingMultiple = value !== 'keep' && images.some(img => (state.items[img].group_male_positions?.positions || []).length > 1);
  if (replacingMultiple && !confirm('This replaces multiple saved male positions with the chosen answer. Continue? You can undo this.')) return;
  return groupBatch('choose', {value, allow_truncate: replacingMultiple}, images);
}

async function restoreLegacyGroup() {
  if (groupImages().some(img => state.items[img].state.group_macro) &&
      !confirm('Restoring the previous individual caption clears the current macro choices. Continue? You can undo this.')) return;
  return groupBatch('restore_legacy');
}
async function assignGroupCount(count) {
  const invalid = groupImages().some(img => {
    const macro = state.items[img].state.group_macro || {};
    if (macro.structure && !(state.groupMacroOptions.formation[String(count)] || []).some(o => o.id === macro.structure)) return true;
    if ((state.items[img].group_action_details || []).some(d => (d.counts?.length ? !d.counts.includes(count) : d.pair_only && count !== 2) || (d.model_specific && (count > 4 || (d.performers?.positions || []).length > count)) || (d.schemaVersion === 2 && d.v2_template?.actorScope === 'per_model' && d.v2_count !== count))) return true;
    if ((state.items[img].group_male_positions?.positions || []).length && (count > 4 || state.items[img].group_male_positions.positions.length > count)) return true;
    if (macro.mixed_pair && count !== 2) return true;
    return Object.keys(state.groupMacroOptions).some(field => {
      const saved = macro[field + '_custom'];
      if (saved && saved.id === macro[field]) { const allowed = saved.counts?.length ? saved.counts : (saved.pair_only ? [2] : []); return !!allowed.length && !allowed.includes(count); }
      return macro[field] && !(state.groupMacroOptions[field][String(count)] || []).some(option => option.id === macro[field]);
    });
  });
  if (invalid && !confirm('Some saved choices do not fit this count. Clear those choices and continue? Previous individual annotations are retained.')) return;
  if (groupImages().some(img => state.items[img].state.group_race_skin && state.items[img].state.group_race_skin.count !== count) &&
      !confirm('Group model assignments (Race, Skin and Beauty) will be retained but withheld from captions until you restore the old count or clear and reassign them. Continue?')) return;
  return groupBatch('count', {value: count, allow_truncate: invalid, simple_caption: true});
}
async function routeSelectedGroup(enabled) {
  const images = Array.from(state.selected);
  if (!images.length) return;
  const data = await api('/api/group_route', {images, enabled});
  if (!enabled) { groupDirty = false; groupDraft = null; }
  for (const image of images) state.selected.delete(image);
  syncState(data);
  if (!enabled) setTab('pose');
}

// Remember positions and the last successfully used option per folder/tab/node.
const bucketScrollPositions = new Map();
const gridScrollPositions = new Map();
let renderedGridContext = null;
const lastUsedBuckets = new Map();
let renderedBucketContext = null;
let renderedBucketSignature = null;
let nodeSpeechEnabled = localStorage.getItem('conventionNodeSpeechEnabled') === 'true';
let nodeSpeechRate = Number(localStorage.getItem('conventionNodeSpeechRate') || '1.5');
if (![1, 1.25, 1.5, 1.75, 2].includes(nodeSpeechRate)) nodeSpeechRate = 1.5;
let lastSpokenNodeKey = null;
function syncNodeSpeechToggle() {
  const button = document.getElementById('node-speech-toggle');
  if (!button) return;
  const supported = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  button.disabled = !supported;
  button.setAttribute('aria-pressed', String(nodeSpeechEnabled && supported));
  button.setAttribute('aria-label', supported
    ? `Speak node prompts is ${nodeSpeechEnabled ? 'on' : 'off'}`
    : 'Node prompt speech is not supported in this browser');
  button.textContent = supported ? (nodeSpeechEnabled ? '🔊 Prompts on' : '🔇 Prompts off') : 'Speech unavailable';
  const rate = document.getElementById('node-speech-rate');
  if (rate) { rate.value = String(nodeSpeechRate); rate.disabled = !supported; }
}
function announceNodePrompt(nodeId, prompt) {
  // Speak the explanatory prompt beneath the plate title, not the title itself.
  syncNodeSpeechToggle();
  if (!nodeSpeechEnabled || !prompt || !('speechSynthesis' in window) || !('SpeechSynthesisUtterance' in window)) return;
  // Speak words only: punctuation can introduce awkward pauses in browser voices.
  // Replace all Unicode punctuation (slashes, commas, colons, dashes, etc.) with spaces.
  const spokenPrompt = prompt
    .split(/(?<=[.!?])\s+|;\s*/)
    .filter(part => !/\b(next|afterwards|later|following)\b/i.test(part))
    .join(' ')
    .replace(/\p{P}/gu, ' ').replace(/\s+/g, ' ').trim();
  const key = `${state.tab}:${nodeId}:${editMode ? 'edit' : 'normal'}:${spokenPrompt}`;
  if (key === lastSpokenNodeKey) return;
  lastSpokenNodeKey = key;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(spokenPrompt);
  utterance.rate = nodeSpeechRate;
  utterance.pitch = 1;
  window.speechSynthesis.speak(utterance);
}
function toggleNodeSpeech() {
  nodeSpeechEnabled = !nodeSpeechEnabled;
  localStorage.setItem('conventionNodeSpeechEnabled', String(nodeSpeechEnabled));
  syncNodeSpeechToggle();
  if (nodeSpeechEnabled) {
    const prompt = document.getElementById('node-prompt')?.textContent?.trim();
    announceNodePrompt(state.activeNode || '', prompt);
  } else if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }
}
document.addEventListener('DOMContentLoaded', () => {
  syncNodeSpeechToggle();
  document.getElementById('node-speech-toggle')?.addEventListener('click', toggleNodeSpeech);
  document.getElementById('node-speech-rate')?.addEventListener('change', event => {
    nodeSpeechRate = Number(event.target.value);
    localStorage.setItem('conventionNodeSpeechRate', String(nodeSpeechRate));
    lastSpokenNodeKey = null;
    if (nodeSpeechEnabled) {
      const prompt = document.getElementById('node-prompt')?.textContent?.trim();
      announceNodePrompt(state.activeNode || '', prompt);
    }
  });
});
let renderedBucketGroup = null;
let renderedSideSelection = null;
let bucketRenderGeneration = 0;
let inspectorGeneration = 0;
let modifierPending = false;
let editMode = null;
// Reuse image responses during a session, but refresh them when the folder is reloaded.
let imageCacheToken = `${Date.now()}-${Math.random().toString(36).slice(2)}`;

function bucketContext() {
  return JSON.stringify(editMode ? [state.folder, "edit", editMode.image, editMode.tab, editMode.nodeId] :
                        [state.folder, state.tab, state.activeNode]);
}

// Recommendations are duplicates of existing Pose buttons, never auto-applied.
// The exact selection and state are part of the request identity so a late
// response cannot be attached to a different image or workflow step.
let poseSuggestionKey = null, poseSuggestionResult = null, poseSuggestionGeneration = 0;
function poseSuggestionsContext(tab, nodeId) {
  const images = editMode ? [editMode.image] : [...state.selected];
  const workflow=['pose','camera'].includes(tab), tags=['beauty','race','pose-actions'].includes(tab);
  if ((!workflow && !tags) || (editMode ? !workflow || editMode.tab !== tab || editMode.nodeId !== nodeId : state.tab !== tab || state.activeNode !== nodeId) || !images.length || images.length > 32 || images.some(image=>!state.items[image] || (tab==='pose' && state.items[image]?.state?.group_mode) || (workflow && !editMode && state.items[image]?.[tab+'_node_id']!==nodeId)) || (nodeId === 'DONE' && tab !== 'camera')) return null;
  images.sort();
  return JSON.stringify([state.folder, imageCacheToken, images, nodeId, !!editMode, images.map(image=>state.items[image]?.state), document.getElementById('hs-model')?.value.trim() || '', tab, tab==='pose-actions' ? state.singletonActions : null, images.map(image=>state.items[image]?.review_pending)]);
}
function syncSuggestionVisibility() {
  const host=document.getElementById('workflow-suggestions');
  const tab=editMode?.tab || state.tab, nodeId=editMode?.nodeId || state.activeNode;
  const key=poseSuggestionsContext(tab,nodeId);
  if(poseSuggestionKey!==key){poseSuggestionKey=null;poseSuggestionResult=null;poseSuggestionGeneration++;host.replaceChildren();}
  host.hidden = !poseSuggestionKey || (hasSecondaryPanel() && secondaryView !== 'preview') ||
    (state.tab === 'pose-actions' && captionPanelMode !== 'suggestions');
}
function renderPoseSuggestions(list, tab, nodeId) {
  const host=document.getElementById('workflow-suggestions');
  const key=poseSuggestionsContext(tab,nodeId);
  if(!key){
    poseSuggestionKey=null;poseSuggestionResult=null;poseSuggestionGeneration++;host.replaceChildren();host.hidden=true;
    if(tab==='pose-actions' && captionPanelMode==='suggestions' && secondaryView==='preview'){
      host.textContent=state.selected.size ? 'Suggestions are unavailable for this selection.' : 'Select images to see suggestions.';host.hidden=false;
    }
    if(['pose','camera','beauty','race','pose-actions'].includes(tab) && state.selected.size>32 && !editMode && !(hasSecondaryPanel() && secondaryView!=='preview')){
      host.textContent='Select up to 32 images at this step to see suggestions.';host.hidden=false;
    }
    return;
  }
  const [folder,,images,,editing,,modelPath]=JSON.parse(key);
  const draw=result=>{
    if(poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key || renderedBucketContext!==bucketContext())return;
    const section=document.createElement('section');section.className='pose-suggested';section.setAttribute('aria-label','Suggested workflow choices');
    const heading=document.createElement('h4');heading.textContent=images.length===1 ? 'Suggested for this image · All' : `Suggested for ${images.length} images · All`;section.appendChild(heading);
    if(result){const refresh=document.createElement('button');refresh.type='button';refresh.textContent='Refresh suggestions';refresh.onclick=()=>{poseSuggestionKey=null;renderPoseSuggestions(list,tab,nodeId);};section.appendChild(refresh);}
    const note=document.createElement('p');note.className='pose-suggested-note';
    note.textContent=result ? (result.items.length ? (images.length===1 ? 'Matching workflow choices from image predictions and caption correlations. Review before choosing.' : 'Matching workflow choices averaged across selected images. Missing predictions count as zero. Review before choosing.') : 'No matching predictions for this step. All workflow choices remain available.') : 'Checking existing suggestions…';
    section.appendChild(note);
    if(result?.warning){const warning=document.createElement('p');warning.className='pose-suggested-note';warning.textContent=result.warning;section.appendChild(warning);}
    if(result)for(const item of result.items){
      const tagTab=['beauty','race','pose-actions'].includes(tab);
      const optionId=tab==='pose-actions' ? 'singleton-action-'+item.id : nodeId==='pose_action' ? 'pose-action-tag-'+item.id : item.id;
      let button;
      if(tagTab){
        button=document.createElement('button');button.type='button';button.className='bucket bucket-target subject-option';
        button.dataset.optId=optionId;button.dataset.group=item.group;
        button.textContent=tab==='pose-actions' ? item.label : `${item.group === 'race' ? 'Race / Phenotype' : state.appearanceSchema.groups.find(g=>g.id===item.group)?.title || item.group}: ${item.label}`;
        button.draggable=tab!=='race';
        button.ondragstart=e=>{
          if(poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key){e.preventDefault();return;}
          if(tab==='pose-actions')actionPlateDrag(e,'singleton_action',item.id);
          else {e.dataTransfer.setData('application/x-appearance-label',JSON.stringify({group:item.group,label:item.label,tab:'beauty'}));e.dataTransfer.effectAllowed='copy';}
        };
      } else {
        const original=Array.from(document.querySelectorAll('#bucket-list .bucket-target, #camera-shot-modifiers .bucket-target')).find(b=>b.dataset.optId===optionId && !b.disabled);
        if(!original)continue;
        button=original.cloneNode(true);
        if(button.dataset.cameraShot)button.ondragstart=e=>{
          if(poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key){e.preventDefault();return;}
          e.dataTransfer.setData('application/x-camera-shot',button.dataset.cameraShot);e.dataTransfer.effectAllowed='copy';
        };
      }
      button.dataset.suggestedId=item.id;
      button.title=`${item.source === 'lexical' ? 'Caption correlation' : item.source.toUpperCase() + ' image prediction'}: ${item.evidence}`;
      button.onclick=()=>{
        if(poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key || renderedBucketContext!==bucketContext())return;
        if(tab==='pose-actions')setPoseActionTags(groupImages(),item.id);
        else if(tagTab)setSubjectLabel(item.group,item.label,Array.from(state.selected));
        else {const live=Array.from(document.querySelectorAll('#bucket-list .bucket-target, #camera-shot-modifiers .bucket-target')).find(b=>b.dataset.optId===optionId && !b.disabled);if(live)live.click();}
      };
      section.appendChild(button);
    }
    host.replaceChildren(section);
    host.hidden=(hasSecondaryPanel() && secondaryView!=='preview') || (state.tab==='pose-actions' && captionPanelMode!=='suggestions');
  };
  if(poseSuggestionKey===key){draw(poseSuggestionResult);return;}
  poseSuggestionKey=key;poseSuggestionResult=null;const generation=++poseSuggestionGeneration;draw(null);
  hsApi('/api/pose_workflow_suggestions',{folder,images,node_id:nodeId,editing,model_path:modelPath || null,tab}).then(result=>{
    if(generation!==poseSuggestionGeneration || poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key)return;
    poseSuggestionResult=result;draw(result);
  }).catch(error=>{
    if(generation!==poseSuggestionGeneration || poseSuggestionKey!==key || poseSuggestionsContext(tab,nodeId)!==key)return;
    poseSuggestionResult={items:[],warning:error.message};draw(poseSuggestionResult);
  });
}

function highlightLastUsed() {
  const list = document.getElementById("bucket-list");
  const lastId = lastUsedBuckets.get(renderedBucketContext);
  list.querySelectorAll(".bucket").forEach(bucket => {
    const targets = bucket.matches(".bucket-target") ? [bucket] : bucket.querySelectorAll(".bucket-target");
    bucket.classList.toggle("last-used", !!lastId && Array.from(targets).some(target => target.dataset.optId === lastId));
  });
}

const poseHoverLabel = document.getElementById("pose-hover-label");
let poseHoverOwner = null;
function hidePoseHoverLabel(owner = null) {
  if (owner && owner !== poseHoverOwner) return;
  poseHoverLabel.hidden = true;
  poseHoverOwner = null;
}
function showPoseHoverLabel(owner, text) {
  poseHoverOwner = owner;
  poseHoverLabel.textContent = text;
  poseHoverLabel.hidden = false;
  const plate = owner.getBoundingClientRect();
  const label = poseHoverLabel.getBoundingClientRect();
  const gap = 8;
  // Prefer outside the sidebar, but keep the label inside narrow viewports.
  const right = plate.right + gap;
  const left = right + label.width <= window.innerWidth - gap ? right : plate.left - label.width - gap;
  poseHoverLabel.style.left = Math.max(gap, Math.min(left, window.innerWidth - label.width - gap)) + "px";
  poseHoverLabel.style.top = Math.max(gap, Math.min(plate.top, window.innerHeight - label.height - gap)) + "px";
}
// The floating description is shared by pose archetypes and action plates.
function attachPlateHover(button, text, detailId, label) {
  if (!text) return;
  button.setAttribute("aria-label", label);
  const detail = document.createElement("span"); detail.className = "pose-archetype-detail";
  detail.id = detailId; detail.textContent = text;
  button.setAttribute("aria-describedby", detail.id); button.appendChild(detail);
  button.addEventListener("mouseenter", () => showPoseHoverLabel(button, text));
  button.addEventListener("mouseleave", () => {
    if (!button.matches(":focus-visible")) hidePoseHoverLabel(button);
  });
  button.addEventListener("focus", () => {
    if (button.matches(":focus-visible")) showPoseHoverLabel(button, text);
  });
  button.addEventListener("blur", () => {
    if (!button.matches(":hover")) hidePoseHoverLabel(button);
  });
  button.addEventListener("click", () => hidePoseHoverLabel(button));
  button.addEventListener("dragstart", () => hidePoseHoverLabel(button));
}
window.addEventListener("resize", () => hidePoseHoverLabel());
document.addEventListener("keydown", e => { if (e.key === "Escape") hidePoseHoverLabel(); });
document.getElementById("bucket-list").addEventListener("scroll", e => {
  hidePoseHoverLabel();
  if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, e.currentTarget.scrollTop);
}, {passive: true});

function isSubjectTab() { return state.tab === "race" || state.tab === "beauty"; }
const RACE_UNASSIGNED = "race-unassigned";
const RACE_GROUP = "race-group";
let groupRacePending = null;
let secondaryView = 'preview';
let captionPanelMode = 'preview';
function hasSecondaryPanel() { return state.tab === 'pose-actions' || state.tab === 'group'; }
function secondaryRaceGroup() { return state.tab === 'group' && secondaryView === 'race'; }

function raceNode(race) { return "race:" + race; }
function selectedRace() { return state.activeNode?.startsWith("race:") ? state.activeNode.slice(5) : null; }
function raceCounts() {
  const counts = new Map();
  for (const img of state.images) {
    if (state.items[img]?.state?.group_mode) continue;
    const race = state.items[img]?.state?.subject_race || "";
    counts.set(race, (counts.get(race) || 0) + 1);
  }
  return counts;
}
function defaultRaceNode() {
  const counts = raceCounts();
  if ((counts.get("") || 0) || !state.images.length) return RACE_UNASSIGNED;
  const first = state.appearanceSchema.races.find(r => counts.has(r)) || [...counts.keys()].find(Boolean);
  if (first) return raceNode(first);
  return state.images.some(img => state.items[img]?.state?.group_mode) ? RACE_GROUP : RACE_UNASSIGNED;
}

function nodeKey() {
  return state.tab === "group" ? "group_step" : state.tab === "camera" ? "camera_node_id" : state.tab === "production" ? "production_node_id" : "pose_node_id";
}
function groupKey() {
  return state.tab === "group" ? "group_count" : state.tab === "camera" ? "camera_group_id" : state.tab === "production" ? "production_group_id" : "pose_group_id";
}
function groupLabelKey() {
  return state.tab === "group" ? "group_count_label" : state.tab === "camera" ? "camera_group_label" : state.tab === "production" ? "production_group_label" : "pose_group_label";
}

function setThumbSize(px) {
  document.documentElement.style.setProperty('--thumb', px + 'px');
}

async function api(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body || {})
  });
  if (!res.ok) {
    const err = await res.text();
    if (!path.startsWith('/api/identity_')) alert("Error: " + err);
    throw new Error(err);
  }
  return res.json();
}

let workspaceRequestGeneration = 0;
async function loadFolder() {
  if (state.tab === "group" && !confirmGroupDiscard()) return;
  const folder = document.getElementById("folder-input").value.trim();
  if (!folder) return;
  const generation = ++workspaceRequestGeneration;
  try {
    const data = await api("/api/load", {folder});
    if (generation !== workspaceRequestGeneration) return;
    imageCacheToken = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    groupDirty = false; groupDraft = null;
    syncState(data);
  } catch (error) {
    document.getElementById("reboot-status").textContent = `Could not load folder: ${error.message || String(error)}`;
  }
}

async function initializeWorkspace() {
  const generation = workspaceRequestGeneration;
  try {
    const response = await fetch("/api/health", {cache: "no-store"});
    if (!response.ok) throw new Error("Unable to check the application status.");
    const health = await response.json();
    if (health.startup_error) {
      document.getElementById("reboot-status").textContent = health.startup_error;
    }
    showUpdateInfo(health.update);
    const res = await fetch("/api/state", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}", cache: "no-store"});
    if (!res.ok) throw new Error("Unable to restore the workspace.");
    const data = await res.json();
    if (generation !== workspaceRequestGeneration) return;
    if (data.folder) syncState(data, {preserveFolderInput: true});
  } catch (error) {
    document.getElementById("reboot-status").textContent = "Could not reconnect to the app. Refresh to retry.";
  }
}

function showUpdateInfo(update) {
  const info = document.getElementById('update-info');
  info.hidden = !update;
  if (!update) return;
  const when = new Date(update.timestamp * 1000).toLocaleString([], {day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'});
  info.className = update.status === 'failed' ? 'update-failed' : update.status === 'updated' ? 'update-new' : '';
  // A problem is shown in full; otherwise show which version is running.
  info.textContent = update.status === 'failed' ? update.message
    : `${update.status === 'updated' ? 'Updated' : update.status === 'current' ? 'Up to date' : 'Version'}: ${update.subject} (${when})`;
  info.title = [update.message, `Running: ${update.subject} (${when})`].filter(Boolean).join('\n');
}

async function rebootApp() {
  if (rebooting) return;
  if (!confirm("Reboot CaptionX and install the latest update? Your saved work and loaded folder will be restored, but the undo history will be cleared.")) return;
  rebooting = true;
  const button = document.getElementById("reboot-btn");
  const status = document.getElementById("reboot-status");
  button.disabled = true;
  status.textContent = "Updating and rebooting…";
  try {
    // Reboot must remain usable even if initial workspace restoration is slow.
    const response = await fetch("/api/reboot", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}", cache: "no-store"});
    if (!response.ok) throw new Error(await response.text());
    const {instance_id: oldInstance} = await response.json();
    const deadline = Date.now() + 240000;
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 500));
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 2000);
      try {
        const health = await fetch("/api/health", {cache: "no-store", signal: controller.signal});
        if (health.ok && (await health.json()).instance_id !== oldInstance) {
          window.location.reload();
          return;
        }
      } catch (_) { /* The server is restarting. */ }
      finally { clearTimeout(timeout); }
    }
    throw new Error("The app did not come back within four minutes. Check the console and refresh this page.");
  } catch (error) {
    status.textContent = error.message || "Reboot failed. Check the console and refresh this page.";
    button.disabled = false;
    rebooting = false;
  }
}

function syncState(data, {preserveFolderInput = false} = {}) {
  const previousFilterGroups = (state.tab === "production" || state.activeNode?.startsWith("seated_leg_tier__"))
    ? getFilterGroupsForActiveNode().length : 0;
  inlineCatalog = null;
  const folderChanged = state.folder !== data.folder;
  if (folderChanged) {
    viewerImage = '';
    sendViewerImage();
    // Do not carry a Head Start batch into a different folder, even when
    // filenames happen to be identical.
    if (state.tab === 'headstart') state.selected.clear();
  }
  if (folderChanged) { editMode = null; groupActionAxis = 'left_right'; groupActionPerformers = []; }
  state.folder = data.folder;
  state.images = data.images;
  state.items = data.items;
  state.identityStatus = data.identity_status || {recurring:0, identities:0};
  const identityTab = document.getElementById('identity-library-tab');
  if (identityTab) identityTab.textContent = `Recurring identities · ${state.identityStatus.recurring || 0}` + (state.identityStatus.review ? ` · ${state.identityStatus.review} to review` : '');
  const identityPageCount = document.getElementById('identity-page-count');
  if (identityPageCount) identityPageCount.textContent = `${state.identityStatus.recurring || 0} recurring · ${state.identityStatus.identities || 0} detected in this dataset`;
  state.canUndo = data.can_undo;
  state.groupMacroOptions = data.group_macro_options || {};
  state.groupSimpleInteractionCaptions = data.group_simple_interaction_captions || {};
  state.groupPairActionSuggestions = data.group_pair_action_suggestions || {};
  state.groupPairPostureConflicts = data.group_pair_posture_conflicts || {};
  state.groupCustomModules = data.group_custom_modules || {cohesion: [], macro_interaction: [], action_detail: []};
  state.singletonActions = data.singleton_actions || [];
  state.cameraShotModifiers = data.camera_shot_modifiers || {};
  state.groupCustomModuleReference = data.group_custom_module_reference || '';
  state.appearanceSchema = data.appearance_schema || state.appearanceSchema;
  const folderInput = document.getElementById("folder-input");
  // A late startup restore must not overwrite a path the user has started typing.
  if (!preserveFolderInput || (document.activeElement !== folderInput && !folderInput.value.trim())) folderInput.value = state.folder;
  document.getElementById("undo-btn").disabled = !state.canUndo;

  if (state.tab === "group") {
    const counts = groupCounts();
    if (folderChanged || !state.activeNode || !counts[state.activeNode]) {
      state.activeNode = groupDefaultStep(); state.activeFilter = null;
    }
    const filters = getFilterGroupsForActiveNode();
    if (filters.length <= 1) state.activeFilter = "ALL";
    else if (!state.activeFilter || (state.activeFilter !== "ALL" && !filters.some(f => f.id === state.activeFilter))) state.activeFilter = filters[0].id;
    for (const img of Array.from(state.selected)) if (!isImageVisible(img)) state.selected.delete(img);
    renderAll(); return;
  }
  if (state.tab === "headstart") { state.activeNode = "all"; state.activeFilter = "ALL"; renderAll(); return; }
  if (state.tab === "pose-actions") {
    state.activeNode = "all"; state.activeFilter = "ALL";
    for (const img of Array.from(state.selected)) if (!isImageVisible(img)) state.selected.delete(img);
    renderAll(); return;
  }
  if (isSubjectTab()) {
    if (folderChanged || !state.activeNode) state.activeNode = state.tab === "race" ? defaultRaceNode() : state.appearanceSchema.tabs[0]?.id;
    if (state.tab === "race" && selectedRace() && !raceCounts().has(selectedRace())) state.activeNode = defaultRaceNode();
    for (const img of Array.from(state.selected)) if (!isImageVisible(img)) state.selected.delete(img);
    renderAll();
    return;
  }
  const counts = state.tab === "pose" ? getNodeCounts({excludeQuarantined: true}) : getNodeCounts();
  if (folderChanged || !state.activeNode || !counts[state.activeNode]) {
    // Preserve a manually chosen subtab while it still has active (non-quarantined) images.
    // Once all images on a subtab are quarantined or moved on, Pose advances away and never pulls back.
    state.activeNode = state.tab === "pose" ? defaultPoseActiveNode(counts) : defaultActiveNode(counts);
    state.activeFilter = null;
  }

  // Keep activeFilter valid or auto-select the first active filter group so categories don't mix
  const fGroups = getFilterGroupsForActiveNode();
  const activeFGroups = state.tab === "pose" && state.activeNode === "sitting_archetype"
    ? fGroups.filter(g => g.activeCount > 0)
    : fGroups;
  if (fGroups.length <= 1) {
    state.activeFilter = "ALL";
  } else if (!state.activeFilter || (state.activeFilter !== "ALL" && !fGroups.some(g => g.id === state.activeFilter)) ||
             ((state.tab === "production" || state.activeNode?.startsWith("seated_leg_tier__")) && state.activeFilter === "ALL" && previousFilterGroups <= 1) ||
             (activeFGroups.length > 0 && state.activeFilter !== "ALL" && !activeFGroups.some(g => g.id === state.activeFilter))) {
    state.activeFilter = (activeFGroups[0] || fGroups[0]).id;
  }

  for (const img of Array.from(state.selected)) {
    if (!isImageVisible(img)) {
      state.selected.delete(img);
    }
  }
  renderAll();
}

function isQuarantinedItem(it) {
  return !!(it && !it.state?.group_mode && it.pose_node_id === "sitting_archetype" && it.state?.sitting_quarantined);
}

function isImageQuarantined(img) {
  return isQuarantinedItem(state.items[img]);
}

function getNodeCounts(opts = {}) {
  const excludeQuarantined = !!opts.excludeQuarantined;
  const k = nodeKey();
  const counts = {};
  for (const img of state.images) {
    const it = state.items[img];
    if (state.tab === "pose" && it.state.group_mode) continue;
    if (excludeQuarantined && state.tab === "pose" && isQuarantinedItem(it)) continue;
    const nid = it[k];
    counts[nid] = (counts[nid] || 0) + 1;
  }
  return counts;
}

// Rank pending subtabs by image count. Equal counts retain their existing
// display order; DONE participates only when no pending subtab remains.
function defaultActiveNode(counts) {
  const pending = Object.keys(counts)
    .filter(id => id !== "DONE" && counts[id] > 0)
    .sort((a, b) => counts[b] - counts[a]);
  return pending[1] || pending[0] || (counts.DONE > 0 ? "DONE" : null);
}

// Prefer the second most populated pending Pose tab, but never choose the
// base standing archetype while another pending tab is available. If standing
// happens to be second, try the next lower rank, then the largest. Ties keep
// the existing display order, as in defaultActiveNode; DONE is a last resort.
function defaultPoseActiveNode(counts) {
  const pending = Object.keys(counts)
    .filter(id => id !== "DONE" && counts[id] > 0)
    .sort((a, b) => counts[b] - counts[a]);
  const ranked = [...pending.slice(1), ...pending.slice(0, 1)];
  return ranked.find(id => id !== "standing_archetype") || pending[0] || (counts.DONE > 0 ? "DONE" : null);
}

function getFilterGroupsForActiveNode() {
  if (!state.activeNode || (state.activeNode === "DONE" && state.tab !== "production")) return [];
  const nk = nodeKey();
  const gk = groupKey();
  const glk = groupLabelKey();
  const map = new Map();
  for (const img of state.images) {
    const it = state.items[img];
    if (state.tab === "pose" && it.state.group_mode) continue;
    if (state.tab === "group" && !it.state.group_mode) continue;
    if (it[nk] !== state.activeNode) continue;
    const gid = state.tab === "group" ? it.group_count : (it[gk] || "all");
    const glbl = state.tab === "group" && it.group_count ? `${it.group_count} models` : (it[glk] || "All");
    if (!map.has(gid)) {
      map.set(gid, { id: gid, label: glbl, count: 0, activeCount: 0 });
    }
    const entry = map.get(gid);
    entry.count += 1;
    if (!(state.tab === "pose" && isQuarantinedItem(it))) entry.activeCount += 1;
  }
  return Array.from(map.values());
}

function isImageVisible(img) {
  const it = state.items[img];
  if (!it) return false;
  if (state.tab === "group") return !!it.state.group_mode && it.group_step === state.activeNode &&
    (!state.activeFilter || state.activeFilter === "ALL" || it.group_count === state.activeFilter);
  if (state.tab === "pose-actions") return !it.state.group_mode;
  if (state.tab === "pose" && it.state.group_mode) return false;
  if (state.tab === "race") return state.activeNode === RACE_GROUP ? !!it.state.group_mode : !it.state.group_mode && (selectedRace() ? it.state.subject_race === selectedRace() : !it.state.subject_race);
  if (state.tab === "beauty") return true;
  if (it[nodeKey()] !== state.activeNode) return false;
  if (state.activeFilter && state.activeFilter !== "ALL") {
    if (it[groupKey()] !== state.activeFilter) return false;
  }
  return true;
}

function visibleImages() {
  return state.images.filter(isImageVisible);
}

function setTab(tab) {
  if (state.tab === "group" && !confirmGroupDiscard()) return false;
  groupDirty = false;
  editMode = null;
  const previousSelection = [...state.selected];
  const previousImage = previousSelection.length === 1 ? previousSelection[0] : '';
  state.tab = tab;
  document.getElementById('secondary-picker').hidden = !hasSecondaryPanel();
  if (!hasSecondaryPanel()) { document.getElementById('secondary-panel').hidden = true; document.getElementById('inspector-body').hidden = false; document.getElementById('inline-search').hidden = false; document.getElementById('inspector-title').textContent = 'Compiled Caption Preview'; }
  document.body.classList.toggle('headstart-mode', tab === 'headstart');
  document.getElementById('headstart-panel').hidden = tab !== 'headstart';
  if (tab !== 'headstart') { document.getElementById('hs-grid').replaceChildren(); hsGridSignature = '';
    clearTimeout(hsLexicalTimer); hsLexical=null; hsLexicalSignature=''; hsLexicalGeneration++; hsPublishLexical(); }
  document.getElementById('tab-headstart').classList.toggle('active', tab === 'headstart');
  document.getElementById("tab-camera").classList.toggle("active", tab === "camera");
  document.getElementById("tab-pose").classList.toggle("active", tab === "pose");
  document.getElementById("tab-pose-actions").classList.toggle("active", tab === "pose-actions");
  document.getElementById("tab-group").classList.toggle("active", tab === "group");
  document.getElementById("move-group-btn").hidden = tab !== "pose";
  groupDraft = null;
  document.getElementById("tab-beauty").classList.toggle("active", tab === "beauty");
  document.getElementById("tab-race").classList.toggle("active", tab === "race");
  document.getElementById("tab-production").classList.toggle("active", tab === "production");
  state.activeNode = null;
  state.activeFilter = null;
  state.selected.clear();
  if (tab === "group") {
    state.activeNode = groupDefaultStep();
    const filters = getFilterGroupsForActiveNode(); state.activeFilter = filters.length > 1 ? filters[0].id : "ALL";
    renderAll(); return;
  }
  if (tab === "headstart") { state.activeNode = "all"; state.activeFilter = "ALL"; hsImage = previousImage || hsImage; state.selected = new Set(previousSelection); renderAll(); return; }
  if (tab === "pose-actions") { state.activeNode = "all"; state.activeFilter = "ALL"; renderAll(); return; }
  if (isSubjectTab()) {
    state.activeNode = tab === "race" ? defaultRaceNode() : state.appearanceSchema.tabs[0]?.id;
    state.activeFilter = "ALL";
    renderAll();
    return;
  }
  const counts = tab === "pose" ? getNodeCounts({excludeQuarantined: true}) : getNodeCounts();
  state.activeNode = tab === "pose" ? defaultPoseActiveNode(counts) : defaultActiveNode(counts);
  const fGroups = getFilterGroupsForActiveNode();
  const activeFGroups = tab === "pose" && state.activeNode === "sitting_archetype" ? fGroups.filter(g => g.activeCount > 0) : fGroups;
  state.activeFilter = fGroups.length > 1 ? (activeFGroups[0] || fGroups[0]).id : "ALL";
  renderAll();
}

function updateWorkflowIndicators() {
  for (const tab of ["camera", "pose"]) {
    const button = document.getElementById(`tab-${tab}`);
    const records = state.images.map(img => state.items[img]).filter(
      item => item && (tab !== "pose" || (!item.state.group_mode && !isQuarantinedItem(item)))
    );
    const reviews = records.filter(item => (item.review_pending || []).includes(tab)).length;
    const pending = records.filter(item => item[`${tab}_node_id`] !== "DONE" || (item.review_pending || []).includes(tab)).length;
    button.classList.toggle("review-needed", reviews > 0);
    button.querySelector(".workflow-count")?.remove();
    if (reviews) {
      const count = document.createElement("span");
      count.className = "workflow-count review-needed";
      count.textContent = `${reviews} review`;
      button.appendChild(count);
    }
    const label = tab === "camera" ? "Camera Orientation" : "Pose";
    button.title = `${label}: ${pending} image${pending === 1 ? "" : "s"} pending; ${reviews} need review`;
  }
}

function renderNodeBar() {
  updateWorkflowIndicators();
  const bar = document.getElementById("node-bar");
  if (state.tab === "pose-actions") { bar.replaceChildren(); return; }
  if (state.tab === "group") {
    bar.replaceChildren();
    const counts = groupCounts();
    for (const step of GROUP_STEPS) {
      if (!counts[step]) continue;
      const pill = document.createElement("button"); pill.type = "button"; pill.dataset.nodeId = step;
      pill.className = "node-pill" + (state.activeNode === step ? " active" : "") + (step === "done" ? " done" : "");
      pill.textContent = `${GROUP_LABELS[step]} (${counts[step]})`;
      pill.onclick = () => {
        if (!confirmGroupDiscard()) return;
        groupDirty = false; state.activeNode = step; state.selected.clear(); state.activeFilter = null;
        const filters = getFilterGroupsForActiveNode(); state.activeFilter = filters.length > 1 ? filters[0].id : "ALL"; renderAll();
      };
      bar.appendChild(pill);
    }
    return;
  }
  if (isSubjectTab()) {
    const previousScroll = bar.scrollLeft;
    bar.replaceChildren();
    const counts = state.tab === "race" ? raceCounts() : null;
    const orderedRaces = state.tab === "race" ? [
      ...state.appearanceSchema.races.filter(r => counts.has(r)),
      ...[...counts.keys()].filter(r => r && !state.appearanceSchema.races.includes(r))
    ] : [];
    const groups = state.tab === "race" ? [
      {id: RACE_UNASSIGNED, title: `Unassigned (${counts.get("") || 0})`},
      ...(state.images.some(img => state.items[img]?.state?.group_mode) ? [{id: RACE_GROUP, title: `Group (${state.images.filter(img => state.items[img]?.state?.group_mode).length})`}] : []),
      ...orderedRaces.map(r => ({id: raceNode(r), title: `${r} (${counts.get(r)})`}))
    ] : state.appearanceSchema.tabs;
    for (const group of groups) {
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = "node-pill" + (group.id === state.activeNode ? " active" : "");
      pill.dataset.nodeId = group.id;
      pill.textContent = group.title;
      pill.setAttribute("aria-pressed", String(group.id === state.activeNode));
      pill.onclick = () => { state.activeNode = group.id; if (state.tab === "race") state.selected.clear(); renderAll(); };
      bar.appendChild(pill);
    }
    bar.scrollLeft = previousScroll;
    return;
  }
  const scrollLeft = bar.scrollLeft;
  const counts = getNodeCounts();
  const activeCounts = state.tab === "pose" ? getNodeCounts({excludeQuarantined: true}) : counts;
  const keys = Object.keys(counts);
  keys.sort((a, b) => {
    const rank = id => id === "DONE" ? 2 : (state.tab === "pose" && !activeCounts[id] ? 1 : 0);
    return rank(a) - rank(b);
  });
  const fragment = document.createDocumentFragment();

  for (const nid of keys) {
    const pill = document.createElement("button");
    pill.type = "button";
    pill.dataset.nodeId = nid;
    const reviewCount = (state.tab === "camera" || state.tab === "pose")
      ? state.images.filter(img => !(state.tab === "pose" && isImageQuarantined(img)) && state.items[img][nodeKey()] === nid && (state.items[img].review_pending || []).includes(state.tab)).length : 0;
    const quarantinedCount = (state.tab === "pose" && nid === "sitting_archetype")
      ? (counts[nid] - (activeCounts[nid] || 0))
      : 0;
    const quarantinedOnly = quarantinedCount > 0 && !(activeCounts[nid] > 0);
    pill.className = "node-pill"
      + (nid === state.activeNode ? " active" : "")
      + (nid === "DONE" ? " done" : "")
      + (quarantinedOnly ? " quarantined-only" : "")
      + (reviewCount ? " review-needed" : "");
    const productionLabels = {photo_hardware: "1. Camera / Hardware", shoot_type: "2. Shoot Type", DONE: "Completed"};
    const baseLabel = state.tab === "production" ? (productionLabels[nid] || nid) : nid;
    if (quarantinedCount > 0) {
      const act = activeCounts[nid] || 0;
      pill.textContent = act > 0
        ? `${baseLabel} (${act} · ${quarantinedCount} quarantined)`
        : `${baseLabel} (${quarantinedCount} quarantined)`;
    } else {
      pill.textContent = `${baseLabel} (${counts[nid]})`;
    }
    if (reviewCount) {
      const review = document.createElement("span"); review.className = "node-review-count";
      review.textContent = ` · ${reviewCount} review`; pill.appendChild(review);
      pill.title = `${reviewCount} image${reviewCount === 1 ? "" : "s"} need review at this step`;
    }
    pill.setAttribute("aria-pressed", String(nid === state.activeNode));
    pill.onclick = () => {
      editMode = null;
      state.activeNode = nid;
      state.selected.clear();
      const fGroups = getFilterGroupsForActiveNode();
      state.activeFilter = fGroups.length > 1 ? fGroups[0].id : "ALL";
      renderAll();
    };
    fragment.appendChild(pill);
  }
  bar.replaceChildren(fragment);
  bar.scrollLeft = scrollLeft;
}

function renderFilterBar() {
  const bar = document.getElementById("filter-bar");
  bar.innerHTML = "";
  if (isSubjectTab() || state.tab === "pose-actions") { bar.classList.remove("visible"); return; }
  const groups = getFilterGroupsForActiveNode();
  if (groups.length <= 1) {
    bar.classList.remove("visible");
    return;
  }
  bar.classList.add("visible");

  const lbl = document.createElement("span");
  lbl.className = "filter-label";
  lbl.textContent = "Filter Category:";
  bar.appendChild(lbl);

  let total = 0;
  for (const g of groups) {
    total += g.count;
    const pill = document.createElement("div");
    pill.className = "filter-pill" + (state.activeFilter === g.id ? " active" : "");
    pill.textContent = `${g.label} (${g.count})`;
    pill.onclick = () => {
      editMode = null;
      state.activeFilter = g.id;
      state.selected.clear();
      renderAll();
    };
    bar.appendChild(pill);
  }

  const allPill = document.createElement("div");
  allPill.className = "filter-pill" + (state.activeFilter === "ALL" ? " active" : "");
  allPill.textContent = `All Mixed (${total})`;
  allPill.onclick = () => {
    editMode = null;
    state.activeFilter = "ALL";
    state.selected.clear();
    renderAll();
  };
  bar.appendChild(allPill);
}

// Build the local search index from the same schema used by the panels.
function beautySearchCatalog(includeRaceSkin = false) {
  const ids = new Set(state.appearanceSchema.tabs.flatMap(tab => tab.groups));
  if (includeRaceSkin) for (const id of state.appearanceSchema.race_skin_groups) ids.add(id);
  const entries = [];
  if (includeRaceSkin) {
    for (const label of state.appearanceSchema.races) {
      entries.push({group:"race", tab:"race", section:"Race & Skin — Race / Phenotype", title:label,
                    words:`${label} ${label.replace(/[^a-z0-9]/gi, "")} race phenotype`});
    }
  }
  for (const group of state.appearanceSchema.groups) {
    if (!ids.has(group.id)) continue;
    const grouped = new Set((group.segmented || []).flatMap(p => p.choices.map(c => c.label)));
    const raceSkin = includeRaceSkin && state.appearanceSchema.race_skin_groups.includes(group.id);
    for (const label of group.options) {
      if ((group.hidden_options || []).includes(label)) continue;
      const display = state.appearanceSchema.custom_labels?.[group.id]?.[label] || label;
      const captionWording = state.appearanceSchema.custom_wording?.[group.id]?.[label] || label;
      if (!grouped.has(label)) {
        entries.push({group: group.id, tab: raceSkin ? "race" : "beauty",
                      section: raceSkin ? `Race & Skin — ${group.title}` : group.title,
                      title: display, canonical_title: label,
                      words: [label, display, captionWording, label.replace(/\s+/g, ""), (raceSkin ? "skin tone" : ""), group.search_context || "", group.search_aliases?.[label] || ""].join(" ")});
      }
    }
    for (const plate of (group.segmented || [])) {
      const aliases = plate.title === "Pierced" ? "piercing pierced nipple piercing double both" : "";
      const mappedPlate = {...plate, choices: plate.choices.map(choice => ({...choice, title: state.appearanceSchema.custom_labels?.[group.id]?.[choice.label] || choice.title}))};
      entries.push({group: group.id, tab: raceSkin ? "race" : "beauty",
                    section: raceSkin ? `Race & Skin — ${group.title}` : group.title, title: plate.title, plate:mappedPlate,
                    words: [plate.title, ...mappedPlate.choices.flatMap(c => [c.label, c.title, state.appearanceSchema.custom_wording?.[group.id]?.[c.label] || ""]), aliases].join(" ")});
    }
  }
  return entries;
}

function soloActionSearchCatalog() {
  return (state.singletonActions || []).filter(action => !action.hidden).map(action => ({
    group: 'singleton_action', tab: 'pose-actions', section: 'Pose Actions',
    title: action.label, actionId: action.id,
    words: [action.label, action.label.replace(/\s+/g, ''), 'pose action', ...action.modes.map(mode => mode.text), ...(action.clothing_items || []), ...(action.body_parts || [])].join(' '),
  }));
}

function cameraShotSearchCatalog() {
  const aliases = {telephoto:'telephoto lens long lens', '50mm':'50 mm fifty millimetre lens', '35mm':'35 mm thirty five millimetre lens'};
  return Object.entries(state.cameraShotModifiers).map(([id, label]) => ({
    group:'camera_shot_modifier', section:'Camera details', title:label, cameraShotId:id,
    words:[label, aliases[id] || '', 'camera shot focal length'].join(' '),
  }));
}

function searchText(text) {
  return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
}

function searchDistance(a, b) {
  if (Math.abs(a.length - b.length) > 2) return 3;
  let previous = Array.from({length: b.length + 1}, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) next[j] = Math.min(next[j - 1] + 1, previous[j] + 1, previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    previous = next;
  }
  return previous[b.length];
}

// Shift+click in a search box queues results; a normal click then adds them all.
function searchStack(wrap, input) {
  const queue = new Map(); let running = false;
  const bar = document.createElement("div"); bar.className = "beauty-search-stack"; bar.hidden = true;
  bar.setAttribute("aria-live", "polite");
  wrap.insertBefore(bar, input.nextSibling);
  const show = text => { bar.textContent = text; bar.hidden = !text; };
  const mark = () => {
    for (const b of wrap.querySelectorAll(".beauty-search-result")) b.classList.toggle("stacked", queue.has(b.dataset.stackKey));
    show(queue.size ? `Queued: ${[...queue.values()].map(q => q.name).join(" + ")}. Click a result to add them all. Esc cancels.` : "");
  };
  const clear = () => { queue.clear(); mark(); };
  input.addEventListener("keydown", e => { if (e.key === "Escape") clear(); });
  wrap.addEventListener("focusout", () => setTimeout(() => { if (!wrap.contains(document.activeElement)) clear(); }, 0));
  // choose() returns {name, run, single}; run() returns false or throws if nothing changed.
  return (button, key, choose) => {
    button.dataset.stackKey = key;
    button.classList.toggle("stacked", queue.has(key));
    button.onmousedown = e => { if (e.shiftKey) e.preventDefault(); };
    button.onclick = async e => {
      const chosen = choose();
      if (e.shiftKey) {
        if (chosen.single) { show("Group images take one tag at a time: click without Shift."); return; }
        // Shift+click again removes it; a different dropdown choice replaces it.
        if (queue.get(key)?.name === chosen.name) queue.delete(key); else queue.set(key, chosen);
        mark(); input.focus(); input.select(); return;
      }
      if (running) return;
      const batch = [...queue].filter(([other]) => other !== key).map(([, q]) => q.run);
      batch.push(chosen.run); clear(); running = true; button.disabled = true;
      try { for (const run of batch) if (await run() === false) break; }
      catch (_) { /* API errors have already been shown. */ }
      finally { running = false; button.disabled = false; }
    };
  };
}

// The dropdown choice named in the search. A strength such as "very" wins over
// the plate's own word, so "very engorged" does not pick plain "Engorged".
function mentionedChoice(choices, query, plateTitle = "") {
  const generic = choice => ` ${searchText(plateTitle)} `.includes(` ${searchText(choice.title)} `) ? 1 : 0;
  const typed = ` ${searchText(query)} `;
  return choices.filter(choice => typed.includes(` ${searchText(choice.title)} `))
    .sort((a, b) => generic(a) - generic(b) || b.title.length - a.title.length)[0];
}

function searchBeautyOptions(catalog, query, limit = 7) {
  const q = searchText(query);
  if (!q) return [];
  const tokens = q.split(" ");
  return catalog.map((entry, index) => {
    const name = searchText(entry.title);
    const text = searchText(entry.words);
    const words = text.split(" ");
    let score = name === q ? 0 : name.startsWith(q) ? 1 : text.includes(q) ? 2 : 4;
    for (const token of tokens) {
      if (words.some(word => word.startsWith(token))) continue;
      if (token.length < 4) return null;
      const distance = Math.min(...words.map(word => searchDistance(token, word)));
      if (distance > (token.length >= 7 ? 2 : 1)) return null;
      score += distance + 2;
    }
    return {entry, score, index};
  }).filter(Boolean).sort((a, b) => a.score - b.score || a.index - b.index).slice(0, limit).map(result => result.entry);
}

// A single man in a two-model image makes the other model the woman.
function groupPairSlots(item, data) {
  const macro=item.group_macro || {}, male=macro.male_positions;
  if (macro.count !== 2) return null;
  const axes={left_right:['left','right'],front_back:['front','back'],upper_lower:['upper','lower']};
  const values=Array.isArray(male?.positions) ? male.positions : [];
  if (values.length > 1) return null;
  const valid=values.length === 1 && axes[male.axis]?.includes(values[0]);
  const axis=data?.axis || (valid ? male.axis : 'left_right');
  const marked=(data?.count === 2 && ['first','last'].includes(data?.man)) ? data.man : '';
  let man='';
  if (valid && axis === male.axis) {
    man=values[0] === axes[axis][0] ? 'first' : 'last';
    if (marked && marked !== man) return null;
  } else if (marked) man=marked;
  if (!man) return null;
  return {man, woman:man === 'first' ? 'last' : 'first'};
}
function groupPairDefaultAxis(item) {
  const macro=item.group_macro || {}, male=macro.male_positions;
  const axes={left_right:['left','right'],front_back:['front','back'],upper_lower:['upper','lower']};
  return macro.count === 2 && male?.positions?.length === 1 && axes[male.axis]?.includes(male.positions[0]) ? male.axis : 'left_right';
}

// A search result on a group image must never silently choose a person.
function chooseGroupSearchTarget(img, group, label, tab) {
  const item = state.items[img]?.state || {};
  const count = item.group_macro?.count, data = item.group_race_skin;
  const dialog = v2Dialog(`Choose model for ${label}`);
  dialog.classList.add('group-search-target');
  const prompt = document.createElement('p');
  prompt.textContent = `Who does “${label}” describe in ${img}?`; dialog.appendChild(prompt);
  const addButton = (text, action) => {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = text;
    button.onclick = () => { dialog.close(); action(); }; dialog.appendChild(button); return button;
  };
  const validCount = Number.isInteger(count) && count >= 2 && count <= 12;
  const currentCount = !data || data.count === count;
  if (!validCount || !currentCount) {
    const note = document.createElement('p'); note.className = 'v2-warning';
    note.textContent = !validCount ? 'Set the model count on the Group page to assign individual models.' :
      'The saved model count differs. Restore it or clear and reassign the saved model assignments first.';
    dialog.appendChild(note);
  } else if (count <= 3) {
    const axis = data?.axis || groupPairDefaultAxis(item);
    const axes = {left_right:[['first','Left'],['middle','Middle'],['last','Right']],
      front_back:[['first','Near'],['middle','Middle'],['last','Far']],
      upper_lower:[['first','Upper'],['middle','Middle'],['last','Lower']]};
    const positions = axes[axis] || axes.left_right;
    let man = data?.man;
    if (man === undefined) {
      const saved = item.group_macro?.male_positions;
      const names = {left_right:['left','middle','right'], front_back:['front','middle','back'], upper_lower:['upper','middle','lower']}[axis];
      if (saved?.axis === axis && saved.positions?.length === 1) {
        const index = names.indexOf(saved.positions[0]); man = index === 0 ? 'first' : index === 1 ? 'middle' : index === 2 ? 'last' : '';
      }
    }
    const pair = groupPairSlots(item, data);
    for (const [slot, name] of positions.filter(p => count === 3 || p[0] !== 'middle')) {
      const who = pair?.man === slot ? ' (man)' : pair?.woman === slot ? ' (woman)' : man === slot ? ' (man)' : '';
      addButton(`${name} model${who}`, () => updateGroupRace(img, 'set', {slot, field:group, label}));
    }
  } else {
    const note = document.createElement('p'); note.textContent = 'For groups of four or more, counts are anonymous and do not identify individual models. Counts exclude the man when his slot is used.'; dialog.appendChild(note);
    const countLabel = document.createElement('label'); countLabel.textContent = 'Number of models: ';
    const select = document.createElement('select'); select.setAttribute('aria-label', 'Number of models');
    const capacity = count - (data?.man_labels && Object.keys(data.man_labels).length ? 1 : 0);
    for (let n=1; n<=capacity; n++) { const option=document.createElement('option'); option.value=String(n); option.textContent=String(n); select.appendChild(option); }
    countLabel.appendChild(select); dialog.appendChild(countLabel);
    addButton('Apply to this many models', () => updateGroupRace(img, 'count', {field:group, label, amount:Number(select.value)}));
    addButton('The man', () => updateGroupRace(img, 'man_label', {field:group, label}));
  }
  if (validCount && currentCount) addButton('All models', () => updateGroupRace(img, group === 'race' ? 'all_race' : 'all_label', {field:group, label}));
  addButton('Image-wide tag (no model specified)', () => setSubjectLabel(group, label, [img], false, tab).catch(() => {}));
  addButton('Cancel', () => {});
}

function piercingChoices(plate, images) {
  if (!plate.contextual_sides) return plate.choices;
  const pairs = images.map(img => state.items[img]?.piercing_sides || []);
  const consistent = pairs.length && pairs[0].length === 2 && pairs.every(p => p.join(',') === pairs[0].join(','));
  const allowed = consistent ? pairs[0] : [];
  return plate.choices.filter(c => c.title === 'Both' || allowed.includes(c.title.toLowerCase()));
}

function beautySearchControl(img, catalog, index, includeRaceSkin = false, includeActions = false) {
  const wrap = document.createElement("div"); wrap.className = "beauty-search";
  // Controls must not select, deselect, marquee or drag the underlying card.
  for (const type of ["mousedown", "mouseup", "click", "dblclick"]) wrap.addEventListener(type, e => e.stopPropagation());
  wrap.addEventListener("keydown", e => e.stopPropagation());
  const input = document.createElement("input"); input.type = "search"; input.autocomplete = "off";
  input.placeholder = includeActions ? "Search actions, beauty & camera…" : includeRaceSkin ? "Search beauty, race & skin tags…" : "Search beauty tags…";
  input.setAttribute("aria-label", includeActions ? `Search pose actions, beauty, race, skin and camera details for ${img}` : includeRaceSkin ? `Search beauty, race and skin tags for ${img}` : `Search beauty tags for ${img}`);
  const results = document.createElement("div"); results.className = "beauty-search-results";
  results.id = `beauty-search-results-${index}`; results.setAttribute("aria-live", "polite");
  input.setAttribute("aria-controls", results.id);
  wrap.append(input, results);
  if (state.items[img]?.state?.group_mode && state.tab !== 'beauty') {
    const hint = document.createElement('small');
    hint.textContent = 'Click to choose a model, count or all models; or drag to a slot, count or photo.';
    wrap.insertBefore(hint, results);
  }
  let draggingResult = false;
  const stack = searchStack(wrap, input);
  function update() {
    results.replaceChildren();
    const query = input.value.trim();
    if (!query) return;
    // Mirror Race & Skin's existing per-race filters for this image.
    const race = state.items[img]?.state?.subject_race;
    const excluded = state.appearanceSchema.skin_tone_restrictions[race] || [];
    const groupTargetSearch = state.items[img]?.state?.group_mode && (state.tab === 'beauty' || (state.tab === 'race' && state.activeNode === RACE_GROUP) || (state.tab === 'group' && secondaryView !== 'preview'));
    const shaved = !groupTargetSearch && state.items[img]?.state?.beauty_tags?.pubic_hair_amount?.includes("Shaved / hairless");
    const available = catalog.filter(entry => !(entry.group === "skin_tone" && excluded.includes(entry.canonical_title || entry.title)) &&
      !(["pubic_hair_shape", "pubic_hair_distribution"].includes(entry.group) && shaved));
    const contextual = available.map(entry => entry.plate?.contextual_sides ? {...entry,
      plate: {...entry.plate, choices: piercingChoices(entry.plate, [img])},
      words: ['pierced nipple piercing both', ...piercingChoices(entry.plate, [img]).map(c => c.label)].join(' ')} : entry);
    const matches = searchBeautyOptions(contextual, query, includeActions ? Infinity : 7);
    if (!matches.length) {
      const empty = document.createElement("div"); empty.className = "beauty-search-empty";
      empty.textContent = "No matching tags"; results.appendChild(empty); return;
    }
    for (const match of matches) {
      const row = document.createElement("div"); row.className = "beauty-search-row";
      const button = document.createElement("button"); button.type = "button"; button.className = "beauty-search-result";
      button.dataset.group = match.group; button.dataset.label = match.canonical_title || match.title;
      if (match.actionId) button.dataset.actionId = match.actionId;
      if (match.cameraShotId) button.dataset.cameraShot = match.cameraShotId;
      button.append(document.createTextNode(match.title));
      const section = document.createElement("small"); section.textContent = match.section; button.appendChild(section);
      let select = null;
      if (match.plate) {
        select = document.createElement("select"); select.className = "beauty-search-select";
        select.setAttribute("aria-label", `${match.title} choice for ${img}`);
        const availableChoices = piercingChoices(match.plate, [img]);
        if (match.plate.contextual_sides && availableChoices.length === 1) select.title = 'Set camera details to choose an individual side.';
        for (const choice of availableChoices) {
          const option = document.createElement("option"); option.value = choice.label; option.textContent = choice.title;
          select.appendChild(option);
        }
        const mentioned = mentionedChoice(availableChoices, query, match.plate.title);
        const fallback = match.plate.title === "Ponytail" ? "Back" : match.plate.title === "Pierced" ? "Both" : "";
        select.value = (mentioned || availableChoices.find(choice => choice.title === fallback) || availableChoices[0]).label;
      }
      button.setAttribute("aria-label", `Add ${match.title} (${match.section}) to ${img}`);
      if ((state.tab === 'race' && state.activeNode === RACE_GROUP) || (state.tab === 'group' && secondaryView !== 'preview') || (state.tab === 'beauty' && state.items[img]?.state?.group_mode)) {
        button.draggable = true;
        if (state.tab !== 'beauty') button.title = 'Click to choose a model, or drag to a slot, count or photo';
        button.ondragstart = e => {
          e.stopPropagation(); draggingResult = true;
          e.dataTransfer.setData('application/x-group-race-label', JSON.stringify({group:match.group, label:select ? select.value : (match.canonical_title || match.title)}));
          e.dataTransfer.effectAllowed = 'copy';
        };
        button.ondragend = () => { draggingResult = false; };
      }
      const fixed = match.cameraShotId || match.actionId;
      const key = fixed || `${match.group}|${match.canonical_title || match.title}`;
      stack(button, key, () => {
        const value = select ? select.value : (match.canonical_title || match.title);
        return {name: select ? value : match.title,
          single: !fixed && !!state.items[img]?.state?.group_mode,
          run: async () => {
            if (match.cameraShotId) await setCameraShot([img], match.cameraShotId, true);
            else if (match.actionId) await setPoseActionTags([img], match.actionId);
            else if (state.items[img]?.state?.group_mode) chooseGroupSearchTarget(img, match.group, value, match.tab || "beauty");
            else await setSubjectLabel(match.group, value, [img], false, match.tab || "beauty");
          }};
      });
      row.appendChild(button); if (select) row.appendChild(select); results.appendChild(row);
    }
  }
  input.addEventListener("input", update);
  input.addEventListener("focus", update);
  input.addEventListener("keydown", e => {
    if (e.key === "Escape") { input.value = ""; results.replaceChildren(); e.preventDefault(); }
    if (e.key === "ArrowDown") { results.querySelector("button")?.focus(); e.preventDefault(); }
    if (e.key === "Enter") { results.querySelector("button")?.click(); e.preventDefault(); }
  });
  wrap.addEventListener("focusout", () => setTimeout(() => {
    const groupView = (state.tab === 'race' && state.activeNode === RACE_GROUP) || (state.tab === 'group' && secondaryView !== 'preview');
    if (!groupView && !draggingResult && !wrap.contains(document.activeElement)) results.replaceChildren();
  }, 0));
  return wrap;
}

function isPoseActionView() {
  return state.tab === 'pose-actions' || state.tab === 'pose' && (editMode ? editMode.nodeId === 'pose_action' : state.activeNode === 'pose_action');
}
async function setPoseActionTags(images, optionId = '', operation = 'add', singletonSearch = false, headstartSearch = false) {
  if (!images.length) return;
  const searchFolder=state.folder, searchToken=imageCacheToken;
  try {
    const request = {images, option_id:optionId, operation};
    if ((state.tab === 'pose-actions' || singletonSearch) && operation === 'add') {
      const action = (state.singletonActions || []).find(a => a.id === optionId && !a.hidden);
      if (!action) return;
      let mode = action.modes[0].id;
      if (action.modes.length > 1) {
        const groups = [{context:'Choose action wording', occurrence:0, options:action.modes.map(m => m.text || 'Plate name only')}];
        const selected = await chooseInteractionVariants(groups, action.label); if (!selected) return;
        mode = action.modes[selected[0].choice].id;
      }
      request.singleton_mode = mode;
      let choices = [];
      let preview = await api('/api/singleton_action_variants', request);
      if (preview.variant_groups.length) {
        const selected = await chooseInteractionVariants(preview.variant_groups, action.label); if (!selected) return;
        choices.push(...selected);
      }
      if (preview.more_variants) {
        preview = await api('/api/singleton_action_variants', {...request, variant_choices:choices});
        if (preview.variant_groups.length) {
          const selected = await chooseInteractionVariants(preview.variant_groups, action.label); if (!selected) return;
          choices.push(...selected);
        }
      }
      request.variant_choices = choices;
      if (action.clothing_items?.length || action.body_parts?.length) {
        const variables = await api('/api/singleton_action_variants', {...request, inspect_clothing:true});
        if (variables.needs_clothing) {
          const groups = [{context:'Choose the clothing item for X', occurrence:0, options:variables.clothing_items}];
          const selected = await chooseInteractionVariants(groups, action.label); if (!selected) return;
          request.clothing_item = variables.clothing_items[selected[0].choice];
        }
        if (variables.needs_body_part) {
          const groups = [{context:'Choose the body part for Y', occurrence:0, options:variables.body_parts}];
          const selected = await chooseInteractionVariants(groups, action.label); if (!selected) return;
          request.body_part = variables.body_parts[selected[0].choice];
        }
      }
    }
    if (headstartSearch) {
      const folder=searchFolder, token=searchToken;
      const preview=await hsApi('/api/pose_action_tag', {...request,search_preview:true});
      if(state.folder!==folder || imageCacheToken!==token || !state.items[images[0]])throw new Error('The folder or image changed.');
      if(preview.conflicts.length && !confirm(`Replace these locked phrases with "${preview.text}"?\n\n${preview.conflicts.join('\n')}\n\nEach listed phrase is replaced in full. You can undo.`))return;
      request.search_expected={folder,locks:preview.locks,text:preview.text,replace:preview.conflicts};
      const data=await hsApi('/api/pose_action_tag',request);
      if(state.folder===folder && imageCacheToken===token){syncState(data);hsCardFeedback(images[0],`Applied: ${preview.text}. Undo restores the previous caption.`);}
    } else {const data = await api('/api/pose_action_tag', request); syncState(data);}
  } catch (error) {if(headstartSearch)hsCardFeedback(images[0],`Not changed: ${error.message}`,true);}
}
function renderPoseActionBuckets(list, nodeDef, nodeId, inlineEdit = null) {
  const actionEdit = inlineEdit || editMode;
  list.replaceChildren();
  const options = (nodeId === 'DONE' && !actionEdit ? nodeDef.pose_action_options : nodeDef.options) || [];
  const actions = options.filter(opt => !['none', 'continue_actions'].includes(opt.id));
  renderActionGroupTabs(list, 'pose_action', actions, inlineEdit ? updateInlineSearch : null);
  const controls = document.createElement('div'); controls.className = 'group-custom-controls';
  const add = document.createElement('button'); add.type = 'button'; add.className = 'grab-plate-config'; add.textContent = '+ Add custom action'; add.onclick = () => editGroupModule('pose_action'); controls.appendChild(add);
  const menu = document.createElement('details'); menu.className = 'pose-action-menu';
  const summary = document.createElement('summary'); summary.textContent = '⋯'; summary.setAttribute('aria-label', 'Manage custom actions'); menu.appendChild(summary);
  const content = document.createElement('div'); content.className = 'pose-action-menu-content';
  const modules = state.groupCustomModules.pose_action || [];
  if (!modules.length) { const p = document.createElement('p'); p.textContent = 'No custom actions yet.'; content.appendChild(p); }
  for (const module of modules) {
    const row = document.createElement('div'); row.className = 'group-custom-controls';
    const name = document.createElement('span'); name.textContent = module.label; row.appendChild(name);
    for (const [label, action] of [['Edit', () => editGroupModule('pose_action', module)], ['Delete', () => deleteGroupModule('pose_action', module)]]) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'grab-plate-config';
      button.textContent = label; button.setAttribute('aria-label', `${label} custom action ${module.label}`); button.onclick = action; row.appendChild(button);
    }
    content.appendChild(row);
  }
  menu.appendChild(content); controls.appendChild(menu); list.appendChild(controls);
  const hint = document.createElement('p'); hint.className = 'choice-hint';
  hint.textContent = 'Drag action plates onto images, drag selected images onto plates, or click plates for selected images. Add multiple actions; remove a sticker with ×.'; list.appendChild(hint);
  for (const opt of organizedActionOptions('pose_action', actions)) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'bucket bucket-target';
    b.dataset.optId = 'pose-action-tag-' + opt.id; b.textContent = opt.label;
    if (opt.id.startsWith('custom_')) b.classList.add('custom-module-plate');
    attachPlateHover(b, opt.updates?.pose_action_text || opt.description, `pose-action-detail-${opt.id}`, opt.label);
    paintActionGroup(b, actionGroupFor('pose_action', opt.id));
    b.draggable = true; b.ondragstart = e => actionPlateDrag(e, 'pose_action', opt.id);
    b.onclick = () => { if (!inlineEdit || inlineSelected(inlineEdit.image)) setPoseActionTags(actionEdit ? [actionEdit.image] : groupImages(), opt.id); }; list.appendChild(b);
  }
  const clear = document.createElement('button'); clear.type = 'button'; clear.className = 'grab-plate-config'; clear.textContent = 'Clear actions for selected';
  clear.onclick = () => { if (!inlineEdit || inlineSelected(inlineEdit.image)) setPoseActionTags(actionEdit ? [actionEdit.image] : groupImages(), '', 'clear'); }; list.appendChild(clear);
  if (actionEdit && !inlineEdit) {
    const finish = document.createElement('button'); finish.type = 'button'; finish.className = 'grab-plate-config'; finish.textContent = 'Done editing actions';
    finish.onclick = () => { editMode = null; renderAll(); }; list.appendChild(finish);
  } else if (!inlineEdit && nodeId === 'pose_action') {
    const next = document.createElement('button'); next.type = 'button'; next.className = 'bucket bucket-target';
    next.dataset.optId = 'continue_actions'; next.textContent = 'Continue (or skip if none)'; next.onclick = () => assignBucket('continue_actions'); list.appendChild(next);
  }
}
async function updateGroupRace(image, operation, options = {}) {
  try { syncState(await api('/api/group_race_skin', {image, operation, ...options})); } catch (_) {}
}
function isGroupLabelDrag(data) {
  return data.types.includes('application/x-group-race-label') || data.types.includes('application/x-appearance-label');
}
function groupLabelFromDrag(data) {
  return JSON.parse(data.getData('application/x-group-race-label') || data.getData('application/x-appearance-label'));
}
function groupRaceControl(img, itemState) {
  const wrap = document.createElement('div'); wrap.className = 'group-race-control';
  for (const type of ['mousedown', 'mouseup', 'click', 'dblclick', 'keydown']) wrap.addEventListener(type, e => e.stopPropagation());
  const count = itemState.group_macro?.count, data = itemState.group_race_skin;
  if (!Number.isInteger(count) || count < 2 || count > 12) {
    wrap.textContent = 'Set the model count on the Group page first.'; return wrap;
  }
  if (data && data.count !== count) {
    const warning = document.createElement('div'); warning.className = 'race-filter-warning';
    warning.textContent = `Group count changed from ${data.count} to ${count}. Saved model assignments are retained but not exported until cleared and reassigned.`; wrap.appendChild(warning);
    const clear = document.createElement('button'); clear.type='button'; clear.textContent='Clear saved model assignments';
    clear.onclick=()=>{if(confirm('Clear all saved model assignments, including Race, Skin and Beauty?')) updateGroupRace(img,'clear');}; wrap.appendChild(clear); return wrap;
  }
  if (count >= 4) {
    const row=document.createElement('div'); row.className='group-race-slots'; wrap.appendChild(row);
    const countBox=document.createElement('div'); countBox.className='group-race-slot'; countBox.dataset.slot='count'; countBox.tabIndex=0;
    countBox.setAttribute('role','button'); countBox.setAttribute('aria-label',`Model count slot for ${img}`);
    countBox.append(document.createTextNode(state.tab === 'beauty' ? 'Model counts' : 'Model counts — drop a label'));
    const chooseCount = choice => {
      if(!choice) return;
      if(choice.remove) {updateGroupRace(img,'count_clear',{field:choice.group}); return;}
      const dialog=v2Dialog('Number of models'); const form=document.createElement('form'); dialog.appendChild(form);
      const label=document.createElement('label'); label.textContent=`${choice.label}: `; const select=document.createElement('select'); select.setAttribute('aria-label','Number of models');
      const capacity=count - (data?.man_labels && Object.keys(data.man_labels).length ? 1 : 0);
      for(let n=0;n<=capacity;n++){const option=document.createElement('option');option.value=String(n);option.textContent=String(n);select.appendChild(option);}
      select.value=String(data?.counts?.[choice.group]?.[choice.label] || data?.beauty_counts?.[choice.group]?.[choice.label] || 1); label.appendChild(select);form.appendChild(label);
      const save=document.createElement('button');save.type='submit';save.textContent='Apply';form.appendChild(save);
      const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Cancel';cancel.onclick=()=>dialog.close();form.appendChild(cancel);
      form.onsubmit=e=>{e.preventDefault();dialog.close();updateGroupRace(img,'count',{field:choice.group,label:choice.label,amount:Number(select.value)});};
    };
    countBox.onclick=()=>{if(state.tab !== 'beauty') chooseCount(groupRacePending);}; countBox.onkeydown=e=>{if(e.target===countBox && (e.key==='Enter'||e.key===' ')){e.preventDefault();if(state.tab !== 'beauty') chooseCount(groupRacePending);}};
    const setDrop=(box, handler)=>{box.ondragover=e=>{if(isGroupLabelDrag(e.dataTransfer)){e.preventDefault();box.classList.add('subject-drop');}};
      box.ondragleave=()=>box.classList.remove('subject-drop');box.ondrop=e=>{e.preventDefault();e.stopPropagation();box.classList.remove('subject-drop');try{handler(groupLabelFromDrag(e.dataTransfer));}catch(_){}};};
    setDrop(countBox,chooseCount);
    for(const field of ['race','skin_tone','skin_undertone']) for(const [label,n] of Object.entries(data?.counts?.[field] || {})) {
      const tag=document.createElement('span');tag.className='subject-sticker';tag.textContent=`${n} · ${label}`;
      const edit=document.createElement('button');edit.type='button';edit.textContent='✎';edit.setAttribute('aria-label',`Change count for ${label} in ${img}`);edit.onclick=e=>{e.stopPropagation();chooseCount({group:field,label});};tag.appendChild(edit);
      const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label',`Remove count for ${label} in ${img}`);remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'count',{field,label,amount:0});};tag.appendChild(remove);countBox.appendChild(tag);
    }
    for (const [field,values] of Object.entries(data?.beauty_counts || {})) for (const [label,n] of Object.entries(values)) {
      const tag=document.createElement('span'); tag.className='subject-sticker'; tag.textContent=`${n} · ${label}`;
      const edit=document.createElement('button'); edit.type='button'; edit.textContent='✎'; edit.setAttribute('aria-label',`Change count for ${label} in ${img}`); edit.onclick=e=>{e.stopPropagation();chooseCount({group:field,label});}; tag.appendChild(edit);
      const remove=document.createElement('button'); remove.type='button'; remove.textContent='×'; remove.setAttribute('aria-label',`Remove count for ${label} in ${img}`); remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'count',{field,label,amount:0});}; tag.appendChild(remove); countBox.appendChild(tag);
    }
    row.appendChild(countBox);
    const manBox=document.createElement('div'); manBox.className='group-race-slot';manBox.dataset.slot='man';manBox.tabIndex=0;manBox.setAttribute('role','button');manBox.setAttribute('aria-label',`Man slot for ${img}`);
    manBox.append(document.createTextNode(state.tab === 'beauty' ? 'Man' : 'Man — drop a label'));
    const assignMan=choice=>{if(choice)updateGroupRace(img,choice.remove?'man_remove':'man_label',{field:choice.group,label:choice.label});};
    setDrop(manBox,assignMan);manBox.onclick=()=>{if(state.tab !== 'beauty') assignMan(groupRacePending);};manBox.onkeydown=e=>{if(e.target===manBox && (e.key==='Enter'||e.key===' ')){e.preventDefault();if(state.tab !== 'beauty') assignMan(groupRacePending);}};
    for(const field of ['race','skin_tone','skin_undertone']) for(const label of (Array.isArray(data?.man_labels?.[field]) ? data.man_labels[field] : data?.man_labels?.[field] ? [data.man_labels[field]] : [])) {
      const tag=document.createElement('span');tag.className='subject-sticker';tag.textContent=label;
      const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label',`Remove ${label} from man in ${img}`);remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'man_remove',{field,label});};tag.appendChild(remove);manBox.appendChild(tag);
    }
    for (const [field, labels] of Object.entries(data?.man_labels?.beauty_tags || {})) for (const label of labels) {
      const tag=document.createElement('span'); tag.className='subject-sticker'; tag.textContent=label;
      const duplicate=state.appearanceSchema.groups.filter(g=>g.options.includes(label)).length > 1;
      const groupTitle=state.appearanceSchema.groups.find(g=>g.id===field)?.title || field;
      const remove=document.createElement('button'); remove.type='button'; remove.textContent='×'; remove.setAttribute('aria-label',`Remove ${label}${duplicate ? ` (${groupTitle})` : ''} from man in ${img}`); remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'man_remove',{field,label});}; tag.appendChild(remove); manBox.appendChild(tag);
    }
    if((Array.isArray(data?.man_labels?.skin_tone) ? data.man_labels.skin_tone : [data?.man_labels?.skin_tone]).some(tone => (state.appearanceSchema.skin_tone_restrictions[data?.man_labels?.race] || []).includes(tone))) {const warning=document.createElement('span');warning.className='race-filter-warning';warning.textContent='Outside race filter; retained';manBox.appendChild(warning);}
    row.appendChild(manBox);
    const note=document.createElement('div'); note.textContent=state.tab === 'beauty' ? 'Anonymous counts exclude the man if assigned.' : 'Counts describe anonymous models and exclude the man when his slot is used.';wrap.appendChild(note);return wrap;
  }
  const axis = data?.axis || groupPairDefaultAxis(itemState);
  const axes = {left_right:[['first','L','Left'],['middle','M','Middle'],['last','R','Right']],
    front_back:[['first','N','Near'],['middle','M','Middle'],['last','F','Far']],
    upper_lower:[['first','U','Upper'],['middle','M','Middle'],['last','L','Lower']]};
  if (count <= 3) {
    const select = document.createElement('select'); select.setAttribute('aria-label', `Group orientation for ${img}`);
    for (const [value,label] of [['left_right','Left / right'],['front_back','Near / far'],['upper_lower','Upper / lower']]) {
      const option = document.createElement('option'); option.value=value; option.textContent=label; select.appendChild(option);
    }
    select.value=axis; select.onchange=()=>{
      if (data && (Object.keys(data.slots || {}).length || data.man) && !confirm('Reinterpret the existing slots in this orientation? Confirm only if the same slot order matches the models.')) {select.value=axis; return;}
      updateGroupRace(img,'axis',{axis:select.value,confirmed:true});
    }; wrap.appendChild(select);
  }
  if (itemState.group_macro?.count === 2 && itemState.group_macro?.male_positions?.positions?.length === 1 && !groupPairSlots(itemState, data)) {
    const warning=document.createElement('div'); warning.className='race-filter-warning';
    warning.textContent='Model slots cannot be matched to the man’s position. Match the orientation and man slot to use man/woman labels.'; wrap.appendChild(warning);
  }
  const row = document.createElement('div'); row.className='group-race-slots'; wrap.appendChild(row);
  const positions = axes[axis].filter(x=>count===3 || x[0]!=='middle');
  let man = data?.man;
  if (man === undefined && count <= 3) {
    const saved=itemState.group_macro?.male_positions;
    const axisPositions={left_right:['left','middle','right'],front_back:['front','middle','back'],upper_lower:['upper','middle','lower']}[axis];
    if(saved?.axis===axis && saved.positions?.length===1) { const index=axisPositions.indexOf(saved.positions[0]); man=index===0?'first':index===1?'middle':index===2?'last':''; }
  }
  for (const [slot,short,title] of positions) {
    const box = document.createElement('div'); box.className='group-race-slot'; box.dataset.slot=slot; box.tabIndex=0;
    box.setAttribute('role','button'); box.setAttribute('aria-label', `${title} slot for ${img}`); box.title=title;
    const heading=document.createElement('strong'); heading.textContent=short; box.appendChild(heading);
    const pair = groupPairSlots(itemState, data);
    if (pair?.man === slot || pair?.woman === slot) {
      const identity = document.createElement('span'); identity.textContent = pair.man === slot ? 'Man' : 'Woman'; box.appendChild(identity);
    }
    const applyPending=()=>{if(state.tab !== 'beauty' && groupRacePending) updateGroupRace(img,'set',{slot,field:groupRacePending.group,label:groupRacePending.label});};
    box.onclick=applyPending; box.onkeydown=e=>{if(e.target===box && (e.key==='Enter'||e.key===' ')){e.preventDefault();applyPending();}};
    box.ondragover=e=>{if(isGroupLabelDrag(e.dataTransfer)){e.preventDefault();box.classList.add('subject-drop');}};
    box.ondragleave=()=>box.classList.remove('subject-drop');
    box.ondrop=e=>{e.preventDefault(); e.stopPropagation(); box.classList.remove('subject-drop');
      try {const value=groupLabelFromDrag(e.dataTransfer); updateGroupRace(img,value.remove?'remove':'set',{slot,field:value.group,label:value.label});}catch(_){} };
    const item=data?.slots?.[slot] || {};
    for(const field of ['race','skin_tone','skin_undertone']) for(const label of (Array.isArray(item[field]) ? item[field] : item[field] ? [item[field]] : [])) {
      const tag=document.createElement('span'); tag.className='subject-sticker'; tag.textContent=label;
      const remove=document.createElement('button'); remove.type='button'; remove.textContent='×'; remove.setAttribute('aria-label',`Remove ${label} from ${title} in ${img}`);
      remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'remove',{slot,field,label});}; tag.appendChild(remove); box.appendChild(tag);
    }
    for (const [field, labels] of Object.entries(item.beauty_tags || {})) for (const label of labels) {
      const tag=document.createElement('span'); tag.className='subject-sticker'; tag.textContent=label;
      const duplicate=state.appearanceSchema.groups.filter(g=>g.options.includes(label)).length > 1;
      const groupTitle=state.appearanceSchema.groups.find(g=>g.id===field)?.title || field;
      const remove=document.createElement('button'); remove.type='button'; remove.textContent='×'; remove.setAttribute('aria-label',`Remove ${label}${duplicate ? ` (${groupTitle})` : ''} from ${title} in ${img}`); remove.onclick=e=>{e.stopPropagation();updateGroupRace(img,'remove',{slot,field,label});}; tag.appendChild(remove); box.appendChild(tag);
    }
    const excluded=state.appearanceSchema.skin_tone_restrictions[item.race] || [];
    if((Array.isArray(item.skin_tone) ? item.skin_tone : [item.skin_tone]).some(tone => excluded.includes(tone))) {const warning=document.createElement('span'); warning.className='race-filter-warning'; warning.textContent='Outside race filter; retained'; box.appendChild(warning);}
    const mark=document.createElement('label'); mark.className='group-race-man'; mark.title='Identify this slot as the man';
    const check=document.createElement('input'); check.type='checkbox'; check.checked=man===slot; check.setAttribute('aria-label',`Man: ${title} in ${img}`);
    check.onclick=e=>e.stopPropagation(); check.onchange=()=>updateGroupRace(img,'man',{slot:check.checked?slot:''});
    mark.onclick=e=>e.stopPropagation(); mark.append(check,document.createTextNode(' Man')); box.appendChild(mark); row.appendChild(box);
  }
  return wrap;
}
function renderGrid() {
  const grid = document.getElementById("grid");
  const wrap = document.getElementById("grid-wrap");
  const context = JSON.stringify([state.folder, state.tab, state.activeNode, state.activeFilter]);
  if (renderedGridContext !== null) gridScrollPositions.set(renderedGridContext, wrap.scrollTop);
  grid.innerHTML = "";
  const vis = visibleImages();
  const groupRaceView = (state.tab === 'race' && state.activeNode === RACE_GROUP) || (state.tab === 'group' && secondaryView !== 'preview');
  const showImageSearch = state.tab === "beauty" || state.tab === "pose-actions" || groupRaceView;
  const beautyCatalog = showImageSearch ? beautySearchCatalog() : null;
  const beautyAndRaceCatalog = showImageSearch ? beautySearchCatalog(true) : null;
  const soloSearchCatalog = state.tab === "pose-actions" ? [...beautyAndRaceCatalog, ...soloActionSearchCatalog(), ...cameraShotSearchCatalog()] : null;
  const showBadges = state.tab !== "group" && state.tab !== "pose-actions" && !isSubjectTab() && state.activeFilter === "ALL" && getFilterGroupsForActiveNode().length > 1;
  const glk = groupLabelKey();

  for (const [index, img] of vis.entries()) {
    const groupModelView = groupRaceView || (state.tab === 'beauty' && !!state.items[img].state.group_mode);
    const quarantined = isImageQuarantined(img);
    const card = document.createElement("div");
    card.className = "card" + (state.selected.has(img) ? " selected" : "") + (quarantined ? " quarantined" : "");
    card.dataset.img = img;
    if (state.tab === 'camera' && !editMode) {
      card.addEventListener('dragover', e=>{if(e.dataTransfer.types.includes('application/x-camera-shot')){e.preventDefault();card.classList.add('subject-drop');}});
      card.addEventListener('dragleave', ()=>card.classList.remove('subject-drop'));
      card.addEventListener('drop', e=>{
        if(!e.dataTransfer.types.includes('application/x-camera-shot'))return;
        e.preventDefault();e.stopPropagation();card.classList.remove('subject-drop');
        const shot=e.dataTransfer.getData('application/x-camera-shot');
        if(Object.hasOwn(state.cameraShotModifiers,shot))setCameraShot([img],shot);
      });
    }
    const itemStateForPiercing = state.items[img]?.state || {};
    const sidePair = state.items[img]?.piercing_sides || [];
    const validPiercing = new Set(sidePair.map(side => `${side[0].toUpperCase()}${side.slice(1)} nipple pierced`));
    const recorded = [itemStateForPiercing.beauty_tags?.nipple_areola || []];
    const groupPiercing = itemStateForPiercing.group_race_skin || {};
    for (const person of [...Object.values(groupPiercing.slots || {}), groupPiercing.man_labels || {}]) recorded.push(person?.beauty_tags?.nipple_areola || []);
    recorded.push(Object.keys(groupPiercing.beauty_counts?.nipple_areola || {}));
    const sideLabels = ['Left','Right','Near','Far','Upper','Lower'].map(side => `${side} nipple pierced`);
    if (recorded.flat().some(label => sideLabels.includes(label) && !validPiercing.has(label))) {
      const warning = document.createElement('div'); warning.className = 'race-filter-warning';
      warning.textContent = sidePair.length ? 'Piercing side differs from current camera/pose context; review saved side.' : 'Set camera details and review the saved piercing side.';
      card.appendChild(warning);
    }

    const imageEl = document.createElement("img");
    imageEl.loading = "lazy";
    if (state.tab === "production") {
      const dimensions = document.createElement("span"); dimensions.className = "card-resolution";
      dimensions.textContent = "Loading resolution…";
      dimensions.setAttribute("aria-label", `Resolution for ${img}: loading`);
      imageEl.onload = () => {
        const size = `${imageEl.naturalWidth} × ${imageEl.naturalHeight} px`;
        dimensions.textContent = size;
        dimensions.setAttribute("aria-label", `Resolution for ${img}: ${size}`);
      };
      imageEl.onerror = () => {
        dimensions.textContent = "Resolution unavailable";
        dimensions.setAttribute("aria-label", `Resolution for ${img}: unavailable`);
      };
      card.appendChild(dimensions);
    }
    imageEl.src = `/api/image?name=${encodeURIComponent(img)}&folder=${encodeURIComponent(state.folder)}&v=${imageCacheToken}`;

    if (showBadges) {
      const badge = document.createElement("div");
      badge.className = "card-badge";
      badge.textContent = state.items[img][glk] || "";
      card.appendChild(badge);
    }
    if (quarantined && state.tab !== "production") {
      const qBadge = document.createElement("div");
      qBadge.className = "card-quarantine-badge";
      qBadge.textContent = "Quarantined";
      card.appendChild(qBadge);
    }

    const foot = document.createElement("div");
    foot.className = "card-footer";
    foot.textContent = img;

    if (beautyCatalog) {
      const includeRaceSkin = !state.items[img].state.group_mode;
      const includeActions = state.tab === "pose-actions";
      card.appendChild(beautySearchControl(img, includeActions ? soloSearchCatalog : includeRaceSkin ? beautyAndRaceCatalog : beautyCatalog, index, includeRaceSkin, includeActions));
    }
    card.appendChild(imageEl);
    if (groupRaceView) {
      imageEl.classList.add('group-race-image'); imageEl.draggable = false;
      imageEl.title = 'Drop a plate here to assign it to all models';
      imageEl.ondragover = e => {
        if (e.dataTransfer.types.includes('application/x-group-race-label')) { e.preventDefault(); imageEl.classList.add('subject-drop'); }
      };
      imageEl.ondragleave = () => imageEl.classList.remove('subject-drop');
      imageEl.ondrop = e => {
        if (!e.dataTransfer.types.includes('application/x-group-race-label')) return;
        e.preventDefault(); e.stopPropagation(); imageEl.classList.remove('subject-drop');
        try { const choice = JSON.parse(e.dataTransfer.getData('application/x-group-race-label'));
          if (choice.group === 'race') updateGroupRace(img, 'all_race', {label:choice.label});
          else updateGroupRace(img, choice.remove ? 'all_clear' : 'all_label', {field:choice.group,label:choice.label});
        } catch (_) { /* Ignore unrelated drops. */ }
      };
    }
    if (state.tab === 'beauty' && groupModelView) {
      imageEl.classList.add('group-race-image'); imageEl.draggable = false;
      imageEl.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('application/x-group-race-label')) e.preventDefault(); });
      imageEl.addEventListener('drop', e => {
        if (!e.dataTransfer.types.includes('application/x-group-race-label')) return;
        e.preventDefault(); e.stopPropagation();
        try { const choice = groupLabelFromDrag(e.dataTransfer); setSubjectLabel(choice.group, choice.label, [img], !!choice.remove, 'beauty'); } catch (_) {}
      });
    }
    if (state.tab === 'group' && state.activeNode === 'male_position') {
      card.ondragover = e => { if (e.dataTransfer.types.includes('application/x-group-male-choice')) { e.preventDefault(); card.classList.add('subject-drop'); } };
      card.ondragleave = () => card.classList.remove('subject-drop');
      card.ondrop = e => { if (!e.dataTransfer.types.includes('application/x-group-male-choice')) return;
        e.preventDefault(); card.classList.remove('subject-drop');
        const value = e.dataTransfer.getData('application/x-group-male-choice'); if (value) chooseGroupMale(value, [img]); };
      const positions = state.items[img].group_male_positions?.positions || [];
      if (positions.length) {
        const stickers = document.createElement('div'); stickers.className = 'subject-stickers group-male-stickers';
        for (const position of positions) {
          const sticker = document.createElement('span'); sticker.className = 'subject-sticker';
          sticker.textContent = `M · ${GROUP_MALE_LABELS[position]}`; stickers.appendChild(sticker);
        }
        card.appendChild(stickers);
      }
    }
    if (state.tab === 'group' && state.activeNode === 'formation' && state.items[img].state.group_macro) {
      card.ondragover = e => { if (e.dataTransfer.types.includes('application/x-group-configuration')) { e.preventDefault(); card.classList.add('subject-drop'); } };
      card.ondragleave = () => card.classList.remove('subject-drop');
      card.ondrop = e => { if (!e.dataTransfer.types.includes('application/x-group-configuration')) return;
        e.preventDefault(); card.classList.remove('subject-drop');
        try { const {scope, value} = JSON.parse(e.dataTransfer.getData('application/x-group-configuration')); chooseGroupConfiguration(scope, value, [img]); } catch (_) {} };
    }
    if (isGroupActionView() && state.items[img].state.group_macro) {
      const stickers = document.createElement('div'); stickers.className = 'subject-stickers group-action-stickers';
      for (const action of state.items[img].group_action_details || []) {
        const sticker = document.createElement('span'); sticker.className = 'subject-sticker'; sticker.dataset.actionId = action.id;
        const label = groupActionStickerLabel(action); sticker.append(document.createTextNode(label)); sticker.title = action.caption;
        const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×';
        remove.setAttribute('aria-label', `Remove ${label} from ${img}`); remove.onmousedown = e => e.stopPropagation();
        remove.onclick = e => { e.stopPropagation(); setGroupActionTags([img], action.id, 'remove'); };
        sticker.appendChild(remove); stickers.appendChild(sticker);
      }
      if (stickers.childNodes.length) card.appendChild(stickers);
      card.ondragover = e => { if (e.dataTransfer.types.includes('application/x-group-action-detail')) { e.preventDefault(); card.classList.add('subject-drop'); } };
      card.ondragleave = () => card.classList.remove('subject-drop');
      card.ondrop = e => { if (!e.dataTransfer.types.includes('application/x-group-action-detail')) return;
        e.preventDefault(); card.classList.remove('subject-drop'); const id = e.dataTransfer.getData('application/x-group-action-detail');
        if (id) setGroupActionTags([img], id); };
    }
    if (isPoseActionView()) {
      const stickers = document.createElement('div'); stickers.className = 'subject-stickers pose-action-stickers';
      for (const action of state.items[img].pose_actions || []) {
        const sticker = document.createElement('span'); sticker.className = 'subject-sticker'; sticker.dataset.actionId = action.id;
        const label = action.label || action.caption; sticker.append(document.createTextNode(label)); sticker.title = action.caption;
        const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×';
        remove.setAttribute('aria-label', `Remove ${label} from ${img}`); remove.onmousedown = e => e.stopPropagation();
        remove.onclick = e => { e.stopPropagation(); setPoseActionTags([img], action.id, 'remove'); };
        sticker.appendChild(remove); stickers.appendChild(sticker);
      }
      if (state.tab === 'pose-actions') {
        const shot = state.items[img].state.camera_shot_modifier;
        const label = state.cameraShotModifiers[shot];
        if (label) {
          const sticker=document.createElement('span');sticker.className='subject-sticker';
          sticker.dataset.group='camera_shot_modifier';sticker.textContent=label;
          const masked=(state.items[img].state.suggestion_locks?.['CAMERA DETAILS'] || []).length > 0;
          sticker.title=masked ? 'Camera details — hidden by a caption lock' : 'Camera details';
          if(masked)sticker.append(document.createTextNode(' (caption locked)'));
          const remove=document.createElement('button');remove.type='button';remove.textContent='×';
          remove.setAttribute('aria-label',`Remove ${label} from ${img}`);remove.onmousedown=e=>e.stopPropagation();
          remove.onclick=e=>{e.stopPropagation();setCameraShot([img],'');};sticker.appendChild(remove);stickers.appendChild(sticker);
        }
      }
      if (stickers.childNodes.length) card.appendChild(stickers);
      card.ondragover = e => { if (e.dataTransfer.types.includes('application/x-pose-action')) { e.preventDefault(); card.classList.add('subject-drop'); } };
      card.ondragleave = () => card.classList.remove('subject-drop');
      card.ondrop = e => { if (!e.dataTransfer.types.includes('application/x-pose-action')) return;
        e.preventDefault(); card.classList.remove('subject-drop'); const id = e.dataTransfer.getData('application/x-pose-action');
        if (id) setPoseActionTags([img], id); };
    }
    if (groupModelView) card.appendChild(groupRaceControl(img, state.items[img].state));
    if (isSubjectTab() || state.tab === "pose-actions" || (state.tab === "group" && secondaryView !== "preview")) {
      const stickers = document.createElement("div");
      stickers.className = "subject-stickers";
      const itemState = state.items[img].state;
      const skinGroups = state.appearanceSchema.race_skin_groups;
      const showSoloRaceSkin = (state.tab === "beauty" || state.tab === "pose-actions") && !itemState.group_mode;
      const tagEntries = state.appearanceSchema.groups
        .filter(g => groupModelView || (state.tab === "race" ? skinGroups.includes(g.id) : !skinGroups.includes(g.id) || showSoloRaceSkin))
        .flatMap(g => (itemState.beauty_tags?.[g.id] || []).map(label => [g.id, label]));
      const entries = (state.tab === "race" || showSoloRaceSkin || groupModelView) && itemState.subject_race ? [["race", itemState.subject_race], ...tagEntries] : tagEntries;
      for (const [group, label] of entries) {
        const sticker = document.createElement("span"); sticker.className = "subject-sticker";
        sticker.dataset.group = group;
        const groupTitle = group === "race" ? "Race / Phenotype" : state.appearanceSchema.groups.find(g => g.id === group)?.title;
        sticker.dataset.subjectColor = state.appearanceSchema.colors[group];
        sticker.title = groupTitle || group;
        sticker.append(document.createTextNode(label));
        const remove = document.createElement("button"); remove.type = "button";
        const duplicate = (state.tab === "beauty" || state.tab === "pose-actions" || groupModelView) && state.appearanceSchema.groups.filter(g => g.options.includes(label)).length > 1;
        remove.textContent = "×"; remove.setAttribute("aria-label", `Remove ${label}${duplicate ? ` (${groupTitle})` : ""} from ${img}`);
        remove.onmousedown = e => e.stopPropagation();
        remove.onclick = e => { e.stopPropagation(); setSubjectLabel(group, label, [img], true, (showSoloRaceSkin || groupModelView) && (group === "race" || skinGroups.includes(group)) ? "race" : (state.tab === "pose-actions" || state.tab === "group" || groupRaceView) ? "beauty" : null); };
        sticker.appendChild(remove); stickers.appendChild(sticker);
      }
      if (entries.length && groupModelView) {
        const note = document.createElement('small'); note.textContent = 'Image-wide labels (not assigned to individual models): '; stickers.prepend(note);
      }
      if (entries.length) card.appendChild(stickers);
      const excluded = state.appearanceSchema.skin_tone_restrictions[itemState.subject_race] || [];
      const conflicting = (itemState.beauty_tags?.skin_tone || []).filter(tone => excluded.includes(tone));
      if ((state.tab === "race" || showSoloRaceSkin) && conflicting.length) {
        const warning = document.createElement("div"); warning.className = "race-filter-warning";
        warning.textContent = `Saved skin tone outside this group’s filter: ${conflicting.join(", ")}. Retained; remove or change if needed.`;
        card.appendChild(warning);
      }
      if (state.tab === "beauty") {
        card.ondragover = e => { if (e.dataTransfer.types.includes("application/x-appearance-label")) { e.preventDefault(); card.classList.add("subject-drop"); } };
        card.ondragleave = () => card.classList.remove("subject-drop");
        card.ondrop = e => {
          e.preventDefault(); card.classList.remove("subject-drop");
          try { const data = JSON.parse(e.dataTransfer.getData("application/x-appearance-label"));
            if (data.group && (data.label || data.remove)) setSubjectLabel(data.group, data.label, [img], !!data.remove);
          } catch (_) { /* Ignore unrelated drops. */ }
        };
      }
    }
    if (hasSecondaryPanel()) {
      card.addEventListener('dragover', e => {
        if (e.dataTransfer.types.includes('application/x-side-subject-label')) { e.preventDefault(); card.classList.add('subject-drop'); }
      });
      card.addEventListener('dragleave', () => card.classList.remove('subject-drop'));
      card.addEventListener('drop', e => {
        if (!e.dataTransfer.types.includes('application/x-side-subject-label')) return;
        e.preventDefault(); e.stopPropagation(); card.classList.remove('subject-drop');
        try { const choice = JSON.parse(e.dataTransfer.getData('application/x-side-subject-label'));
          if (choice.group && (choice.label || choice.remove)) setSubjectLabel(choice.group, choice.label, [img], !!choice.remove, choice.tab);
        } catch (_) { /* Ignore unrelated drops. */ }
      });
    }
    const reviewTabs = (state.items[img].review_pending || []).filter(tab => tab === "camera" || tab === "pose");
    if (reviewTabs.length) {
      const review = document.createElement("div"); review.className = "workflow-review-badge";
      review.textContent = `${reviewTabs.map(tab => tab === "pose" ? "Pose" : "Camera").join(" & ")} review needed`;
      card.appendChild(review);
    }
    card.appendChild(foot);
    grid.appendChild(card);
  }
  renderedGridContext = context;
  wrap.scrollTop = gridScrollPositions.get(context) || 0;
}

let singletonActionSearch = '';
function openSingletonActionBuilder(existing = null) {
  const editing = !!existing;
  const original = editing && existing.source === 'singleton' ? (state.groupCustomModules.singleton_action || []).find(m => m.id === existing.id) : null;
  const dialog = v2Dialog(editing ? 'Edit Pose Actions plate' : 'Create Pose Actions plate');
  const form = v2Element('form'); dialog.appendChild(form);
  const name = v2Field(form, 'Plate name', v2Input(existing?.label || '', 80)); name.required = true;
  const silentName = v2Check('Make plate name silent in the caption', !!original?.silent_name, form);
  const multi = v2Check('Add a second wording (for example, one hand / both hands)', original ? !!original.second_caption : !!existing?.modes?.some(m => m.id === 'one') && !!existing?.modes?.some(m => m.id === 'two'), form);
  const first = v2Field(form, 'Action text', v2Input(original?.caption ?? existing?.modes?.find(m => m.id === 'one')?.text ?? existing?.modes?.[0]?.text ?? '', 300));
  const secondLabel = v2Element('label', 'Second action text', 'v2-field');
  const second = v2Input(original?.second_caption ?? existing?.modes?.find(m => m.id === 'two')?.text ?? '', 300); secondLabel.appendChild(second); form.appendChild(secondLabel);
  const clothingLabel = v2Element('label', 'Clothing items for X', 'v2-field');
  const clothing = document.createElement('textarea'); clothing.rows = 3; clothing.maxLength = 4096;
  clothing.placeholder = 'One item per line or separated by commas';
  clothing.value = (original?.clothing_items || []).join('\n'); clothingLabel.appendChild(clothing); form.appendChild(clothingLabel);
  const bodyPartsLabel = v2Element('label', 'Body parts for Y', 'v2-field');
  const bodyParts = document.createElement('textarea'); bodyParts.rows = 3; bodyParts.maxLength = 4096;
  bodyParts.placeholder = 'One body part per line or separated by commas';
  bodyParts.value = (original?.body_parts || []).join('\n'); bodyPartsLabel.appendChild(bodyParts); form.appendChild(bodyPartsLabel);
  const hasClothingX = text => /(?<![\p{L}\p{N}_-])X(?![\p{L}\p{N}_-])/u.test(text);
  const hasBodyY = text => /(?<![\p{L}\p{N}_-])Y(?![\p{L}\p{N}_-])/u.test(text);
  form.appendChild(v2Element('p', 'Leave action text blank to use the plate name alone. When the name is silent, action text is required. Write an action for one person, such as lifting her arm. Use left/right for a word choice or "lifting her arm", "resting her hand" for phrase choices. Choices are selected when applying the plate.', 'choice-hint'));
  if (editing && existing.source === 'group') form.appendChild(v2Element('p', 'Edits apply to Pose Actions only; the Group plate and existing image captions are unchanged.', 'choice-hint'));
  form.appendChild(v2Element('p', 'Use standalone uppercase X for a clothing item and Y for a body part. When applying the plate, X is chosen first, then Y.', 'choice-hint'));
  const preview = v2Element('div', '', 'v2-preview'); form.appendChild(preview);
  const buttons = v2Element('div', null, 'variant-buttons');
  const cancel = v2Element('button', 'Cancel'); cancel.type = 'button'; cancel.onclick = () => dialog.close();
  const save = v2Element('button', 'Save plate', 'primary'); save.type = 'submit'; buttons.append(cancel, save); form.appendChild(buttons);
  function refresh() {
    secondLabel.hidden = !multi.checked; second.required = multi.checked; first.required = silentName.checked;
    const values = [first.value.trim(), ...(multi.checked ? [second.value.trim()] : [])];
    const needsClothing = values.some(hasClothingX); clothingLabel.hidden = !needsClothing; clothing.required = needsClothing;
    const needsBodyParts = values.some(hasBodyY); bodyPartsLabel.hidden = !needsBodyParts; bodyParts.required = needsBodyParts;
    const plateName = name.value.trim();
    preview.textContent = plateName ? values.map((v, i) => { const action = [silentName.checked ? '' : plateName, v].filter(Boolean).join(', '); return (multi.checked ? `${i + 1}: ` : '') + `POSE DESCRIPTION: Standing.\n${action ? `ACTION: ${action}.` : 'Enter action text when the plate name is silent.'}`; }).join('\n') : 'Enter a plate name to preview the ACTION line.';
  }
  form.addEventListener('input', refresh); form.addEventListener('change', refresh); refresh();
  form.onsubmit = async event => {
    event.preventDefault(); save.disabled = true;
    try {
      const data = await api('/api/singleton_action_save', {id:editing ? existing.id : '', label:name.value, caption:first.value, second_caption:multi.checked ? second.value : '', silent_name:silentName.checked, clothing_items: clothingLabel.hidden ? [] : clothing.value.split(/[\n,]+/).map(v => v.trim()).filter(Boolean), body_parts: bodyPartsLabel.hidden ? [] : bodyParts.value.split(/[\n,]+/).map(v => v.trim()).filter(Boolean)});
      singletonActionSearch = ''; dialog.close(); syncState(data);
    } catch (_) { save.disabled = false; }
  };
  name.focus();
}

async function hideSingletonAction(id, hidden) {
  try { syncState(await api('/api/singleton_action_hide', {id, hidden})); } catch (_) {}
}
// Shared renderer for the main subject sidebar and the optional right panel.
function renderSubjectGroups(listEl, groups, {panelTab, groupRace = false, promptEl, secondary = false}) {
  const applySubject = async (group, label, images, remove = false) => {
    const wording = state.appearanceSchema.custom_wording?.[group]?.[label] || label;
    const hasY = /(?<![A-Za-z0-9])Y(?![A-Za-z0-9])/.test(wording);
    let y = null;
    if (!remove && hasY) {
      const choices = state.appearanceSchema.custom_y_choices?.[group]?.[label] || [];
      y = choices.length ? await chooseBeautyBodyPart(wording, choices) : prompt(`What body part should Y stand for in "${wording}"?`);
      if (y === null) return; y = y.trim(); if (!y) { alert('Choose or enter a body part for Y.'); return; }
    }
    return setSubjectLabel(group, label, images, remove, secondary ? panelTab : null, y);
  };
  const chooseBeautyBodyPart = (wording, choices) => new Promise(resolve => {
    const dialog = v2Dialog(`Choose body part for ${wording}`), form = v2Element('form'); dialog.appendChild(form);
    const select = document.createElement('select');
    for (const value of choices) { const option = document.createElement('option'); option.value = value; option.textContent = value; select.appendChild(option); }
    v2Field(form, 'Body part (Y)', select);
    const cancel = v2Element('button', 'Cancel'); cancel.type = 'button'; cancel.onclick = () => { dialog.close(); resolve(null); };
    const use = v2Element('button', 'Apply', 'primary'); use.type = 'submit'; form.append(cancel, use);
    form.onsubmit = e => { e.preventDefault(); const value = select.value; dialog.close(); resolve(value); };
  });
  const openBeautyOptionEditor = (group, label) => {
    const dialog = v2Dialog(`Edit Beauty option: ${label}`), form = v2Element('form'); dialog.appendChild(form);
    const displayName = v2Input(displayBeautyLabel(group, label), 80); v2Field(form, 'Option name shown in Beauty', displayName);
    const wording = v2Input(state.appearanceSchema.custom_wording?.[group]?.[label] || label, 120); v2Field(form, 'Caption wording (standalone Y is optional)', wording);
    const bodyParts = document.createElement('textarea'); bodyParts.rows = 4; bodyParts.maxLength = 4096;
    bodyParts.placeholder = 'One body part per line or comma-separated';
    bodyParts.value = (state.appearanceSchema.custom_y_choices?.[group]?.[label] || []).join('\n');
    v2Field(form, 'Choices for Y (body part)', bodyParts);
    const magnitudeChoices = document.createElement('textarea'); magnitudeChoices.rows = 4; magnitudeChoices.maxLength = 4096;
    magnitudeChoices.placeholder = 'For example: lightly, heavily';
    magnitudeChoices.value = (state.appearanceSchema.custom_z_choices?.[group]?.[label] || []).join('\n');
    v2Field(form, 'Choices for Z (magnitude)', magnitudeChoices);
    form.appendChild(v2Element('p', 'Edit the option name and caption wording independently. Standalone Y inserts a body part; standalone Z inserts a magnitude such as lightly or heavily. Beauty supports Y and Z, not X.', 'choice-hint'));
    const buttons = v2Element('div', null, 'variant-buttons');
    const cancel = v2Element('button', 'Cancel'); cancel.type = 'button'; cancel.onclick = () => dialog.close();
    const save = v2Element('button', 'Save option', 'primary'); save.type = 'submit'; buttons.append(cancel, save); form.appendChild(buttons);
    form.onsubmit = async e => {
      e.preventDefault(); save.disabled = true;
      try {
        const result = await api('/api/beauty_wording', {group, label, display_label:displayName.value, wording:wording.value, y_choices:bodyParts.value.split(/[\n,]+/).map(x => x.trim()).filter(Boolean), z_choices:magnitudeChoices.value.split(/[\n,]+/).map(x => x.trim()).filter(Boolean)});
        state.appearanceSchema.custom_wording = result.custom_wording; state.appearanceSchema.custom_y_choices = result.custom_y_choices; state.appearanceSchema.custom_labels = result.custom_labels; state.appearanceSchema.custom_z_choices = result.custom_z_choices;
        dialog.close(); renderAll();
      } catch (error) { save.disabled = false; alert(error.message || 'Could not save Beauty option.'); }
    };
    wording.focus();
  };
  const displayBeautyLabel = (group, label) => state.appearanceSchema.custom_labels?.[group]?.[label] || label;
  const editBeautyLabel = (group, label) => openBeautyOptionEditor(group, label);
  const bindBeautyOption = (button, group, label, action) => {
    if (panelTab === "beauty" && !secondary) {
      let timer = null;
      button.title = "Double-click to edit; single-click to apply";
      button.onclick = () => { clearTimeout(timer); timer = setTimeout(action, 260); };
      button.ondblclick = e => { e.preventDefault(); e.stopPropagation(); clearTimeout(timer); editBeautyLabel(group, label); };
    } else button.onclick = action;
  };
  const fragment = document.createDocumentFragment();
  if (panelTab === "beauty" && !secondary) {
    const editHint = document.createElement("p"); editHint.className = "subject-group-note";
    editHint.textContent = "Double-click an option to edit its wording and Y body-part / Z magnitude choices.";
    fragment.appendChild(editHint);
  }
  for (const group of groups) {
    const section = document.createElement("section");
    section.className = "subject-group";
    section.dataset.group = group.id;
    section.dataset.subjectColor = state.appearanceSchema.colors[group.id];
    const heading = document.createElement("h4");
    heading.className = "subject-group-heading";
    heading.textContent = group.title;
    section.appendChild(heading);
    if (group.note) {
      const note = document.createElement("p"); note.className = "subject-group-note";
      note.textContent = group.note; section.appendChild(note);
    }
    function clearSection(isBaseline = false) {
      const clear = document.createElement("button"); clear.type = "button";
      clear.className = "bucket subject-option subject-clear" + (panelTab === "race" || group.id === "skin_details" ? " bucket-target" : "");
      clear.dataset.group = group.id;
      if (secondary) clear.dataset.sideTab = panelTab;
      clear.dataset.remove = "true";
      clear.textContent = isBaseline ? (group.baseline_label || "Untagged / middle (0)") : "Untagged / clear this section";
      clear.setAttribute("aria-label", `Clear ${group.title}`);
      clear.onclick = () => applySubject(group.id, "", Array.from(state.selected), true);
      if (secondary || (panelTab === "beauty")) {
        clear.draggable = true;
        clear.ondragstart = e => {
          const value = JSON.stringify({group: group.id, label: "", remove: true, tab: panelTab});
          e.dataTransfer.setData(secondary ? "application/x-side-subject-label" : "application/x-appearance-label", value);
          if (secondary && state.tab === 'group') e.dataTransfer.setData('application/x-group-race-label', value);
          e.dataTransfer.effectAllowed = "copy";
        };
      }
      section.appendChild(clear);
    }
    for (const [index, label] of group.options.entries()) {
      if ((group.hidden_options || []).includes(label)) continue;
      const plate = (group.segmented || []).find(p => p.choices.some(choice => choice.label === label));
      if (plate) {
        if (plate.choices[0].label !== label) continue;
        const container = document.createElement("div"); container.className = "subject-segmented";
        container.setAttribute("role", "group"); container.setAttribute("aria-label", plate.note ? `${plate.title} — ${plate.note}` : plate.title);
        const heading = document.createElement("span"); heading.className = "subject-segmented-title";
        heading.textContent = plate.note ? `${plate.title} · ${plate.note}` : plate.title; container.appendChild(heading);
        const choices = document.createElement("div"); choices.className = "subject-segmented-choices";
        const selectedImages = Array.from(state.selected);
        const visibleChoices = piercingChoices(plate, selectedImages);
        if (plate.contextual_sides && visibleChoices.length === 1) {
          const note = document.createElement('span'); note.className = 'subject-group-note';
          note.textContent = 'Choose images with matching camera and pose sides for single piercings.';
          container.appendChild(note);
        }
        for (const choice of visibleChoices) {
          const button = document.createElement("button"); button.type = "button";
          button.className = "bucket subject-option";
          button.dataset.group = group.id; button.dataset.optId = choice.label;
          button.textContent = displayBeautyLabel(group.id, choice.label);

          button.setAttribute("aria-label", `${plate.title}: ${choice.title}${plate.note === "anatomical sides" ? " (anatomical)" : ""}`);
          const images = Array.from(state.selected);
          const count = images.filter(img => state.items[img]?.state?.beauty_tags?.[group.id]?.includes(choice.label)).length;
          const checked = images.length > 0 && count === images.length;
          button.setAttribute("aria-pressed", count && !checked ? "mixed" : String(checked));
          bindBeautyOption(button, group.id, choice.label, () => applySubject(group.id, choice.label, Array.from(state.selected), checked));
          button.draggable = true;
          button.ondragstart = e => {
            const value = JSON.stringify({group: group.id, label: choice.label, tab: panelTab});
            e.dataTransfer.setData(secondary ? "application/x-side-subject-label" : "application/x-appearance-label", value);
            if (secondary && state.tab === 'group') e.dataTransfer.setData('application/x-group-race-label', value);
            e.dataTransfer.effectAllowed = "copy";
          };
          choices.appendChild(button);
        }
        container.appendChild(choices); section.appendChild(container);
        continue;
      }
      if (group.id !== "race" && index === group.baseline_index) clearSection(true);
      const button = document.createElement("button"); button.type = "button";
      button.className = "bucket bucket-target subject-option";
      button.dataset.optId = label; button.dataset.group = group.id;
      if (secondary) { button.dataset.sideTab = panelTab; if (groupRace) button.dataset.sideGroupRace = "true"; }
      const title = document.createElement("span");
      const checkbox = group.checkbox && !groupRace;
      title.className = checkbox ? "subject-checkbox-label" : "subject-option-label";
      if (checkbox) {
        const images = Array.from(state.selected);
        const count = images.filter(img => state.items[img]?.state?.beauty_tags?.[group.id]?.includes(label)).length;
        const checked = images.length > 0 && count === images.length;
        button.setAttribute("role", "checkbox");
        button.setAttribute("aria-checked", count && !checked ? "mixed" : String(checked));
        const check = document.createElement("span"); check.className = "subject-checkmark";
        check.setAttribute("aria-hidden", "true"); check.textContent = checked ? "✓" : count ? "−" : "";
        title.appendChild(check);
        bindBeautyOption(button, group.id, label, () => applySubject(group.id, label, Array.from(state.selected), checked));
      } else {
        if (groupRace) button.onclick = () => {groupRacePending={group:group.id,label}; promptEl.textContent=`Selected ${label}: click a model slot.`;};
        else bindBeautyOption(button, group.id, label, () => applySubject(group.id, label, Array.from(state.selected)));
      }
      if (["pubic_hair_amount", "pubic_hair_shape", "pubic_hair_distribution"].includes(group.id)) {
        const images = Array.from(state.selected);
        const count = images.filter(img => state.items[img]?.state?.beauty_tags?.[group.id]?.includes(label)).length;
        button.setAttribute("aria-pressed", count && count !== images.length ? "mixed" : String(images.length > 0 && count === images.length));
      }
      title.append(document.createTextNode(displayBeautyLabel(group.id, label)));

      button.appendChild(title);
      if (group.descriptions?.[label]) {
        const detail = document.createElement("span"); detail.className = "subject-option-detail";
        detail.textContent = group.descriptions[label]; button.appendChild(detail);
      }
      if (groupRace) {
        button.draggable = true;
        button.ondragstart = e => {e.dataTransfer.setData('application/x-group-race-label', JSON.stringify({group:group.id,label})); if(group.id==='race') e.dataTransfer.setData('application/x-group-race-all','1'); e.dataTransfer.effectAllowed='copy';};
      } else if (secondary || (panelTab === "beauty")) {
        button.draggable = true;
        button.ondragstart = e => {
          const value = JSON.stringify({group: group.id, label, tab: panelTab});
          e.dataTransfer.setData(secondary ? "application/x-side-subject-label" : "application/x-appearance-label", value);
          if (secondary && state.tab === 'group') e.dataTransfer.setData('application/x-group-race-label', value);
          e.dataTransfer.effectAllowed = "copy";
        };
      }
      section.appendChild(button);
    }
    if (!groupRace && group.id !== "race" && !Number.isInteger(group.baseline_index)) clearSection();
    fragment.appendChild(section);
  }
  listEl.replaceChildren(fragment);
}

let cameraShotPending = false;
async function setCameraShot(images, shot, requireVisible = false) {
  if (!images.length || cameraShotPending || !['camera','pose-actions'].includes(state.tab)) return;
  const folder=state.folder, token=imageCacheToken;
  cameraShotPending=true;
  try {
    const data=await api('/api/camera_shot_modifier', {folder, images, shot, require_visible:requireVisible});
    if(state.folder===folder && imageCacheToken===token)syncState(data);
  } catch (_) { /* api reports the failure */ }
  finally { cameraShotPending=false; }
}
// Dropping one Pose Actions image on another copies its tags. Dropping on a
// selected image copies them to the whole selection.
function tagCopyTarget(drag, x, y) {
  if (state.tab !== 'pose-actions' || !drag.cardImg) return null;
  const card = document.elementFromPoint(x, y)?.closest('#grid .card');
  const over = card?.dataset.img;
  if (!over || over === drag.cardImg) return null;
  const many = drag.baseSelection.has(over) ? [...drag.baseSelection].filter(img => img !== drag.cardImg && isImageVisible(img)) : [over];
  return {card, images: many};
}
let tagCopyPending = false;
async function copyImageTags(source, images) {
  if (tagCopyPending || !images.length) return;
  const folder=state.folder, token=imageCacheToken;
  tagCopyPending=true;
  try {
    const data=await api('/api/copy_tags', {folder, source, images});
    if(state.folder===folder && imageCacheToken===token){
      syncState(data.state);
      if(data.skipped.length)alert(`Copied, except ${data.skipped.join(', ')}: it does not match the camera/pose details of every image.`);
    }
  } catch (_) { /* api reports the failure */ }
  finally { tagCopyPending=false; }
}
function renderCameraShotModifiers() {
  const host=document.getElementById('camera-shot-modifiers');
  host.hidden=state.tab!=='camera' || !!editMode;
  if(host.hidden){host.replaceChildren();return;}
  const heading=document.createElement('h4');heading.textContent='Camera shot modifier';
  const note=document.createElement('p');note.textContent='Optional: choose one. Click for selected images, or drag a plate onto an image. Click the selected plate again to clear.';
  const images=[...state.selected];
  if(images.some(img => (state.items[img]?.state?.[state.items[img]?.state?.group_mode ? 'group_suggestion_locks' : 'suggestion_locks']?.['CAMERA DETAILS'] || []).length))
    note.textContent+=' A caption lock can hide this modifier until unlocked.';
  const row=document.createElement('div');row.className='camera-shot-row';
  for(const [id,label] of Object.entries(state.cameraShotModifiers)){
    const b=document.createElement('button');b.type='button';b.className='bucket bucket-target';
    b.dataset.cameraShot=id;b.dataset.optId='camera_shot__'+id;b.textContent=label;b.draggable=true;
    const count=images.filter(img=>state.items[img]?.state?.camera_shot_modifier===id).length;
    b.setAttribute('aria-pressed', count && count<images.length ? 'mixed' : String(!!images.length && count===images.length));
    b.onclick=()=>setCameraShot([...state.selected], images.length && count===images.length ? '' : id);
    b.ondragstart=e=>{e.dataTransfer.setData('application/x-camera-shot',id);e.dataTransfer.effectAllowed='copy';};
    row.appendChild(b);
  }
  host.replaceChildren(heading,note,row);
}

async function renderBuckets() {
  renderCameraShotModifiers();
  hidePoseHoverLabel();
  const generation = ++bucketRenderGeneration;
  const titleEl = document.getElementById("node-title");
  const promptEl = document.getElementById("node-prompt");
  const listEl = document.getElementById("bucket-list");
  promptEl.hidden = false;
  if (state.tab === "pose-actions") {
    titleEl.textContent = 'Pose Actions';
    promptEl.textContent = '';
    promptEl.hidden = true;
    listEl.classList.remove('loading-options'); listEl.replaceChildren();
    renderActionGroupTabs(listEl, 'singleton_action', (state.singletonActions || []).filter(a => !a.hidden));
    const add = document.createElement('button'); add.type = 'button'; add.className = 'grab-plate-config'; add.textContent = '+ Create custom plate'; add.onclick = () => openSingletonActionBuilder(); listEl.appendChild(add);
    const search = document.createElement('input'); search.type = 'search'; search.placeholder = 'Search custom actions'; search.setAttribute('aria-label', 'Search pose actions');
    listEl.appendChild(search);
    const results = document.createElement('div'); listEl.appendChild(results);
    const restore = document.createElement('details'); const summary = document.createElement('summary'); summary.textContent = 'Restore removed actions'; restore.appendChild(summary); listEl.appendChild(restore);
    function draw() {
      results.replaceChildren(); restore.querySelectorAll('button').forEach(b => b.remove());
      const actions = state.singletonActions || [];
      for (const action of actions) {
        if (action.hidden) {
          const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Restore ' + action.label;
          b.onclick = () => hideSingletonAction(action.id, false); restore.appendChild(b);
        }
      }
      for (const action of organizedActionOptions('singleton_action', actions.filter(a => !a.hidden))) {
        if (!action.label.toLowerCase().includes(search.value.trim().toLowerCase())) continue;
        const row = document.createElement('div'); row.className = 'group-custom-controls';
        const b = document.createElement('button'); b.type = 'button'; b.className = 'bucket bucket-target custom-module-plate';
        b.dataset.optId = 'singleton-action-' + action.id; b.textContent = action.label;
        b.title = action.modes.map(m => m.text || 'Plate name only').join(' / ') + ' - Double-click to edit'; b.draggable = true;
        paintActionGroup(b, actionGroupFor('singleton_action', action.id));
        b.ondragstart = e => actionPlateDrag(e, 'singleton_action', action.id);
        let actionClickTimer = null;
        b.onclick = () => { clearTimeout(actionClickTimer); actionClickTimer = setTimeout(() => setPoseActionTags(groupImages(), action.id), 260); };
        b.ondblclick = e => { e.preventDefault(); e.stopPropagation(); clearTimeout(actionClickTimer); openSingletonActionBuilder(action); };
        row.appendChild(b);
        const edit = document.createElement('button'); edit.type = 'button'; edit.className = 'grab-plate-config';
        edit.textContent = 'Edit';
        edit.setAttribute('aria-label', `Edit ${action.label} plate`);
        edit.title = action.source === 'group' ? 'Edit the Pose Actions version without changing Group' : 'Edit this Pose Actions plate';
        edit.onclick = () => openSingletonActionBuilder(action); row.appendChild(edit);
        const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×';
        remove.setAttribute('aria-label', 'Remove ' + action.label + ' from Pose Actions');
        remove.title = 'Remove from Pose Actions only'; remove.onclick = () => hideSingletonAction(action.id, true); row.appendChild(remove);
        results.appendChild(row);
      }
      if (!results.childNodes.length) { const p = document.createElement('p'); p.textContent = 'No matching individual custom actions.'; results.appendChild(p); }
    }
    search.value = singletonActionSearch; search.oninput = () => { singletonActionSearch = search.value; draw(); }; draw();
    renderedBucketContext = bucketContext(); renderPoseSuggestions(listEl, state.tab, state.activeNode); return;
  }
  if (state.tab === "group") {
    const context = bucketContext();
    if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
    renderGroupBuckets(titleEl, promptEl, listEl);
    renderedBucketContext = context; renderedBucketSignature = null; renderedBucketGroup = null; renderedSideSelection = null;
    listEl.scrollTop = bucketScrollPositions.get(context) || 0;
    return;
  }
  if (isSubjectTab()) {
    listEl.classList.remove("loading-options");
    listEl.dataset.mixedSideControls = "false";
    const context = bucketContext();
    if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
    const race = state.tab === "race" ? selectedRace() : null;
    const groupRace = state.tab === "race" && state.activeNode === RACE_GROUP;
    const tab = state.tab === "race" ? {id: state.activeNode, title: groupRace ? "Group Race & Skin" : race ? `${race} — Skin` : "Assign Race / Phenotype"} :
      state.appearanceSchema.tabs.find(t => t.id === state.activeNode);
    let groups = groupRace ? [{id:"race", title:"Race / Phenotype", options:state.appearanceSchema.races}, ...state.appearanceSchema.race_skin_groups.map(id=>state.appearanceSchema.groups.find(g=>g.id===id)).filter(Boolean)] : state.tab === "race" ? (race ?
      state.appearanceSchema.race_skin_groups.map(id => state.appearanceSchema.groups.find(g => g.id === id)).filter(Boolean) :
      [{id: "race", title: "Race / Phenotype", options: state.appearanceSchema.races}]) :
      (tab?.groups || []).map(id => state.appearanceSchema.groups.find(g => g.id === id)).filter(Boolean);
    if (race) {
      const excluded = state.appearanceSchema.skin_tone_restrictions[race] || [];
      groups = groups.map(g => g.id === "skin_tone" ? {...g, options: g.options.filter(label => !excluded.includes(label))} : g);
    }
    titleEl.textContent = tab?.title || "Load a folder";
    promptEl.textContent = groupRace ? "Drop a plate on the image for all models, or drag it onto a model slot. You can also click a label then a slot. Mark the man explicitly where needed." : state.tab === "race" ? (race ?
      "Select images and drag them onto a skin label, or click a label. Remove the race sticker to reassign. Existing tones outside this filter are retained and flagged." :
      "Select unassigned images, then drag them onto a race label or click a label. Choose a race subtab to tag skin.") :
      (state.activeNode === "body" ? "Drag Beauty labels onto group model slots to assign individuals, or onto a photo for an image-wide tag. Select images and click labels or drag images onto Skin Surface / Details labels." :
      "Drag Beauty labels onto group model slots to assign individuals, or onto a photo for an image-wide tag. Select images and click labels; remove stickers with ×.");
    renderSubjectGroups(listEl, groups, {panelTab: state.tab, groupRace, promptEl});
    renderedBucketContext = context;
    listEl.scrollTop = bucketScrollPositions.get(context) || 0;
    renderPoseSuggestions(listEl, state.tab, state.activeNode);
    return;
  }
  const context = bucketContext();
  const vis = visibleImages();
  const sampleImg = editMode ? editMode.image : (state.selected.size > 0 ? Array.from(state.selected)[0] : vis[0]);

  if (!state.activeNode || !sampleImg) {
    if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
    renderedBucketContext = context;
    renderedBucketSignature = null;
    renderedBucketGroup = null;
    renderedSideSelection = null;
    listEl.replaceChildren();
    listEl.dataset.mixedSideControls = "false";
    listEl.classList.remove("loading-options");
    titleEl.textContent = state.activeNode || "No Active Node";
    promptEl.textContent = state.activeNode ? "No images in this view." : "Load a folder to begin.";
    return;
  }

  const tab = editMode ? editMode.tab : state.tab;
  const nodeId = editMode ? editMode.nodeId : state.activeNode;
  const group = editMode ? "edit" : (state.items[sampleImg]?.[groupKey()] || "all");
  const selectedImages = editMode ? [editMode.image] : Array.from(state.selected);
  const contextSensitive = nodeId.startsWith("leg_side__") || nodeId.startsWith("limb_count__") || nodeId.startsWith("seated_leg_tier__") || nodeId === "standing_split_bend";
  const contextImages = contextSensitive && !selectedImages.length ? vis : selectedImages;
  const sideSelection = contextSensitive ? JSON.stringify([sampleImg, [...contextImages].sort()]) : null;
  // Keep old options inert until the previous selections for this group load.
  const needsOptions = renderedBucketContext !== context || renderedBucketGroup !== group ||
    renderedSideSelection !== sideSelection;
  listEl.classList.toggle("loading-options", needsOptions);
  let nodeDef;
  try {
    nodeDef = await api("/api/node_options", {tab, node_id: nodeId, sample_image: sampleImg,
      images: contextImages, editing: !!editMode});
  } catch (_) {
    if (generation === bucketRenderGeneration) {
      if (needsOptions) {
        if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
        renderedBucketContext = context;
        renderedBucketSignature = null;
        renderedBucketGroup = null;
        renderedSideSelection = null;
        listEl.replaceChildren();
        titleEl.textContent = nodeId;
        promptEl.textContent = "Unable to load options.";
      }
      listEl.classList.remove("loading-options");
    }
    return;
  }
  // A later selection or node switch wins even if requests finish out of order.
  if (generation !== bucketRenderGeneration) return;
  listEl.classList.remove("loading-options");
  renderedSideSelection = sideSelection;
  listEl.dataset.mixedSideControls = nodeDef.mixed_side_controls ? "true" : "false";
  const modifierImages = editMode ? [editMode.image] : Array.from(state.selected);
  const signature = JSON.stringify([nodeDef.title, nodeDef.prompt, nodeDef.buckets || nodeDef.options || [],
                                    nodeDef.modifiers || [], nodeDef.foot_lift_choices || [],
                                    nodeDef.side_contexts || [], nodeDef.shared_clause || null, nodeDef.ui_buckets || [], nodeDef.pose_action_options || [], nodeDef.custom_grab_plate || null, nodeDef.independent_distal || null, nodeDef.simple_distal || null, nodeDef.split_bend_controls || null, nodeDef.lift_mechanics_controls || null, nodeDef.mixed_side_controls || false,
                                    nodeDef.archetype_order_state || null, nodeDef.cropped_wording ?? null,
                                    nodeDef.side_contexts?.length ? (editMode?.image || Array.from(state.selected)[0] || null) : null]);
  function updateModifierButton(button, modifier) {
    if (modifier.id === "sitting_crossed_under_thigh" && nodeId === "sitting_crossed_recline" && modifierImages.length > 0 &&
        modifierImages.every(img => {
          const mod = state.items[img]?.state?.sitting_crossed_module || "";
          return mod === "under-thigh cross" || mod.endsWith(" under-thigh cross") && !state.items[img]?.state?.sitting_crossed_under_thigh;
        })) {
      button.setAttribute("aria-checked", "true");
      button.disabled = true;
      button.firstChild.textContent = modifier.label;
      button.title = button.querySelector(".modifier-note").textContent = "Already active via Under-thigh cross module.";
      return;
    }
    const modifierStates = modifierImages.map(img => modifier.id === "knee_up_knees_visible" ?
      state.items[img]?.state?.[modifier.id] !== false : !!state.items[img]?.state?.[modifier.id]);
    const enabled = modifierStates.length > 0 && modifierStates.every(Boolean);
    const mixed = modifierStates.some(Boolean) && !enabled;
    const isCheckbox = ["head_tilted", "shoulder_rotated", "pelvis_side_sway", "standing_wall_braced", "knee_up_knees_visible", "pose_dance", "pose_locomotion", "sitting_quarantined", "sitting_crossed_under_thigh", "sitting_hip_sit_edge", "crouch_glute_shelf", "torso_bent_laterally", "torso_support_arm_bent"].includes(modifier.id);
    button.setAttribute(isCheckbox ? "aria-checked" : "aria-pressed", mixed ? "mixed" : String(enabled));
    button.disabled = modifierStates.length === 0 || (!!editMode && modifier.id === "sitting_quarantined");
    if (modifier.id === "sitting_quarantined") {
      button.firstChild.textContent = enabled ? "Quarantined (click to unquarantine)" : mixed ? "Quarantine (mixed)" : "Quarantine";
      button.querySelector(".modifier-note").textContent = modifierStates.length
        ? modifier.description
        : "Select misplaced images (or drag onto this button) to quarantine them.";
      button.title = button.querySelector(".modifier-note").textContent;
    } else {
      button.firstChild.textContent = modifier.label;
      button.title = button.querySelector(".modifier-note").textContent = modifierStates.length
        ? modifier.description : "Select images to toggle this modifier.";
    }
  }
  const panelTitle = (editMode ? "Edit choice — " : "") + (nodeDef.display_title || nodeDef.title || nodeId);
  titleEl.replaceChildren(document.createTextNode(panelTitle));
  const moduleChoice = !editMode && state.items[sampleImg]?.state?.pose_archetype;
  if (moduleChoice) {
    const readableModule = moduleChoice.replace(/^(standing|sitting|lying_on_back|lying_on_side|lying_on_stomach|kneeling|crouching)_/, '')
      .replaceAll('_', ' ').replace(/\b\w/g, ch => ch.toUpperCase());
    const badge = document.createElement('span'); badge.className = 'core-module-badge';
    badge.textContent = readableModule; badge.title = 'Selected core pose module';
    titleEl.appendChild(badge);
  }
  announceNodePrompt(nodeId, (nodeDef.display_prompt ?? nodeDef.prompt) || "");
  promptEl.textContent = (nodeDef.display_prompt ?? nodeDef.prompt) || "";
  if (editMode) {
    const banner = document.createElement("div");
    banner.className = "edit-banner";
    banner.textContent = `Editing ${editMode.image} · ${{camera: "Camera", pose: "Pose", production: "Photo & Shoot"}[editMode.tab]}. Choose a bucket to save.`;
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "edit-cancel";
    cancel.textContent = "Cancel editing";
    cancel.onclick = () => { editMode = null; renderBuckets(); };
    banner.append(document.createElement("br"), cancel);
    promptEl.appendChild(banner);
  }
  if (tab === 'pose' && nodeId === 'pose_action') {
    if (renderedBucketContext === context && renderedBucketSignature === signature) { renderPoseSuggestions(listEl,tab,nodeId); return; }
    if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
    renderPoseActionBuckets(listEl, nodeDef, nodeId);
    renderedBucketContext = context; renderedBucketSignature = signature; renderedBucketGroup = group;
    listEl.scrollTop = bucketScrollPositions.get(context) || 0;
    renderPoseSuggestions(listEl,tab,nodeId);
    return;
  }
  if (renderedBucketContext === context && renderedBucketSignature === signature) {
    renderedBucketGroup = group;
    for (const modifier of (nodeDef.modifiers || [])) {
      const button = Array.from(listEl.querySelectorAll(".modifier-bucket"))
        .find(el => el.dataset.optId === modifier.id);
      if (button) updateModifierButton(button, modifier);
    }
    updateFootLiftButtons(listEl);
    updateLiftMechanics(listEl);
    highlightLastUsed();
    renderPoseSuggestions(listEl, tab, nodeId);
    return;
  }

  function updateFootLiftButtons(container) {
    const values = modifierImages.map(img => state.items[img]?.state?.standing_lifted_foot || "none");
    const heading = container.querySelector(".foot-lift-selector .foot-lift-heading") || (container.classList.contains("foot-lift-selector") ? container.querySelector(".foot-lift-heading") : null);
    if (heading) heading.textContent = "Optional lifted foot — choose before direction / toe support" +
      (new Set(values).size > 1 ? " (mixed selection)" : "");
    for (const button of container.querySelectorAll(".foot-lift-choice")) {
      const selected = values.length > 0 && values.every(v => v === button.dataset.lift);
      button.setAttribute("aria-pressed", String(selected));
      button.disabled = values.length === 0;
    }
  }

  function updateLiftMechanics(container) {
    for (const select of container.querySelectorAll(".lift-mechanics-select")) {
      const values = modifierImages.map(img => state.items[img]?.state?.[select.dataset.key] || "");
      const mixed = new Set(values).size > 1;
      const placeholder = select.querySelector('option[data-mixed]');
      placeholder.hidden = !mixed;
      select.value = mixed ? "__mixed__" : (values[0] || "");
      select.disabled = values.length === 0;
    }
  }

  // The same controls are used by the inline selected-image editor.
  const fragment = buildChoiceControls({nodeDef, nodeId, tab, editMode, updateFootLiftButtons, updateLiftMechanics, updateModifierButton,
    onOption: assignBucket, onFootLift: setFootLift, onLiftMechanics: setLiftMechanics, onRefresh: renderBuckets,
    onPrevious: async (origin, target, item) => {
      if (item.disabled) return;
      item.disabled = true;
      try {
        if (editMode) {
          const data = await api("/api/image_choices", {image: target});
          const choices = data.choices[tab] || [];
          const idx = choices.findIndex(c => c.node_id === nodeId);
          const prev = idx > 0 ? choices[idx - 1] : null;
          const entry = (nodeId.startsWith("leg_side__") && prev?.node_id?.startsWith("seated_leg_tier__"))
            ? prev : choices.find(c => c.node_id === origin);
          if (!entry || data.review_pending?.length) throw new Error("This choice is no longer available for editing.");
          editMode = {image: target, tab, nodeId: entry.node_id, optionId: entry.option_id, optionLabel: entry.label};
          state.selected = new Set([target]); renderAll();
        } else {
          const data = await api("/api/return_to_previous_selection", {image: target, tab, node_id: nodeId});
          state.activeNode = data.items[target]?.[tab + "_node_id"] || origin; state.activeFilter = "ALL"; state.selected = new Set([target]); syncState(data);
        }
      } catch (_) { item.disabled = false; }
    }});
  if (renderedBucketContext !== null) bucketScrollPositions.set(renderedBucketContext, listEl.scrollTop);
  listEl.replaceChildren(fragment);
  renderedBucketContext = context;
  renderedBucketSignature = signature;
  renderedBucketGroup = group;
  listEl.scrollTop = bucketScrollPositions.get(context) || 0;
  highlightLastUsed();
  renderPoseSuggestions(listEl, tab, nodeId);
}

function buildChoiceControls({nodeDef, nodeId, tab, editMode, updateFootLiftButtons, updateLiftMechanics,
                              updateModifierButton, onOption, onFootLift, onLiftMechanics, onPrevious, onRefresh}) {
  const fragment = document.createDocumentFragment();
  const sidewaysPairDrop = nodeId === 'torso_pitch' ? nodeDef.sideways_pair_drop : null;
  function configureSidewaysPairDrop(button, option) {
    if (!sidewaysPairDrop) return;
    const label = option.display_label || option.label;
    if (sidewaysPairDrop.source_labels.includes(label)) {
      button.draggable = true;
      button.classList.add('torso-sideways-drag-source');
      button.title = `Drag ${label} onto Sideways to combine the axes`;
      button.addEventListener('dragstart', event => {
        event.dataTransfer.setData('application/x-torso-sideways-pair', label);
        event.dataTransfer.effectAllowed = 'copy';
      });
    }
    if (label === sidewaysPairDrop.target_label) {
      button.classList.add('torso-sideways-drop-target');
      button.title = 'Drop Upright, Forward, or Backward here to combine it with Sideways';
      button.addEventListener('dragover', event => {
        if (event.dataTransfer.types.includes('application/x-torso-sideways-pair')) {
          event.preventDefault(); event.dataTransfer.dropEffect = 'copy';
          button.classList.add('torso-sideways-drop-active');
        }
      });
      button.addEventListener('dragleave', () => button.classList.remove('torso-sideways-drop-active'));
      button.addEventListener('drop', event => {
        const source = event.dataTransfer.getData('application/x-torso-sideways-pair');
        const optionId = sidewaysPairDrop.options[source];
        if (!optionId) return;
        event.preventDefault(); event.stopPropagation();
        button.classList.remove('torso-sideways-drop-active');
        onOption(optionId);
      });
    }
  }
  if (nodeDef.side_contexts?.length) {
    const panel = document.createElement("section");
    panel.className = "side-template-panel" + (nodeDef.side_contexts.length > 2 ? " multiple-contexts" : "");
    panel.setAttribute("aria-label", "Previous selection");
    const heading = document.createElement("div");
    heading.className = "side-template-heading";
    heading.textContent = nodeDef.side_contexts.length === 1 ? "Previous selection" : "Previous selections";
    panel.appendChild(heading);
    for (const context of nodeDef.side_contexts) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "side-template-selected";
      const target = editMode ? editMode.image : Array.from(state.selected)[0];
      item.disabled = !target || !context.images.includes(target);
      item.textContent = context.selected_template;
      item.title = !target ? "Select an image to return to its previous choice" :
        context.images.includes(target) ? `Go back to this choice for ${target}` : `This choice belongs to other selected images; select one of them first`;
      item.setAttribute("aria-label", target && context.images.includes(target) ?
        `Go back to previous selection for ${target}: ${context.selected_template}` : context.selected_template);
      item.onclick = () => {
        let origin = null;
        if (nodeId.startsWith("leg_side__")) origin = nodeId.slice("leg_side__".length);
        else if (nodeId.startsWith("limb_count__")) origin = nodeId.slice("limb_count__".length);
        else if (nodeId.startsWith("seated_leg_tier__")) {
          const parts = nodeId.slice("seated_leg_tier__".length).split("__");
          const depth = Number(parts.pop()), base = parts.join("__");
          origin = depth <= 1 ? base : `seated_leg_tier__${base}__${depth - 1}`;
        }
        if (target && origin) onPrevious(origin, target, item);
      };
      if (nodeDef.side_contexts.length > 1) {
        const names = document.createElement("div");
        names.className = "side-template-images";
        names.textContent = context.images.length === 1 ? context.images[0] : `${context.images.length} images: ${context.images.slice(0, 3).join(", ")}${context.images.length > 3 ? `, +${context.images.length - 3} more` : ""}`;
        names.title = context.images.join(", ");
        item.appendChild(names);
      }
      panel.appendChild(item);
    }
    fragment.appendChild(panel);
  }
  if (nodeDef.shared_clause && !nodeDef.mixed_side_controls) {
    const sharedBox = document.createElement("div");
    sharedBox.className = "shared-clause-banner";
    const sharedTitle = document.createElement("div");
    sharedTitle.className = "side-template-heading";
    sharedTitle.textContent = "Shared across all options";
    const sharedBody = document.createElement("div");
    sharedBody.className = "shared-clause-text";
    sharedBody.textContent = nodeDef.shared_clause;
    sharedBox.append(sharedTitle, sharedBody);
    fragment.appendChild(sharedBox);
  }
  if (nodeDef.mixed_side_controls && !nodeDef.independent_distal && !nodeDef.simple_distal) {
    const warning = document.createElement("div");
    warning.textContent = nodeId.startsWith("seated_leg_tier__")
      ? "These images have different earlier leg selections. Select images with the same previous choice."
      : "These images need different side controls. Select images with the same previous choice and visibility.";
    fragment.appendChild(warning);
  }
  if (nodeDef.foot_lift_choices?.length) {
    const group = document.createElement("div");
    group.className = "foot-lift-group foot-lift-selector";
    const label = document.createElement("div");
    label.className = "foot-lift-heading";
    label.textContent = nodeId === "standing_generic_detail" ?
      "Optional leg / foot lift — choose independently of the leg detail" :
      "Optional lifted foot — choose before direction / toe support";
    group.appendChild(label);
    for (const option of nodeDef.foot_lift_choices) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "foot-lift-choice";
      b.dataset.lift = option.id;
      if (["left", "near", "upper"].includes(option.id)) b.dataset.sideGroup = "first";
      if (["right", "far", "lower"].includes(option.id)) b.dataset.sideGroup = "second";
      b.textContent = option.label;
      b.onclick = () => onFootLift(option.id);
      group.appendChild(b);
    }
    updateFootLiftButtons(group);
    fragment.appendChild(group);
  }
  if (nodeDef.lift_mechanics_controls?.length) {
    const group = document.createElement("div"); group.className = "foot-lift-group";
    const title = document.createElement("div"); title.className = "foot-lift-heading";
    title.textContent = "Optional lifted-leg details — choose before the lift below";
    group.appendChild(title);
    for (const control of nodeDef.lift_mechanics_controls) {
      const label = document.createElement("label"); label.textContent = control.label + " ";
      const select = document.createElement("select"); select.className = "lift-mechanics-select";
      select.dataset.key = control.key; select.setAttribute("aria-label", control.label);
      const mixed = document.createElement("option"); mixed.value = "__mixed__"; mixed.dataset.mixed = "true"; mixed.textContent = "Mixed selection"; mixed.hidden = true; select.appendChild(mixed);
      for (const choice of control.choices) {
        const option = document.createElement("option"); option.value = choice.id; option.textContent = choice.label; select.appendChild(option);
      }
      select.onchange = () => onLiftMechanics(control.key, select.value);
      label.appendChild(select); group.appendChild(label);
    }
    updateLiftMechanics(group); fragment.appendChild(group);
  }
  for (const modifier of (nodeDef.modifiers || [])) {
    if (editMode && modifier.id === "sitting_quarantined") continue;
    const b = document.createElement("button");
    b.type = "button";
    b.className = "bucket bucket-target modifier-bucket";
    b.dataset.optId = modifier.id;
    if (["head_tilted", "shoulder_rotated", "pelvis_side_sway", "standing_wall_braced", "knee_up_knees_visible", "pose_dance", "pose_locomotion", "sitting_quarantined", "sitting_crossed_under_thigh", "sitting_hip_sit_edge", "crouch_glute_shelf", "torso_bent_laterally", "torso_support_arm_bent"].includes(modifier.id)) b.setAttribute("role", "checkbox");
    b.append(document.createTextNode(""));
    const note = document.createElement("span");
    note.className = "modifier-note";
    b.appendChild(note);
    updateModifierButton(b, modifier);
    b.onclick = () => onOption(modifier.id);
    fragment.appendChild(b);
  }
  if (nodeDef.split_bend_controls) {
    const selected = ["unspecified", "unspecified"];
    const choices = [["unspecified", "Unspecified"], ["straight", "Straight"], ["slight", "Slightly bent"],
                     ["moderate", "Moderately bent"], ["sharp", "Sharply bent"]];
    if (editMode && editMode.optionId?.startsWith("split_bends__")) {
      const parts = editMode.optionId.split("__");
      if (parts.length === 3 && parts.slice(1).every(v => choices.some(c => c[0] === v))) {
        selected[0] = parts[1]; selected[1] = parts[2];
      }
    } else if (editMode && editMode.optionId?.startsWith("split_knee_")) {
      const old = {split_knee_straight: "straight", split_knee_slight: "slight", split_knee_moderate: "moderate", split_knee_sharp: "sharp"};
      selected[1] = old[editMode.optionId] || "unspecified";
    }
    const group = document.createElement("div"); group.className = "independent-distal split-bend-controls";
    const apply = document.createElement("button"); apply.type = "button";
    apply.className = "bucket bucket-target independent-apply"; apply.textContent = "Apply leg bends";
    apply.disabled = !!nodeDef.mixed_side_controls;
    if (nodeDef.mixed_side_controls) {
      const warning = document.createElement("div");
      warning.textContent = "Selected images have different knee visibility. Select images with matching visibility.";
      group.appendChild(warning);
    }
    function updateBends() {
      apply.dataset.optId = selected.every(v => v === "unspecified") ? "__silent_default__" : `split_bends__${selected[0]}__${selected[1]}`;
      group.querySelectorAll(".split-bend-choice").forEach(b => b.setAttribute("aria-pressed", String(selected[Number(b.dataset.row)] === b.dataset.value)));
    }
    ["Raised (upper) leg", "Supporting (lower) leg"].forEach((label, i) => {
      const row = document.createElement("div"); row.className = "independent-row";
      const heading = document.createElement("div"); heading.className = "independent-heading";
      heading.textContent = label + (nodeDef.split_bend_controls.visible[i] ? "" : " — knee not visible"); row.appendChild(heading);
      for (const [value, text] of choices) {
        const button = document.createElement("button"); button.type = "button";
        button.className = "independent-choice split-bend-choice"; button.dataset.row = String(i); button.dataset.value = value;
        button.disabled = !!nodeDef.mixed_side_controls || !nodeDef.split_bend_controls.visible[i]; button.textContent = text;
        button.onclick = () => { selected[i] = value; updateBends(); }; row.appendChild(button);
      }
      group.appendChild(row);
    });
    apply.onclick = () => onOption(apply.dataset.optId);
    group.appendChild(apply); updateBends(); fragment.appendChild(group);
  }
  if (nodeDef.independent_distal || nodeDef.simple_distal) {
    const spec = nodeDef.independent_distal || nodeDef.simple_distal;
    const activeRow = nodeDef.simple_distal?.active_row;
    const selected = ["unspecified", "unspecified"];
    if (editMode && nodeDef.independent_distal && editMode.optionId?.startsWith("distal_independent_side__")) {
      const parts = editMode.optionId.split("__");
      if (parts.length === 3 && ["unspecified", ...spec.anchors].includes(parts[1]) && ["unspecified", ...spec.anchors].includes(parts[2])) {
        selected[0] = parts[1]; selected[1] = parts[2];
      }
    } else if (editMode && activeRow !== undefined && editMode.optionId?.startsWith("leg_anchor_")) {
      const side = editMode.optionId.slice("leg_anchor_".length);
      if (spec.anchors.includes(side)) selected[activeRow] = side;
    }
    const group = document.createElement("div");
    group.className = "independent-distal";
    const apply = document.createElement("button");
    apply.type = "button";
    apply.className = "bucket bucket-target independent-apply";
    apply.textContent = "Apply side choices";
    apply.disabled = !!nodeDef.mixed_side_controls;
    if (nodeDef.mixed_side_controls) {
      const warning = document.createElement("div");
      warning.textContent = "These images need different side controls. Select images with the same previous choice and visibility.";
      group.appendChild(warning);
    }
    function update() {
      const chosen = selected[activeRow];
      const id = nodeDef.independent_distal ? `distal_independent_side__${selected[0]}__${selected[1]}` :
        chosen === "unspecified" ? "__silent_default__" : `leg_anchor_${chosen}`;
      apply.dataset.optId = id;
      group.querySelectorAll(".independent-choice").forEach(b => b.setAttribute("aria-pressed", String(selected[Number(b.dataset.row)] === b.dataset.side)));
    }
    spec.clauses.forEach((clause, i) => {
      const row = document.createElement("div");
      row.className = "independent-row";
      const heading = document.createElement("div");
      heading.className = "independent-heading";
      heading.textContent = `${i + 1}. ${clause}`;
      row.appendChild(heading);
      for (const side of ["unspecified", ...spec.anchors]) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "independent-choice";
        b.dataset.row = String(i);
        b.dataset.side = side;
        if (side !== "unspecified") b.dataset.sideGroup = side === spec.anchors[0] ? "first" : "second";
        b.disabled = !!nodeDef.mixed_side_controls || (activeRow !== undefined && i !== activeRow) || (spec.disabled_sides?.[i] || []).includes(side);
        b.textContent = side === "unspecified" ? "🔇 Silent default" : side[0].toUpperCase() + side.slice(1) + " " + (i === 1 ? "foot" : spec.part);
        b.onclick = () => { selected[i] = side; update(); };
        row.appendChild(b);
      }
      group.appendChild(row);
    });
    apply.onclick = () => onOption(apply.dataset.optId);
    group.appendChild(apply);
    update();
    fragment.appendChild(group);
  }
  if (nodeDef.custom_support_plates) {
    const spec = nodeDef.custom_support_plates;
    const isObject = spec.scope === "object";
    const manager = document.createElement("div");
    manager.className = "grab-plate support-plate-manager";
    manager.dataset.supportScope = spec.scope;
    manager.setAttribute("role", "group");
    manager.setAttribute("aria-label", isObject ? "Saved object support plates" : "Saved arm support plates");
    const heading = document.createElement("div");
    heading.className = "grab-plate-heading";
    heading.textContent = isObject ? "Saved object support plates" : "Saved arm support plates";
    manager.appendChild(heading);
    const note = document.createElement("div");
    note.className = "grab-plate-note";
    note.textContent = "Shared across all folders. Saved plates appear as buttons below; deleting a plate never alters already-saved captions.";
    manager.appendChild(note);
    if (Array.isArray(spec.plates) && spec.plates.length) {
      const listWrap = document.createElement("div");
      listWrap.className = "grab-plate-actions support-plate-saved-list";
      listWrap.style.flexWrap = "wrap";
      listWrap.style.marginBottom = "6px";
      for (const savedPlate of spec.plates) {
        const chip = document.createElement("div");
        chip.style.display = "inline-flex";
        chip.style.alignItems = "center";
        chip.style.gap = "4px";
        chip.style.padding = "3px 6px";
        chip.style.border = "1px solid #64748b";
        chip.style.borderRadius = "4px";
        chip.style.background = "#141923";
        chip.style.fontSize = "11.5px";
        const text = document.createElement("span");
        text.textContent = `${savedPlate.label} (${savedPlate.phrase})`;
        const del = document.createElement("button");
        del.type = "button";
        del.className = "grab-plate-config delete-support-plate-btn";
        del.dataset.deleteSupportPlate = savedPlate.id;
        del.style.padding = "2px 6px";
        del.textContent = "Delete";
        del.setAttribute("aria-label", `Delete saved plate ${savedPlate.label}`);
        del.onclick = async () => {
          del.disabled = true;
          try {
            await api("/api/support_plates", {operation: "delete", scope: spec.scope, id: savedPlate.id});
            renderedBucketSignature = null;
            await onRefresh();
          } catch (_) {
            del.disabled = false;
          }
        };
        chip.append(text, del);
        listWrap.appendChild(chip);
      }
      manager.appendChild(listWrap);
    }
    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "grab-plate-config add-support-plate-toggle";
    toggleBtn.textContent = "+ Add persistent plate";
    const form = document.createElement("form");
    form.className = "support-plate-form";
    form.hidden = true;
    const phraseInput = document.createElement("input");
    phraseInput.className = "grab-plate-input support-plate-phrase-input";
    phraseInput.type = "text";
    phraseInput.maxLength = 200;
    phraseInput.required = true;
    phraseInput.placeholder = isObject
      ? "Object phrase (e.g. a kitchen island, the windowsill)"
      : "Target phrase (e.g. on a windowsill, against a balustrade)";
    phraseInput.setAttribute("aria-label", isObject ? "Persistent object phrase" : "Persistent arm support target");
    const labelInput = document.createElement("input");
    labelInput.className = "grab-plate-input support-plate-label-input";
    labelInput.type = "text";
    labelInput.maxLength = 80;
    labelInput.placeholder = "Optional short plate label (auto-filled if blank)";
    labelInput.setAttribute("aria-label", "Optional plate label");
    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "grab-plate-config save-support-plate-btn";
    saveBtn.textContent = "Save persistent plate";
    form.append(phraseInput, labelInput, saveBtn);
    toggleBtn.onclick = () => {
      form.hidden = !form.hidden;
      if (!form.hidden) phraseInput.focus();
    };
    form.onsubmit = async e => {
      e.preventDefault();
      saveBtn.disabled = true;
      try {
        await api("/api/support_plates", {
          operation: "save",
          scope: spec.scope,
          phrase: phraseInput.value,
          label: labelInput.value,
        });
        renderedBucketSignature = null;
        await onRefresh();
      } catch (_) {
        saveBtn.disabled = false;
      }
    };
    manager.append(toggleBtn, form);
    fragment.appendChild(manager);
  }
  if (nodeDef.custom_grab_plate) {
    const spec = nodeDef.custom_grab_plate;
    const plate = document.createElement("div");
    plate.className = "grab-plate";
    plate.setAttribute("role", "group");
    plate.setAttribute("aria-label", spec.target ? `Custom grabbing — ${spec.target}` : "Unspecified grabbing plate");
    const heading = document.createElement("div"); heading.className = "grab-plate-heading";
    heading.textContent = spec.target ? `Grabbing ${spec.target}` : "Unspecified grabbing plate";
    plate.appendChild(heading);
    const note = document.createElement("div"); note.className = "grab-plate-note";
    note.textContent = spec.target ? "Shared across folders. Renaming affects future selections, not saved captions." :
      "Name the target once for all folders (for example: the hair).";
    plate.appendChild(note);
    if (editMode && ["custom_grab_one_hand", "custom_grab_both_hands"].includes(editMode.optionId)
        && !spec.options.some(option => option.id === editMode.optionId && option.label === editMode.optionLabel)) {
      const previous = document.createElement("div"); previous.className = "grab-plate-note";
      previous.textContent = `Saved selection: ${editMode.optionLabel}. Choose a new option only if you want to change it.`;
      plate.appendChild(previous);
    }
    const form = document.createElement("form");
    form.hidden = !!spec.target;
    const input = document.createElement("input"); input.className = "grab-plate-input";
    input.type = "text"; input.maxLength = 200; input.placeholder = "What is being grabbed? e.g. the hair";
    input.setAttribute("aria-label", "Grabbing target"); input.value = spec.target || "";
    const save = document.createElement("button"); save.type = "submit"; save.className = "grab-plate-config";
    save.textContent = "Save plate name";
    form.append(input, save);
    form.onsubmit = async e => {
      e.preventDefault(); save.disabled = true;
      try {
        await api("/api/grab_plate", {target: input.value});
        renderedBucketSignature = null;
        await onRefresh();
      } catch (_) { save.disabled = false; }
    };
    if (spec.target) {
      const rename = document.createElement("button"); rename.type = "button"; rename.className = "grab-plate-config";
      rename.textContent = "Rename plate";
      rename.onclick = () => { form.hidden = false; rename.hidden = true; input.focus(); };
      plate.appendChild(rename);
    }
    plate.appendChild(form);
    const actions = document.createElement("div"); actions.className = "grab-plate-actions";
    const option = spec.count_option;
    const button = document.createElement("button"); button.type = "button";
    button.className = "bucket bucket-target"; button.textContent = "Hand / hands grabbing";
    button.disabled = !option;
    if (option) {
      button.dataset.optId = option.id; button.title = option.label;
      button.setAttribute("aria-label", option.label);
      if (editMode && option.id === editMode.optionId && option.label === editMode.optionLabel) button.classList.add("current-choice");
      button.onclick = () => onOption(option.id);
    }
    actions.appendChild(button);
    plate.appendChild(actions); fragment.appendChild(plate);
  }
  if (typeof nodeDef.cropped_wording === "boolean") {
    const row = document.createElement("label");
    row.className = "framing-wording-toggle";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.id = "framing-cropped-wording";
    box.checked = nodeDef.cropped_wording;
    box.onchange = async () => {
      box.disabled = true;
      try {
        await api("/api/framing_wording", {cropped: box.checked});
        renderedBucketSignature = null;
        await onRefresh();
      } catch (_) {
        box.checked = !box.checked;
        box.disabled = false;
      }
    };
    row.append(box, document.createTextNode('Caption "-up" framings as "cropped"'));
    fragment.prepend(row);
  }
  if (nodeDef.archetype_order_state) {
    const orderState = nodeDef.archetype_order_state;
    const bar = document.createElement("div");
    bar.className = "archetype-order-bar";
    const status = document.createElement("span");
    status.className = "archetype-order-status";
    status.textContent = orderState.node_has_counts
      ? `Ordered by frequency (${orderState.total_selections} saved)`
      : "Ordered by frequency (default order)";
    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "grab-plate-config reset-archetype-order-btn";
    resetBtn.textContent = "Reset order";
    resetBtn.disabled = !orderState.node_has_counts;
    resetBtn.onclick = async () => {
      resetBtn.disabled = true;
      try {
        await api("/api/reset_archetype_order", {node_id: nodeId});
        renderedBucketSignature = null;
        await onRefresh();
      } catch (_) {
        resetBtn.disabled = !orderState.node_has_counts;
      }
    };
    bar.append(status, resetBtn);
    fragment.appendChild(bar);
  }
  function setPlateLabel(button, opt) {
    button.dataset.fullLabel = opt.label || "";
    if (!opt.display_label) {
      button.textContent = opt.label;
      if (opt.hover_detail) {
        attachPlateHover(button, opt.hover_detail, "pose-plate-detail-" + opt.id, opt.label);
      }
      return;
    }
    button.classList.add("pose-archetype-plate");
    button.setAttribute("aria-label", opt.display_label);
    const name = document.createElement("span"); name.className = "pose-archetype-name";
    name.textContent = opt.display_label;
    button.appendChild(name);
    if (opt.usage_count > 0) {
      button.classList.add("has-usage-count");
      button.dataset.usageCount = String(opt.usage_count);
      const count = document.createElement("span");
      count.className = "pose-archetype-count";
      count.setAttribute("aria-hidden", "true");
      count.textContent = `×${opt.usage_count}`;
      button.appendChild(count);
    }
    const full = opt.hover_detail || opt.label;
    if (full) {
      attachPlateHover(button, full, "pose-plate-detail-" + opt.id, opt.display_label);
    }
  }
  for (const opt of (nodeDef.simple_distal ? [] : (nodeDef.ui_buckets || nodeDef.buckets || nodeDef.options || []))) {
    if (opt.leg_split) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "bucket bucket-target pose-category";
      b.dataset.optId = opt.id;
      if (opt.pose_class) b.dataset.poseClass = opt.pose_class;
      if (opt.direction_class) b.dataset.directionClass = opt.direction_class;
      if (opt.brace_class) b.dataset.braceClass = opt.brace_class;
      if (opt.color_slot !== undefined) { b.dataset.colorSlot = String(opt.color_slot); b.dataset.colorFamily = opt.color_family; }
      setPlateLabel(b, opt);
      if (editMode && opt.id === editMode.optionId) b.classList.add("current-choice");
      b.onclick = () => onOption(opt.id);
      configureSidewaysPairDrop(b, opt);
      fragment.appendChild(b);
    } else {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "bucket bucket-target";
      if (opt.leg_side) b.classList.add(`leg-${opt.leg_side}`);
      if (opt.pose_class) b.dataset.poseClass = opt.pose_class;
      if (opt.direction_class) b.dataset.directionClass = opt.direction_class;
      if (opt.brace_class) b.dataset.braceClass = opt.brace_class;
      if (opt.color_slot !== undefined) { b.dataset.colorSlot = String(opt.color_slot); b.dataset.colorFamily = opt.color_family; }
      setPlateLabel(b, opt);
      if (opt.description && !opt.display_label) {
        const detail = document.createElement("span"); detail.className = "subject-option-detail";
        detail.textContent = opt.description; b.appendChild(detail);
      }
      b.disabled = !!nodeDef.mixed_side_controls;
      b.dataset.optId = opt.id;
      if (editMode && opt.id === editMode.optionId) b.classList.add("current-choice");
      b.onclick = () => onOption(opt.id);
      configureSidewaysPairDrop(b, opt);
      fragment.appendChild(b);
    }
  }
  return fragment;
}

// The inline editor is deliberately bound to exactly one selected image.
let inlineCatalog = null, inlineGeneration = 0, inlineOpen = null, inlineImage = null, inlineBrowseTab = null, inlineBusy = false, inlineTimer = null;
function inlineTokens(text) {
  const synonyms = {knees:'knee', thighs:'thigh', legs:'leg', feet:'foot', toes:'toe', shoulders:'shoulder', hips:'hip',
    hidden:'visible', invisible:'visible', visibility:'visible', cropped:'crop', cropping:'crop', forward:'forward', forwards:'forward'};
  return (text.toLowerCase().match(/[a-z0-9]+/g) || []).filter(t => !['not','no','the','a','is','are','of','with'].includes(t)).map(t=>synonyms[t] || t);
}
function inlineScore(query, text) {
  const terms = inlineTokens(query), haystack = inlineTokens(text).join(' ');
  if (!terms.length) return 0;
  let score = 0;
  for (const term of terms) {
    const words = haystack.split(' ');
    if (words.some(w=>w === term)) score += 4;
    else if (words.some(w=>w.startsWith(term))) score += 2;
    else return 0;
  }
  return score;
}
function inlineSelected(image) { return state.selected.size === 1 && state.selected.has(image) && !!state.items[image]; }
function inlineElement(tag, text, cls) { const el=document.createElement(tag); if(text) el.textContent=text; if(cls) el.className=cls; return el; }
async function updateInlineSearch() {
  const gen=++inlineGeneration, input=document.getElementById('inline-query'), hint=document.getElementById('inline-search-hint'), results=document.getElementById('inline-search-results');
  if (!input) return;
  const image=state.selected.size === 1 ? Array.from(state.selected)[0] : null;
  if (inlineImage !== image) { inlineImage=image; inlineCatalog=null; inlineOpen=null; input.value=''; }
  input.disabled=!image;
  if (!image) { hint.textContent='Select exactly one image.'; results.replaceChildren(); return; }
  const query=input.value.trim();
  const workflow=state.tab==='pose-actions' ? 'pose' : state.tab;
  if(inlineBrowseTab!==workflow){inlineBrowseTab=workflow;if(inlineOpen?.type==='browse')inlineOpen=null;}
  if(!query && !['camera','pose','production'].includes(workflow)) {
    hint.textContent=`Search choices for ${image}; switch to Camera, Pose or Photo & Shoot to browse previous tiers.`;
    results.replaceChildren();return;
  }
  hint.textContent=query ? 'Searching this image’s choices…' : 'Loading previous tier…';
  let catalog=inlineCatalog;
  if (!catalog || catalog.image!==image) {
    try { catalog=await api('/api/inline_catalog',{image}); } catch (_) { if(gen===inlineGeneration) hint.textContent='Unable to search this image.'; return; }
    if(gen!==inlineGeneration || !inlineSelected(image)) return;
    inlineCatalog=catalog;
  }
  if (gen!==inlineGeneration || !inlineSelected(image)) return;
  if(!query){
    const entries=catalog.items.filter(item=>item.tab===workflow && !item.pending);
    const chosen=(inlineOpen?.type==='browse' && inlineOpen.tab===workflow ? entries.find(item=>item.node_id===inlineOpen.key) : null) || entries.at(-1);
    hint.textContent=catalog.review_pending.length ? 'Review in progress: the parent of a side/count step can be changed here; otherwise complete the review or undo.' :
      `Previous tier for ${image}. Choose a plate to change it; search is optional.`;
    if(!chosen){results.replaceChildren(inlineElement('p','No previous tier on this image’s current workflow yet.','inline-search-hint'));return;}
    const container=inlineElement('div','','inline-previous-tier');container.dataset.inlinePreviousTier=chosen.node_id;
    container.appendChild(inlineElement('strong','Previous tier — choose a replacement'));
    const pos=entries.indexOf(chosen);
    if(pos<entries.length-1){
      const next=inlineElement('button','Show more recent tier','inline-result');next.type='button';
      next.onclick=()=>{inlineOpen={type:'browse',tab:workflow,key:entries[pos+1].node_id};updateInlineSearch();};container.appendChild(next);
    }
    results.replaceChildren(container);
    await renderInlineNode(container,chosen,image,gen,catalog.review_pending.length>0);
    return;
  }
  const slash=query.startsWith('/'), q=slash ? query.slice(1).trim() : query;
  if (!q) { hint.textContent='Type a branch name after /.'; results.replaceChildren(); return; }
  if (catalog.review_pending.length) hint.textContent='Finish the highlighted review or undo before editing another choice.';
  else hint.textContent=slash ? 'Select a matching branch.' : 'Select a matching choice.';
  const fragment=document.createDocumentFragment();
  if (slash) {
    const branches=new Map();
    for (const item of catalog.items) {
      const score=inlineScore(q,item.branch+' '+item.aliases);
      if(score) { const row=branches.get(item.branch)||{score:0,items:[]}; row.score=Math.max(score,row.score); row.items.push(item); branches.set(item.branch,row); }
    }
    const rows=[...branches.entries()].sort((a,b)=>b[1].score-a[1].score || a[0].localeCompare(b[0]));
    for(const [name, branch] of rows) {
      const button=inlineElement('button',`${name} (${branch.items.length})`,'inline-result');button.type='button';button.dataset.inlineBranch=name;
      button.onclick=()=>{inlineOpen={type:'branch',key:name};updateInlineSearch();};fragment.appendChild(button);
    }
    if (!rows.length) fragment.appendChild(inlineElement('p','No matching branch on this image’s path.','inline-search-hint'));
    if (inlineOpen?.type==='branch' && branches.has(inlineOpen.key)) {
      fragment.appendChild(inlineElement('strong',inlineOpen.key));
      const host=inlineElement('div','','inline-branch-controls');fragment.appendChild(host);
      results.replaceChildren(fragment);
      for(const item of branches.get(inlineOpen.key).items) {
        if(gen!==inlineGeneration) return;
        await renderInlineNode(host,item,image,gen,catalog.review_pending.length>0);
      }
      return;
    }
  } else {
    const rows=catalog.items.map(item=>{const direct=inlineScore(q,item.title+' '+item.terms), title=inlineScore(q,item.title), modifier=inlineScore(q,item.modifiers||'');
      return {item,score:Math.max(direct,inlineScore(q,item.title+' '+item.aliases))+(title?12:0)+(modifier?24:0)};
    }).filter(x=>x.score).sort((a,b)=>b.score-a.score);
    for(const {item} of rows) {
      const button=inlineElement('button',`${item.title}${item.label ? ' — '+item.label : item.pending ? ' — current step' : ''}`,'inline-result');
      button.type='button';button.dataset.inlineNode=item.node_id;button.dataset.inlineTab=item.tab;
      button.onclick=()=>{inlineOpen={type:'node',key:item.tab+':'+item.node_id};updateInlineSearch();};fragment.appendChild(button);
    }
    if(!rows.length) fragment.appendChild(inlineElement('p','No matching choice on this image’s path.','inline-search-hint'));
    const picked=rows.find(({item})=>inlineOpen?.type==='node' && inlineOpen.key===item.tab+':'+item.node_id);
    if(picked){
      const host=inlineElement('div','','inline-node-controls');fragment.appendChild(host);results.replaceChildren(fragment);
      const previous=catalog.items.find(x=>x.tab===picked.item.tab && x.node_id===picked.item.previous_node_id);
      let jump=null;
      if(previous){
        jump=inlineElement('button','Jump to previous tier','inline-result');jump.type='button';jump.disabled=true;
        jump.onclick=()=>{const tier=host.querySelector('.inline-previous-tier');tier?.scrollIntoView({block:'start'});tier?.querySelector('strong')?.focus({preventScroll:true});};
        host.appendChild(jump);
      }
      const current=inlineElement('div','','inline-current-tier');current.appendChild(inlineElement('strong','Selected tier'));host.appendChild(current);
      await renderInlineNode(current,picked.item,image,gen,catalog.review_pending.length>0);
      if(gen!==inlineGeneration || !inlineSelected(image)) return;
      if(previous){
        const earlier=inlineElement('div','','inline-previous-tier');earlier.dataset.inlinePreviousTier=previous.node_id;
        const heading=inlineElement('strong','Previous tier — all available choices');heading.tabIndex=-1;earlier.appendChild(heading);host.appendChild(earlier);
        await renderInlineNode(earlier,previous,image,gen,catalog.review_pending.length>0);
        if(gen===inlineGeneration && inlineSelected(image))jump.disabled=false;
      }
      return;
    }
  }
  results.replaceChildren(fragment);
}
async function inlineRequest(item,image,endpoint,body) {
  if (!inlineSelected(image) || inlineBusy) return;
  inlineBusy=true;
  try {
    const data=await api(endpoint,body);
    // Keep the current page unless this image actually moved to another step.
    if (inlineSelected(image) && ['pose','camera','production'].includes(state.tab)) {
      const next=data.items[image]?.[state.tab+'_node_id'];
      if (state.items[image]?.[state.tab+'_node_id'] === state.activeNode && next && next !== state.activeNode) {
        state.activeNode=next; state.activeFilter='ALL';
      }
    }
    syncState(data);
  } catch (_) { /* api displays the error; never mutate the selection on failure. */ }
  finally { inlineBusy=false; }
}
async function renderInlineNode(host,item,image,gen,blocked) {
  let node;
  try { node=await api('/api/node_options',{tab:item.tab,node_id:item.node_id,sample_image:image,images:[image],editing:!item.pending}); }
  catch (_) { if(gen===inlineGeneration) host.appendChild(inlineElement('p','This choice is no longer available.','inline-search-hint')); return; }
  if(gen!==inlineGeneration || !inlineSelected(image)) return;
  const section=inlineElement('section','','inline-node');section.dataset.inlineEditor=item.node_id;section.dataset.inlineTab=item.tab;
  section.appendChild(inlineElement('h4',node.title||item.title));
  const earlier=inlineCatalog?.items.find(x=>x.tab===item.tab && x.node_id===item.previous_node_id);
  if(earlier){
    const back=inlineElement('button','Show earlier tier','inline-result');back.type='button';back.dataset.inlineEarlier=earlier.node_id;
    back.onclick=()=>{
      if(!inlineSelected(image))return;
      const input=document.getElementById('inline-query');
      if(!input.value.trim()) inlineOpen={type:'browse',tab:earlier.tab,key:earlier.node_id};
      else {inlineOpen={type:'node',key:earlier.tab+':'+earlier.node_id};input.value=earlier.title;}
      updateInlineSearch();
    };
    section.appendChild(back);
  }
  if(item.inferred) section.appendChild(inlineElement('p','Previous choice inferred from saved state; verify it before changing.','inline-search-hint'));
  if(item.pending) section.appendChild(inlineElement('p','Current pending step. Choosing an option advances this image.','inline-search-hint'));
  else if(item.label) section.appendChild(inlineElement('p','Current: '+item.label,'inline-search-hint'));
  const inlinePrompt = node.display_prompt ?? node.prompt;
  if(inlinePrompt) section.appendChild(inlineElement('p',inlinePrompt,'inline-search-hint'));
  host.appendChild(section);
  const editContext=item.pending ? null : {image,tab:item.tab,nodeId:item.node_id,optionId:item.option_id,optionLabel:item.label};
  const itemBlocked=blocked && !item.pending;
  const stagedPending=state.items[image]?.[item.tab+'_node_id'] || '';
  const stagedParent=inlineCatalog?.items.find(x=>x.tab===item.tab && x.node_id===stagedPending)?.previous_node_id;
  const stagedOrigin=stagedPending.startsWith('leg_side__') ? stagedPending.slice('leg_side__'.length) :
    stagedPending.startsWith('limb_count__') ? stagedPending.slice('limb_count__'.length) :
    stagedPending.startsWith('support_surface_group__') ? (stagedParent || ('support_surface__' + stagedPending.slice('support_surface_group__'.length))) :
    stagedPending.startsWith('support_surface_detail__') ? (stagedParent || ('support_surface__' + stagedPending.slice('support_surface_detail__'.length))) : '';
  const stagedEdit=itemBlocked && ((stagedPending.startsWith('seated_leg_tier__') && item.node_id===stagedParent) ||
    (!stagedPending.startsWith('seated_leg_tier__') && (stagedOrigin===item.node_id || (stagedOrigin && item.node_id===stagedParent && item.node_id.startsWith('seated_leg_tier__'))))) &&
    item.tab===(state.tab==='pose-actions'?'pose':state.tab);
  const values=()=>state.items[image]?.state || {};
  const checkIds=['head_tilted','shoulder_rotated','pelvis_side_sway','standing_wall_braced','knee_up_knees_visible','pose_dance','pose_locomotion','sitting_quarantined','sitting_crossed_under_thigh','sitting_hip_sit_edge','crouch_glute_shelf','torso_bent_laterally','torso_support_arm_bent'];
  function modifierButton(button,modifier) {
    if(!item.pending && modifier.id==='sitting_quarantined'){button.hidden=true;button.disabled=true;return;}
    if(modifier.id==='sitting_crossed_under_thigh' && item.node_id==='sitting_crossed_recline' && values().sitting_crossed_module==='under-thigh cross'){
      button.setAttribute('aria-checked','true');button.disabled=true;
      button.firstChild.textContent=modifier.label;
      button.querySelector('.modifier-note').textContent='Already active via Under-thigh cross module.';
      return;
    }
    const enabled=modifier.id==='knee_up_knees_visible' ? values()[modifier.id]!==false : !!values()[modifier.id];
    button.setAttribute(checkIds.includes(modifier.id)?'aria-checked':'aria-pressed',String(enabled));
    button.disabled=itemBlocked;
    button.firstChild.textContent=modifier.label;
    button.title=button.querySelector('.modifier-note').textContent=modifier.description||'';
  }
  function footButtons(container){for(const b of container.querySelectorAll('.foot-lift-choice')){b.setAttribute('aria-pressed',String((values().standing_lifted_foot||'none')===b.dataset.lift));b.disabled=itemBlocked;}}
  function liftSelects(container){for(const select of container.querySelectorAll('.lift-mechanics-select')){select.value=values()[select.dataset.key]||'';select.disabled=itemBlocked;}}
  async function choose(optionId, _group=null, _remove=false, surfaceText=null) {
    if(!inlineSelected(image)) return;
    const mod=(node.modifiers||[]).find(m=>m.id===optionId);
    if(itemBlocked){
      if(stagedEdit && !mod && surfaceText===null)
        return inlineRequest(item,image,'/api/replace_staged_previous',{folder:state.folder,image,tab:item.tab,node_id:item.node_id,option_id:optionId});
      return;
    }
    if(mod){
      const endpoints={head_tilted:'/api/head_tilt',shoulder_rotated:'/api/shoulder_rotation',standing_wall_braced:'/api/standing_wall_braced',sitting_crossed_under_thigh:'/api/sitting_crossed_under_thigh',sitting_hip_sit_edge:'/api/sitting_hip_sit_edge',crouch_glute_shelf:'/api/crouch_glute_shelf',torso_bent_laterally:'/api/torso_bent_laterally',torso_support_arm_bent:'/api/torso_support_arm_bent',knee_up_knees_visible:'/api/knee_up_knees_visible',pose_dance:'/api/pose_motion',pose_locomotion:'/api/pose_motion',pelvis_side_sway:'/api/pelvis_side_sway',sitting_quarantined:'/api/sitting_quarantine'};
      const endpoint=endpoints[optionId];if(!endpoint) return;
      const enabled=optionId==='knee_up_knees_visible' ? values()[optionId]===false : !values()[optionId];
      return inlineRequest(item,image,endpoint,{images:[image],enabled,editing:!item.pending,key:optionId,node_id:item.node_id});
    }
    if(optionId==='custom_surface' && surfaceText===null){
      let form=section.querySelector('.inline-surface-form');if(form){form.querySelector('input').focus();return;}
      const promptText=item.node_id==='torso_support_arm_target'
        ? 'Enter target phrase (e.g. on a windowsill, against a pillar, or a balustrade):'
        : item.node_id==='torso_support_object'
        ? 'Enter supporting object (begin with a, an, or the — e.g. a kitchen island):'
        : 'What is the object? Begin with a or an.';
      const placeholderText=item.node_id==='torso_support_arm_target'
        ? 'on a windowsill'
        : item.node_id==='torso_support_object'
        ? 'a kitchen island'
        : 'a reclining chair';
      form=inlineElement('form','','inline-surface-form');const label=inlineElement('label',promptText);
      const input=inlineElement('input');input.placeholder=placeholderText;input.maxLength=200;input.required=true;input.setAttribute('aria-label','Support object');
      const submit=inlineElement('button','Use object');submit.type='submit';form.append(label,input,submit);section.appendChild(form);
      form.onsubmit=e=>{e.preventDefault();choose(optionId,null,false,input.value);};input.focus();return;
    }
    const endpoint=item.pending?'/api/apply':'/api/edit_choice';
    const body=item.pending?{images:[image],tab:item.tab,node_id:item.node_id,option_id:optionId,surface_text:surfaceText}:
      {image,tab:item.tab,node_id:item.node_id,option_id:optionId,surface_text:surfaceText};
    return inlineRequest(item,image,endpoint,body);
  }
  if(item.node_id==='pose_action') {
    if(itemBlocked) {section.appendChild(inlineElement('p','Complete the current review first.','inline-search-hint'));return;}
    const actionHost=inlineElement('div');section.appendChild(actionHost);
    renderPoseActionBuckets(actionHost,node,item.node_id,{image,tab:'pose',nodeId:item.node_id});
    const selected=state.items[image]?.pose_actions || [];
    for (const action of selected) {
      const plate=actionHost.querySelector(`[data-opt-id="pose-action-tag-${CSS.escape(action.id)}"]`);
      if(plate) plate.classList.add('current-choice');
      const remove=inlineElement('button',`Remove ${action.label || action.id}`,'inline-result');remove.type='button';
      remove.onclick=()=>{if(inlineSelected(image)) setPoseActionTags([image],action.id,'remove');};actionHost.appendChild(remove);
    }
    return;
  }
  const controls=buildChoiceControls({nodeDef:node,nodeId:item.node_id,tab:item.tab,editMode:editContext,
    updateModifierButton:modifierButton,updateFootLiftButtons:footButtons,updateLiftMechanics:liftSelects,onOption:choose,
    onFootLift:value=>inlineRequest(item,image,'/api/standing_foot_lift',{images:[image],value,editing:!item.pending,node_id:item.node_id}),
    onLiftMechanics:(key,value)=>inlineRequest(item,image,'/api/standing_lift_mechanics',{images:[image],key,value,editing:!item.pending,node_id:item.node_id}),
    onRefresh:async()=>{inlineCatalog=null;await updateInlineSearch();},
    onPrevious:async(origin)=>{const found=inlineCatalog?.items.find(x=>x.tab===item.tab && x.node_id===origin);if(found){
      const input=document.getElementById('inline-query');
      if(!input.value.trim())inlineOpen={type:'browse',tab:found.tab,key:found.node_id};
      else {inlineOpen={type:'node',key:found.tab+':'+found.node_id};input.value=found.title;}
      updateInlineSearch();}}
  });
  section.appendChild(controls);
  const query=document.getElementById('inline-query').value.trim();
  if (!query.startsWith('/')) {
    for (const button of section.querySelectorAll('[data-opt-id]'))
      if (inlineScore(query, button.textContent + ' ' + (button.dataset.fullLabel || ''))) button.classList.add('inline-match');
  }
  if(itemBlocked) {
    const available=new Set([...(node.options||[]),...(node.ui_buckets||[]),...(node.buckets||[])].map(o=>o.id));
    const modifiers=new Set((node.modifiers||[]).map(m=>m.id));
    section.querySelectorAll('button,select,input').forEach(el=>{
      if(el.dataset.inlineEarlier)return;
      if(stagedEdit && el.tagName==='BUTTON' && el.dataset.optId && available.has(el.dataset.optId) && !modifiers.has(el.dataset.optId))return;
      el.disabled=true;
    });
  }
}
document.getElementById('inline-query').addEventListener('input',()=>{
  inlineOpen=null; inlineGeneration++; clearTimeout(inlineTimer);
  inlineTimer=setTimeout(updateInlineSearch,180);
});

function renderSecondaryPanel() {
  const enabled = hasSecondaryPanel();
  const picker = document.getElementById('secondary-picker');
  const select = document.getElementById('secondary-view');
  const modePicker = document.getElementById('caption-mode-picker');
  const modeSelect = document.getElementById('caption-mode');
  const panel = document.getElementById('secondary-panel');
  picker.hidden = !enabled;
  modePicker.hidden = state.tab !== 'pose-actions' || secondaryView !== 'preview';
  modeSelect.value = captionPanelMode;
  const desired = [['preview', 'Caption preview'], ...state.appearanceSchema.tabs.map(tab => ['beauty:' + tab.id, 'Beauty — ' + tab.title]), ['race', 'Race & Skin']];
  const signature = JSON.stringify(desired);
  if (select.dataset.options !== signature) {
    select.replaceChildren(...desired.map(([value, title]) => {const option = document.createElement('option'); option.value=value; option.textContent=title; return option;}));
    select.dataset.options = signature;
  }
  if (!desired.some(([value]) => value === secondaryView)) secondaryView = 'preview';
  select.value = secondaryView;
  const show = enabled && secondaryView !== 'preview';
  const showSuggestions = state.tab === 'pose-actions' && secondaryView === 'preview' && captionPanelMode === 'suggestions';
  document.getElementById('inspector-title').textContent = show ? 'Reference plates' : showSuggestions ? 'Suggestions' : 'Compiled Caption Preview';
  panel.hidden = !show;
  document.getElementById('inline-search').hidden = show || showSuggestions;
  document.getElementById('inspector-body').hidden = show || showSuggestions;
  document.getElementById('workflow-suggestions').hidden = show ||
    (state.tab === 'pose-actions' ? !showSuggestions : !poseSuggestionKey);
  if (!show) return false;
  const title = document.getElementById('secondary-title'), prompt = document.getElementById('secondary-prompt');
  const list = document.getElementById('secondary-list');
  const scroll = list.scrollTop;
  let groups, panelTab, groupRace = false;
  if (secondaryView === 'race') {
    panelTab = 'race'; groupRace = state.tab === 'group';
    const raceGroup = {id:'race', title:'Race / Phenotype', options:state.appearanceSchema.races};
    groups = [raceGroup, ...state.appearanceSchema.race_skin_groups.map(id => state.appearanceSchema.groups.find(g => g.id === id)).filter(Boolean)];
    // A common selected race can safely narrow the shown skin choices; mixed
    // selections retain the full list and are validated atomically by the API.
    const selectedRaces = [...new Set(Array.from(state.selected).map(img => state.items[img]?.state?.subject_race || ''))];
    if (!groupRace && selectedRaces.length === 1 && selectedRaces[0]) {
      const excluded = state.appearanceSchema.skin_tone_restrictions[selectedRaces[0]] || [];
      groups = groups.map(g => g.id === 'skin_tone' ? {...g, options:g.options.filter(label => !excluded.includes(label))} : g);
    }
    title.textContent = 'Race & Skin';
    prompt.textContent = groupRace ? 'Choose a plate, then click a model slot, or drag a plate to a slot. Drop a plate on the image to assign it to all models.' : 'Select images and click a plate, or drag a plate onto an image. Skin-tone filters still apply.';
  } else {
    panelTab = 'beauty';
    const tab = state.appearanceSchema.tabs.find(t => 'beauty:' + t.id === secondaryView);
    groups = (tab?.groups || []).map(id => state.appearanceSchema.groups.find(g => g.id === id)).filter(Boolean);
    title.textContent = tab?.title || 'Beauty';
    prompt.textContent = state.tab === 'group' ? 'Drag plates to a slot, count or photo (all models). Click or drop on the card outside the photo for an image-wide tag.' : 'Select images and click a plate, or drag a plate onto an image.';
  }
  renderSubjectGroups(list, groups, {panelTab, groupRace, promptEl:prompt, secondary:true});
  list.scrollTop = scroll;
  return true;
}

document.getElementById('secondary-view').addEventListener('change', e => {
  secondaryView = e.target.value;
  groupRacePending = null;
  renderGrid();
  updateInspector();
});
document.getElementById('caption-mode').addEventListener('change', e => {
  captionPanelMode = e.target.value === 'suggestions' ? 'suggestions' : 'preview';
  renderSecondaryPanel();
  if (captionPanelMode === 'suggestions') renderPoseSuggestions(document.getElementById('bucket-list'), state.tab, state.activeNode);
  else syncSuggestionVisibility();
});

function renderFormattedCaption(target, text) {
  target.replaceChildren();
  const lines = String(text || "").split("\n");
  lines.forEach((line, index) => {
    if (index) target.appendChild(document.createTextNode("\n"));
    const split = line.indexOf(":");
    if (split < 0) { target.appendChild(document.createTextNode(line)); return; }
    const title = document.createElement("span"); title.className = "caption-field-title"; title.textContent = line.slice(0, split + 1);
    const value = document.createElement("span"); value.className = "caption-field-value"; value.textContent = line.slice(split + 1);
    target.append(title, value);
  });
}

async function updateInspector() {
  const generation = ++inspectorGeneration;
  document.getElementById("sel-count").textContent = `${state.selected.size} selected`;
  syncSuggestionVisibility();
  if (renderSecondaryPanel()) return;
  const bodyEl = document.getElementById("inspector-body");
  if (state.selected.size === 0) {
    bodyEl.textContent = "Select an image to preview its compiled 6-field T5 caption.";
    return;
  }
  const first = Array.from(state.selected)[0];
  const folder = state.folder;
  let res;
  try { res = await api("/api/image_choices", {image: first}); }
  catch (_) { if (generation === inspectorGeneration) bodyEl.textContent = "Unable to load caption and choices."; return; }
  if (generation !== inspectorGeneration || state.folder !== folder || Array.from(state.selected)[0] !== first) return;
  const fragment = document.createDocumentFragment();
  const preview = document.createElement("div");
  preview.className = "caption-preview";
  renderFormattedCaption(preview, res.formatted_text);
  fragment.appendChild(preview);
  if (res.race_note) {
    const note = document.createElement("div"); note.className = "race-filter-warning"; note.textContent = res.race_note;
    fragment.appendChild(note);
  }
  const statusDetails = document.createElement("details"); statusDetails.className = "inspector-collapsible";
  const statusSummary = document.createElement("summary"); statusSummary.textContent = "Workflow status"; statusDetails.appendChild(statusSummary);
  const statusContent = document.createElement("div"); statusContent.className = "inspector-collapsible-content"; statusDetails.appendChild(statusContent);
  const statuses = document.createElement("div"); statuses.className = "workflow-statuses";
  const statusHeading = document.createElement("strong");
  statusHeading.textContent = `Workflow status for ${first}` + (state.selected.size > 1 ? " (first selected; navigation opens this image only)" : "");
  statuses.appendChild(statusHeading);
  for (const tab of (state.items[first].state.group_mode ? ["camera"] : ["camera", "pose"])) {
    const item = state.items[first];
    const node = item[`${tab}_node_id`];
    const review = (item.review_pending || []).includes(tab);
    const complete = node === "DONE" && !review;
    const status = document.createElement("button"); status.type = "button";
    status.className = "workflow-status" + (review ? " review-needed" : complete ? " complete" : "");
    status.dataset.workflow = tab; status.dataset.nodeId = node;
    const name = tab === "pose" ? "Pose" : "Camera";
    status.textContent = complete ? `${name}: complete` : `${name}: ${review ? "review needed" : "pending"} — ${node} · Go to step`;
    status.title = complete ? `${name} workflow complete` : `Go to ${name} step ${node} for ${first}`;
    status.disabled = complete;
    status.onclick = () => {
      if (!state.items[first]) return;
      if (setTab(tab) === false) return;
      state.activeNode = node;
      state.activeFilter = "ALL";
      state.selected = new Set([first]);
      renderAll();
    };
    statuses.appendChild(status);
  }
  statusContent.appendChild(statuses);
  fragment.appendChild(statusDetails);
  if (res.review_pending && res.review_pending.length) {
    const warning = document.createElement("p");
    warning.className = "choice-hint";
    warning.textContent = `Some ${res.review_pending.join(" and ")} choices need review; the preview may still include previous values. Open the highlighted step above. Unchanged later choices are retained when compatible; some further steps may need confirmation.`;
    fragment.appendChild(warning);
  }
  const choicesDetails = document.createElement("details"); choicesDetails.className = "inspector-collapsible";
  const heading = document.createElement("summary");
  heading.textContent = "Selected buckets";
  choicesDetails.appendChild(heading);
  const choicesContent = document.createElement("div"); choicesContent.className = "inspector-collapsible-content";
  choicesDetails.appendChild(choicesContent);
  const hint = document.createElement("p");
  hint.className = "choice-hint";
  hint.textContent = state.selected.size > 1 ? `Showing ${first} only. Choose a bucket to edit this image.` :
    "Choose a bucket to edit it. Unaffected later choices are kept.";
  choicesContent.appendChild(hint);
  let count = 0;
  for (const tab of ["camera", "pose", "production"]) {
    const entries = res.choices[tab] || [];
    if (!entries.length) continue;
    const section = document.createElement("div");
    section.className = "choice-section";
    section.textContent = {camera: "Camera", pose: "Pose", production: "Photo & Shoot"}[tab];
    choicesContent.appendChild(section);
    for (const entry of entries) {
      count++;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "choice-link";
      button.disabled = !!(res.review_pending && res.review_pending.length);
      button.dataset.tab = tab;
      button.dataset.nodeId = entry.node_id;
      const label = document.createElement("strong");
      label.textContent = entry.title;
      const modifiers = entry.pose_modifiers?.length ? ` · ${entry.pose_modifiers.join(", ")} modifier` : "";
      button.append(label, document.createTextNode(entry.label + modifiers + (entry.inferred && entry.option_id ? " (inferred from saved state)" : "")));
      button.onclick = () => {
        if (!state.selected.has(first)) return;
        if (isSubjectTab() || state.tab === "group") {
          if (setTab(tab) === false) return;
          state.activeNode = state.items[first][nodeKey()];
          state.activeFilter = "ALL";
          state.selected = new Set([first]);
          editMode = {image: first, tab, nodeId: entry.node_id, optionId: entry.option_id, optionLabel: entry.label};
          renderAll();
        } else {
          editMode = {image: first, tab, nodeId: entry.node_id, optionId: entry.option_id, optionLabel: entry.label};
          if (entry.node_id === 'pose_action') renderGrid();
          renderBuckets();
        }
      };
      choicesContent.appendChild(button);
    }
  }
  if (!count) {
    const empty = document.createElement("p");
    empty.className = "choice-hint";
    empty.textContent = "No completed choices yet.";
    choicesContent.appendChild(empty);
  }
  fragment.appendChild(choicesDetails);
  bodyEl.replaceChildren(fragment);
}

function canSendBackImage(img) {
  const item = state.items[img];
  if (!item) return false;
  if (state.tab === "camera") return item.camera_node_id !== "primary_framing";
  if (state.tab === "pose") return !item.state.group_mode && item.pose_node_id !== "entry_profile";
  if (state.tab === "production") return !!item.production_node_id && item.production_node_id !== "photo_hardware";
  if (state.tab === "group") return !!item.state.group_mode && !!item.group_step && item.group_step !== "count";
  return false;
}

function updateSendBackButton() {
  const btn = document.getElementById("send-back-btn");
  if (!btn) return;
  const phased = state.tab === "camera" || state.tab === "pose" || state.tab === "production" || state.tab === "group";
  btn.hidden = !phased;
  btn.disabled = !phased || !Array.from(state.selected).some(canSendBackImage);
}

function updateSelectionDOM() {
  updateInlineSearch();
  updateSendBackButton();
  if (editMode && (state.selected.size !== 1 || !state.selected.has(editMode.image))) editMode = null;
  document.querySelectorAll(".card").forEach(card => {
    card.classList.toggle("selected", state.selected.has(card.dataset.img));
  });
  bucketRender = renderBuckets();
  updateInspector();
}

function renderAll() {
  updateSendBackButton();
  const viewerAvailable = state.tab === 'pose' || state.tab === 'headstart' || state.tab === 'pose-actions' || state.tab === 'production';
  document.getElementById('open-image-viewer').hidden = !viewerAvailable;
  document.getElementById('image-viewer-status').hidden = !viewerAvailable;
  if (state.tab === "headstart") { updateWorkflowIndicators(); renderCameraShotModifiers(); renderHeadstart(); return; }
  updateInlineSearch();
  renderNodeBar();
  renderFilterBar();
  renderGrid();
  renderBuckets();
  updateInspector();
}

async function setLiftMechanics(key, value) {
  if (modifierPending || !state.selected.size || value === "__mixed__") return;
  const editing = !!editMode;
  const images = editing ? [editMode.image] : Array.from(state.selected);
  const list = document.getElementById("bucket-list");
  modifierPending = true; list.classList.add("loading-options");
  try {
    const data = await api("/api/standing_lift_mechanics", {images, key, value, editing,
      node_id: editing ? editMode.nodeId : state.activeNode});
    syncState(data);
  } catch (_) { list.classList.remove("loading-options"); }
  finally { modifierPending = false; }
}

async function setFootLift(value) {
  if (modifierPending || !state.selected.size || document.getElementById("bucket-list").classList.contains("loading-options")) return;
  const editing = !!editMode;
  const images = editing ? [editMode.image] : Array.from(state.selected);
  modifierPending = true;
  const list = document.getElementById("bucket-list");
  list.classList.add("loading-options");
  try {
    const node_id = editing ? editMode.nodeId : state.activeNode;
    const data = await api("/api/standing_foot_lift", {images, value, editing, node_id});
    if (editing && data.edit_review?.length) {
      const image = editMode.image;
      editMode = null;
      state.tab = "pose";
      state.activeNode = data.items[image].pose_node_id;
      state.activeFilter = data.items[image].pose_group_id || "ALL";
      state.selected = new Set([image]);
    }
    syncState(data);
  } catch (_) { list.classList.remove("loading-options"); }
  finally { modifierPending = false; }
}

async function assignPoseActionBatch(optionId) {
  const images = Array.from(state.selected).filter(img => isImageVisible(img));
  if (!images.length) return;
  try { const data = await api('/api/pose_action_batch', {images, option_id: optionId}); syncState(data); } catch (_) {}
}
async function assignBucket(optionId, optionGroup = null, remove = false, surfaceText = null) {
  if (state.tab === 'pose-actions' && optionId.startsWith('singleton-action-')) return setPoseActionTags(groupImages(), optionId.slice('singleton-action-'.length));
  if (state.tab === 'pose' && optionId.startsWith('pose-action-tag-')) return setPoseActionTags(editMode ? [editMode.image] : groupImages(), optionId.slice('pose-action-tag-'.length));
  if (state.tab === 'pose' && optionId.startsWith('pose-action-batch-')) return assignPoseActionBatch(optionId.slice('pose-action-batch-'.length));
  if (state.tab === "group") {
    if (optionId.startsWith('group-male-choice-')) return chooseGroupMale(optionId.slice('group-male-choice-'.length));
    if (optionId.startsWith('group-action-tag-')) return setGroupActionTags(groupImages(), optionId.slice('group-action-tag-'.length));
    if (optionId === 'group-action-continue' || optionId === 'group-configuration-continue') return groupBatch('continue');
    if (optionId.startsWith("group-count-")) return assignGroupCount(Number(optionId.slice("group-count-".length)));
    if (optionId.startsWith("group-choice-")) return state.activeNode === "formation" ? chooseGroupConfiguration(optionGroup, optionId.slice("group-choice-".length)) : chooseGroupOption(optionId.slice("group-choice-".length));
    if (optionId === "group-restore-legacy") return restoreLegacyGroup();
    if (optionId.startsWith("group-reopen-")) return groupBatch("reopen", {value: optionId.slice("group-reopen-".length)});
    return;
  }
  if (isSubjectTab()) {
    if (state.tab === "race") {
      const images = Array.from(state.selected);
      if (optionGroup === "race" && !selectedRace() && state.appearanceSchema.races.includes(optionId))
        await setSubjectLabel("race", optionId, images);
      else if (selectedRace() && state.appearanceSchema.race_skin_groups.includes(optionGroup))
        await setSubjectLabel(optionGroup, optionId, images, remove);
    } else if (state.tab === "beauty" && state.activeNode === "body" && optionGroup === "skin_details") {
      await setSubjectLabel(optionGroup, optionId, Array.from(state.selected), remove);
    }
    return;
  }
  if (state.selected.size === 0 || !state.activeNode) return;
  // CSS blocks pointer input while loading; also block keyboard activation.
  if (document.getElementById("bucket-list").classList.contains("loading-options") ||
      document.getElementById("bucket-list").dataset.mixedSideControls === "true" ||
      renderedBucketContext !== bucketContext()) return;
  if (optionId === "custom_surface" && surfaceText === null) {
    const list = document.getElementById("bucket-list");
    let form = list.querySelector(".custom-surface-form");
    if (!form) {
      const targetNode = editMode ? editMode.nodeId : state.activeNode;
      const promptText = targetNode === "torso_support_arm_target"
        ? "Enter braced target (e.g. on a windowsill, against a pillar, or a balustrade):"
        : targetNode === "torso_support_object"
        ? "Enter supporting object (begin with a, an, or the — e.g. a kitchen island):"
        : "What is the object? Begin with a or an.";
      const placeholderText = targetNode === "torso_support_arm_target"
        ? "on a windowsill"
        : targetNode === "torso_support_object"
        ? "a kitchen island"
        : "a reclining chair";
      form = document.createElement("form"); form.className = "custom-surface-form grab-plate";
      const label = document.createElement("label"); label.textContent = promptText;
      const input = document.createElement("input"); input.className = "grab-plate-input";
      input.setAttribute("aria-label", "Support object"); input.placeholder = placeholderText; input.maxLength = 200;
      input.required = true;
      const submit = document.createElement("button"); submit.type = "submit"; submit.textContent = "Use object";
      form.append(label, input, submit);
      form.onsubmit = e => { e.preventDefault(); assignBucket("custom_surface", null, false, input.value); };
      const button = list.querySelector('[data-opt-id="custom_surface"]');
      if (button) button.after(form); else list.prepend(form);
    }
    form.querySelector("input").focus();
    return;
  }
  if (["pelvis_side_sway", "head_tilted", "shoulder_rotated", "standing_wall_braced", "sitting_crossed_under_thigh", "sitting_hip_sit_edge", "crouch_glute_shelf", "torso_bent_laterally", "torso_support_arm_bent", "knee_up_knees_visible", "pose_dance", "pose_locomotion", "sitting_quarantined"].includes(optionId)) {
    if (modifierPending) return;
    const editing = !!editMode;
    const images = editing ? [editMode.image] : Array.from(state.selected);
    const enabled = !images.every(img => optionId === "knee_up_knees_visible" ?
      state.items[img]?.state?.[optionId] !== false : !!state.items[img]?.state?.[optionId]);
    modifierPending = true;
    const list = document.getElementById("bucket-list");
    list.classList.add("loading-options");
    try {
      const endpoint = optionId === "head_tilted" ? "/api/head_tilt" :
        optionId === "shoulder_rotated" ? "/api/shoulder_rotation" :
        optionId === "standing_wall_braced" ? "/api/standing_wall_braced" :
        optionId === "sitting_crossed_under_thigh" ? "/api/sitting_crossed_under_thigh" :
        optionId === "sitting_hip_sit_edge" ? "/api/sitting_hip_sit_edge" :
        optionId === "crouch_glute_shelf" ? "/api/crouch_glute_shelf" :
        optionId === "torso_bent_laterally" ? "/api/torso_bent_laterally" :
        optionId === "torso_support_arm_bent" ? "/api/torso_support_arm_bent" :
        optionId === "knee_up_knees_visible" ? "/api/knee_up_knees_visible" :
        optionId === "sitting_quarantined" ? "/api/sitting_quarantine" :
        ["pose_dance", "pose_locomotion"].includes(optionId) ? "/api/pose_motion" : "/api/pelvis_side_sway";
      const data = await api(endpoint, {images, enabled, editing, key: optionId, node_id: editing ? editMode.nodeId : state.activeNode});
      if (editing && ["knee_up_knees_visible", "pose_locomotion"].includes(optionId)) {
        editMode = null;
        state.activeNode = data.items[images[0]].pose_node_id;
      }
      if (optionId === "sitting_quarantined" && enabled) {
        state.selected.clear();
      }
      syncState(data);
    } catch (_) { list.classList.remove("loading-options"); }
    finally { modifierPending = false; }
    return;
  }
  if (editMode) {
    const editing = editMode;
    let data;
    try {
      data = await api("/api/edit_choice", {image: editing.image, tab: editing.tab,
        node_id: editing.nodeId, option_id: optionId, surface_text: surfaceText});
    } catch (_) { return; }
    editMode = null;
    state.tab = (data.edit_review && data.edit_review.includes(editing.tab)) ? editing.tab :
      ((data.edit_review && data.edit_review[0]) || editing.tab);
    document.getElementById("tab-camera").classList.toggle("active", state.tab === "camera");
    document.getElementById("tab-pose").classList.toggle("active", state.tab === "pose");
    document.getElementById("tab-group").classList.remove("active");
    document.getElementById("move-group-btn").hidden = state.tab !== "pose";
    document.getElementById("tab-production").classList.toggle("active", state.tab === "production");
    document.getElementById("tab-beauty").classList.remove("active");
    document.getElementById("tab-race").classList.remove("active");
    state.activeNode = data.items[editing.image][nodeKey()];
    state.activeFilter = data.items[editing.image][groupKey()] || "ALL";
    state.selected = new Set([editing.image]);
    syncState(data);
    return;
  }
  const imgs = Array.from(state.selected);
  // Editing/review follows its own dependent steps; do not redirect it into
  // another image's backlog as the review progresses.
  const reviewing = imgs.some(img => (state.items[img]?.review_pending || []).includes(state.tab));
  const context = bucketContext();
  let data;
  try {
    data = await api("/api/apply", {
      tab: state.tab,
      node_id: state.activeNode,
      option_id: optionId,
      surface_text: surfaceText,
      images: imgs,
    });
  } catch (_) {
    return; // Failed assignments must not change the last-used marker.
  }
  lastUsedBuckets.set(context, optionId);
  highlightLastUsed();
  if (reviewing && !data.images.some(img => data.items[img]?.[nodeKey()] === state.activeNode)) {
    const image = imgs.find(img => (state.items[img]?.review_pending || []).includes(state.tab));
    if (image && data.items[image]) {
      state.activeNode = data.items[image][nodeKey()];
      state.activeFilter = data.items[image][groupKey()] || "ALL";
    }
  } else if (state.tab === "pose" && imgs.length) {
    const nextNode = data.items[imgs[0]]?.[nodeKey()];
    const canAutoAdvance = nextNode && (
      nextNode.startsWith("seated_leg_tier__") ||
      ((state.activeNode === "sitting_leg_details" || state.activeNode === "straddling_leg_details" || state.activeNode?.startsWith("seated_leg_tier__")) && nextNode.startsWith("leg_side__")) ||
      ((state.activeNode === "torso_pitch" || state.activeNode === "torso_lateral_and_arch" || state.activeNode?.startsWith("seated_leg_tier__torso_") || state.activeNode?.startsWith("torso_support_")) && nextNode.startsWith("torso_support_"))
    );
    if (canAutoAdvance &&
        !data.images.some(img => data.items[img]?.[nodeKey()] === state.activeNode &&
          (state.activeFilter === "ALL" || data.items[img]?.[groupKey()] === state.activeFilter))) {
      state.activeNode = nextNode;
      state.activeFilter = data.items[imgs[0]][groupKey()] || "ALL";
    }
  }
  state.selected.clear();
  syncState(data);
}

function selectAllVisible() {
  if (state.tab === "group" && groupDirty && visibleImages().some(img => !state.selected.has(img))) {
    if (!confirmGroupDiscard()) return;
    groupDirty = false;
  }
  const vis = visibleImages();
  const activeVis = state.tab === "pose" ? vis.filter(img => !isImageQuarantined(img)) : vis;
  (activeVis.length ? activeVis : vis).forEach(img => state.selected.add(img));
  updateSelectionDOM();
}

function clearSelection() {
  if (state.tab === "group" && !confirmGroupDiscard()) return;
  if (state.tab === "group") { groupDirty = false; groupDraft = null; }
  state.selected.clear();
  updateSelectionDOM();
}

async function setSubjectLabel(group, label, images, remove = false, tabOverride = null, yValue = null, zValue = null) {
  if (!images.length) return;
  const tab = tabOverride || state.tab;
  const wording = state.appearanceSchema.custom_wording?.[group]?.[label] || label;
  if (tab === "beauty" && !remove && yValue == null && /(?<![A-Za-z0-9])Y(?![A-Za-z0-9])/.test(wording)) {
    const choices = state.appearanceSchema.custom_y_choices?.[group]?.[label] || [];
    if (choices.length) {
      const selected = await chooseInteractionVariants([{context:"Choose the body part for Y", occurrence:0, options:choices}], label);
      if (!selected) return;
      yValue = choices[selected[0].choice];
    } else {
      yValue = prompt(`What body part should Y stand for in "${wording}"?`);
      if (yValue === null) return;
    }
    yValue = yValue.trim();
    if (!yValue) { alert("Choose or enter a body part for Y."); return; }
  }
  if (tab === "beauty" && !remove && zValue == null && /(?<![A-Za-z0-9])Z(?![A-Za-z0-9])/.test(wording)) {
    const choices = state.appearanceSchema.custom_z_choices?.[group]?.[label] || [];
    if (!choices.length) { alert("Add at least one magnitude choice for Z in the Beauty option editor."); return; }
    const selected = await chooseInteractionVariants([{context:"Choose the magnitude for Z", occurrence:0, options:choices}], label);
    if (!selected) return;
    zValue = choices[selected[0].choice];
  }
  const data = await api("/api/subject_label", {tab, group, label, images, remove, y_value: yValue, z_value: zValue});
  if (state.tab === "race" && group === "race" && !remove && state.activeNode === RACE_UNASSIGNED &&
      !data.images.some(img => !data.items[img].state.group_mode && !data.items[img].state.subject_race)) state.activeNode = raceNode(label);
  syncState(data);
}

async function sendBackSelected() {
  const images = Array.from(state.selected).filter(canSendBackImage);
  if (!images.length) return;
  if (state.tab === "group") {
    if (!confirmGroupDiscard()) return;
    groupDirty = false;
    groupDraft = null;
  }
  editMode = null;
  const prevNode = state.activeNode;
  const data = await api("/api/send_back", {tab: state.tab, images});
  state.selected.clear();
  if (state.tab === "camera" || state.tab === "pose" || state.tab === "production") {
    const k = nodeKey();
    const remainingAtCurrent = data.images.some(
      img => !(state.tab === "pose" && (data.items[img]?.state?.group_mode || isQuarantinedItem(data.items[img]))) && data.items[img]?.[k] === prevNode
    );
    if (!remainingAtCurrent) {
      const dests = Array.from(new Set(images.map(img => data.items[img]?.[k]).filter(Boolean)));
      if (dests.length === 1) {
        state.activeNode = dests[0];
        state.activeFilter = null;
      }
    }
  } else if (state.tab === "group") {
    const remainingAtCurrent = data.images.some(
      img => data.items[img]?.state?.group_mode && data.items[img]?.group_step === prevNode
    );
    if (!remainingAtCurrent) {
      const dests = Array.from(new Set(images.map(img => data.items[img]?.group_step).filter(Boolean)));
      if (dests.length === 1) {
        state.activeNode = dests[0];
        state.activeFilter = null;
      }
    }
  }
  syncState(data);
}

async function resetSelected() {
  if (state.selected.size === 0) return;
  if (state.tab === "pose-actions") { if (confirm("Clear actions on the selected images?")) await setPoseActionTags(groupImages(), "", "clear"); return; }
  if (state.tab === "group") {
    if (!confirmGroupDiscard()) return;
    groupDirty = false;
    const data = await api("/api/group_reset", {images: Array.from(state.selected)});
    groupDraft = null; syncState(data); return;
  }
  if (isSubjectTab()) {
    const data = await api("/api/subject_reset", {tab: state.tab, images: Array.from(state.selected)});
    state.selected.clear(); syncState(data); return;
  }
  const data = await api("/api/reset", {
    tab: state.tab,
    images: Array.from(state.selected),
  });
  state.selected.clear();
  syncState(data);
}

async function undoAction() {
  if (state.tab === "headstart" && hsActiveProcessing) { hsStatus("Wait for queued assignments to finish before Undo."); return; }
  if (state.tab === "group" && !confirmGroupDiscard()) return;
  groupDirty = false;
  editMode = null;
  groupDraft = null;
  const data = await api("/api/undo", {});
  syncState(data);
}

async function previewDuplicateNames() {
  if (hsBusy) { alert('Wait for the current Head Start operation to finish.'); return; }
  let preview;
  try { preview = await api('/api/duplicate_names_preview', {}); } catch (_) { return; }
  const dialog = v2Dialog('Duplicate image names');
  const details = document.createElement('pre');
  details.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:45vh;overflow:auto';
  const lines = [];
  if (!preview.groups.length && !preview.blocked.length) lines.push('No duplicate image names found.');
  for (const group of preview.groups) {
    lines.push(`Keep: ${group.keep}`);
    for (const item of group.renames) lines.push(`  ${item.old} → ${item.new}`);
    if (group.captions.length) lines.push(`  Shared caption left untouched: ${group.captions.join(', ')}`);
    lines.push('');
  }
  for (const group of preview.blocked) {
    lines.push(`Cannot safely rename: ${group.images.join(', ')}`);
    for (const reason of group.reasons) lines.push(`  ${reason}`);
    lines.push('');
  }
  details.textContent = lines.join('\n'); dialog.appendChild(details);
  const warning = document.createElement('p'); warning.className = 'choice-hint';
  warning.textContent = 'Review and back up your folder first. Shared .txt captions stay exactly where they are; their original image cannot be determined. Review them before exporting again. Other sidecars are never changed, and groups with possible extra sidecars are skipped. External programs, legacy caches and older workspace backups may still reference old filenames. A rename map is saved in .convention_backups. Existing workspace choices, earlier edit undo history and registered learning-pool paths follow the renamed images. This disk rename itself is not undone by Ctrl+Z.';
  dialog.appendChild(warning);
  const buttons = document.createElement('div'); buttons.className = 'variant-buttons';
  const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel'; cancel.onclick = () => dialog.close(); buttons.appendChild(cancel);
  if (preview.renames.length) {
    const apply = document.createElement('button'); apply.type = 'button'; apply.className = 'primary';
    apply.textContent = `Rename ${preview.renames.length} image${preview.renames.length === 1 ? '' : 's'}`;
    apply.onclick = async () => {
      if (hsBusy) { alert('Wait for the current Head Start operation to finish.'); return; }
      if (state.tab === 'group' && !confirmGroupDiscard()) return;
      apply.disabled = true;
      try {
        const result = await api('/api/duplicate_names_rename', {token:preview.token});
        const changes = Object.fromEntries(result.renamed.map(item => [item.old, item.new]));
        state.selected = new Set([...state.selected].map(name => changes[name] || name));
        viewerImage = changes[viewerImage] || viewerImage;
        hsImage = changes[hsImage] || hsImage;
        if (hsCaption && changes[hsCaption.image]) hsCaption = {...hsCaption, image:changes[hsCaption.image]};
        for (const cache of [hsPredictions, hsDismissals]) {
          for (const [key, value] of [...cache]) {
            let parts; try { parts = JSON.parse(key); } catch (_) { continue; }
            if (Array.isArray(parts) && parts[0] === state.folder && changes[parts[1]]) {
              cache.delete(key); parts[1] = changes[parts[1]]; cache.set(JSON.stringify(parts), value);
            }
          }
        }
        hsGeneration++; imageCacheToken = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        editMode = null; groupDirty = false; groupDraft = null;
        sendViewerImage(); syncState(result); dialog.close();
        alert(`Renamed ${result.renamed.length} image${result.renamed.length === 1 ? '' : 's'}. ${result.blocked.length ? `${result.blocked.length} group(s) still need manual review.` : 'Review any shared captions before exporting.'}`);
      } catch (_) { apply.disabled = false; }
    };
    buttons.appendChild(apply);
  }
  dialog.appendChild(buttons);
}

async function exportTxt() {
  const res = await api("/api/export", {});
  alert(`Exported ${res.exported} .txt caption files to:\n${res.folder}`);
}

// Unified Mouse Interaction: Click / Ctrl-Shift Toggle / Marquee Box / Drag-to-Bucket
let dragState = null;
// Dragging an unselected image selects it, which reloads the plates.
let bucketRender = Promise.resolve();

function highlightDragTarget(x, y) {
  const target = document.elementFromPoint(x, y)?.closest(".bucket-target");
  document.querySelectorAll(".bucket-target").forEach(b => {
    b.classList.toggle("drag-over", b === target && validBucketTarget(target));
  });
}

// The plate under the pointer, even while the list is still loading and inert.
function loadingPlateAt(x, y) {
  const list = document.getElementById("bucket-list");
  if (!list.classList.contains("loading-options")) return null;
  list.classList.remove("loading-options");
  const plate = document.elementFromPoint(x, y)?.closest(".bucket-target") || null;
  list.classList.add("loading-options");
  return plate;
}
function validBucketTarget(target) {
  if (target?.dataset.suggestedId && (poseSuggestionKey !== poseSuggestionsContext(editMode?.tab || state.tab, editMode?.nodeId || state.activeNode) || renderedBucketContext !== bucketContext())) return false;
  if (target?.dataset.suggestedId && ['beauty','race','pose-actions'].includes(state.tab)) return true;
  return !!target && target.dataset.sideGroupRace !== "true" && (target.dataset.sideTab || state.tab !== "beauty" || (state.activeNode === "body" && target.dataset.group === "skin_details"));
}

window.addEventListener("dragstart", e => { if (e.target.closest(".card img")) e.preventDefault(); });

window.addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  const gridWrap = document.getElementById("grid-wrap");
  if (!gridWrap.contains(e.target)) return;

  if (e.target.closest("button, input, select, textarea, a, [contenteditable=true], .card-control")) return;
  const card = e.target.closest(".card");
  const img = card ? card.dataset.img : null;
  const additive = e.shiftKey || e.ctrlKey || e.metaKey;
  const canAssign = state.tab !== "beauty" || state.activeNode === "body";
  dragState = {
    mode: card && canAssign && !additive ? "bucket" : "marquee",
    startX: e.clientX, startY: e.clientY, moved: false, cardImg: img,
    wasSelected: !!img && state.selected.has(img), additive,
    baseSelection: new Set(state.selected), accumulated: new Set(),
    lastX: e.clientX, lastY: e.clientY,
  };
});

window.addEventListener("mousemove", (e) => {
  if (!dragState) return;
  const dx = Math.abs(e.clientX - dragState.startX);
  const dy = Math.abs(e.clientY - dragState.startY);
  if (dx > 4 || dy > 4) dragState.moved = true;
  if (!dragState.moved) return;

  dragState.lastX = e.clientX; dragState.lastY = e.clientY;
  if (dragState.mode === "bucket") {
    if (dragState.cardImg && !dragState.wasSelected) {
      state.selected = new Set([dragState.cardImg]);
      dragState.wasSelected = true;
      updateSelectionDOM();
      const ds = dragState;
      // Light the plate once it is ready, even if the pointer is holding still.
      bucketRender.then(() => { if (dragState === ds) highlightDragTarget(ds.lastX, ds.lastY); });
    }
    const ghost = document.getElementById("drag-ghost");
    ghost.style.display = "block";
    ghost.style.left = (e.clientX + 12) + "px";
    ghost.style.top = (e.clientY + 12) + "px";
    ghost.textContent = `Assign ${state.selected.size} image(s)`;

    const atPoint = document.elementFromPoint(e.clientX, e.clientY);
    const copyTo = tagCopyTarget(dragState, e.clientX, e.clientY);
    document.querySelectorAll('.card.tag-copy-drop').forEach(c => c.classList.remove('tag-copy-drop'));
    if (copyTo) {
      copyTo.card.classList.add('tag-copy-drop');
      ghost.textContent = `Copy tags to ${copyTo.images.length} image(s)`;
    }
    document.getElementById("tab-group").classList.toggle("group-drop", state.tab === "pose" && !!atPoint?.closest("#tab-group"));
    highlightDragTarget(e.clientX, e.clientY);
  } else if (dragState.mode === "marquee") {
    const mq = document.getElementById("marquee");
    const x1 = Math.min(dragState.startX, e.clientX);
    const y1 = Math.min(dragState.startY, e.clientY);
    const x2 = Math.max(dragState.startX, e.clientX);
    const y2 = Math.max(dragState.startY, e.clientY);
    mq.style.display = "block";
    mq.style.left = x1 + "px";
    mq.style.top = y1 + "px";
    mq.style.width = (x2 - x1) + "px";
    mq.style.height = (y2 - y1) + "px";

    document.querySelectorAll(".card").forEach(card => {
      const r = card.getBoundingClientRect();
      const hit = !(r.right < x1 || r.left > x2 || r.bottom < y1 || r.top > y2);
      if (hit) dragState.accumulated.add(card.dataset.img);
    });
    state.selected = dragState.additive ? new Set(dragState.baseSelection) : new Set();
    for (const img of dragState.accumulated) state.selected.add(img);
    document.querySelectorAll(".card").forEach(card => card.classList.toggle("selected", state.selected.has(card.dataset.img)));
    document.getElementById("sel-count").textContent = `${state.selected.size} selected`;
  }
});

window.addEventListener("scroll", () => {
  if (dragState?.mode === "marquee" && dragState.moved) {
    window.dispatchEvent(new MouseEvent("mousemove", {clientX: dragState.lastX, clientY: dragState.lastY}));
  }
}, true);

function dropOnBucket(ds, x, y) {
  const targetBucket = document.elementFromPoint(x, y)?.closest(".bucket-target");
  if (validBucketTarget(targetBucket) && (targetBucket.dataset.optId || targetBucket.dataset.remove === "true")) {
    if (state.tab === 'camera' && targetBucket.dataset.cameraShot) { setCameraShot([...state.selected],targetBucket.dataset.cameraShot); return; }
    if (targetBucket.dataset.suggestedId && ['beauty','race','pose-actions'].includes(state.tab)) { targetBucket.click(); return; }
    if (targetBucket.dataset.sideTab) {
      const images = state.selected.has(ds.cardImg) ? Array.from(state.selected).filter(isImageVisible) : [ds.cardImg];
      setSubjectLabel(targetBucket.dataset.group, targetBucket.dataset.optId || '', images, targetBucket.dataset.remove === 'true', targetBucket.dataset.sideTab);
      return;
    }
    if ((isPoseActionView() || isGroupActionView() || (state.tab === 'group' && state.activeNode === 'male_position')) && !state.selected.has(ds.cardImg)) state.selected = new Set([ds.cardImg]);
    assignBucket(targetBucket.dataset.optId || "", targetBucket.dataset.group, targetBucket.dataset.remove === "true");
  }
}

window.addEventListener("mouseup", (e) => {
  if (!dragState) return;
  const ds = dragState;
  dragState = null;

  document.getElementById("marquee").style.display = "none";
  document.getElementById("drag-ghost").style.display = "none";
  document.getElementById("tab-group").classList.remove("group-drop");
  document.querySelectorAll(".bucket-target.drag-over").forEach(b => b.classList.remove("drag-over"));

  if (!ds.moved) {
    if (state.tab === "group" && groupDirty) {
      const additive = e.shiftKey || e.ctrlKey || e.metaKey;
      const changes = ds.cardImg ? (additive || state.selected.size !== 1 || !state.selected.has(ds.cardImg)) : (!additive && state.selected.size > 0);
      if (changes) {
        if (!confirmGroupDiscard()) return;
        groupDirty = false;
      }
    }
    if (ds.cardImg) {
      if (state.tab === 'pose' || state.tab === 'pose-actions' || state.tab === 'production') showClickedImageInViewer(ds.cardImg);
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        if (state.selected.has(ds.cardImg)) state.selected.delete(ds.cardImg);
        else state.selected.add(ds.cardImg);
      } else {
        state.selected.clear();
        state.selected.add(ds.cardImg);
      }
    } else if (!e.shiftKey && !e.ctrlKey && !e.metaKey) {
      state.selected.clear();
    }
    updateSelectionDOM();
    return;
  }

  if (ds.mode === "bucket") {
    document.querySelectorAll('.card.tag-copy-drop').forEach(c => c.classList.remove('tag-copy-drop'));
    const copyTo = tagCopyTarget(ds, e.clientX, e.clientY);
    if (copyTo) {
      state.selected = new Set(ds.baseSelection);
      updateSelectionDOM();
      copyImageTags(ds.cardImg, copyTo.images);
      return;
    }
    if (state.tab === "pose" && document.elementFromPoint(e.clientX, e.clientY)?.closest("#tab-group")) {
      routeSelectedGroup(true); return;
    }
    const x = e.clientX, y = e.clientY;
    const seen = loadingPlateAt(x, y);
    if (!seen) { dropOnBucket(ds, x, y); return; }
    // Released before the plates finished loading: finish the drop when they
    // have, but only if the same plate is still under that point.
    const selection = JSON.stringify([...state.selected]);
    bucketRender.then(() => {
      const now = document.elementFromPoint(x, y)?.closest(".bucket-target");
      if (now && now.dataset.optId === seen.dataset.optId && now.dataset.group === seen.dataset.group &&
          JSON.stringify([...state.selected]) === selection) dropOnBucket(ds, x, y);
    });
  } else if (ds.mode === "marquee") {
    if (state.tab === "group" && groupDirty && (state.selected.size !== ds.baseSelection.size || [...state.selected].some(img => !ds.baseSelection.has(img)))) {
      if (!confirmGroupDiscard()) state.selected = new Set(ds.baseSelection);
      else { groupDirty = false; groupDraft = null; }
    }
    updateSelectionDOM();
  }
});

window.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    undoAction();
  }
});
let identityCatalog = [];
let identityDetail = null;
let identityDetailFaces = [];

function openIdentityLibrary() {
  document.getElementById('identity-library-page').hidden = false;
  document.getElementById('identity-gallery-view').hidden = false;
  document.getElementById('identity-detail-view').hidden = true;
  document.getElementById('identity-page-status').textContent = '';
  loadIdentityGallery();
}
// Race plates tag images on the server, so the grid is reloaded on the way out.
let identityTagsChanged = false;
function closeIdentityLibrary() {
  hideIdentityHover(); document.getElementById('identity-library-page').hidden = true; updateInspector();
  if(!identityTagsChanged) return;
  identityTagsChanged = false;
  const folder=state.folder, token=imageCacheToken;
  api('/api/state',{}).then(data=>{ if(state.folder===folder && imageCacheToken===token) syncState(data,{preserveFolderInput:true}); }).catch(()=>{});
}
// Back and Escape step one level: identity or group photos, then all identities, then the app.
function identityBack() {
  if(document.getElementById('identity-detail-view').hidden) closeIdentityLibrary(); else showIdentityGallery();
}
window.addEventListener('keydown',event=>{ if(event.key==='Escape' && !document.getElementById('identity-library-page').hidden) identityBack(); });
new MutationObserver(()=>{
  document.getElementById('identity-back').textContent=document.getElementById('identity-detail-view').hidden ? '← Back to app' : '← All identities';
}).observe(document.getElementById('identity-detail-view'),{attributes:true,attributeFilter:['hidden']});
function showIdentityGallery() {
  identityDetail = null; identityDetailFaces = [];
  document.getElementById('identity-detail-view').hidden = true;
  document.getElementById('identity-gallery-view').hidden = false;
  document.getElementById('identity-page-status').textContent = '';
  loadIdentityGallery();
}
const IDENTITY_ROW_HEIGHT = 130;
const identityImageSizes = new Map();
function identityImageUrl(name) {
  return `/api/image?name=${encodeURIComponent(name)}&folder=${encodeURIComponent(state.folder)}&v=${imageCacheToken}`;
}
// Choose the row breaks that keep every row closest to the target height while
// filling the full width, so tiles keep their native aspect with no gaps.
function identityRows(aspects, width, target) {
  const count=aspects.length, best=new Array(count+1).fill(Infinity), choice=new Array(count);
  best[count]=0;
  for(let start=count-1;start>=0;start--) {
    let sum=0;
    for(let end=start;end<count;end++) {
      sum+=aspects[end];
      let height=width/sum;
      if(height<target*0.65 && end>start) break;
      let cost=((height-target)/target)**2;
      if(height>target*1.5) {
        if(end<count-1) continue;
        height=target; cost=1;  // too few images left to fill the last row
      }
      if(cost+best[end+1]<best[start]) { best[start]=cost+best[end+1]; choice[start]={end:end+1,height}; }
    }
  }
  const rows=[];
  for(let i=0;i<count;i=choice[i].end) rows.push({start:i,end:choice[i].end,height:choice[i].height});
  return rows;
}
function layoutIdentityGrid(grid) {
  const cards=[...grid.children], width=grid.clientWidth;
  if(!width) return;
  if(cards.some(card=>!card.dataset.aspect)) return;  // wait for every image's shape
  const aspects=cards.map(card=>Number(card.dataset.aspect));
  const plate=Number(cards[0]?.dataset.plate || 0);  // label strip under each image
  let y=0;
  for(const row of identityRows(aspects,width,IDENTITY_ROW_HEIGHT)) {
    let x=0;
    const top=Math.round(y), height=Math.round(y+row.height+plate)-top;
    for(let i=row.start;i<row.end;i++) {
      const next=x+aspects[i]*row.height;
      Object.assign(cards[i].style,{left:`${Math.round(x)}px`,top:`${top}px`,width:`${Math.round(next)-Math.round(x)}px`,height:`${height}px`,visibility:'visible'});
      x=next;
    }
    y+=row.height+plate;
  }
  grid.style.height=`${Math.round(y)}px`;
}
const identityGridObserver=new ResizeObserver(entries=>{
  for(const {target} of entries) if(target.dataset.width!==String(target.clientWidth)) { target.dataset.width=String(target.clientWidth); layoutIdentityGrid(target); }
});
identityGridObserver.observe(document.getElementById('identity-gallery-cards'));
function hideIdentityHover() { document.getElementById('identity-hover').hidden=true; }
function showIdentityHover(entry, details) {
  const panel=document.getElementById('identity-hover'); panel.replaceChildren();
  const picture=document.createElement('div'); picture.className='identity-hover-picture';
  const image=new Image(); image.alt='';
  image.onload=()=>{
    if(!Array.isArray(entry.bbox) || entry.bbox.length!==4) return;
    const [x1,y1,x2,y2]=entry.bbox.map(Number), W=image.naturalWidth, H=image.naturalHeight;
    const face=document.createElement('div'); face.className='identity-hover-face';
    Object.assign(face.style,{left:`${x1/W*100}%`,top:`${y1/H*100}%`,width:`${(x2-x1)/W*100}%`,height:`${(y2-y1)/H*100}%`});
    picture.appendChild(face);
  };
  image.src=identityImageUrl(entry.image); picture.appendChild(image); panel.appendChild(picture);
  const list=document.createElement('dl');
  const size=identityImageSizes.get(image.getAttribute('src'));
  for(const [label,value] of [...details,['File',entry.image],['Size',size ? `${size.width} × ${size.height}` : '']]) {
    if(!value) continue;
    const term=document.createElement('dt'), text=document.createElement('dd'); term.textContent=label; text.textContent=value; list.append(term,text);
  }
  panel.appendChild(list); panel.hidden=false;
}
function identityTile(entry, {label, plate, details, onClick}) {
  const card=document.createElement('button'); card.type='button'; card.className='identity-card'; card.style.visibility='hidden';
  card.setAttribute('aria-label',label);
  const image=new Image(); image.alt=''; image.draggable=false;
  const ready=(width,height)=>{ card.dataset.aspect=String(width/height); if(card.parentElement) layoutIdentityGrid(card.parentElement); };
  image.onload=()=>{
    identityImageSizes.set(image.getAttribute('src'),{width:image.naturalWidth,height:image.naturalHeight});
    ready(image.naturalWidth,image.naturalHeight);
  };
  image.onerror=()=>{ const error=document.createElement('span'); error.textContent='Preview unavailable'; image.replaceWith(error); card.classList.add('identity-face-error'); ready(1,1); };
  image.src=identityImageUrl(entry.image);
  card.append(image);
  if(plate) {
    const strip=document.createElement('span'); strip.className='identity-card-plate'; card.dataset.plate='50';
    for(const [className,value] of [['identity-card-name',plate.name],['identity-card-count',plate.count]]) {
      const line=document.createElement('span'); line.className=className; line.textContent=value; strip.appendChild(line);
    }
    strip.style.height='50px'; image.style.height='calc(100% - 50px)'; card.append(strip);
  }
  for(const event of ['mouseenter','focus']) card.addEventListener(event,()=>showIdentityHover(entry,details));
  for(const event of ['mouseleave','blur','dragstart']) card.addEventListener(event,hideIdentityHover);
  card.onclick=()=>{ hideIdentityHover(); showClickedImageInViewer(entry.image); onClick?.(); };
  return card;
}
let identityTab='unassigned', identityGroups=[], identityGroupDetail=null;
// Assigned means it has been put on a plate. Failed names stay unassigned so
// they can be dropped on a race plate again.
function identityAssigned(entry) {
  return entry.name_status==='burst' || /^Burst Shoot \d+$/.test(entry.name || '') || Boolean(entry.race_category && entry.name_status!=='error');
}
let identityMinimum=Number(localStorage.getItem('identityMinimum')) || 2;
document.getElementById('identity-min').value=String(identityMinimum);
function setIdentityMinimum(value) { identityMinimum=Number(value); localStorage.setItem('identityMinimum',value); renderIdentityCards(); }
function renderIdentityReviews(reviews) {
  const host=document.getElementById('identity-reviews'); host.replaceChildren();
  for(const review of reviews) {
    const row=document.createElement('div'); row.className='identity-review';
    const text=document.createElement('span'); text.textContent=`${review.name} has turned up in ${review.new_images} new photo${review.new_images===1?'':'s'}. Make it an identity?`; row.appendChild(text);
    const button=(label,action)=>{ const b=document.createElement('button'); b.type='button'; b.textContent=label; b.onclick=action; row.appendChild(b); };
    const resolve=async promote=>{
      try {
        await api('/api/identity_review',{identity_id:review.identity_id,promote}); await loadIdentityGallery();
        document.getElementById('identity-page-status').textContent=promote ? 'It is now an identity in Unassigned. Drag it onto a race plate to name it.' : `${review.name} stays a burst shoot.`;
      } catch(err) { document.getElementById('identity-page-status').textContent=`Could not update: ${err.message || String(err)}`; }
    };
    button('Show photos',()=>{ const entry=identityCatalog.find(item=>item.id===review.identity_id); if(entry) openIdentityDetail(entry); });
    button('Make it an identity',()=>resolve(true));
    button('Keep as burst shoot',()=>resolve(false));
    host.appendChild(row);
  }
}
function setIdentityTab(tab) { identityTab=tab; renderIdentityCards(); }
function identityGroupTile(group, number) {
  const name=`Group ${number}`, count=`${group.images.length} image${group.images.length===1?'':'s'}`;
  return identityTile({image:group.image},{label:`${name}, ${count}`,plate:{name,count},
    details:[['Name',name],['People',String(group.people)],['Images',String(group.images.length)]],
    onClick:()=>openGroupDetail(group,name)});
}
function openGroupDetail(group, name) {
  identityDetail=null; identityDetailFaces=[]; identityGroupDetail=group;
  document.getElementById('identity-gallery-view').hidden=true;
  document.getElementById('identity-detail-view').hidden=false;
  document.getElementById('identity-detail-title').textContent=name;
  document.getElementById('identity-detail-label').textContent=`${group.people} people`;
  document.getElementById('identity-burst-shoot').hidden=true;
  document.getElementById('identity-ungroup').hidden=false;
  document.getElementById('identity-page-status').textContent='';
  document.getElementById('identity-detail-layout').classList.add('assigned');  // no sorting plates for groups
  const host=document.getElementById('identity-occurrence-grid'); host.replaceChildren();
  identitySetGrid(host,group.images.map(image=>identityTile({image},{label:image,details:[['Name',name]]})));
}
document.getElementById('identity-ungroup').addEventListener('click', async()=>{
  try { await api('/api/identity_ungroup',{group_id:identityGroupDetail.id}); showIdentityGallery(); }
  catch(err) { document.getElementById('identity-page-status').textContent=`Could not ungroup: ${err.message || String(err)}`; }
});
function renderIdentityCards() {
  const cards=document.getElementById('identity-gallery-cards');
  const big=identityCatalog.filter(entry=>entry.total_count>=identityMinimum);  // counts every dataset
  const people={unassigned:big.filter(entry=>!identityAssigned(entry) && !entry.grouped_only),
    assigned:big.filter(identityAssigned)};
  for(const [tab,label,total] of [['unassigned','Unassigned',people.unassigned.length],['assigned','Assigned',people.assigned.length],['group','Group',identityGroups.length]]) {
    const button=document.getElementById(`identity-tab-${tab}`);
    button.textContent=`${label} · ${total}`;
    button.setAttribute('aria-pressed',String(identityTab===tab));
  }
  const layout=document.querySelector('.identity-gallery-layout');
  layout.classList.toggle('assigned',identityTab==='assigned');
  layout.classList.toggle('grouped',identityTab==='group');
  hideIdentityHover(); cards.replaceChildren(); cards.style.height='';
  if(identityTab==='group') identityGroups.forEach((group,index)=>cards.appendChild(identityGroupTile(group,index+1)));
  else for(const entry of people[identityTab]) cards.appendChild(identityCard(entry));
  layoutIdentityGrid(cards);
  const empty=document.getElementById('identity-gallery-empty'); empty.hidden=cards.children.length>0;
  empty.textContent=identityTab==='group' ? 'No groups yet. Drag a group photo from Unassigned onto the Group plate.'
    : !identityCatalog.length ? 'No recurring identities in this dataset yet. Scan to find identities appearing in at least two images.'
    : identityMinimum>2 ? 'Nothing here with that many images. Lower the Show filter.'
    : identityTab==='assigned' ? 'Nothing assigned yet. Drag identities from Unassigned onto a plate.' : 'Nothing left to sort.';
}
function identityCard(entry) {
  const name=entry.name || entry.display || entry.id, assigned=identityAssigned(entry);
  const category=entry.race_category ? entry.race_category : 'Race unassigned';
  const status=entry.name ? 'named' : ['generating','queued'].includes(entry.name_status) ? 'name pending' : entry.name_status==='error' ? 'name failed' : 'needs name';
  const card=identityTile(entry,{label:`${name}, ${entry.image_count} images`,onClick:()=>openIdentityDetail(entry),
    plate:assigned ? {name:entry.name || 'Generating name…',count:`${entry.image_count} images`} : null,
    details:[['Name',name],['Images here',String(entry.image_count)],['All datasets',String(entry.total_count)],['Race',category],['Status',status],['Error',entry.name_error]]});
  card.draggable=true;
  card.addEventListener('dragstart',event=>{ event.dataTransfer.setData('text/identity-id',entry.id); event.dataTransfer.effectAllowed='move'; });
  return card;
}
function buildIdentityRacePlates() {
  const sidebar=document.getElementById('identity-race-plates');
  if(sidebar.dataset.ready) return;
  sidebar.dataset.ready='1';
  const addPlate=(label,assign)=>{
    const plate=document.createElement('button'); plate.type='button'; plate.className='identity-race-plate'; plate.textContent=label;
    plate.addEventListener('dragover',event=>{ event.preventDefault(); plate.classList.add('drag-over'); });
    plate.addEventListener('dragleave',()=>plate.classList.remove('drag-over'));
    plate.addEventListener('drop',event=>{ event.preventDefault(); plate.classList.remove('drag-over'); const id=event.dataTransfer.getData('text/identity-id'); const entry=identityCatalog.find(item=>item.id===id); if(entry) assign(entry); });
    sidebar.appendChild(plate);
  };
  addPlate('Burst Shoot',assignIdentityBurstShoot);
  addPlate('Group',assignIdentityGroup);
  for(const plate of sidebar.querySelectorAll('button')) plate.classList.add('identity-sorting-plate');
  for(const race of state.appearanceSchema?.races || []) addPlate(race,entry=>assignIdentityRace(entry,race));
}
async function assignIdentityGroup(entry) {
  const status=document.getElementById('identity-page-status'); status.textContent='Grouping…';
  try {
    await api('/api/identity_group',{image:entry.image,identity_id:entry.id});
    await loadIdentityGallery();
    status.textContent='Added to Group. Duplicate entries for this photo have been cleared.';
  } catch(err) { status.textContent=`Could not add to Group: ${err.message || String(err)}`; }
}
async function assignIdentityBurstShoot(entry) {
  const status=document.getElementById('identity-page-status'); status.textContent='Assigning the next Burst Shoot number…';
  try {
    const result=await api('/api/identity_burst_shoot',{image:entry.image,identity_id:entry.id});
    await loadIdentityGallery();
    identityTagsChanged=true;
    status.textContent=`Tagged and named ${result.name}.`;
  } catch(err) { status.textContent=`Could not tag as a Burst Shoot: ${err.message || String(err)}`; }
}
async function assignIdentityRace(entry,race) {
  const status=document.getElementById('identity-page-status'); status.textContent=`Assigning ${race} and generating a name…`;
  try {
    await api('/api/identity_assign_race',{image:entry.image,identity_id:entry.id,race_category:race});
    identityTagsChanged=true;
    status.textContent=entry.name ? `${entry.name} is now ${race}.` : `${race} assigned. A unique female first-and-last name is being generated.`;
    await loadIdentityGallery();
  } catch(err) { status.textContent=`Could not assign race or generate name: ${err.message || String(err)}`; }
}
async function loadIdentityGallery() {
  const cards=document.getElementById('identity-gallery-cards');
  if(!state.folder) { document.getElementById('identity-gallery-empty').hidden=false; document.getElementById('identity-gallery-empty').textContent='Load a dataset, then scan for identities.'; return; }
  try {
    const result=await api('/api/identity_gallery',{}); identityCatalog=(result.identities || []).filter(identity=>identity.total_count >= 2).sort((a,b)=>b.total_count-a.total_count || String(a.name || a.id).localeCompare(String(b.name || b.id)));
    identityGroups=result.groups || [];
    renderIdentityReviews(result.reviews || []);
    buildIdentityRacePlates();
    renderIdentityCards();
    if(identityCatalog.some(item=>['queued','generating'].includes(item.name_status)) && !document.getElementById('identity-library-page').hidden && !document.getElementById('identity-gallery-view').hidden) setTimeout(loadIdentityGallery,4000);
  } catch(err) { document.getElementById('identity-page-status').textContent=`Could not refresh identities; previous results are still shown. ${err.message || String(err)}`; }
}
async function openIdentityDetail(entry) {
  identityDetail=entry;
  document.getElementById('identity-ungroup').hidden=true;
  document.getElementById('identity-gallery-view').hidden=true;
  document.getElementById('identity-detail-view').hidden=false;
  document.getElementById('identity-detail-title').textContent=entry.name || entry.id;
  document.getElementById('identity-detail-label').textContent=`${entry.race_category || 'Race unassigned'} · ${entry.name_status || 'unnamed'}`;
  document.getElementById('identity-burst-shoot').hidden=entry.name_status==='burst';
  document.getElementById('identity-detail-layout').classList.remove('assigned');
  document.getElementById('identity-occurrence-grid').replaceChildren();
  identitySelected.clear(); identityDetailFaces=[];
  document.getElementById('identity-page-status').textContent='Loading images…';
  try {
    await loadIdentitySorting();
    if(['queued','generating'].includes(entry.name_status)) watchIdentityName(entry.id);
  } catch(err) { document.getElementById('identity-page-status').textContent=`Could not load identity images: ${err.message || String(err)}`; }
}
const identitySelected=new Set();
let identityOrder=[], identityAnchor=null, identityDragged=[];
async function loadIdentitySorting() {
  const id=identityDetail.id, result=await api('/api/identity_occurrences',{identity_id:id});
  if(identityDetail?.id!==id) return;
  identityDetailFaces=result.faces || [];
  renderIdentitySorting();
}
function identitySetGrid(parent, tiles) {
  const grid=document.createElement('div'); grid.className='identity-gallery-grid';
  grid.append(...tiles); parent.appendChild(grid); identityGridObserver.observe(grid); layoutIdentityGrid(grid);
}
function identityDropTarget(element, target, number) {
  element.addEventListener('dragover',event=>{ event.preventDefault(); element.classList.add('drag-over'); });
  element.addEventListener('dragleave',()=>element.classList.remove('drag-over'));
  element.addEventListener('drop',async event=>{
    event.preventDefault(); element.classList.remove('drag-over');
    if(!identityDragged.length) return;
    const images=identityDragged; identityDragged=[];
    try {
      await api('/api/identity_sort',{identity_id:identityDetail.id,images,target,number});
      identitySelected.clear(); await loadIdentitySorting();
    } catch(err) { document.getElementById('identity-page-status').textContent=`Could not sort: ${err.message || String(err)}`; }
  });
}
function identitySortTile(face) {
  const card=identityTile(face,{label:face.image,details:[['Name',face.name || identityDetail.id],
    ['Same shoot',face.shoot ? String(face.shoot) : ''],['Burst shoot',face.burst ? String(face.burst) : '']],
    onClick:()=>{}});
  card.classList.toggle('selected',identitySelected.has(face.image)); card.draggable=true;
  card.addEventListener('click',event=>{
    if(event.shiftKey && identityAnchor) {
      const [a,b]=[identityOrder.indexOf(identityAnchor),identityOrder.indexOf(face.image)].sort((x,y)=>x-y);
      for(const image of identityOrder.slice(Math.max(0,a),b+1)) identitySelected.add(image);
    } else {
      identitySelected.has(face.image) ? identitySelected.delete(face.image) : identitySelected.add(face.image);
      identityAnchor=face.image;
    }
    for(const other of document.querySelectorAll('#identity-occurrence-grid .identity-card')) other.classList.toggle('selected',identitySelected.has(other.getAttribute('aria-label')));
    document.getElementById('identity-page-status').textContent=identitySelected.size ? `${identitySelected.size} selected. Drag onto a plate.` : '';
  });
  card.addEventListener('dragstart',event=>{
    identityDragged=identitySelected.has(face.image) ? [...identitySelected] : [face.image];
    event.dataTransfer.setData('text/identity-image',face.image); event.dataTransfer.effectAllowed='move';
  });
  return card;
}
function renderIdentitySorting() {
  const host=document.getElementById('identity-occurrence-grid'), plates=document.getElementById('identity-sort-plates');
  const faces=[...new Map(identityDetailFaces.map(face=>[face.image,face])).values()];
  const numbers=(list,key)=>[...new Set(list.map(face=>face[key]).filter(Boolean))].sort((a,b)=>a-b);
  host.replaceChildren(); plates.replaceChildren(); identityOrder=[];
  const plate=(label,target,number)=>{
    const button=document.createElement('button'); button.type='button'; button.className='identity-race-plate'; button.textContent=label;
    identityDropTarget(button,target,number); plates.appendChild(button);
  };
  plate('New Same Shoot','new_shoot'); plate('New Burst Shoot','new_burst');
  for(const n of numbers(faces,'shoot')) plate(`Same Shoot ${n}`,'shoot',n);
  for(const n of numbers(faces,'burst')) plate(`Burst Shoot ${n}`,'burst',n);
  plate('Unsorted','none');
  const section=(parent,title,list,target,number)=>{
    const box=document.createElement('section'); box.className='identity-set';
    const heading=document.createElement('h3'); heading.textContent=`${title} · ${list.total ?? list.length} image${(list.total ?? list.length)===1?'':'s'}`;
    identityDropTarget(heading,target,number); box.appendChild(heading); parent.appendChild(box);
    if(list.length) { identityOrder.push(...list.map(face=>face.image)); identitySetGrid(box,list.map(identitySortTile)); }
    return box;
  };
  const bursts=(parent,list)=>{ for(const n of numbers(list,'burst')) section(parent,`Burst Shoot ${n}`,list.filter(face=>face.burst===n),'burst',n); };
  for(const n of numbers(faces,'shoot')) {
    const inside=faces.filter(face=>face.shoot===n), loose=inside.filter(face=>!face.burst); loose.total=inside.length;
    bursts(section(host,`Same Shoot ${n}`,loose,'shoot',n),inside);
  }
  const outside=faces.filter(face=>!face.shoot);
  bursts(host,outside);
  const unsorted=outside.filter(face=>!face.burst);
  if(unsorted.length) section(host,'Unsorted',unsorted,'none');
  document.getElementById('identity-page-status').textContent=`${faces.length} image${faces.length===1?'':'s'} in this dataset. Click to select (Shift for a range), then drag onto a plate.`;
}
async function watchIdentityName(identityId) {
  while(identityDetail?.id===identityId && !document.getElementById('identity-detail-view').hidden) {
    await new Promise(resolve=>setTimeout(resolve,3000));
    if(identityDetail?.id!==identityId || document.getElementById('identity-detail-view').hidden) return;
    try {
      const response=await api('/api/identity_name_status',{identity_id:identityId}), naming=response.identity;
      identityDetail={...identityDetail,...naming,display:naming.name || identityDetail.id};
      document.getElementById('identity-detail-label').textContent=`${naming.race_category || 'Race unassigned'} · ${naming.name_status}`;
      if(naming.name_status==='named' && naming.name) {
        document.getElementById('identity-detail-title').textContent=naming.name;
        document.getElementById('identity-page-status').textContent=`Generated name assigned: ${naming.name}`;
        await loadIdentityGallery(); return;
      }
      if(naming.name_status==='error') {
        document.getElementById('identity-page-status').textContent=`Name generation failed: ${naming.name_error || 'Unknown error'}. Drop the identity onto its race plate to retry.`; return;
      }
      document.getElementById('identity-page-status').textContent='Generating a unique female first-and-last name…';
    } catch(err) { document.getElementById('identity-page-status').textContent=`Waiting for name-generation status: ${err.message || String(err)}`; }
  }
}
document.getElementById('identity-burst-shoot').addEventListener('click', async()=>{
  if(!identityDetail || !identityDetailFaces.length) { document.getElementById('identity-page-status').textContent='Wait for this identity’s images to load before tagging it.'; return; }
  const button=document.getElementById('identity-burst-shoot'), status=document.getElementById('identity-page-status');
  button.disabled=true; button.textContent='Assigning…'; status.textContent='Assigning the next Burst Shoot number…';
  try {
    const result=await api('/api/identity_burst_shoot',{image:identityDetailFaces[0].image,identity_id:identityDetail.id});
    const updated={...identityDetail,name:result.name,display:result.name}; identityDetail=updated;
    document.getElementById('identity-detail-title').textContent=result.name;
    document.getElementById('identity-detail-label').textContent='Burst shoot · sequential name reserved';
    button.hidden=true;
    await loadIdentityGallery();
    status.textContent=`Tagged and named ${result.name}. This sequence number is reserved for this identity.`;
  } catch(err) { status.textContent=`Could not tag as a Burst Shoot: ${err.message || String(err)}`; }
  finally { button.disabled=false; button.textContent='Mark as Burst Shoot'; }
});
document.getElementById('identity-scan-btn').addEventListener('click', async () => {
  const button=document.getElementById('identity-scan-btn'), status=document.getElementById('identity-page-status');
  if(!state.folder) { status.textContent='Load a dataset before scanning identities'; return; }
  button.disabled=true; button.textContent='Scanning…'; status.textContent='Matching faces locally; unreadable images will be skipped.';
  try {
    const data=await api('/api/identity_scan',{}); syncState(data); await loadIdentityGallery();
    const skipped=data.identity_scan_skipped || 0;
    status.textContent=skipped ? `Scan complete. ${skipped} image(s) skipped; first: ${data.identity_scan_errors?.[0]?.image} — ${data.identity_scan_errors?.[0]?.error}` : `${data.identity_status?.recurring || 0} recurring identities found.`;
  } catch(err) { status.textContent=`Identity scan failed: ${err.message || String(err)}`; }
  finally { button.disabled=false; button.textContent='Scan loaded dataset'; }
});
initHeadstart();
initialWorkspaceReady = initializeWorkspace();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            self._send_json({"instance_id": INSTANCE_ID, "startup_error": STARTUP_ERROR, "update": UPDATE_INFO})
            return
        if parsed.path == "/suggestion-tiers.js":
            import suggestion_tiers
            raw = ('const HS_TIER_RULES = ' + json.dumps(suggestion_tiers.RULES, ensure_ascii=True) + ';').encode('utf-8')
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/headstart.js":
            raw = Path(__file__).resolve().with_name('headstart.js').read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/node-library":
            raw = Path(__file__).resolve().with_name('node_library.html').read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/image-viewer":
            raw = Path(__file__).resolve().with_name('image_viewer.html').read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/":
            raw = INDEX_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/api/image":
            qs = urllib.parse.parse_qs(parsed.query)
            name = qs.get("name", [""])[0]
            if WORKSPACE.folder and name:
                img_path = (WORKSPACE.folder / name).resolve()
                if img_path.parent == WORKSPACE.folder and img_path.is_file():
                    # MIME databases vary by OS; browsers must receive JPEG
                    # and AVIF types even when those extensions are unknown.
                    ctype = {".jfif": "image/jpeg", ".avif": "image/avif"}.get(img_path.suffix.lower())
                    if ctype is None:
                        ctype, _ = mimetypes.guess_type(str(img_path))
                    data = img_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype or "application/octet-stream")
                    self.send_header("Cache-Control", "max-age=3600")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_error(404, "Image not found")
            return

        self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

        try:
            if self.path == "/api/identity_scan":
                self._send_json(WORKSPACE.scan_identities())
            elif self.path == "/api/identity_gallery":
                self._send_json({'identities': WORKSPACE.identity_gallery(), 'groups': WORKSPACE.identity_groups(),
                                 'reviews': WORKSPACE.identity_reviews()})
            elif self.path == "/api/identity_review":
                self._send_json(WORKSPACE.resolve_identity_review(body.get('identity_id'), body.get('promote')))
            elif self.path == "/api/identity_sort":
                self._send_json(WORKSPACE.sort_identity_images(body.get('identity_id'), body.get('images'), body.get('target'), body.get('number')))
            elif self.path == "/api/identity_group":
                self._send_json(WORKSPACE.add_identity_group(body.get('image'), body.get('identity_id')))
            elif self.path == "/api/identity_ungroup":
                self._send_json(WORKSPACE.remove_identity_group(body.get('group_id')))
            elif self.path == "/api/identity_occurrences":
                self._send_json({'faces': WORKSPACE.identity_occurrences(body.get('identity_id'))})
            elif self.path == "/api/identity_name":
                self._send_json(WORKSPACE.set_identity_name(body.get('image'), body.get('identity_id'), body.get('name', '')))
            elif self.path == "/api/identity_burst_shoot":
                self._send_json(WORKSPACE.mark_identity_burst_shoot(body.get('image'), body.get('identity_id')))
            elif self.path == "/api/identity_assign_race":
                self._send_json(WORKSPACE.assign_identity_race(body.get('image'), body.get('identity_id'), body.get('race_category')))
            elif self.path == "/api/identity_name_status":
                naming = identity.REGISTRY.identity_naming(body.get('identity_id'))
                if naming.get('name_status') == 'named':
                    with WORKSPACE.lock:
                        WORKSPACE._refresh_identity_captions_unlocked()
                self._send_json({'identity': naming})
            elif self.path == "/api/reboot":
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Reboot requires an application/json request.")
                if not isinstance(self.server, RestartableHTTPServer):
                    raise ValueError("Reboot is unavailable when the app is embedded in another server.")
                if not self.server.prepare_reboot():
                    raise ValueError("A reboot is already in progress.")
                # Workspace mutations are persisted as they occur; do not perform
                # a second full JSON rewrite here. Stop a potentially long InsightFace
                # request so ThreadingHTTPServer can drain and relaunch promptly.
                identity.SCANNER.cancel()
                try:
                    self._send_json({"instance_id": INSTANCE_ID})
                finally:
                    self.server.begin_reboot()
            elif self.path == "/api/load":
                self._send_json(WORKSPACE.load_folder(body.get("folder", "")))
            elif self.path == "/api/state":
                self._send_json(WORKSPACE.get_summary())
            elif self.path == "/api/pose_workflow_suggestions":
                self._send_json(WORKSPACE.pose_workflow_suggestions_batch(body.get('folder'), body.get('images'), body.get('node_id'), bool(body.get('editing', False)), body.get('model_path'), body.get('tab', 'pose')))
            elif self.path == "/api/node_options":
                tab = body.get("tab", "camera")
                node_id = body.get("node_id", "")
                sample_img = body.get("sample_image", "")
                images = body.get("images", [])
                if not isinstance(images, list) or any(not isinstance(img, str) for img in images):
                    raise ValueError("Invalid image selection")
                self._send_json(WORKSPACE.get_node_options(tab, node_id, sample_img, images, bool(body.get("editing", False))))
            elif self.path == "/api/apply":
                self._send_json(
                    WORKSPACE.apply_option(
                        body.get("tab", "camera"),
                        body.get("node_id", ""),
                        body.get("option_id", ""),
                        body.get("images", []),
                        body.get("surface_text"),
                    )
                )
            elif self.path == "/api/camera_shot_modifier":
                self._send_json(WORKSPACE.set_camera_shot(body.get('folder'), body.get('images'), body.get('shot'), body.get('require_visible', False)))
            elif self.path == "/api/grab_plate":
                self._send_json({"target": GRAB_PLATE_SETTINGS.set(body.get("target", ""))})
            elif self.path == "/api/support_plates":
                op = body.get("operation", "save")
                scope = body.get("scope", "")
                if op == "save":
                    plates = SUPPORT_PLATE_SETTINGS.save(scope, body.get("phrase", ""), body.get("label"), body.get("id"))
                elif op == "delete":
                    plates = SUPPORT_PLATE_SETTINGS.delete(scope, body.get("id", ""))
                else:
                    raise ValueError("Invalid support plate operation.")
                self._send_json({"scope": scope, "plates": plates})
            elif self.path == "/api/framing_wording":
                self._send_json(WORKSPACE.framing_wording.set(body.get("cropped")))
            elif self.path == "/api/reset_archetype_order":
                self._send_json(WORKSPACE.reset_archetype_order(body.get("node_id")))
            elif self.path == "/api/group_module_save":
                self._send_json(WORKSPACE.save_group_module(body.get("stage"), body.get("label"),
                    body.get("caption"), body.get("pair_only"), body.get("id", ""), body.get("counts"), body.get("contexts"), body.get("model_specific"), body.get("singular", ""), body.get("plural", ""), body.get("parent_id"), body.get("number_forms"), body.get("pose_module"), body.get("pose_text"), body.get("pose_only")))
            elif self.path == "/api/group_action_v2_save":
                self._send_json(WORKSPACE.save_group_action_v2(body.get('draft')))
            elif self.path == "/api/group_action_v2_preview":
                self._send_json(WORKSPACE.action_v2_preview(body.get('text', ''), body.get('actor', 'together'), body.get('count', 2), body.get('performers'), body.get('target', 'each_other'), body.get('quoted'), body.get('words'), True, body.get('possessive', False), body.get('template'), body.get('mode', 'one')))
            elif self.path == "/api/group_action_v2_apply":
                self._send_json(WORKSPACE.action_v2_apply(body.get('images'), body.get('stage'), body.get('id'), body.get('mode'), body.get('performers'), body.get('target', 'each_other'), body.get('quoted'), body.get('words'), body.get('expected', {}), body.get('detail_physical')))
            elif self.path == "/api/group_builtin_action_delete":
                self._send_json(WORKSPACE.set_builtin_action_deleted(body.get('id', ''), body.get('deleted')))
            elif self.path == "/api/group_pose_module":
                self._send_json(WORKSPACE.set_group_pose_module(body.get('id', ''), body.get('enabled'), body.get('images', [])))
            elif self.path == "/api/group_workshop_preview":
                self._send_json(WORKSPACE.preview_group_workshop(body.get('image', ''), body.get('draft', {}), body.get('performers'), body.get('number_mode', 'one')))
            elif self.path == "/api/action_groups":
                self._send_json(WORKSPACE.update_action_groups(body.get('stage'), body.get('operation'),
                    body.get('group_id', ''), body.get('label', ''), body.get('color', ''), body.get('plate_id', '')))
            elif self.path == "/api/group_module_delete":
                self._send_json(WORKSPACE.delete_group_module(body.get("stage"), body.get("id")))
            elif self.path == "/api/group_route":
                self._send_json(WORKSPACE.route_group(body.get("images", []), body.get("enabled")))
            elif self.path == "/api/suggestion_caption":
                self._send_json(WORKSPACE.suggestion_caption(body.get('image', '')))
            elif self.path == "/api/suggestion_captions":
                self._send_json(WORKSPACE.suggestion_captions(body.get('images'), body.get('folder')))
            elif self.path == "/api/suggestion_predict":
                self._send_json(WORKSPACE.predict_suggestions(body.get('image', ''), body.get('model_path', '')))
            elif self.path == "/api/headstart_check_model":
                model_path = body.get('model_path')
                if not isinstance(model_path, str) or not model_path.strip(): raise ValueError('Enter a trained model path')
                job_id = body.get('job_id')
                if not isinstance(job_id, str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,100}', job_id): raise ValueError('Invalid Head Start job')
                self._send_json(SUGGESTER.request({'operation': 'check_model', 'model_path': model_path.strip(), 'job_id': job_id}))
            elif self.path == "/api/headstart_prepare_vectors":
                self._send_json(WORKSPACE.prepare_headstart_vectors(body.get('images'), body.get('source'), body.get('model_path'), body.get('folder'), body.get('job_id')))
            elif self.path == "/api/headstart_release_worker":
                job_id = body.get('job_id')
                if not isinstance(job_id, str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,100}', job_id): raise ValueError('Invalid Head Start job')
                SUGGESTER.release_headstart(job_id)
                self._send_json({'released': True})
            elif self.path == "/api/headstart_saved_predictions":
                self._send_json(WORKSPACE.saved_headstart_predictions(body.get('images'), body.get('model_path'), body.get('folder')))
            elif self.path == "/api/suggestion_predict_batch":
                self._send_json(WORKSPACE.predict_suggestions_batch(body.get('images'), body.get('model_path'), body.get('folder'), body.get('job_id')))
            elif self.path == "/api/suggestion_lock":
                self._send_json(WORKSPACE.update_suggestion_lock(body.get('image'), body.get('field'), body.get('text'), body.get('source'), body.get('remove', False), body.get('replace'), body.get('folder'), body.get('expected_locks'), body.get('expected_trigger')))
            elif self.path == "/api/suggestion_lock_batch":
                self._send_json(WORKSPACE.update_suggestion_locks_batch(body.get('folder'), body.get('updates')))
            elif self.path == "/api/suggestion_flip_side":
                self._send_json(WORKSPACE.flip_suggestion_side(body.get('folder'), body.get('image'), body.get('field'), body.get('text'), body.get('expected_locks')))
            elif self.path == "/api/learning_status":
                self._send_json(learning_pool.stats())
            elif self.path == "/api/learning_progress":
                self._send_json(LEARNING_PROGRESS.snapshot(body.get('progress_id')))
            elif self.path == "/api/learning_add_folder":
                with WORKSPACE.lock:
                    if not WORKSPACE.folder: raise ValueError('Load an image folder first')
                    folder = str(WORKSPACE.folder)
                    count = learning_pool.register_folder(folder)
                if not count: raise ValueError(f'No non-empty matching .txt captions found next to images in {folder}. For example, photo.jpg needs photo.txt in the same folder.')
                self._send_json({'added': count, **learning_pool.stats()})
            elif self.path == "/api/learning_generate_vectors":
                def generate(update):
                    with WORKSPACE.lock:
                        if not WORKSPACE.folder: raise ValueError('Load an image folder first')
                        folder = str(WORKSPACE.folder)
                        paired = learning_pool.register_folder(folder, progress=lambda done, total: update({'percent': 3 * done / total, 'stage': f'Checking captions: {done}/{total}'}))
                    result = SUGGESTER.request({'operation':'generate_vectors', 'model_path':str(learning_pool.database_model()), 'folder':folder}, on_progress=update)
                    return {**result, 'captioned_in_folder': paired}
                self._send_json(run_learning_job(body, 'vectors', generate))
            elif self.path == "/api/learning_import_cache":
                with WORKSPACE.lock:
                    if not WORKSPACE.folder: raise ValueError('Load the original image folder first')
                    folder = str(WORKSPACE.folder)
                self._send_json(SUGGESTER.request({'operation':'import_legacy', 'model_path':str(learning_pool.database_model()), 'folder':folder, 'confirmed':body.get('confirmed')}))
            elif self.path == "/api/suggestion_train":
                path = body.get('model_path')
                if not isinstance(path, str) or not path.strip(): raise ValueError('Enter a trained model path')
                if os.path.normcase(os.path.abspath(path.strip())) != os.path.normcase(str(learning_pool.database_model())):
                    raise ValueError(f'Retraining uses the central model: {learning_pool.database_model()}')
                minimum = body.get('min_count', 3)
                if isinstance(minimum, bool) or not isinstance(minimum, int) or not 2 <= minimum <= 100:
                    raise ValueError('Minimum examples must be between 2 and 100')
                def train(update):
                    with WORKSPACE.lock:
                        folder = str(WORKSPACE.folder) if WORKSPACE.folder else None
                        paired = learning_pool.register_folder(folder, progress=lambda done, total: update({'percent': 3 * done / total, 'stage': f'Checking captions: {done}/{total}'})) if folder else 0
                    if not learning_pool.stats()['examples']:
                        checked = f'Folder checked: {folder}. ' if folder else 'No image folder is loaded. '
                        raise ValueError(checked + 'No non-empty .txt captions matched images. Put a same-named .txt beside each image, or export captions in that image folder. Images and captions do not belong in the trusted-model folder.')
                    result = SUGGESTER.request({'operation':'train', 'model_path':path.strip(), 'min_count':minimum}, on_progress=update)
                    return {**result, 'captioned_in_folder': paired, 'checked_folder': folder}
                self._send_json(run_learning_job(body, 'train', train))
            elif self.path == "/api/singleton_action_save":
                self._send_json(WORKSPACE.save_singleton_action(body.get('label'), body.get('caption'), body.get('second_caption', ''), body.get('id', ''), body.get('silent_name'), body.get('clothing_items'), body.get('body_parts')))
            elif self.path == "/api/singleton_action_hide":
                with WORKSPACE.lock:
                    if not WORKSPACE.folder: raise ValueError('Load a folder before editing action plates')
                    GROUP_MODULE_SETTINGS.hide_singleton_action(body.get('id'), body.get('hidden'), WORKSPACE.folder)
                    self._send_json(WORKSPACE._get_summary_unlocked())
            elif self.path == "/api/singleton_action_variants":
                if body.get('singleton_mode') not in ('one', 'two'): raise ValueError('Invalid action wording')
                self._send_json(WORKSPACE.set_pose_action_tags(body.get('images', []), body.get('option_id', ''), 'add', body.get('singleton_mode'), body.get('variant_choices'), True, inspect_clothing=bool(body.get('inspect_clothing', False)), inspect_body_parts=bool(body.get('inspect_body_parts', False))))
            elif self.path == "/api/pose_action_tag":
                self._send_json(WORKSPACE.set_pose_action_tags(body.get("images", []), body.get("option_id", ""), body.get("operation", "add"), body.get('singleton_mode'), body.get('variant_choices'), clothing_item=body.get('clothing_item'), search_preview=body.get('search_preview', False), search_expected=body.get('search_expected'), body_part=body.get('body_part')))
            elif self.path == "/api/pose_action_batch":
                self._send_json(WORKSPACE.set_pose_action_batch(body.get("images", []), body.get("option_id", "")))
            elif self.path == "/api/group_male_positions":
                self._send_json(WORKSPACE.set_group_male_positions(body.get('images', []), body.get('stage', ''),
                    body.get('operation', ''), body.get('axis', ''), body.get('position', ''), body.get('allow_reaxis', False)))
            elif self.path == "/api/group_variant_options":
                if body.get('kind') == 'action_detail':
                    self._send_json(WORKSPACE.set_group_action_detail_tags(body.get('images', []), body.get('stage', ''),
                        body.get('option_id', ''), 'add', body.get('detail_physical'), body.get('performers'), body.get('number_mode'), variant_choices=body.get('variant_choices'), inspect_variants=True))
                elif body.get('kind') == 'macro_interaction':
                    self._send_json(WORKSPACE.group_batch(body.get('images', []), body.get('stage', ''), 'choose',
                        body.get('option_id'), allow_truncate=body.get('allow_truncate', False), show_all=body.get('show_all', False), variant_choices=body.get('variant_choices'), inspect_variants=True))
                else:
                    raise ValueError('Invalid interaction variant request')
            elif self.path == "/api/group_action_detail_tag":
                self._send_json(WORKSPACE.set_group_action_detail_tags(body.get('images', []), body.get('stage', ''), body.get('option_id', ''), body.get('operation', 'add'), body.get('detail_physical'), body.get('performers'), body.get('number_mode'), body.get('variant_choices')))
            elif self.path == "/api/group_batch":
                self._send_json(WORKSPACE.group_batch(body.get("images", []), body.get("stage", ""),
                    body.get("operation", ""), body.get("value"), body.get("scope", ""),
                    body.get("index"), body.get("key", ""), body.get("allow_truncate", False), body.get("show_all", False), body.get("detail_physical"), body.get("detail_classifications"), body.get("simple_caption", False), body.get("variant_choices")))
            elif self.path == "/api/group_save":
                self._send_json(WORKSPACE.save_group(body.get("image", ""), body.get("details")))
            elif self.path == "/api/group_reset":
                self._send_json(WORKSPACE.reset_group(body.get("images", [])))
            elif self.path == "/api/beauty_wording":
                wording, y_choices, custom_labels, z_choices = appearance.set_custom_beauty_option(body.get("group", ""), body.get("label", ""), body.get("wording", ""), body.get("y_choices", []), body.get("display_label", ""), body.get("z_choices", []))
                self._send_json({"custom_wording": wording, "custom_y_choices": y_choices, "custom_labels": custom_labels, "custom_z_choices": z_choices})
            elif self.path == "/api/subject_label":
                self._send_json(WORKSPACE.set_subject_label(body.get("tab", ""), body.get("group", ""),
                    body.get("label", ""), body.get("images", []), bool(body.get("remove", False)),
                    search_preview=body.get('search_preview', False), search_expected=body.get('search_expected'), y_value=body.get('y_value'), z_value=body.get('z_value')))
            elif self.path == "/api/group_race_skin":
                self._send_json(WORKSPACE.group_race_skin(body.get('image', ''), body.get('operation', ''),
                    body.get('slot', ''), body.get('field', ''), body.get('label', ''), body.get('axis', ''), body.get('confirmed', False), body.get('amount'), body.get('expected_count')))
            elif self.path == "/api/subject_reset":
                self._send_json(WORKSPACE.reset_subject_labels(body.get("tab", ""), body.get("images", [])))
            elif self.path == "/api/reset":
                self._send_json(
                    WORKSPACE.reset_images(
                        body.get("tab", "camera"),
                        body.get("images", []),
                        body.get("target_node"),
                    )
                )
            elif self.path == "/api/copy_tags":
                self._send_json(WORKSPACE.copy_image_tags(body.get("folder", ""), body.get("source", ""), body.get("images", [])))
            elif self.path == "/api/undo":
                self._send_json(WORKSPACE.undo())
            elif self.path == "/api/head_tilt":
                self._send_json(WORKSPACE.set_head_tilt(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/shoulder_rotation":
                self._send_json(WORKSPACE.set_shoulder_rotation(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/standing_lift_mechanics":
                self._send_json(WORKSPACE.set_standing_lift_mechanics(body.get("images", []), body.get("key", ""),
                    body.get("value", ""), body.get("editing", False), body.get("node_id", "standing_lift_height")))
            elif self.path == "/api/knee_up_knees_visible":
                self._send_json(WORKSPACE.set_knee_up_knees_visible(body.get("images", []), body.get("enabled"),
                    bool(body.get("editing", False)), body.get("node_id", "standing_leg_details")))
            elif self.path == "/api/standing_wall_braced":
                self._send_json(WORKSPACE.set_standing_wall_braced(body.get("images", []), body.get("enabled"),
                    bool(body.get("editing", False)), body.get("node_id", "standing_lift_height")))
            elif self.path == "/api/sitting_hip_sit_edge":
                self._send_json(WORKSPACE.set_sitting_hip_sit_edge(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/crouch_glute_shelf":
                self._send_json(WORKSPACE.set_crouch_glute_shelf(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/sitting_crossed_under_thigh":
                self._send_json(WORKSPACE.set_sitting_crossed_under_thigh(body.get("images", []), body.get("enabled"),
                    bool(body.get("editing", False)), body.get("node_id", "sitting_crossed_module")))
            elif self.path == "/api/standing_foot_lift":
                self._send_json(WORKSPACE.set_standing_foot_lift(body.get("images", []), body.get("value", ""), body.get("editing", False), body.get("node_id", "standing_distal_orientation")))
            elif self.path == "/api/pose_motion":
                self._send_json(WORKSPACE.set_pose_motion(body.get("images", []), body.get("key", ""), body.get("enabled"),
                    body.get("editing", False), body.get("node_id", "standing_archetype")))
            elif self.path == "/api/sitting_quarantine":
                self._send_json(WORKSPACE.set_sitting_quarantine(body.get("images", []), body.get("enabled")))
            elif self.path == "/api/torso_bent_laterally":
                self._send_json(WORKSPACE.set_torso_bent_laterally(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/torso_support_arm_bent":
                self._send_json(WORKSPACE.set_torso_support_arm_bent(body.get("images", []), body.get("enabled"), bool(body.get("editing", False))))
            elif self.path == "/api/pelvis_side_sway":
                self._send_json(WORKSPACE.set_pelvis_side_sway(body.get("images", []), body.get("enabled"), body.get("editing", False)))
            elif self.path == "/api/replace_staged_previous":
                self._send_json(WORKSPACE.replace_staged_previous(body.get("folder"), body.get("image"),
                    body.get("tab"), body.get("node_id"), body.get("option_id")))
            elif self.path == "/api/return_to_previous_selection":
                self._send_json(WORKSPACE.return_to_previous_selection(body.get("image", ""),
                    body.get("tab", ""), body.get("node_id", "")))
            elif self.path == "/api/send_back":
                self._send_json(WORKSPACE.send_back(body.get("tab", ""), body.get("images", [])))
            elif self.path == "/api/lexical_suggestions":
                self._send_json(WORKSPACE.lexical_suggestions(body.get('folder'), body.get('image'), body.get('model_path'), body.get('model_version')))
            elif self.path == "/api/node_library_catalog":
                self._send_json(node_library.catalog(GROUP_MODULE_SETTINGS.get()))
            elif self.path == "/api/headstart_search_archetype":
                self._send_json(WORKSPACE.headstart_search_archetype(body.get('folder'), body.get('image'), body.get('node'), body.get('option_id'), bool(body.get('preview', False)), body.get('expected')))
            elif self.path == "/api/headstart_leg_workflow":
                self._send_json(WORKSPACE.headstart_leg_workflow(body.get('folder'), body.get('image'), body.get('steps'), body.get('signature'), bool(body.get('apply', False))))
            elif self.path == "/api/headstart_remove_side_sway":
                self._send_json(WORKSPACE.headstart_remove_side_sway(body.get('folder'), body.get('image'), body.get('expected_locks')))
            elif self.path == "/api/headstart_remove_archetype":
                self._send_json(WORKSPACE.headstart_remove_archetype(body.get('folder'), body.get('image'), body.get('archetype'), bool(body.get('preview', False)), body.get('expected')))
            elif self.path == "/api/headstart_search_composition":
                self._send_json(WORKSPACE.headstart_search_composition(body.get('folder'), body.get('image'), body.get('node'), body.get('option_id'), bool(body.get('preview', False)), body.get('expected')))
            elif self.path == "/api/headstart_search_production":
                self._send_json(WORKSPACE.headstart_search_production(body.get('folder'), body.get('image'), body.get('node'), body.get('option_id'), bool(body.get('preview', False)), body.get('expected')))
            elif self.path == "/api/node_library_dutch_angle":
                self._send_json(WORKSPACE.library_apply_dutch_angle(body.get('folder'), body.get('image'), body.get('node'), body.get('expected_locks')))
            elif self.path == "/api/node_library_side_sway":
                self._send_json(WORKSPACE.library_add_side_sway(body.get('folder'), body.get('image'), body.get('expected_locks')))
            elif self.path == "/api/inline_catalog":
                self._send_json(WORKSPACE.get_inline_catalog(body.get("image", "")))
            elif self.path == "/api/image_choices":
                self._send_json(WORKSPACE.get_image_choices(body.get("image", "")))
            elif self.path == "/api/edit_choice":
                self._send_json(WORKSPACE.edit_choice(body.get("image", ""), body.get("tab", ""),
                                                       body.get("node_id", ""), body.get("option_id", ""), body.get("surface_text")))
            elif self.path == "/api/compile":
                img = body.get("image", "")
                rec = WORKSPACE.data.get(img, _default_image_record())
                self._send_json(trees.compile_all_fields(_caption_state(rec)))
            elif self.path == "/api/duplicate_names_preview":
                self._send_json(WORKSPACE.preview_duplicate_names())
            elif self.path == "/api/duplicate_names_rename":
                if not SUGGESTER.lock.acquire(blocking=False):
                    raise ValueError('Wait for the image suggestion or learning operation to finish before renaming.')
                try:
                    with LEARNING_PROGRESS.lock:
                        if LEARNING_PROGRESS.state and LEARNING_PROGRESS.state['status'] == 'running':
                            raise ValueError('Wait for the learning operation to finish before renaming.')
                        self._send_json(WORKSPACE.rename_duplicate_names(body.get('token', '')))
                finally:
                    SUGGESTER.lock.release()
            elif self.path == "/api/export":
                self._send_json(WORKSPACE.export_txt())
            else:
                self.send_error(404)
        except Exception as e:
            raw = str(e).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)


class RestartableHTTPServer(ThreadingHTTPServer):
    # Wait for in-flight requests to finish and save before replacing Python.
    daemon_threads = False
    # On Windows, "reuse address" lets a second copy share a port without any
    # error, and the browser may then keep talking to the older one.
    allow_reuse_address = os.name != 'nt'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._reboot_lock = threading.Lock()
        self.reboot_requested = False

    def prepare_reboot(self):
        with self._reboot_lock:
            if self.reboot_requested:
                return False
            self.reboot_requested = True
            return True

    def begin_reboot(self):
        # shutdown must run in a different thread from serve_forever.
        threading.Thread(target=self.shutdown, daemon=True).start()


def _start_server(address, attempts=20, delay=0.5):
    """Bind the port, allowing a moment for a restarting copy to let go of it."""
    for attempt in range(attempts):
        try:
            return RestartableHTTPServer(address, Handler)
        except OSError:
            if attempt == attempts - 1:
                raise SystemExit(
                    f"CaptionX could not start: port {address[1]} is already in use. Another copy is "
                    "probably still running. Close all of its windows (or end python in Task Manager), "
                    "then start it again.")
            time.sleep(delay)


def main():
    global STARTUP_ERROR, UPDATE_INFO
    parser = argparse.ArgumentParser(description="CaptionX dataset captioning app")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    folder = os.environ.pop(_REBOOT_FOLDER_ENV, "")
    try:
        outcome = json.loads(os.environ.pop(_REBOOT_UPDATE_ENV, "") or "{}")
    except ValueError:
        outcome = {}
    version = app_update.installed_version()
    UPDATE_INFO = {**version, **outcome} if version else None
    if folder:
        try:
            WORKSPACE.load_folder(folder, build_summary=False)
        except Exception as exc:
            STARTUP_ERROR = f"Could not reopen {folder}: {exc}"
            print(STARTUP_ERROR, file=sys.stderr, flush=True)
    server = _start_server((args.host, args.port))
    print(f"CaptionX running at http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        if server.reboot_requested:
            # server_close() joins every request thread, so one stuck handler
            # would block the reboot forever (changing block_on_close this late
            # has no effect). Close only the listening socket; exec replaces
            # the remaining threads.
            print('Reboot: HTTP listener stopped', flush=True)
            server.socket.close()
        else:
            server.server_close()
        SUGGESTER.close()
        if server.reboot_requested:
            print('Reboot: worker shutdown complete', flush=True)
    if server.reboot_requested:
        identity.SCANNER.close()  # atexit handlers do not run across exec.
        # Let an in-progress save finish, but never hang on a stuck request.
        if not WORKSPACE.lock.acquire(timeout=30):
            print('Reboot: workspace still busy after 30s; restarting anyway', flush=True)
        folder = str(WORKSPACE.folder) if WORKSPACE.folder else ""
        if folder:
            os.environ[_REBOOT_FOLDER_ENV] = folder
        print('Reboot: checking for updates', flush=True)
        try:
            outcome = app_update.update()
        except Exception as exc:  # An update problem must never stop the restart.
            outcome = {"status": "failed", "message": f"Not updated: {exc}"}
        print(f"Reboot: {outcome['message']}", flush=True)
        os.environ[_REBOOT_UPDATE_ENV] = json.dumps(outcome)
        # Preserve the original interpreter, module/script and command-line
        # flags; exec keeps the same console and process on POSIX systems.
        original = getattr(sys, "orig_argv", None)
        argv = [sys.executable, *(original[1:] if original else sys.argv)]
        print("Rebooting CaptionX…", flush=True)
        os.execv(sys.executable, argv)


if __name__ == "__main__":
    main()