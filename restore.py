import copy
import json
import os
import shutil
from pathlib import Path
import trees

try:
    import extensions  # noqa: F401
except ImportError:
    pass

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
CAMERA_FLOW = {
    "primary_framing",
    "secondary_crop",
    "camera_azimuth_bracket",
    "camera_azimuth_detail",
    "camera_elevation_group",
    "camera_elevation_tier",
    "camera_perspective",
    "secondary_figure",
    "secondary_figure_detail",
    "composition_axis_and_frame",
    "composition_placement",
    "composition_size",
}
CAMERA_START = "primary_framing"
POSE_START = "entry_profile"
ALL_VALID_NODES = set(getattr(trees, "NODE_BUILDERS", {}).keys()) | CAMERA_FLOW | {POSE_START, "DONE"}

VIS_HELPER_KEYS = {
    "head_visible", "torso_visible", "pelvis_visible", "glutes_visible",
    "thighs_visible", "knees_visible", "shins_visible", "feet_visible",
    "arms_visible", "hands_visible", "is_flush_side_view",
}


def clean_path(raw: str) -> Path:
    s = raw.strip()
    if s.startswith("&"):
        s = s[1:].strip()
    return Path(s.strip('"').strip("'")).expanduser().resolve()


def build_entry_profile_node() -> dict:
    profiles = trees.get_entry_profiles()
    return {
        "id": POSE_START,
        "options": [
            {"id": p["id"], "updates": copy.deepcopy(p["initial_state"])}
            for p in profiles
        ],
    }


def get_tab_node(tab: str, node_id: str, state: dict) -> dict:
    if node_id == "DONE":
        return {"id": "DONE", "options": []}
    if tab == "pose" and node_id == POSE_START:
        return build_entry_profile_node()
    return trees.get_node(node_id, state)


def advance_tab_node(tab: str, current_node_id: str, state: dict) -> str:
    if tab == "camera":
        nxt = trees.resolve_next_node_id(current_node_id, state)
        if nxt in CAMERA_FLOW:
            return nxt
        if current_node_id == "camera_perspective":
            return "secondary_figure"
        return "DONE"
    else:
        if current_node_id == POSE_START:
            pf = state.get("posture_family", "standing")
            mapping = {
                "standing": "standing_archetype",
                "bending_over": "bending_over_archetype",
                "nadir_undershot": "nadir_undershot_archetype",
                "crouching": "crouching_archetype",
                "kneeling": "kneeling_archetype",
                "sitting": "sitting_archetype",
                "straddling": "straddling_archetype",
                "lying_back": "lying_on_back_archetype",
                "lying_side": "lying_on_side_archetype",
                "lying_stomach": "lying_on_stomach_archetype",
            }
            return mapping.get(pf, "standing_archetype")
        nxt = trees.resolve_next_node_id(current_node_id, state)
        if nxt in CAMERA_FLOW or nxt == "DONE":
            return "DONE"
        return nxt


def walk_tab_from_state(tab: str, state: dict) -> str:
    start = CAMERA_START if tab == "camera" else POSE_START
    if not state:
        return start
    if tab == "pose" and not state.get("posture_family"):
        return POSE_START
    if tab == "camera" and not state.get("framing"):
        return CAMERA_START

    # Check if state was pre-populated with full initial_state defaults
    profiles = trees.get_entry_profiles()
    pf = state.get("posture_family", "standing")
    prof = next((p for p in profiles if p["initial_state"].get("posture_family") == pf), profiles[0] if profiles else None)
    init_st = prof["initial_state"] if prof else {}

    cur = start
    visited = []
    while cur and cur != "DONE" and cur not in visited:
        visited.append(cur)
        if cur == POSE_START:
            cur = advance_tab_node("pose", cur, state)
            continue
        if cur == CAMERA_START:
            if state.get("framing"):
                cur = advance_tab_node("camera", cur, state)
                continue
            break

        try:
            node_def = get_tab_node(tab, cur, state)
        except Exception:
            break

        options = node_def.get("options", [])
        if not options:
            break

        # Match option ignoring secondary visibility flags that downstream nodes may override
        matched_opt = None
        for opt in options:
            ups = opt.get("updates", {})
            if not ups:
                continue
            primary_ups = {k: v for k, v in ups.items() if k not in VIS_HELPER_KEYS} or ups
            if all(k in state and state[k] == v for k, v in primary_ups.items()):
                matched_opt = opt
                break

        if not matched_opt:
            break

        cur = advance_tab_node(tab, cur, state)

    return cur


def find_image_records_recursively(obj, actual_images: list[str]) -> dict[str, dict]:
    exact = set(actual_images)
    lower_map = {f.lower(): f for f in actual_images}
    stem_map = {Path(f).stem.lower(): f for f in actual_images}

    def match_name(k) -> str | None:
        if not isinstance(k, str):
            return None
        base = os.path.basename(k.strip())
        if base in exact:
            return base
        if base.lower() in lower_map:
            return lower_map[base.lower()]
        stem = Path(base).stem.lower()
        if stem in stem_map:
            return stem_map[stem]
        return None

    found: dict[str, dict] = {}

    def walk(node):
        if isinstance(node, dict):
            # Check if this dict itself maps image names -> records
            local_matches = {}
            for k, v in node.items():
                m = match_name(k)
                if m and isinstance(v, dict):
                    local_matches[m] = v
            if local_matches:
                for m, v in local_matches.items():
                    # Prefer records with non-empty state
                    if m not in found or (v.get("state") or len(v) > 2):
                        found[m] = v
            # Also recurse into child dicts/lists
            for k, v in node.items():
                if match_name(k) is None and isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    for fk in ("filename", "file", "image", "name", "path", "id"):
                        m = match_name(item.get(fk))
                        if m:
                            found[m] = item
                            break
                    else:
                        walk(item)

    walk(obj)
    return found


def build_workspace_record(raw_rec: dict) -> dict:
    # 1. Extract state dictionary
    st = {}
    for st_key in ("state", "current_state", "pose_state", "values", "data", "answers"):
        if isinstance(raw_rec.get(st_key), dict):
            st = copy.deepcopy(raw_rec[st_key])
            break
    if not st:
        meta_keys = {
            "camera_node_id", "pose_node_id", "camera_node", "pose_node",
            "node_id", "current_node", "current_node_id", "step_id", "current_step", "step", "node",
            "history", "done", "completed", "status", "filename", "file", "name", "path",
            "camera_group_id", "camera_group_label", "pose_group_id", "pose_group_label",
        }
        st = {k: copy.deepcopy(v) for k, v in raw_rec.items() if k not in meta_keys and not isinstance(v, (dict, list))}

    # Replay choices/history if present
    choices = raw_rec.get("choices") or raw_rec.get("decisions") or raw_rec.get("selections")
    if isinstance(choices, dict):
        for nid, oid in choices.items():
            try:
                nd = get_tab_node("pose" if nid == POSE_START else "camera", nid, st)
                opt = next((o for o in nd.get("options", []) if o["id"] == oid), None)
                if opt:
                    st.update(copy.deepcopy(opt.get("updates", {})))
            except Exception:
                pass

    # 2. Extract any explicit node IDs
    c_node = raw_rec.get("camera_node_id") or raw_rec.get("camera_node")
    p_node = raw_rec.get("pose_node_id") or raw_rec.get("pose_node")
    if c_node not in ALL_VALID_NODES:
        c_node = None
    if p_node not in ALL_VALID_NODES:
        p_node = None

    # Check for single-DAG node ID under any key name
    single_node = None
    for k, v in raw_rec.items():
        if k in ("camera_node_id", "pose_node_id", "camera_node", "pose_node", "state"):
            continue
        if isinstance(v, str) and v in ALL_VALID_NODES:
            single_node = v
            break
    if raw_rec.get("done") is True or raw_rec.get("completed") is True or raw_rec.get("status") == "DONE":
        single_node = "DONE"

    walked_cam = walk_tab_from_state("camera", st)
    walked_pose = walk_tab_from_state("pose", st)

    if single_node == "DONE":
        c_node = "DONE"
        p_node = "DONE"
    elif single_node:
        if single_node in CAMERA_FLOW:
            c_node = c_node or single_node
            # In single-DAG flow, azimuth/elevation/perspective/composition come AFTER pose
            if single_node not in ("primary_framing", "secondary_crop"):
                p_node = p_node or (walked_pose if walked_pose != POSE_START else "DONE")
            else:
                p_node = p_node or walked_pose
        else:
            p_node = p_node or single_node
            c_node = c_node or walked_cam

    # If c_node/p_node were missing or reset to start while `st` has progressed, use walked nodes
    if not c_node or (c_node == CAMERA_START and walked_cam != CAMERA_START):
        c_node = walked_cam
    if not p_node or (p_node == POSE_START and walked_pose != POSE_START):
        p_node = walked_pose

    return {
        "state": st,
        "camera_node_id": c_node or CAMERA_START,
        "pose_node_id": p_node or POSE_START,
    }


def main():
    print("=== CaptionX Session -> .pose_workspace.json Restorer ===\n")
    p1 = clean_path(input("1) Drag & drop your pose caption session JSON here and press Enter:\n> "))
    p2 = clean_path(input("\n2) Drag & drop your .pose_workspace.json (or dataset folder) here and press Enter:\n> "))

    if p2.is_dir():
        folder = p2
        dst_file = folder / ".pose_workspace.json"
        src_file = p1
    elif p1.is_dir():
        folder = p1
        dst_file = folder / ".pose_workspace.json"
        src_file = p2
    elif p1.name == ".pose_workspace.json" and p2.name != ".pose_workspace.json":
        dst_file = p1
        src_file = p2
        folder = dst_file.parent
    else:
        src_file = p1
        dst_file = p2
        folder = dst_file.parent

    if not src_file.is_file():
        print(f"\n[Error] Source file not found: {src_file}")
        input("Press Enter to exit...")
        return

    actual_images = sorted(
        f.name for f in folder.iterdir()
        if f.is_file() and f.suffix.lower() in IMAGE_EXTS
    )
    print(f"\nDataset folder: {folder} ({len(actual_images)} images on disk)")
    print(f"Reading session source: {src_file}")

    raw_src = json.loads(src_file.read_text(encoding="utf-8"))
    if isinstance(raw_src, dict):
        print(f"Source top-level keys (first 8): {list(raw_src.keys())[:8]}")

    matched_records = find_image_records_recursively(raw_src, actual_images)
    print(f"Matched {len(matched_records)} / {len(actual_images)} images in source JSON.")

    if not matched_records:
        print("\n[Error] Could not match any image filenames from that folder inside the source JSON!")
        input("Press Enter to exit...")
        return

    sample_img, sample_raw = next(iter(matched_records.items()))
    print(f"Sample raw record for '{sample_img}' keys: {list(sample_raw.keys())[:10]}")

    out_data: dict[str, dict] = {}
    cam_counts: dict[str, int] = {}
    pose_counts: dict[str, int] = {}

    for img in actual_images:
        if img in matched_records:
            rec = build_workspace_record(matched_records[img])
        else:
            rec = {"state": {}, "camera_node_id": CAMERA_START, "pose_node_id": POSE_START}
        out_data[img] = rec
        cam_counts[rec["camera_node_id"]] = cam_counts.get(rec["camera_node_id"], 0) + 1
        pose_counts[rec["pose_node_id"]] = pose_counts.get(rec["pose_node_id"], 0) + 1

    if dst_file.is_file():
        shutil.copy2(dst_file, str(dst_file) + ".bak")

    dst_file.write_text(json.dumps(out_data, indent=2), encoding="utf-8")

    # Verify with app.py's exact load_folder check
    verify_loaded = json.loads(dst_file.read_text(encoding="utf-8"))
    valid_count = sum(
        1 for img in actual_images
        if isinstance(verify_loaded.get(img), dict) and "state" in verify_loaded[img] and bool(verify_loaded[img]["state"])
    )

    print(f"\n[Success] Wrote {len(out_data)} flat records ({valid_count} with active state) to:\n  {dst_file}")
    print(f"  Camera Node Distribution: {cam_counts}")
    print(f"  Pose Node Distribution:   {pose_counts}")
    print("\nNow click 'Load Folder' in app.py to reload the restored workspace.")
    input("\nPress Enter to exit...")


if __name__ == "__main__":
    main()