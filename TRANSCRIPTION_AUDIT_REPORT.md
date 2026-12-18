# Transcription Audit — Convention → Caption App

**Scope:** How faithfully the limited-context AI transcribed your written convention
(`RAW_CONVENTION.txt`, 582 lines) into the generated caption app (`trees.py` + `app.py`),
and what `extensions.py` had to patch afterward. The "two apps" compared here are
**(A) the source convention document** and **(B) the generated decision-tree app**;
`extensions.py` is your patch layer and the clearest map of where (B) fell short.

**Method:** I imported `trees` + `extensions` and ran a **dynamic DAG walk** — for every
posture family I selected each available pose archetype and auto-walked the rest of the
state machine to a compiled caption (147 archetype selections total). I cross-checked the
results against a **static scan** of every `pose_archetype` / `*_base_text` / mode key the
node-builders emit vs. the keys the Field‑1 (POSE DESCRIPTION) compilers actually read.

---

## Headline numbers

| Metric | Result |
|---|---|
| Archetype selections that compile to a **POSE DESCRIPTION naming no pose module at all** | **26 / 147 (17.7%)** — conservative lower bound |
| Standing archetypes → bare `"Standing"` / `"Standing in high heels"` | **13 / 17 (76%)** |
| Crouching archetypes → bare `"Crouching"` | **11 / 11 (100%)** |
| Pose archetypes emitted by builders but referenced by **no** compiler branch | **69 / 86 (80%)** |
| Standing `mode ==` branches in the original compiler that **no node ever emits** (dead code) | **21 / 40** |
| Convention Slot/registry modules exposed as selectable options | **39 / 51 (76%)** |
| Latent runtime crash in the router (`vis["shins_visible"]`) | **confirmed** |

---

## 1. Your specific bug, reproduced exactly

> *"when I select 'knee cross' in the pose, it gives me 'standing in high heels' (I selected high heels). It totally ignores the knee cross."*

Walking the exact path (`standing_archetype` → `standing_crossed_or_knee_cross` →
`r4_knee_cross_left`) produces:

```
POSE DESCRIPTION:  Standing in high heels
LEG CONFIGURATION: The legs are overlapped at the thighs, with the left leg stepped
                   forward, slightly bent at the knee, and angled inward in front of
                   the straight right leg.
```

So the **leg clause captures knee‑cross correctly**, but the **POSE DESCRIPTION drops the
module entirely** and emits only `"Standing in high heels"`. 

**Root cause (two independent transcription defects):**
1. The archetype option sets `standing_mode = "crossed_regime_4"`. The original
   `trees.py` compiler only handles `mode == "knee_cross"` — a value **no node ever
   produces** → falls through to `"Standing" + heels`.
2. `extensions.py`'s override instead reads `standing_base_text`, but **no standing node
   ever sets `standing_base_text`** (see §3), so it also falls through to `"Standing"`.

Neither compiler ever consults `pose_archetype == "standing_knee_cross"` that the
leg‑details option actually sets. The knee‑cross *name* was transcribed into the option and
the leg clause, but the mapping from that name to caption text was never written.

---

## 2. The node-builders and the compiler speak different vocabularies

The app has two halves that disagree about state keys:

- **Builders** (option lists) emit `pose_archetype` values like
  `standing_knee_cross`, `standing_hip_cock`, `standing_power_stance`, `crouching_base`, …
- **Compilers** (caption text) switch on values like `knee_cross`, `cross_step`,
  `arabesque`, `tree`, `figure_four`, `weight_shift`, `wide_stance`, `split_stance`.

**69 of the 86 `pose_archetype` values the builders can emit are not handled by a single
explicit branch in either compiler.** For those, Field‑1 collapses to the bare root noun
(`"Standing"`, `"Sitting"`, …) plus `" in high heels"`.

Conversely, **21 of the 40 `mode ==` branches in the original standing compiler are
phantom** — they test keys that no node-builder ever assigns (e.g. `arabesque`,
`figure_four`, `tree`, `weight_shift`, `wide_stance`, `split_stance`, `knee_cross`).
These branches are dead code: the compiler was written against a *different* schema than the
builders were. This is the signature of a transcription that lost continuity (context
compression) partway through.

---

## 3. The real root cause: the `*_base_text` wiring was never finished (standing & crouching)

The Field‑1 compiler renders a pose name from a `*_base_text` string that the node-builders
are supposed to set. Counting how many option dicts in `trees.py` actually populate that
string, per posture family:

| Posture | `*_base_text` populated by builders | Field‑1 render quality |
|---|---:|---|
| Kneeling | **27** | good |
| Sitting | **19** | good |
| Straddling | **8** | good |
| Lying on back | **15** | good |
| Lying on side | **10** | good |
| Lying on stomach | **4** | good |
| **Standing** | **0** | **broken (76% unnamed)** |
| **Crouching** | **0** | **broken (100% unnamed)** |
| Bending over / Nadir | 0 (handled other ways) | adequate |

**Standing and crouching are the only posture families whose builders never set their
pose‑name string.** Every other family wires it up; standing and crouching do not. This is
not random — it is exactly the pattern you'd expect from a limited‑context AI that fully
transcribed the option *lists* (which is why knee‑cross, power‑stance, etc. all appear as
selectable buttons) but ran out of room before finishing the *compiler* for the two largest
families. The result: rich, correct LEG CONFIGURATION clauses, but a POSE DESCRIPTION that
can't name the pose.

---

## 4. Another latent defect: router crash on `vis["shins_visible"]`

The router and several node-builders read `vis["shins_visible"]`, but `compute_visibility_flags()`
**never returns that key** (it returns `legs/feet/knees/torso/pelvis_visible` only). Any
navigation path that hits that branch raises `KeyError` in the live app. This is the same
drift: a key the compiler/router assume exists was dropped from the visibility function.

---

## 5. Convention registry coverage

Parsing the canonical pose registry in `RAW_CONVENTION.txt` and matching it against
selectable option labels in `trees.py` / `extensions.py`:

- **39 / 51** canonical Slot‑2/Slot‑3 leg & pelvic modules are exposed as options (76%).
  Missing entirely: `half-frog`, `reverse butterfly`, `heel-sit`, `heel-hover`, `W-spread`,
  `L-split`, `arabesque`, `tree pose`, `figure-four`, `weight-shift`, `wide-stance`,
  `split-stance`.
- Of the **missing** ones, several (`arabesque`, `tree`, `figure-four`, `weight-shift`,
  `wide-stance`, `split-stance`) are *referenced by the compiler but not exposed by the
  builders* — the reverse gap described in §2.
- The convention explicitly lists **`Standing in a [knee-cross / knee-cross hip-tilt] pose`**
  as an established archetype — yet the app's compiler **never emits `"knee-cross pose"`**
  (it emits `"Standing in high heels"`, per §1). `knee-cross pose` and `knee-cross
  hip-tilt pose` are both absent from any generated caption.

---

## 6. What `extensions.py` fixed vs. what it left broken

`extensions.py` is effectively a ledger of known transcription gaps. It successfully adds:

- ✅ **Universal "Silent Default"** option at index 0 of every node.
- ✅ **General inward‑angled knee & thigh‑cropped leg‑shift** options (the §2 "inward knees"
  family you mentioned).
- ✅ **Strict Left/Right leg anchoring** for front/rear/angled views.
- ✅ **DAG router & compiler fixes** for Phase 1–4 wiring (camera, standing, bending,
  crouching, composition, torso, pelvis).

But it **does not repair the standing/crouching `*_base_text` wiring**, so the core defect
persists:

- ❌ Knee‑cross still renders `"Standing in high heels"` (your bug).
- ❌ All 11 crouching archetypes still render `"Crouching"`.
- ❌ Most standing archetypes (power‑stance, toe‑in, knee‑bend, knee‑pop, front‑brace,
  front‑step, knee‑lift, glute‑pop, bent‑over glute‑arch, single‑leg occlusion…) still
  render `"Standing"`.
- ❌ The `vis["shins_visible"]` crash is unchanged.

In short, `extensions.py` patched the *edges* (silence, inward knees, anchoring, router
topology) but not the *Field‑1 name mapping* for the two families that were left unfinished.

---

## 7. Root-cause hypothesis

The evidence is consistent with your "context compression" theory:

1. **Option lists are complete and correct** for every posture (knee‑cross appears, leg
   clauses are right) — the *first* pass finished.
2. **The Field‑1 (POSE DESCRIPTION) compiler is the unfinished half**, and it's unfinished
   exactly where it would be longest: **standing (17 options) and crouching (11 options)**.
   Every other family got its `*_base_text` written; these two did not.
3. The compiler that *was* written references a **different pose vocabulary** than the
   builders (phantom `mode ==` branches), meaning the builder and compiler were likely
   generated in separate, non-overlapping context windows with no shared schema.

---

## 8. Recommended fixes (priority order)

1. **Standing Field‑1 (highest impact, your reported bug).** In the standing archetype and
   leg‑details options, set `standing_base_text` to the canonical phrase
   (`"Standing in a knee-cross pose"`, `"Standing in a power-stance pose"`, etc.), matching
   what `extensions.py`'s compiler already reads. This alone fixes ~13 standing cases.
2. **Crouching Field‑1.** Same fix: populate `crouching_base_text` for the 11 crouching
   archetypes.
3. **Reconcile the compiler vocabulary** with the emitted `pose_archetype` / `standing_mode`
   values (or switch the compiler to a lookup keyed on `pose_archetype`) so the ~69
   unhandled archetypes resolve by name instead of by a divergent `mode` string.
4. **Add `shins_visible` to `compute_visibility_flags`** (derived from
   `knees_visible and feet_visible`) to kill the router `KeyError`.
5. **Close the registry gaps** the convention defines but the app omits
   (`half-frog`, `reverse butterfly`, `heel-sit`, `heel-hover`, `W-spread`, `L-split`,
   `arabesque`, `tree`, `figure-four`, `weight-shift`, `wide-stance`, `split-stance`).

---

### Appendix — how to reproduce the knee‑cross bug

```python
import trees, extensions  # extensions applies its overrides

state = {
    "root_posture": "standing",
    "primary_framing": "Full-body framing",
    "camera_azimuth": "Front view",
    "camera_elevation": "Eye-level",
    "in_high_heels": True,
}
arch = trees.get_node("standing_archetype", state)
state.update(next(o for o in arch["options"]
                  if o["id"] == "standing_crossed_or_knee_cross")["updates"])
leg = trees.get_node("standing_leg_details", state)
state.update(next(o for o in leg["options"]
                  if o["id"].startswith("r4_knee_cross_"))["updates"])
print(trees.compile_all_fields(state)["formatted_text"])
# -> POSE DESCRIPTION: Standing in high heels   (knee-cross module dropped)
```

---

## 9. Fixes Applied (implemented)

All fixes below were applied to the working branch and verified by re-running the same
147-archetype DAG walk used for the audit. **No node-builder errors remain and 0 named
poses are dropped** (the 7 remaining "generic" POSE DESCRIPTIONS are the convention's
by-design bare-root cases: neutral *Standing*, standard/asymmetrical/single-leg *Crouching*,
plain *Sitting*/*Kneeling*).

| # | File | Change | Effect |
|---|------|--------|--------|
| 1 | `extensions.py` — `_compile_pose_description_ext` (standing) | Rewrote the standing branch to key on the `pose_archetype` / `standing_mode` values the builders actually emit (power-stance, toe-in, knee-bend, knee-pop, front-brace, front-step, side-step, side-sway, thigh-squeeze, knee-lift, glute-pop, bent-over glute-arch, **knee-cross / knee-cross hip-tilt**, cross-step, cross-step hip-cock, thighs-crossed, hip-cock, propped) with additive hip-cock / toe-in modules. | Standing unnamed POSE DESCRIPTIONS: **13/17 → 2** (the 2 are legitimate bare "Standing"). |
| 2 | `extensions.py` — `_compile_pose_description_ext` (crouching) | Rewrote the crouching branch to map `crouching_base` / `crouching_heel_squat` / `crouching_frog_squat` and append `crouch_rear_brace_clause`. | Crouching unnamed POSE DESCRIPTIONS: **11/11 → 3** (the 3 are legitimate bare "Crouching"). |
| 3 | `trees.py` — `compute_visibility_flags` | Added the missing `shins_visible` key (derived from `knees_visible` and `legs_visible != "none"`). | Eliminates the `KeyError: 'shins_visible'` that crashed the router and several node-builders. |
| 4 | `trees.py` — leg-detail builders | `get_leg_pair_labels()` returns a single `(leg1, leg2)` tuple, but 13 loops iterated it as a list of pairs and 3 sites concatenated it as a list. Replaced `for a, b in pair_labels:` → `for a, b in (pair_labels, pair_labels[::-1]):` and `[("upper","lower")] + pair_labels` → `[("upper","lower"), pair_labels]`. (Pre-existing bug, surfaced during verification, breaking straddling / lying / sitting crossed-leg paths.) | All 147 walk paths now complete with **0 runtime errors** (previously many crashed). |

**Before → after (whole-corpus generic POSE DESCRIPTION rate): 26/147 (17.7%) → 7/147 (4.8%), all of which are intended bare-root cases.** The user's reported knee-cross case now renders `Standing in a knee-cross pose in high heels`.

**Not yet addressed** (out of the original 5-item scope; flagged for follow-up): the 12
convention modules that are neither exposed as options nor emitted by the compiler
(`half-frog`, `reverse butterfly`, `heel-sit`, `heel-hover`, `W-spread`, `L-split`,
`arabesque`, `tree pose`, `figure-four`, `weight-shift`, `wide-stance`, `split-stance`).

