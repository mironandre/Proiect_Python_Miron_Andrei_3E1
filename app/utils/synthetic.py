"""Deterministic synthetic MediaPipe motion generator (§7.0.2).

Builds API-ready frames for a known exercise with a controllable number of
reps/sets, cadence, noise and perturbations, together with the analytic ground
truth (peak timestamps, rep windows and the primary angle series per side).

The module is pure: NumPy only, no FastAPI/SQLAlchemy/I/O.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

# Planar two-link geometry per exercise (image convention, y increasing down).
# Each entry defines the vertex landmark and how to lay out the stored triplet.
_REST_PEAK: dict[str, tuple[float, float]] = {
    "shoulder_abduction": (20.0, 150.0),
    "knee_flexion_squat": (170.0, 90.0),
    "elbow_flexion": (165.0, 40.0),
    "hip_abduction_standing": (178.0, 145.0),
}


@dataclass
class SyntheticSession:
    frames: list[dict[str, Any]]
    truth: dict[str, Any] = field(default_factory=dict)


def _raised_cosine(tau: float, period: float) -> float:
    """Return the (1 - cos) half-cycle fraction in [0, 1] for tau in [0, T]."""
    if period <= 0:
        return 0.0
    tau = min(max(tau, 0.0), period)
    return (1.0 - math.cos(2.0 * math.pi * tau / period)) / 2.0


def _angle_at(
    t_s: float,
    *,
    rep_windows: list[tuple[float, float]],
    rest: float,
    peak: float,
) -> tuple[float, int | None]:
    """Return (angle_deg, 1-based rep index or None) for a time in seconds."""
    for i, (start, end) in enumerate(rep_windows):
        if start <= t_s <= end:
            frac = _raised_cosine(t_s - start, end - start)
            return rest + (peak - rest) * frac, i + 1
    return rest, None


def _primary_targets(exercise: str | Any) -> tuple[str, float, float]:
    """Resolve (exercise_code, rest_deg, peak_deg)."""
    if isinstance(exercise, str):
        if exercise not in _REST_PEAK:
            raise ValueError(f"Unknown synthetic exercise: {exercise!r}.")
        rest, peak = _REST_PEAK[exercise]
        return exercise, rest, peak
    # EffectiveTargets-like object.
    code = getattr(exercise, "exercise_code", "shoulder_abduction")
    rest = exercise.rest_angle_deg
    peak = exercise.target_peak_deg
    return code, float(rest), float(peak)


def _build_rep_windows(
    *,
    n_reps: int,
    n_sets: int,
    rep_duration_s: float,
    rest_gap_s: float,
    set_gap_s: float,
    lead_in_s: float,
) -> tuple[list[tuple[float, float]], float]:
    """Return rep windows (seconds) and total active duration before the tail."""
    windows: list[tuple[float, float]] = []
    t = lead_in_s
    for s in range(n_sets):
        for r in range(n_reps):
            start = t
            end = t + rep_duration_s
            windows.append((start, end))
            t = end
            if r < n_reps - 1:
                t += rest_gap_s
        if s < n_sets - 1:
            t += set_gap_s
    return windows, t


def _shoulder_abduction_frame(theta_l: float, theta_r: float) -> dict[str, dict]:
    """Build the reference frontal-plane pose in normalised image units.

    Shoulders at (0.57, 0.30)/(0.43, 0.30); hips directly below at y=0.62;
    upper-arm length 0.16 (image-height relative). elbow = shoulder + L*(sin, cos)
    (+ for the left arm); wrist continues the straight arm.
    """
    pts: dict[str, tuple[float, float]] = {}
    sh_l = (0.57, 0.30)
    sh_r = (0.43, 0.30)
    hip_l = (0.57, 0.62)
    hip_r = (0.43, 0.62)
    pts["left_shoulder"] = sh_l
    pts["right_shoulder"] = sh_r
    pts["left_hip"] = hip_l
    pts["right_hip"] = hip_r

    length = 0.16
    tl = math.radians(theta_l)
    tr = math.radians(theta_r)
    # Left arm abducts to image-left (+x), right to image-right (-x).
    el_l = (sh_l[0] + length * math.sin(tl), sh_l[1] + length * math.cos(tl))
    el_r = (sh_r[0] - length * math.sin(tr), sh_r[1] + length * math.cos(tr))
    pts["left_elbow"] = el_l
    pts["right_elbow"] = el_r
    # Wrist continues the straight arm (same direction, doubled length).
    pts["left_wrist"] = (sh_l[0] + 2 * length * math.sin(tl), sh_l[1] + 2 * length * math.cos(tl))
    pts["right_wrist"] = (sh_r[0] - 2 * length * math.sin(tr), sh_r[1] + 2 * length * math.cos(tr))
    return {name: {"x": p[0], "y": p[1]} for name, p in pts.items()}


def _knee_flexion_frame(theta_l: float, theta_r: float) -> dict[str, dict]:
    """Build a frontal-plane squat pose; vertex = knee between hip and ankle."""
    pts: dict[str, tuple[float, float]] = {}
    sh_l = (0.55, 0.25)
    sh_r = (0.45, 0.25)
    hip_l = (0.55, 0.50)
    hip_r = (0.45, 0.50)
    pts["left_shoulder"] = sh_l
    pts["right_shoulder"] = sh_r
    pts["left_hip"] = hip_l
    pts["right_hip"] = hip_r

    thigh = 0.14

    def knee_ankle(hip: tuple[float, float], theta: float) -> tuple[tuple, tuple]:
        # Knee straight below the hip; the interior hip-knee-ankle angle = theta.
        knee = (hip[0], hip[1] + thigh)
        # Shank direction makes interior angle theta at the knee vertex.
        # Vector knee->hip points up (0, -1). Rotate by (180 - theta) for shank.
        phi = math.radians(180.0 - theta)
        # Shank down-ish; x offset small so it stays frontal.
        shank = (thigh * math.sin(phi), thigh * math.cos(phi))
        ankle = (knee[0] + shank[0], knee[1] + abs(shank[1]) + 0.0)
        return knee, ankle

    kl, al = knee_ankle(hip_l, theta_l)
    kr, ar = knee_ankle(hip_r, theta_r)
    pts["left_knee"] = kl
    pts["left_ankle"] = al
    pts["right_knee"] = kr
    pts["right_ankle"] = ar
    return {name: {"x": p[0], "y": p[1]} for name, p in pts.items()}


def _elbow_flexion_frame(theta_l: float, theta_r: float) -> dict[str, dict]:
    """Vertex = elbow between shoulder and wrist."""
    pts: dict[str, tuple[float, float]] = {}
    sh_l = (0.55, 0.30)
    sh_r = (0.45, 0.30)
    pts["left_shoulder"] = sh_l
    pts["right_shoulder"] = sh_r
    pts["left_hip"] = (0.55, 0.62)
    pts["right_hip"] = (0.45, 0.62)
    upper = 0.15
    forearm = 0.14

    def elbow_wrist(sh: tuple[float, float], theta: float, sign: int) -> tuple[tuple, tuple]:
        elbow = (sh[0], sh[1] + upper)
        # Upper-arm direction shoulder->elbow is (0, +1). Interior angle theta.
        phi = math.radians(180.0 - theta)
        wrist = (
            elbow[0] + sign * forearm * math.sin(phi),
            elbow[1] - forearm * math.cos(phi),
        )
        return elbow, wrist

    el_l, wl = elbow_wrist(sh_l, theta_l, +1)
    el_r, wr = elbow_wrist(sh_r, theta_r, -1)
    pts["left_elbow"] = el_l
    pts["left_wrist"] = wl
    pts["right_elbow"] = el_r
    pts["right_wrist"] = wr
    return {name: {"x": p[0], "y": p[1]} for name, p in pts.items()}


def _hip_abduction_frame(theta_l: float, theta_r: float) -> dict[str, dict]:
    """Vertex = hip between shoulder and knee."""
    pts: dict[str, tuple[float, float]] = {}
    sh_l = (0.55, 0.25)
    sh_r = (0.45, 0.25)
    hip_l = (0.55, 0.50)
    hip_r = (0.45, 0.50)
    pts["left_shoulder"] = sh_l
    pts["right_shoulder"] = sh_r
    pts["left_hip"] = hip_l
    pts["right_hip"] = hip_r
    thigh = 0.16

    def knee(hip: tuple[float, float], theta: float, sign: int) -> tuple:
        # shoulder->hip points down (0,+1); interior angle theta at the hip.
        phi = math.radians(180.0 - theta)
        return (hip[0] + sign * thigh * math.sin(phi), hip[1] + thigh * math.cos(phi))

    pts["left_knee"] = knee(hip_l, theta_l, +1)
    pts["right_knee"] = knee(hip_r, theta_r, -1)
    return {name: {"x": p[0], "y": p[1]} for name, p in pts.items()}


_FRAME_BUILDERS = {
    "shoulder_abduction": _shoulder_abduction_frame,
    "knee_flexion_squat": _knee_flexion_frame,
    "elbow_flexion": _elbow_flexion_frame,
    "hip_abduction_standing": _hip_abduction_frame,
}


def _apply_trunk_lean(points: dict[str, dict], lean_deg: float) -> None:
    """Rotate both shoulders around the mid-hip point in the frontal plane."""
    if lean_deg == 0.0:
        return
    if "left_hip" not in points or "right_hip" not in points:
        return
    ox = (points["left_hip"]["x"] + points["right_hip"]["x"]) / 2.0
    oy = (points["left_hip"]["y"] + points["right_hip"]["y"]) / 2.0
    ang = math.radians(lean_deg)
    cos_a, sin_a = math.cos(ang), math.sin(ang)
    for name in ("left_shoulder", "right_shoulder"):
        if name not in points:
            continue
        dx = points[name]["x"] - ox
        dy = points[name]["y"] - oy
        points[name]["x"] = ox + dx * cos_a - dy * sin_a
        points[name]["y"] = oy + dx * sin_a + dy * cos_a


def generate_session_frames(
    exercise: str | Any,
    *,
    n_reps: int = 10,
    n_sets: int = 1,
    rep_duration_s: float = 3.5,
    rest_gap_s: float = 0.6,
    set_gap_s: float = 6.0,
    lead_in_s: float = 1.5,
    tail_s: float = 1.0,
    rest_deg: float | None = None,
    peak_deg: float | None = None,
    fps: float = 30.0,
    jitter_ms: float = 0.0,
    noise_std: float = 0.002,
    seed: int = 0,
    video_size: tuple[int, int] = (1280, 720),
    coordinate_space: Literal["2D", "3D"] = "2D",
    trunk_lean_deg: float = 0.0,
    lean_reps: Collection[int] = (),
    right_peak_deg: float | None = None,
    low_visibility_windows_ms: Sequence[tuple[float, float]] = (),
    dropped_windows_ms: Sequence[tuple[float, float]] = (),
    start_timestamp_ms: float = 10_000.0,
) -> SyntheticSession:
    """Generate deterministic synthetic frames with ground truth (§7.0.2)."""
    code, default_rest, default_peak = _primary_targets(exercise)
    rest = default_rest if rest_deg is None else rest_deg
    peak = default_peak if peak_deg is None else peak_deg
    peak_r = peak if right_peak_deg is None else right_peak_deg
    builder = _FRAME_BUILDERS[code]

    rng = np.random.default_rng(seed)

    windows, active_end = _build_rep_windows(
        n_reps=n_reps,
        n_sets=n_sets,
        rep_duration_s=rep_duration_s,
        rest_gap_s=rest_gap_s,
        set_gap_s=set_gap_s,
        lead_in_s=lead_in_s,
    )
    total_s = active_end + tail_s
    dt = 1.0 / fps
    n_samples = int(round(total_s / dt)) + 1

    lean_set = set(lean_reps)

    frames: list[dict[str, Any]] = []
    peaks_ms: list[float] = []
    rep_windows_ms: list[tuple[float, float]] = []
    theta_l_series: list[float] = []
    theta_r_series: list[float] = []
    t_truth_ms: list[float] = []

    for start, end in windows:
        rep_windows_ms.append(
            ((start) * 1000.0, (end) * 1000.0)
        )
        peaks_ms.append(((start + end) / 2.0) * 1000.0)

    for i in range(n_samples):
        t_s = i * dt
        jitter = 0.0
        if jitter_ms:
            jitter = float(rng.uniform(-jitter_ms, jitter_ms)) / 1000.0
        t_eff = max(t_s + jitter, 0.0)
        ts_ms = start_timestamp_ms + t_eff * 1000.0

        theta_l, rep_idx = _angle_at(t_eff, rep_windows=windows, rest=rest, peak=peak)
        theta_r, _ = _angle_at(t_eff, rep_windows=windows, rest=rest, peak=peak_r)
        theta_l_series.append(theta_l)
        theta_r_series.append(theta_r)
        t_truth_ms.append(t_eff * 1000.0)

        points = builder(theta_l, theta_r)

        # Apply trunk lean on selected reps with a raised-cosine ramp.
        if trunk_lean_deg and rep_idx in lean_set:
            w_start, w_end = windows[rep_idx - 1]
            ramp = _raised_cosine(t_eff - w_start, w_end - w_start)
            _apply_trunk_lean(points, trunk_lean_deg * ramp)

        # Aspect-ratio mapping: builder coords are square (height-relative) units.
        # Emit image_normalized coords so x and y share the height pixel scale,
        # i.e. pixel = coord * H, normalised_x = pixel_x / W, normalised_y = coord_y.
        width, height = video_size
        aspect = height / width

        # Add z for 3D; add noise; attach visibility.
        in_low_vis = _in_windows(t_eff * 1000.0 + 0.0, low_visibility_windows_ms)
        landmarks: dict[str, dict] = {}
        for name, coord in points.items():
            nx = coord["x"] * aspect
            ny = coord["y"]
            x = nx + float(rng.normal(0.0, noise_std))
            y = ny + float(rng.normal(0.0, noise_std))
            entry = {"x": x, "y": y}
            if coordinate_space == "3D":
                entry["z"] = float(rng.normal(0.0, noise_std))
            else:
                entry["z"] = 0.0
            entry["visibility"] = 0.1 if in_low_vis else 0.99
            landmarks[name] = entry

        # Drop frames inside dropped windows (tracking gaps).
        if _in_windows(t_eff * 1000.0, dropped_windows_ms):
            continue

        frames.append(
            {
                "frame_index": i,
                "timestamp_ms": ts_ms,
                "landmarks": landmarks,
            }
        )

    truth = {
        "exercise": code,
        "rest_deg": rest,
        "peak_deg": peak,
        "right_peak_deg": peak_r,
        "peaks_ms": peaks_ms,
        "rep_windows_ms": rep_windows_ms,
        "t_ms": t_truth_ms,
        "theta_left": theta_l_series,
        "theta_right": theta_r_series,
        "n_reps": n_reps * n_sets,
        "fps": fps,
    }
    return SyntheticSession(frames=frames, truth=truth)


def _in_windows(t_ms: float, windows: Sequence[tuple[float, float]]) -> bool:
    for start, end in windows:
        if start <= t_ms <= end:
            return True
    return False
