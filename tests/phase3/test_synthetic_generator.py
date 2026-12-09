"""Synthetic motion generator: determinism and closed-form angle (§7.0.2)."""

from __future__ import annotations

import math

import numpy as np

from app.utils.synthetic import generate_session_frames


def _angle(a, b, c) -> float:
    """Interior angle at vertex b (degrees) for three (x, y) points."""
    ba = np.array([a["x"] - b["x"], a["y"] - b["y"]])
    bc = np.array([c["x"] - b["x"], c["y"] - b["y"]])
    cos = np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def test_determinism_by_seed():
    a = generate_session_frames("shoulder_abduction", n_reps=3, seed=7, noise_std=0.001)
    b = generate_session_frames("shoulder_abduction", n_reps=3, seed=7, noise_std=0.001)
    assert len(a.frames) == len(b.frames)
    assert a.frames[10]["landmarks"]["left_elbow"]["x"] == (
        b.frames[10]["landmarks"]["left_elbow"]["x"]
    )


def test_different_seed_differs():
    a = generate_session_frames("shoulder_abduction", n_reps=3, seed=1)
    b = generate_session_frames("shoulder_abduction", n_reps=3, seed=2)
    assert (
        a.frames[10]["landmarks"]["left_elbow"]["x"]
        != b.frames[10]["landmarks"]["left_elbow"]["x"]
    )


def test_true_angle_matches_closed_form():
    # Noise-free, square video ⇒ emitted left-shoulder angle equals the truth.
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=2,
        noise_std=0.0,
        fps=30.0,
        seed=0,
        video_size=(1000, 1000),
    )
    truth = sess.truth
    max_err = 0.0
    for frame, theta in zip(sess.frames, truth["theta_left"], strict=True):
        lm = frame["landmarks"]
        measured = _angle(lm["left_hip"], lm["left_shoulder"], lm["left_elbow"])
        max_err = max(max_err, abs(measured - theta))
    assert max_err < 0.5


def test_asymmetry_option():
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=2,
        noise_std=0.0,
        right_peak_deg=100.0,
        seed=0,
    )
    assert sess.truth["right_peak_deg"] == 100.0
    assert max(sess.truth["theta_right"]) < max(sess.truth["theta_left"])


def test_low_visibility_window():
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=2,
        noise_std=0.0,
        low_visibility_windows_ms=[(0.0, 500.0)],
        seed=0,
    )
    # Frames inside the window (relative time 0..500ms) carry low visibility.
    early = [f for f in sess.frames if f["timestamp_ms"] - 10_000.0 <= 500.0]
    assert any(
        lm["visibility"] == 0.1
        for f in early
        for lm in f["landmarks"].values()
    )


def test_dropped_window_removes_frames():
    full = generate_session_frames("shoulder_abduction", n_reps=2, noise_std=0.0)
    gapped = generate_session_frames(
        "shoulder_abduction",
        n_reps=2,
        noise_std=0.0,
        dropped_windows_ms=[(1000.0, 1500.0)],
    )
    assert len(gapped.frames) < len(full.frames)
