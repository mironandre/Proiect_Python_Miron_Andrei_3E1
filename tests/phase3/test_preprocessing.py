"""Pure preprocessing pipeline tests (§6.2)."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
import pytest

from app.services.preprocessing import (
    DataQualityError,
    PreprocessConfig,
    preprocess,
    resample_series,
)
from app.utils.synthetic import generate_session_frames

REQUIRED_SH = [
    "left_shoulder",
    "right_shoulder",
    "left_hip",
    "right_hip",
    "left_elbow",
    "right_elbow",
]


def _cfg(**overrides) -> PreprocessConfig:
    base = dict(
        target_fs_hz=30.0,
        max_gap_ms=300.0,
        min_effective_fps=10.0,
        min_usable_frames=30,
        quality_warning_ratio=0.4,
        max_low_confidence_ratio=0.6,
        min_visibility=0.5,
    )
    base.update(overrides)
    return PreprocessConfig(**base)


def _meta(width, height, **overrides):
    base = {
        "coordinate_space": "2D",
        "landmark_source": "image_normalized",
        "video_width_px": width,
        "video_height_px": height,
        "device_fps": 30.0,
    }
    base.update(overrides)
    return base


def _angle_from_series(series, idx) -> float:
    hip = series.landmarks["left_hip"][idx]
    sh = series.landmarks["left_shoulder"][idx]
    el = series.landmarks["left_elbow"][idx]
    ba = hip[:2] - sh[:2]
    bc = el[:2] - sh[:2]
    cos = np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def test_preprocessing_has_no_fastapi_or_sqlalchemy_imports():
    source = Path("app/services/preprocessing.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "fastapi" not in imported
    assert "sqlalchemy" not in imported


def test_aspect_ratio_recovers_same_angle():
    # The same true motion generated at 1000x1000 and 1280x720 must recover
    # identically after P4.
    square = generate_session_frames(
        "shoulder_abduction", n_reps=3, noise_std=0.0, video_size=(1000, 1000)
    )
    wide = generate_session_frames(
        "shoulder_abduction", n_reps=3, noise_std=0.0, video_size=(1280, 720)
    )
    sq = preprocess(square.frames, _meta(1000, 1000), REQUIRED_SH, _cfg())
    wd = preprocess(wide.frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    # Peak angle should match within a degree.
    idx = len(sq.t_ms) // 2
    assert abs(_angle_from_series(sq, idx) - _angle_from_series(wd, idx)) < 1.0


def test_uniform_axis_30hz():
    sess = generate_session_frames("shoulder_abduction", n_reps=3, noise_std=0.0)
    series = preprocess(sess.frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    assert series.t_ms[0] == 0.0
    steps = np.diff(series.t_ms)
    assert np.allclose(steps, 1000.0 / 30.0)


def test_translation_scale_invariance():
    sess = generate_session_frames("shoulder_abduction", n_reps=2, noise_std=0.0)
    base = preprocess(sess.frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    # Shift and scale all coordinates; normalised output must be unchanged.
    shifted = []
    for f in sess.frames:
        lm = {
            name: {
                "x": v["x"] * 0.5 + 0.1,
                "y": v["y"] * 0.5 + 0.1,
                "z": 0.0,
                "visibility": v["visibility"],
            }
            for name, v in f["landmarks"].items()
        }
        shifted.append({**f, "landmarks": lm})
    scaled = preprocess(shifted, _meta(1280, 720), REQUIRED_SH, _cfg())
    idx = len(base.t_ms) // 2
    assert np.allclose(
        base.landmarks["left_elbow"][idx], scaled.landmarks["left_elbow"][idx], atol=1e-6
    )


def test_visibility_masking():
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=3,
        noise_std=0.0,
        low_visibility_windows_ms=[(500.0, 700.0)],
    )
    series = preprocess(sess.frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    assert series.quality.n_low_confidence_frames > 0


def test_resample_series_gap_masking():
    t = np.array([0.0, 100.0, 500.0, 600.0])  # 400ms gap between 100 and 500
    vals = np.array([0.0, 1.0, 5.0, 6.0])
    valid = np.array([True, True, True, True])
    t_u = np.arange(0.0, 600.0, 1000.0 / 30.0)
    out = resample_series(t, vals, valid, t_u, max_gap_ms=300.0)
    # Samples strictly inside the 400ms gap must be NaN.
    inside_gap = (t_u > 100.0) & (t_u < 500.0)
    assert np.all(np.isnan(out[inside_gap]))


def test_resample_series_short_gap_interpolates():
    t = np.array([0.0, 100.0, 300.0, 400.0])  # 200ms gap <= 300
    vals = np.array([0.0, 1.0, 3.0, 4.0])
    valid = np.array([True, True, True, True])
    t_u = np.arange(0.0, 400.0, 1000.0 / 30.0)
    out = resample_series(t, vals, valid, t_u, max_gap_ms=300.0)
    inside = (t_u > 100.0) & (t_u < 300.0)
    assert np.all(np.isfinite(out[inside]))


def test_fps_too_low_gate():
    sess = generate_session_frames(
        "shoulder_abduction", n_reps=5, noise_std=0.0, fps=5.0
    )
    with pytest.raises(DataQualityError) as exc:
        preprocess(sess.frames, _meta(1280, 720, device_fps=5.0), REQUIRED_SH, _cfg())
    assert exc.value.reason == "FPS_TOO_LOW"


def test_too_few_usable_frames_gate():
    sess = generate_session_frames(
        "shoulder_abduction", n_reps=1, rep_duration_s=0.5, lead_in_s=0.1,
        tail_s=0.1, noise_std=0.0, fps=30.0,
    )
    with pytest.raises(DataQualityError) as exc:
        preprocess(sess.frames, _meta(1280, 720), REQUIRED_SH, _cfg(min_usable_frames=10_000))
    assert exc.value.reason == "TOO_FEW_USABLE_FRAMES"


def test_low_confidence_ratio_gate():
    # Anchors stay visible (scale valid); a required non-anchor (elbow) is
    # low-visibility in >60% of frames ⇒ LOW_CONFIDENCE_RATIO_TOO_HIGH.
    frames = []
    n = 120
    for i in range(n):
        low = i < int(0.7 * n)
        lm = {}
        for name in REQUIRED_SH:
            vis = 0.99
            if low and name in ("left_elbow", "right_elbow"):
                vis = 0.1
            # spread points so the torso has a real length
            y = 0.30 if "shoulder" in name else (0.62 if "hip" in name else 0.45)
            x = 0.57 if name.startswith("left") else 0.43
            lm[name] = {"x": x, "y": y, "z": 0.0, "visibility": vis}
        frames.append(
            {"frame_index": i, "timestamp_ms": 10_000.0 + i * 33.0, "landmarks": lm}
        )
    with pytest.raises(DataQualityError) as exc:
        preprocess(frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    assert exc.value.reason == "LOW_CONFIDENCE_RATIO_TOO_HIGH"


def test_fps_mismatch_warning():
    sess = generate_session_frames("shoulder_abduction", n_reps=3, noise_std=0.0, fps=30.0)
    series = preprocess(
        sess.frames, _meta(1280, 720, device_fps=60.0), REQUIRED_SH, _cfg()
    )
    assert "FPS_MISMATCH" in series.quality.warnings


def test_invalid_torso_scale():
    # All hips and shoulders coincide ⇒ torso length ~0 ⇒ INVALID_TORSO_SCALE.
    frames = []
    for i in range(40):
        lm = {
            name: {"x": 0.5, "y": 0.5, "z": 0.0, "visibility": 0.99}
            for name in REQUIRED_SH
        }
        frames.append({"frame_index": i, "timestamp_ms": 10_000.0 + i * 33.0, "landmarks": lm})
    with pytest.raises(DataQualityError) as exc:
        preprocess(frames, _meta(1280, 720), REQUIRED_SH, _cfg())
    assert exc.value.reason == "INVALID_TORSO_SCALE"


def test_empty_frames_raises():
    with pytest.raises(DataQualityError) as exc:
        preprocess([], _meta(1280, 720), REQUIRED_SH, _cfg())
    assert exc.value.reason == "TOO_FEW_USABLE_FRAMES"


def test_world_meters_3d_path():
    # world_meters, 3D ⇒ no aspect scaling, unit metres.
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=3,
        noise_std=0.0,
        coordinate_space="3D",
        video_size=(1000, 1000),
    )
    meta = _meta(None, None, coordinate_space="3D", landmark_source="world_meters")
    series = preprocess(sess.frames, meta, REQUIRED_SH, _cfg())
    assert series.unit == "m"
    assert series.coordinate_space == "3D"
    assert series.landmarks["left_elbow"].shape[1] == 3


def test_defensive_duplicate_dropped():
    # Two raw frames share a timestamp ⇒ P2 drops the duplicate.
    base = generate_session_frames(
        "shoulder_abduction", n_reps=3, noise_std=0.0, video_size=(1000, 1000)
    ).frames
    dup = dict(base[5])
    dup["timestamp_ms"] = base[4]["timestamp_ms"]
    frames = base[:5] + [dup] + base[5:]
    series = preprocess(frames, _meta(1000, 1000), REQUIRED_SH, _cfg())
    assert series.quality.n_dropped_duplicate >= 1


def test_tracking_gaps_warning():
    # A mid-session gap > max_gap_ms raises the TRACKING_GAPS warning.
    base = generate_session_frames(
        "shoulder_abduction", n_reps=4, noise_std=0.0, video_size=(1000, 1000)
    ).frames
    # Remove a window of frames to open a >300ms hole without failing usability.
    kept = [
        f
        for f in base
        if not (2000.0 <= (f["timestamp_ms"] - base[0]["timestamp_ms"]) <= 2400.0)
    ]
    series = preprocess(kept, _meta(1000, 1000), REQUIRED_SH, _cfg())
    assert "TRACKING_GAPS" in series.quality.warnings
