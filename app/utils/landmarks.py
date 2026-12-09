"""MediaPipe Pose landmark names, mirroring and ``required_landmarks`` derivation (§6.1)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.models.enums import Laterality

# §6.1.1 - 33 MediaPipe Pose landmark names in index order.
LANDMARK_NAMES: tuple[str, ...] = (
    "nose",
    "left_eye_inner",
    "left_eye",
    "left_eye_outer",
    "right_eye_inner",
    "right_eye",
    "right_eye_outer",
    "left_ear",
    "right_ear",
    "mouth_left",
    "mouth_right",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_pinky",
    "right_pinky",
    "left_index",
    "right_index",
    "left_thumb",
    "right_thumb",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
    "left_heel",
    "right_heel",
    "left_foot_index",
    "right_foot_index",
)

LANDMARK_INDEX: dict[str, int] = {name: i for i, name in enumerate(LANDMARK_NAMES)}

# Anchors are always required: normalisation origin/scale and trunk metrics (§6.1.3).
ANCHORS: tuple[str, ...] = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")


def mirror(name: str) -> str:
    """Return the contralateral landmark name (``left_x`` <-> ``right_x``)."""
    if name.startswith("left_"):
        return "right_" + name[len("left_") :]
    if name.startswith("right_"):
        return "left_" + name[len("right_") :]
    return name


def mirror_triplet(triplet: Iterable[str]) -> tuple[str, str, str]:
    """Mirror each landmark of an angle triplet to the opposite side."""
    mirrored = tuple(mirror(n) for n in triplet)
    return (mirrored[0], mirrored[1], mirrored[2])


def active_sides(laterality: Laterality | str) -> list[str]:
    """Return the active sides for a laterality (§6.1.2)."""
    value = laterality.value if isinstance(laterality, Laterality) else str(laterality)
    if value == "left":
        return ["left"]
    if value == "right":
        return ["right"]
    return ["left", "right"]


def _triplet_for_side(stored_triplet: Iterable[str], side: str) -> tuple[str, str, str]:
    """Return the triplet for a side; the stored triplet is always left-side."""
    triplet = tuple(stored_triplet)
    if side == "right":
        return mirror_triplet(triplet)
    return (triplet[0], triplet[1], triplet[2])


def _rule_landmarks(code: str, sides: list[str]) -> set[str]:
    """Return the landmarks a compensation rule needs for the active sides (§6.1.3)."""
    if code in ("trunk_lateral_lean", "trunk_forward_lean"):
        return set(ANCHORS)
    if code == "hip_drop":
        return {"left_hip", "right_hip"}
    if code == "shoulder_hike":
        return {"left_shoulder", "right_shoulder"}
    if code == "knee_valgus":
        result: set[str] = set()
        for side in sides:
            result |= {f"{side}_hip", f"{side}_knee", f"{side}_ankle"}
        return result
    if code == "bilateral_asymmetry":
        # Primary triplets of both sides are added by the caller via active sides.
        return set()
    return set()


RULE_LANDMARKS = _rule_landmarks


def _as_dict(obj: Any) -> dict[str, Any]:
    """Coerce a Pydantic model or mapping into a plain dict."""
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return dict(obj)


def derive_required_landmarks(exercise_like: Any) -> list[str]:
    """Derive the sorted ``required_landmarks`` list (§6.1.3).

    ``exercise_like`` may be a Pydantic model, an ORM object or a mapping that
    exposes ``laterality``, ``primary_angle``, ``secondary_angles`` and
    ``compensation_rules`` (effective rules for :class:`EffectiveTargets`).
    """

    def _get(attr: str, default: Any) -> Any:
        if isinstance(exercise_like, dict):
            return exercise_like.get(attr, default)
        return getattr(exercise_like, attr, default)

    laterality = _get("laterality", Laterality.BILATERAL)
    sides = active_sides(laterality)

    primary = _as_dict(_get("primary_angle", {}))
    secondaries = [_as_dict(s) for s in _get("secondary_angles", []) or []]
    rules = [_as_dict(r) for r in _get("compensation_rules", []) or []]

    required: set[str] = set(ANCHORS)

    primary_triplet = primary.get("landmarks", [])
    for side in sides:
        required |= set(_triplet_for_side(primary_triplet, side))
        for secondary in secondaries:
            required |= set(_triplet_for_side(secondary.get("landmarks", []), side))

    for rule in rules:
        if not rule.get("enabled", True):
            continue
        code = rule.get("code")
        required |= _rule_landmarks(code, sides)
        if code == "bilateral_asymmetry":
            for side in sides:
                required |= set(_triplet_for_side(primary_triplet, side))

    # Keep only valid MediaPipe names, sorted by index (§6.1.3).
    valid = [n for n in required if n in LANDMARK_INDEX]
    return sorted(valid, key=lambda n: LANDMARK_INDEX[n])


# ``_as_dict(data)`` is referenced to avoid an unused-variable lint on ``data``
# when the input is already attribute-accessible.
_ = _as_dict


# ``_as_dict(data)`` is referenced to avoid an unused-variable lint on ``data``
# when the input is already attribute-accessible.
_ = _as_dict
