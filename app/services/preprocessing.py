"""Pure motion preprocessing: assemble, mask, resample, normalise (§6.2).

This module is deterministic and imports only NumPy. It MUST NOT import FastAPI
or SQLAlchemy, and performs no I/O beyond debug logging.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

logger = logging.getLogger(__name__)

ANCHORS = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")


@dataclass(frozen=True)
class PreprocessConfig:
    target_fs_hz: float
    max_gap_ms: float
    min_effective_fps: float
    min_usable_frames: int
    quality_warning_ratio: float
    max_low_confidence_ratio: float
    min_visibility: float


@dataclass(frozen=True)
class QualityReport:
    n_input_frames: int
    n_dropped_duplicate: int
    n_dropped_out_of_order: int
    n_low_confidence_frames: int
    low_confidence_ratio: float
    n_gaps: int
    max_gap_ms: float
    masked_ratio: float
    effective_fps: float
    duration_ms: int
    usable_frames: int
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PreparedSeries:
    t_ms: np.ndarray
    fs_hz: float
    landmarks: dict[str, np.ndarray]
    coordinate_space: Literal["2D", "3D"]
    scale: float
    unit: Literal["px", "m"]
    quality: QualityReport


class DataQualityError(Exception):
    """Raised when a quality gate fails; mapped to 422 INSUFFICIENT_DATA_QUALITY."""

    def __init__(self, reason: str, quality: QualityReport | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.quality = quality


def resample_series(
    t_ms: np.ndarray,
    values: np.ndarray,
    valid: np.ndarray,
    t_u: np.ndarray,
    max_gap_ms: float,
) -> np.ndarray:
    """Interpolate one coordinate series onto the uniform axis (§6.2 P6)."""
    out = np.full(t_u.shape, np.nan)
    tv, vv = t_ms[valid], values[valid]
    if tv.size < 2:
        return out
    inside = (t_u >= tv[0]) & (t_u <= tv[-1])
    tu = t_u[inside]
    interp = np.interp(tu, tv, vv)
    idx = np.clip(np.searchsorted(tv, tu, side="left"), 1, tv.size - 1)
    left, right = tv[idx - 1], tv[idx]
    on_sample = np.minimum(np.abs(tu - left), np.abs(tu - right)) <= 0.5
    too_far = (right - left) > max_gap_ms
    interp[too_far & ~on_sample] = np.nan
    out[inside] = interp
    return out


def preprocess(
    frames: list[dict],
    meta: dict,
    required_landmarks: list[str],
    cfg: PreprocessConfig,
) -> PreparedSeries:
    """Turn raw frames into a normalised, uniformly sampled series (§6.2)."""
    coordinate_space: Literal["2D", "3D"] = meta.get("coordinate_space", "2D")
    landmark_source = meta.get("landmark_source", "image_normalized")
    width = float(meta.get("video_width_px") or 1.0)
    height = float(meta.get("video_height_px") or 1.0)
    dim = 3 if coordinate_space == "3D" else 2

    n_input = len(frames)
    if n_input == 0:
        raise DataQualityError("TOO_FEW_USABLE_FRAMES")

    # Collect all landmark names present (union across frames, plus required).
    names: set[str] = set(required_landmarks)
    for frame in frames:
        names.update(frame["landmarks"].keys())
    name_list = sorted(names)

    # --- P1 assemble -------------------------------------------------------
    raw_ts = np.array([float(f["timestamp_ms"]) for f in frames], dtype=float)
    P: dict[str, np.ndarray] = {
        name: np.full((n_input, dim), np.nan) for name in name_list
    }
    V: dict[str, np.ndarray] = {name: np.zeros(n_input) for name in name_list}
    for i, frame in enumerate(frames):
        for name, lm in frame["landmarks"].items():
            coords = [float(lm.get("x", np.nan)), float(lm.get("y", np.nan))]
            if dim == 3:
                coords.append(float(lm.get("z", 0.0)))
            P[name][i] = coords
            V[name][i] = float(lm.get("visibility", 1.0))

    # --- P2 order check ----------------------------------------------------
    order = np.argsort(raw_ts, kind="stable")
    raw_ts = raw_ts[order]
    for name in name_list:
        P[name] = P[name][order]
        V[name] = V[name][order]
    keep = np.ones(n_input, dtype=bool)
    n_dup = 0
    n_ooo = 0
    last_kept = -np.inf
    for i in range(n_input):
        if raw_ts[i] == last_kept:
            keep[i] = False
            n_dup += 1
        elif raw_ts[i] < last_kept:
            keep[i] = False
            n_ooo += 1
        else:
            last_kept = raw_ts[i]
    raw_ts = raw_ts[keep]
    for name in name_list:
        P[name] = P[name][keep]
        V[name] = V[name][keep]
    n = raw_ts.size
    if n < 2:
        raise DataQualityError("TOO_FEW_USABLE_FRAMES")

    # --- P3 time rebase ----------------------------------------------------
    t = raw_ts - raw_ts[0]
    duration_ms = float(t[-1])
    if duration_ms <= 0:
        raise DataQualityError("TOO_FEW_USABLE_FRAMES")
    effective_fps = (n - 1) / (duration_ms / 1000.0)

    # --- P4 units / aspect ratio ------------------------------------------
    if landmark_source == "image_normalized":
        unit: Literal["px", "m"] = "px"
        for name in name_list:
            P[name][:, 0] *= width
            P[name][:, 1] *= height
            if dim == 3:
                P[name][:, 2] *= width
    else:
        unit = "m"

    # --- P5 visibility mask ------------------------------------------------
    valid_mask: dict[str, np.ndarray] = {}
    for name in name_list:
        finite = np.isfinite(P[name]).all(axis=1)
        vis_ok = V[name] >= cfg.min_visibility
        valid = finite & vis_ok
        P[name][~valid] = np.nan
        valid_mask[name] = valid

    required_present = [r for r in required_landmarks if r in valid_mask]
    low_conf = np.zeros(n, dtype=bool)
    for name in required_present:
        low_conf |= ~valid_mask[name]
    n_low_conf = int(low_conf.sum())
    low_conf_ratio = n_low_conf / n if n else 0.0

    # --- P6 uniform resampling --------------------------------------------
    step = 1000.0 / cfg.target_fs_hz
    t_u = np.arange(0.0, duration_ms, step)
    if t_u.size == 0:
        t_u = np.array([0.0])
    resampled: dict[str, np.ndarray] = {}
    for name in name_list:
        cols = []
        for d in range(dim):
            cols.append(
                resample_series(t, P[name][:, d], valid_mask[name], t_u, cfg.max_gap_ms)
            )
        resampled[name] = np.stack(cols, axis=1)

    # Gap accounting on accepted-frame spacing (§6.2 P6).
    diffs = np.diff(t)
    gap_mask = diffs > cfg.max_gap_ms
    n_gaps = int(gap_mask.sum())
    max_gap = float(diffs.max()) if diffs.size else 0.0

    # --- P7 normalisation --------------------------------------------------
    origin = (resampled["left_hip"] + resampled["right_hip"]) / 2.0
    mid_sh = (resampled["left_shoulder"] + resampled["right_shoulder"]) / 2.0
    torso_vec = mid_sh - origin
    torso_len = np.sqrt(np.nansum(torso_vec**2, axis=1))
    torso_len[~np.isfinite(torso_len)] = np.nan
    scale = float(np.nanmedian(torso_len)) if np.isfinite(torso_len).any() else np.nan
    if not np.isfinite(scale) or scale < 1e-6:
        quality = _quality(
            n_input, n_dup, n_ooo, n_low_conf, low_conf_ratio, n_gaps, max_gap,
            1.0, effective_fps, duration_ms, 0, [],
        )
        raise DataQualityError("INVALID_TORSO_SCALE", quality)

    normalised: dict[str, np.ndarray] = {}
    for name in name_list:
        normalised[name] = (resampled[name] - origin) / scale

    # --- P8 quality gate ---------------------------------------------------
    usable = np.ones(t_u.size, dtype=bool)
    for name in required_present:
        usable &= np.isfinite(normalised[name]).all(axis=1)
    usable_frames = int(usable.sum())

    masked_total = 0
    masked_count = 0
    for name in required_present:
        col = np.isnan(normalised[name]).any(axis=1)
        masked_count += int(col.sum())
        masked_total += col.size
    masked_ratio = masked_count / masked_total if masked_total else 0.0

    warnings: list[str] = []
    if low_conf_ratio > cfg.quality_warning_ratio:
        warnings.append("LOW_CONFIDENCE_HIGH")
    declared = float(meta.get("device_fps") or 0.0)
    if declared > 0 and abs(effective_fps - declared) / declared > 0.30:
        warnings.append("FPS_MISMATCH")
    if max_gap > cfg.max_gap_ms:
        warnings.append("TRACKING_GAPS")

    quality = _quality(
        n_input, n_dup, n_ooo, n_low_conf, low_conf_ratio, n_gaps, max_gap,
        masked_ratio, effective_fps, duration_ms, usable_frames, warnings,
    )

    if effective_fps < cfg.min_effective_fps:
        raise DataQualityError("FPS_TOO_LOW", quality)
    if usable_frames < cfg.min_usable_frames:
        raise DataQualityError("TOO_FEW_USABLE_FRAMES", quality)
    if low_conf_ratio > cfg.max_low_confidence_ratio:
        raise DataQualityError("LOW_CONFIDENCE_RATIO_TOO_HIGH", quality)

    t_u_out = t_u - t_u[0]
    return PreparedSeries(
        t_ms=t_u_out,
        fs_hz=cfg.target_fs_hz,
        landmarks=normalised,
        coordinate_space=coordinate_space,
        scale=scale,
        unit=unit,
        quality=quality,
    )


def _quality(
    n_input, n_dup, n_ooo, n_low_conf, low_conf_ratio, n_gaps, max_gap,
    masked_ratio, effective_fps, duration_ms, usable_frames, warnings,
) -> QualityReport:
    return QualityReport(
        n_input_frames=n_input,
        n_dropped_duplicate=n_dup,
        n_dropped_out_of_order=n_ooo,
        n_low_confidence_frames=n_low_conf,
        low_confidence_ratio=round(low_conf_ratio, 6),
        n_gaps=n_gaps,
        max_gap_ms=round(max_gap, 3),
        masked_ratio=round(masked_ratio, 6),
        effective_fps=round(effective_fps, 4),
        duration_ms=int(round(duration_ms)),
        usable_frames=usable_frames,
        warnings=list(warnings),
    )


def quality_to_dict(quality: QualityReport) -> dict:
    """Serialise a :class:`QualityReport` to a plain dict for persistence."""
    return {
        "n_input_frames": quality.n_input_frames,
        "n_dropped_duplicate": quality.n_dropped_duplicate,
        "n_dropped_out_of_order": quality.n_dropped_out_of_order,
        "n_low_confidence_frames": quality.n_low_confidence_frames,
        "low_confidence_ratio": quality.low_confidence_ratio,
        "n_gaps": quality.n_gaps,
        "max_gap_ms": quality.max_gap_ms,
        "masked_ratio": quality.masked_ratio,
        "effective_fps": quality.effective_fps,
        "duration_ms": quality.duration_ms,
        "usable_frames": quality.usable_frames,
        "warnings": quality.warnings,
    }
