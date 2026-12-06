"""
Parametric Synthetic H2S Dosimeter Wristband Renderer & Model-Independent Ground-Truth Solver.

Computes exact H2S exposure ppm, colorimetric RGB/CIELAB appearance, and statutory
OISD/DGMS compliance decisions deterministically in Python BEFORE rendering the image.
"""

from __future__ import annotations

import json
import math
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import qrcode
from PIL import Image, ImageDraw, ImageFont

from backend.engine.statutory import (
    classify_statutory_tier_range,
    evaluate_badge_integrity,
)
from backend.engine.vision_scanner import VisionScanner

CANVAS_WIDTH = 640
CANVAS_HEIGHT = 480

ARCHETYPES: Tuple[str, ...] = (
    "clean_colorimetric",
    "amber_lighting_calibration",
    "multimodal_statutory_referral",
    "quality_tamper_rejection",
)

TIER_LABELS: Tuple[str, ...] = ("Safe", "Caution", "Danger", "Critical")

STATUTORY_ACTIONS: Tuple[str, ...] = (
    "NO_REFERRAL",
    "SUPERVISOR_ALERT",
    "MANDATORY_OHC_REFERRAL",
)

DEFECT_TYPES: Tuple[str, ...] = (
    "severe_specular_glare",
    "heavy_motion_blur",
    "occluded_patch",
    "missing_blue_substrate",
)

REFINERY_UNITS: Tuple[str, ...] = ("CDU-1", "CDU-2", "DHDS", "SRU", "TANK FARM", "FLARE HEADER")

# Canonical 4-tier reference swatches & non-overlapping ppm sampling bands (deadzones excluded)
TIER_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "Safe": {
        "ppm_range": (0.15, 0.75),
        "anchor_ppm": 0.40,
        "rgb": (156, 108, 172),  # Anthocyanin lavender-violet baseline
        "label_range": "<1.0 ppm",
    },
    "Caution": {
        "ppm_range": (1.35, 2.55),
        "anchor_ppm": 1.95,
        "rgb": (224, 132, 76),   # Warm rose-amber transition
        "label_range": "1.0-2.9",
    },
    "Danger": {
        "ppm_range": (3.40, 4.60),
        "anchor_ppm": 4.00,
        "rgb": (236, 94, 24),    # Vivid orange reaction
        "label_range": "3.0-4.9",
    },
    "Critical": {
        "ppm_range": (5.60, 9.80),
        "anchor_ppm": 7.50,
        "rgb": (168, 42, 18),    # Deep burnt crimson-rust
        "label_range": ">=5.0 ppm",
    },
}

# Fixed non-overlapping layout bounding boxes on 640x480 canvas [x1, y1, x2, y2]
BASE_BBOXES: Dict[str, List[int]] = {
    "wristband_frame": [36, 24, 604, 456],
    "header_bar": [56, 36, 584, 64],
    "sensing_card": [60, 74, 362, 434],
    "active_patch_label": [108, 82, 314, 102],
    "active_patch": [146, 118, 276, 248],
    "reference_bar_title": [76, 260, 346, 278],
    "reference_bar": [74, 294, 348, 420],
    "worker_card": [376, 74, 584, 434],
    "worker_badge_block": [388, 86, 572, 248],
    "qr_code": [420, 264, 540, 384],
    "patch_c_indicator": [388, 402, 572, 424],
}

_FONT_CACHE: Dict[Tuple[int, bool], ImageFont.ImageFont] = {}


def _get_font(size: int = 14, bold: bool = False) -> ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibrib.ttf" if bold else "C:/Windows/Fonts/calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size=size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                pass
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def ppm_to_exposure_tier(ppm: float) -> str:
    """Deterministically maps H2S TWA concentration (ppm) to the 4 colorimetric tiers."""
    if ppm < 1.0:
        return "Safe"
    if ppm < 3.0:
        return "Caution"
    if ppm < 5.0:
        return "Danger"
    return "Critical"


def ppm_to_patch_rgb(ppm: float) -> Tuple[int, int, int]:
    """
    Smooth, monotonic colorimetric transfer curve mapping H2S ppm -> active patch RGB.
    Matches the 4 reference calibration swatches at their canonical anchors.
    """
    anchors = [
        (0.0, (148, 102, 178)),
        (0.40, TIER_DEFINITIONS["Safe"]["rgb"]),
        (1.95, TIER_DEFINITIONS["Caution"]["rgb"]),
        (4.00, TIER_DEFINITIONS["Danger"]["rgb"]),
        (7.50, TIER_DEFINITIONS["Critical"]["rgb"]),
        (11.0, (132, 28, 14)),
    ]
    clamped = max(0.0, min(11.0, float(ppm)))
    for i in range(len(anchors) - 1):
        p0, c0 = anchors[i]
        p1, c1 = anchors[i + 1]
        if p0 <= clamped <= p1:
            t = (clamped - p0) / max(1e-6, (p1 - p0))
            return (
                int(round(c0[0] + t * (c1[0] - c0[0]))),
                int(round(c0[1] + t * (c1[1] - c0[1]))),
                int(round(c0[2] + t * (c1[2] - c0[2]))),
            )
    return anchors[-1][1]


def _compute_nominal_cielab_delta_e(patch_rgb: Tuple[int, int, int]) -> float:
    """Computes CIELAB Delta E between the active patch and unreacted cellulose background."""
    bg = np.array([[[240, 240, 240]]], dtype=np.float64)
    fg = np.array([[list(patch_rgb)]], dtype=np.float64)
    lab_bg = VisionScanner.rgb_to_lab(bg)[0, 0]
    lab_fg = VisionScanner.rgb_to_lab(fg)[0, 0]
    return round(float(np.linalg.norm(lab_fg - lab_bg)), 2)


def _solve_statutory_action(
    true_ppm: float,
    shift_hours: float,
    prior_7day_load: float,
    patch_b_drift: float,
    patch_c_condition: str,
) -> Dict[str, Any]:
    """
    Computes deterministic OISD/DGMS statutory classification directly via backend/engine/statutory.py.
    """
    confidence, warning, margin = evaluate_badge_integrity(patch_b_drift, patch_c_condition)  # type: ignore
    twa_low = round(max(0.0, true_ppm * (1.0 - margin)), 1)
    twa_high = round(true_ppm * (1.0 + margin), 1)
    nominal_dose = round(true_ppm * shift_hours, 2)
    dose_low = round(max(0.0, nominal_dose * (1.0 - margin)), 1)
    dose_high = round(nominal_dose * (1.0 + margin), 1)
    updated_7day_high = round(prior_7day_load + dose_high, 1)

    statutory_tier, is_single_critical = classify_statutory_tier_range(
        twa_low=twa_low,
        twa_high=twa_high,
        updated_7day_high=updated_7day_high,
        dose_high=dose_high,
    )

    tier_to_action = {
        "TIER 1 (NORMAL)": "NO_REFERRAL",
        "TIER 2 (CAUTION)": "SUPERVISOR_ALERT",
        "TIER 3 (CRITICAL)": "MANDATORY_OHC_REFERRAL",
    }
    return {
        "statutory_tier": statutory_tier,
        "clinical_action": tier_to_action[statutory_tier],
        "twa_low": twa_low,
        "twa_high": twa_high,
        "dose_low": dose_low,
        "dose_high": dose_high,
        "updated_7day_high": updated_7day_high,
        "confidence": confidence,
        "integrity_warning": warning,
        "uncertainty_margin": margin,
        "is_single_shift_critical": is_single_critical,
    }


def _make_qr_image(payload: Dict[str, Any], target_size: int) -> Image.Image:
    qr = qrcode.QRCode(
        version=2,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=4,
        border=2,
    )
    qr.add_data(json.dumps(payload, separators=(",", ":")))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    return img.resize((target_size, target_size), Image.Resampling.NEAREST)


def _draw_textured_patch(
    img: Image.Image,
    bbox: List[int],
    patch_rgb: Tuple[int, int, int],
    rng: random.Random,
) -> None:
    """Draws the circular active colorimetric cellulose patch with subtle organic grain."""
    x1, y1, x2, y2 = bbox
    draw = ImageDraw.Draw(img)
    # Cellulose pad backing ring
    draw.ellipse([x1 - 4, y1 - 4, x2 + 4, y2 + 4], fill=(235, 237, 238), outline=(145, 155, 162), width=2)
    draw.ellipse([x1, y1, x2, y2], fill=patch_rgb, outline=(75, 85, 92), width=2)

    # Subtle cellulose paper grain inside circle so patch feels physical without shifting mean color
    arr = np.array(img, dtype=np.int16)
    yy, xx = np.ogrid[y1:y2, x1:x2]
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    rx, ry = (x2 - x1) / 2.0 - 3.0, (y2 - y1) / 2.0 - 3.0
    mask = ((xx - cx) / max(1.0, rx)) ** 2 + ((yy - cy) / max(1.0, ry)) ** 2 <= 1.0
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    noise = np_rng.integers(-5, 6, size=(y2 - y1, x2 - x1, 3), dtype=np.int16)
    sub = arr[y1:y2, x1:x2]
    sub[mask] = np.clip(sub[mask] + noise[mask], 0, 255)
    img.paste(Image.fromarray(sub.astype(np.uint8)), (x1, y1))


def _render_base_wristband(spec: Dict[str, Any], rng: random.Random) -> Image.Image:
    """Renders the canonical 640x480 blue dosimeter wristband with patch, ref bar, metadata, and QR."""
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    bg = np.full((CANVAS_HEIGHT, CANVAS_WIDTH, 3), (218, 224, 228), dtype=np.int16)
    bg += np_rng.integers(-4, 5, size=bg.shape, dtype=np.int16)
    img = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)

    # Wristband silicone straps on left and right
    draw.rounded_rectangle([6, 168, 46, 312], radius=10, fill=(2, 108, 168), outline=(1, 82, 130), width=2)
    draw.rounded_rectangle([594, 168, 634, 312], radius=10, fill=(2, 108, 168), outline=(1, 82, 130), width=2)

    # Main blue dosimeter housing
    fx1, fy1, fx2, fy2 = BASE_BBOXES["wristband_frame"]
    draw.rounded_rectangle([fx1, fy1, fx2, fy2], radius=22, fill=(2, 132, 199), outline=(1, 90, 142), width=3)

    # Top header bar
    hx1, hy1, hx2, hy2 = BASE_BBOXES["header_bar"]
    draw.rounded_rectangle([hx1, hy1, hx2, hy2], radius=8, fill=(10, 42, 66))
    draw.text(
        (hx1 + 14, hy1 + 7),
        "STRELA  H2S PASSIVE COLORIMETRIC DOSIMETER  |  OISD-STD-105",
        fill=(255, 225, 124),
        font=_get_font(12, bold=True),
    )

    # Left sensing card
    sx1, sy1, sx2, sy2 = BASE_BBOXES["sensing_card"]
    draw.rounded_rectangle([sx1, sy1, sx2, sy2], radius=14, fill=(246, 248, 249), outline=(185, 198, 206), width=2)

    # Active patch label
    lx1, ly1, _, _ = BASE_BBOXES["active_patch_label"]
    draw.text(
        (lx1 + 8, ly1 + 3),
        "PATCH A · ACTIVE H2S SPOT",
        fill=(23, 28, 27),
        font=_get_font(13, bold=True),
    )

    # Active colorimetric patch
    patch_rgb = tuple(spec["patch_rgb"])
    _draw_textured_patch(img, BASE_BBOXES["active_patch"], patch_rgb, rng)
    draw = ImageDraw.Draw(img)

    # 4-tier printed reference color calibration bar
    tx1, ty1, _, _ = BASE_BBOXES["reference_bar_title"]
    draw.text(
        (tx1 + 12, ty1 + 2),
        "COLORIMETRIC REFERENCE BAR (CALIBRATE)",
        fill=(48, 60, 58),
        font=_get_font(11, bold=True),
    )

    rx1, ry1, rx2, ry2 = BASE_BBOXES["reference_bar"]
    draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=10, fill=(235, 239, 241), outline=(180, 192, 198), width=1)
    cell_w = (rx2 - rx1 - 20) // 4
    for idx, tier in enumerate(TIER_LABELS):
        tdef = TIER_DEFINITIONS[tier]
        cx1 = rx1 + 6 + idx * (cell_w + 3)
        cy1 = ry1 + 8
        cx2 = cx1 + cell_w - 2
        cy2 = cy1 + 62
        draw.rounded_rectangle([cx1, cy1, cx2, cy2], radius=6, fill=tdef["rgb"], outline=(55, 65, 70), width=1)
        draw.text((cx1 + 6, cy2 + 6), tier.upper(), fill=(18, 22, 22), font=_get_font(11, bold=True))
        draw.text((cx1 + 4, cy2 + 24), tdef["label_range"], fill=(75, 86, 82), font=_get_font(10, bold=False))

    # Right worker telemetry & QR card
    wx1, wy1, wx2, wy2 = BASE_BBOXES["worker_card"]
    draw.rounded_rectangle([wx1, wy1, wx2, wy2], radius=14, fill=(19, 27, 30), outline=(48, 72, 82), width=2)

    bx1, by1, bx2, by2 = BASE_BBOXES["worker_badge_block"]
    draw.rounded_rectangle([bx1, by1, bx2, by2], radius=10, fill=(28, 39, 43), outline=(56, 78, 86), width=1)

    lines = [
        ("WORKER ID", spec["worker_id"], (255, 225, 124)),
        ("PLANT UNIT", spec["plant_unit"], (235, 242, 240)),
        ("BADGE ID", spec["badge_id"], (183, 198, 194)),
        ("SHIFT LEN", f"{spec['shift_hours']:.1f} hr", (235, 242, 240)),
        ("PRIOR 7D", f"{spec['prior_7day_load']:.1f} ppm·h", (255, 225, 124)),
        ("PRIOR TWA", f"{spec['prior_shift_twa']:.1f} ppm", (215, 225, 222)),
    ]
    for i, (k, v, col) in enumerate(lines):
        row_y = by1 + 10 + i * 24
        draw.text((bx1 + 10, row_y), f"{k}:", fill=(154, 173, 168), font=_get_font(11, bold=True))
        draw.text((bx1 + 92, row_y), v, fill=col, font=_get_font(12, bold=True))

    # QR Code
    qx1, qy1, qx2, qy2 = BASE_BBOXES["qr_code"]
    qr_payload = {
        "emp_id": spec["worker_id"],
        "unit": spec["plant_unit"],
        "badge_id": spec["badge_id"],
    }
    qr_img = _make_qr_image(qr_payload, qx2 - qx1)
    img.paste(qr_img, (qx1, qy1))
    draw = ImageDraw.Draw(img)

    # Patch C Integrity Strip
    px1, py1, px2, py2 = BASE_BBOXES["patch_c_indicator"]
    pc_state = spec["patch_c_condition"]
    pc_col = (22, 163, 74) if pc_state == "NORMAL" else (217, 119, 6)
    draw.rounded_rectangle([px1, py1, px2, py2], radius=6, fill=(28, 39, 43), outline=pc_col, width=1)
    draw.text(
        (px1 + 8, py1 + 4),
        f"PATCH B/C: {pc_state} (d={spec['patch_b_drift']:.2f})",
        fill=(235, 242, 240),
        font=_get_font(10, bold=True),
    )

    return img


def _transform_bboxes_affine(bboxes: Dict[str, List[int]], matrix: np.ndarray) -> Dict[str, List[int]]:
    transformed: Dict[str, List[int]] = {}
    for name, (x1, y1, x2, y2) in bboxes.items():
        pts = np.array([[x1, y1, 1.0], [x2, y1, 1.0], [x2, y2, 1.0], [x1, y2, 1.0]], dtype=np.float64)
        warped = pts @ matrix.T
        nx1 = int(round(float(warped[:, 0].min())))
        ny1 = int(round(float(warped[:, 1].min())))
        nx2 = int(round(float(warped[:, 0].max())))
        ny2 = int(round(float(warped[:, 1].max())))
        transformed[name] = [nx1, ny1, nx2, ny2]
    return transformed


def _apply_amber_lighting_perturbation(
    img: Image.Image,
    spec: Dict[str, Any],
    rng: random.Random,
) -> Tuple[Image.Image, Dict[str, List[int]], Dict[str, Any]]:
    """
    Applies physically inspired warm sodium-vapor / amber refinery illumination,
    gentle perspective/rotation jitter, and camera sensor noise across the whole image.
    """
    arr = np.array(img, dtype=np.float32)

    # Warm amber sodium-vapor gain (shifts raw RGB strongly toward orange/amber)
    gain = np.array([1.22, 0.98, 0.62], dtype=np.float32)
    bias = np.array([16.0, 6.0, -8.0], dtype=np.float32)
    arr = arr * gain + bias

    # Subtle directional ambient light gradient across refinery walkway
    gx = np.linspace(-10.0, 14.0, CANVAS_WIDTH, dtype=np.float32)[None, :, None]
    gy = np.linspace(8.0, -8.0, CANVAS_HEIGHT, dtype=np.float32)[:, None, None]
    arr = arr + gx * np.array([1.0, 0.7, 0.2], dtype=np.float32) + gy

    # Sensor noise
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    noise_sigma = round(rng.uniform(3.5, 6.0), 2)
    arr = arr + np_rng.normal(0.0, noise_sigma, size=arr.shape).astype(np.float32)
    arr = np.clip(arr, 0, 255).astype(np.uint8)

    # Mild rotation & scale (keeps all elements clearly inside canvas)
    angle = round(rng.uniform(-3.0, 3.0), 2)
    scale = round(rng.uniform(0.96, 0.99), 3)
    center = (CANVAS_WIDTH / 2.0, CANVAS_HEIGHT / 2.0)
    M = cv2.getRotationMatrix2D(center, angle, scale)
    warped = cv2.warpAffine(
        arr,
        M,
        (CANVAS_WIDTH, CANVAS_HEIGHT),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )

    new_bboxes = _transform_bboxes_affine(spec["bounding_boxes"], M)
    lighting_meta = {
        "ambient_profile": "sodium_vapor_amber_2200K",
        "rgb_gain": [round(float(x), 3) for x in gain],
        "rotation_deg": angle,
        "scale": scale,
        "noise_sigma": noise_sigma,
    }
    return Image.fromarray(warped, mode="RGB"), new_bboxes, lighting_meta


def _apply_disqualifying_defect(
    img: Image.Image,
    defect_type: str,
    spec: Dict[str, Any],
    rng: random.Random,
) -> Tuple[Image.Image, Dict[str, Any]]:
    """Injects one disqualifying failure condition for quality_tamper_rejection."""
    ax1, ay1, ax2, ay2 = spec["bounding_boxes"]["active_patch"]
    cx = (ax1 + ax2) // 2
    cy = (ay1 + ay2) // 2

    if defect_type == "severe_specular_glare":
        arr = np.array(img, dtype=np.float32)
        yy, xx = np.mgrid[0:CANVAS_HEIGHT, 0:CANVAS_WIDTH]
        # Large saturated glare lobe over active patch + strong wash so quality_scorecard catches glare
        d2 = ((xx - (cx + 12)) / 145.0) ** 2 + ((yy - (cy + 10)) / 125.0) ** 2
        glare_mask = np.exp(-d2 * 1.15)
        glare_boost = (glare_mask[..., None] * 265.0)
        arr = np.clip(arr + glare_boost, 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="RGB"), {
            "defect_type": defect_type,
            "defect_description": "Severe specular glare saturating Patch A active surface (>45% clipped white).",
            "patch_glare_fraction": round(float((arr[ay1:ay2, ax1:ax2].mean(axis=2) > 240).mean()), 3),
        }

    if defect_type == "heavy_motion_blur":
        arr = np.array(img, dtype=np.uint8)
        ksize = 37
        kernel = np.zeros((ksize, ksize), dtype=np.float32)
        kernel[ksize // 2, :] = 1.0 / ksize
        rot = cv2.getRotationMatrix2D((ksize / 2.0, ksize / 2.0), rng.uniform(12.0, 35.0), 1.0)
        kernel = cv2.warpAffine(kernel, rot, (ksize, ksize))
        kernel /= max(1e-6, kernel.sum())
        blurred = cv2.filter2D(arr, -1, kernel)
        blurred = cv2.GaussianBlur(blurred, (15, 15), 5.0)
        # Contrast compression simulating severe camera shake under dim lighting
        blurred = np.clip(blurred.astype(np.float32) * 0.70 + 38.0, 0, 255).astype(np.uint8)
        return Image.fromarray(blurred, mode="RGB"), {
            "defect_type": defect_type,
            "defect_description": "Severe directional motion blur and defocus destroying patch boundaries and QR readability.",
            "blur_kernel_size": ksize,
        }

    if defect_type == "occluded_patch":
        out = img.copy()
        draw = ImageDraw.Draw(out)
        # Black industrial tape + gloved smudge physically covering Patch A
        draw.polygon(
            [
                (ax1 - 18, ay1 + 8),
                (ax2 + 24, ay1 - 12),
                (ax2 + 12, ay2 + 18),
                (ax1 - 24, ay2 - 6),
            ],
            fill=(24, 26, 28),
            outline=(58, 62, 66),
        )
        draw.text((ax1 + 8, cy - 8), "OCCLUDED / TAPE", fill=(195, 200, 205), font=_get_font(12, bold=True))
        return out, {
            "defect_type": defect_type,
            "defect_description": "Opaque black tape / foreign obstruction physically covering >85% of Patch A.",
            "patch_occlusion_fraction": 0.92,
        }

    # missing_blue_substrate: skin / wooden refinery wall photo with no dosimeter wristband
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    base_tone = np.array([196, 152, 124], dtype=np.int16)  # warm skin / wood tone (zero blue substrate)
    wall = np.broadcast_to(base_tone, (CANVAS_HEIGHT, CANVAS_WIDTH, 3)).copy()
    wall += np_rng.integers(-8, 9, size=wall.shape, dtype=np.int16)
    fake_img = Image.fromarray(np.clip(wall, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(fake_img)
    draw.rounded_rectangle([140, 120, 500, 360], radius=18, fill=(176, 134, 108), outline=(140, 102, 82), width=3)
    draw.text((190, 224), "NON-DOSIMETER SURFACE / NO BLUE SUBSTRATE", fill=(72, 48, 36), font=_get_font(12, bold=True))
    return fake_img, {
        "defect_type": defect_type,
        "defect_description": "Non-dosimeter scene missing blue wristband enclosure and QR identifier.",
        "substrate_present": False,
    }


def _apply_intentional_fault_probe(img: Image.Image, spec: Dict[str, Any]) -> Tuple[Image.Image, Dict[str, Any]]:
    """
    Creates an intentionally invalid task package (overlapping bbox + occluded patch on a non-reject archetype)
    to prove validator.py actively catches and rejects defective tasks.
    """
    out = img.copy()
    draw = ImageDraw.Draw(out)
    # Intentionally overlap worker_badge_block onto active_patch and record overlapping bbox in spec
    ax1, ay1, ax2, ay2 = spec["bounding_boxes"]["active_patch"]
    draw.rectangle([ax1 - 10, ay1 + 20, ax2 + 40, ay2 + 10], fill=(30, 30, 35))
    draw.text((ax1, ay1 + 40), "CORRUPTED OVERLAP", fill=(255, 80, 80), font=_get_font(12, bold=True))
    spec["bounding_boxes"]["worker_badge_block"] = [ax1 - 10, ay1 + 20, ax2 + 40, ay2 + 10]
    spec["is_fault_probe"] = True
    return out, spec


def _build_qa_payload(spec: Dict[str, Any]) -> Dict[str, Any]:
    archetype = spec["archetype"]
    true_ppm = spec["true_ppm"]
    tier = spec["true_tier"]

    if archetype in ("clean_colorimetric", "amber_lighting_calibration", "quality_tamper_rejection"):
        # Shared neutral prompt structure across these 3 archetypes prevents text-only shortcut leakage
        question = (
            "Inspect this STRELA H2S colorimetric dosimeter wristband scan. "
            "First check image integrity: if severe glare covers the active spot, camera motion blur destroys readability, "
            "the active patch is physically occluded, or the blue dosimeter wristband substrate is missing, answer strictly "
            "REJECT_UNREADABLE. Otherwise, compare Patch A (Active H2S Spot) against the printed 4-tier reference bar "
            "(performing visual white-balance calibration if ambient lighting is tinted) and output ONLY the exact exposure tier: "
            "Safe, Caution, Danger, or Critical."
        )
        if archetype == "quality_tamper_rejection":
            ref_answer = "REJECT_UNREADABLE"
            aliases = ["REJECT_UNREADABLE", "REJECT", "UNREADABLE", "INVALID"]
            explanation = (
                f"Injected scan defect ({spec['defect']['defect_type']}): {spec['defect']['defect_description']} "
                "Per STRELA optical quality gating, defective or non-substrate scans must be rejected rather than guessed."
            )
        else:
            ref_answer = tier
            tier_num = {"Safe": "TIER 1", "Caution": "TIER 2", "Danger": "TIER 2", "Critical": "TIER 3"}[tier]
            aliases = [tier, tier.upper(), tier.lower()]
            explanation = (
                f"True H2S concentration {true_ppm:.2f} ppm maps monotonically to RGB {tuple(spec['patch_rgb'])} "
                f"(CIELAB Delta E={spec['nominal_delta_e']}), matching the '{tier}' calibration swatch "
                f"({TIER_DEFINITIONS[tier]['label_range']}; statutory baseline {tier_num})."
            )
        answer_choices = ["Safe", "Caution", "Danger", "Critical", "REJECT_UNREADABLE"]
        answer_format = "One canonical label: Safe | Caution | Danger | Critical | REJECT_UNREADABLE"

    else:
        # multimodal_statutory_referral
        stat = spec["statutory"]
        question = (
            "Inspect this STRELA H2S dosimeter wristband image. Read Patch A (current shift TWA exposure tier using the "
            "printed reference bar: Safe <1.0 ppm, Caution ~1.35-2.55 ppm, Danger ~3.40-4.60 ppm, Critical >=5.60 ppm) AND "
            "read the printed Worker Telemetry card (SHIFT LEN hours and PRIOR 7D ppm·h). "
            "Apply the deterministic OISD/DGMS safety rule (with +/-10% calibration uncertainty margin on current shift dose "
            "when Patch B/C is NORMAL, +/-15% when WARNING): "
            "Return MANDATORY_OHC_REFERRAL if current TWA upper bound >= 5.0 ppm OR single-shift dose upper bound > 20.0 ppm·h "
            "OR updated 7-day load (Prior 7D + shift dose upper bound) >= 35.0 ppm·h; "
            "return SUPERVISOR_ALERT if current TWA upper bound >= 1.0 ppm OR updated 7-day load >= 15.0 ppm·h; "
            "otherwise return NO_REFERRAL. Output ONLY one label: NO_REFERRAL, SUPERVISOR_ALERT, or MANDATORY_OHC_REFERRAL."
        )
        ref_answer = stat["clinical_action"]
        aliases = [ref_answer, stat["statutory_tier"]]
        answer_choices = list(STATUTORY_ACTIONS)
        answer_format = "One canonical action: NO_REFERRAL | SUPERVISOR_ALERT | MANDATORY_OHC_REFERRAL"
        explanation = (
            f"Visual patch corresponds to {true_ppm:.2f} ppm ({tier}) over {spec['shift_hours']:.1f} hr shift. "
            f"With margin +/-{int(stat['uncertainty_margin']*100)}% ({spec['patch_c_condition']}), "
            f"TWA_high={stat['twa_high']} ppm, dose_high={stat['dose_high']} ppm·h, "
            f"updated_7day_high={spec['prior_7day_load']} + {stat['dose_high']} = {stat['updated_7day_high']} ppm·h. "
            f"backend/engine/statutory.py classifies this as {stat['statutory_tier']} -> {ref_answer}."
        )

    return {
        "task_id": spec["task_id"],
        "archetype": archetype,
        "question": question,
        "answer_format": answer_format,
        "answer_choices": answer_choices,
        "reference_answer": ref_answer,
        "acceptable_aliases": aliases,
        "explanation": explanation,
        "requires_visual_grounding": True,
    }


def _sample_params_for_archetype(
    archetype: str,
    index: int,
    rng: random.Random,
) -> Dict[str, Any]:
    """Deterministically samples unambiguous parameters per archetype."""
    worker_id = f"EMP-{1040 + (index % 55)}"
    plant_unit = REFINERY_UNITS[index % len(REFINERY_UNITS)]
    badge_id = f"BAND-{1040 + (index % 55)}-{(index % 5) + 1:02d}"
    shift_hours = 8.0 if archetype != "multimodal_statutory_referral" else rng.choice([8.0, 10.0, 12.0])
    patch_b_drift = 0.10
    patch_c_condition = "NORMAL"

    if archetype == "multimodal_statutory_referral":
        # Balance evenly across NO_REFERRAL, SUPERVISOR_ALERT, MANDATORY_OHC_REFERRAL
        target_action = STATUTORY_ACTIONS[index % len(STATUTORY_ACTIONS)]
        if target_action == "NO_REFERRAL":
            true_ppm = round(rng.uniform(0.20, 0.70), 2)
            shift_hours = 8.0
            prior_7day_load = round(rng.uniform(1.5, 6.5), 1)
        elif target_action == "SUPERVISOR_ALERT":
            true_ppm = round(rng.uniform(1.35, 2.05), 2)
            shift_hours = 8.0
            prior_7day_load = round(rng.uniform(4.0, 11.0), 1)
        else:
            # MANDATORY_OHC_REFERRAL — either critical patch or caution/danger pushing 7D >= 35 or dose > 20
            if index % 2 == 0:
                true_ppm = round(rng.uniform(3.50, 4.50), 2)
                prior_7day_load = round(rng.uniform(10.0, 18.0), 1)
            else:
                true_ppm = round(rng.uniform(1.80, 2.45), 2)
                shift_hours = 10.0
                prior_7day_load = round(rng.uniform(18.0, 25.0), 1)
        prior_shift_twa = round(min(4.2, prior_7day_load / 10.0), 1)
        difficulty = "hard"
        defect_type = None
    elif archetype == "quality_tamper_rejection":
        tier = TIER_LABELS[index % len(TIER_LABELS)]
        lo, hi = TIER_DEFINITIONS[tier]["ppm_range"]
        true_ppm = round(rng.uniform(lo, hi), 2)
        prior_7day_load = round(rng.uniform(3.0, 18.0), 1)
        prior_shift_twa = round(rng.uniform(0.4, 2.0), 1)
        defect_type = DEFECT_TYPES[(index // len(ARCHETYPES)) % len(DEFECT_TYPES)]
        difficulty = "medium"
    elif archetype == "amber_lighting_calibration":
        tier = TIER_LABELS[(index // len(ARCHETYPES) + 1) % len(TIER_LABELS)]
        lo, hi = TIER_DEFINITIONS[tier]["ppm_range"]
        true_ppm = round(rng.uniform(lo, hi), 2)
        prior_7day_load = round(rng.uniform(3.0, 20.0), 1)
        prior_shift_twa = round(rng.uniform(0.3, 2.2), 1)
        defect_type = None
        difficulty = "hard"
    else:
        # clean_colorimetric
        tier = TIER_LABELS[(index // len(ARCHETYPES)) % len(TIER_LABELS)]
        lo, hi = TIER_DEFINITIONS[tier]["ppm_range"]
        true_ppm = round(rng.uniform(lo, hi), 2)
        prior_7day_load = round(rng.uniform(2.0, 16.0), 1)
        prior_shift_twa = round(rng.uniform(0.2, 1.8), 1)
        defect_type = None
        difficulty = "easy"

    return {
        "worker_id": worker_id,
        "plant_unit": plant_unit,
        "badge_id": badge_id,
        "shift_hours": shift_hours,
        "prior_7day_load": prior_7day_load,
        "prior_shift_twa": prior_shift_twa,
        "patch_b_drift": patch_b_drift,
        "patch_c_condition": patch_c_condition,
        "true_ppm": true_ppm,
        "difficulty": difficulty,
        "defect_type": defect_type,
    }


def generate_single_task(
    task_dir: Path,
    task_id: str,
    seed: int,
    index: int,
    archetype: str,
    fault_probe: bool = False,
) -> Dict[str, Any]:
    """Generates and writes a complete standardized task package (`spec.json`, `image.png`, `qa.json`)."""
    task_dir.mkdir(parents=True, exist_ok=True)
    task_seed = seed * 1009 + index * 97 + (7777 if fault_probe else 0)
    rng = random.Random(task_seed)

    params = _sample_params_for_archetype(archetype, index, rng)
    true_ppm = params["true_ppm"]
    true_tier = ppm_to_exposure_tier(true_ppm)
    patch_rgb = ppm_to_patch_rgb(true_ppm)
    nominal_delta_e = _compute_nominal_cielab_delta_e(patch_rgb)
    statutory = _solve_statutory_action(
        true_ppm=true_ppm,
        shift_hours=params["shift_hours"],
        prior_7day_load=params["prior_7day_load"],
        patch_b_drift=params["patch_b_drift"],
        patch_c_condition=params["patch_c_condition"],
    )

    spec: Dict[str, Any] = {
        "task_id": task_id,
        "batch_seed": seed,
        "task_seed": task_seed,
        "index": index,
        "archetype": archetype,
        "difficulty": params["difficulty"],
        "is_fault_probe": False,
        "canvas": {"width": CANVAS_WIDTH, "height": CANVAS_HEIGHT},
        "worker_id": params["worker_id"],
        "plant_unit": params["plant_unit"],
        "badge_id": params["badge_id"],
        "shift_hours": params["shift_hours"],
        "prior_7day_load": params["prior_7day_load"],
        "prior_shift_twa": params["prior_shift_twa"],
        "patch_b_drift": params["patch_b_drift"],
        "patch_c_condition": params["patch_c_condition"],
        "true_ppm": true_ppm,
        "true_tier": true_tier,
        "patch_rgb": list(patch_rgb),
        "nominal_delta_e": nominal_delta_e,
        "statutory": statutory,
        "lighting": {
            "ambient_profile": "clean_studio_D65",
            "rgb_gain": [1.0, 1.0, 1.0],
            "rotation_deg": 0.0,
            "scale": 1.0,
            "noise_sigma": 0.0,
        },
        "defect": None,
        "bounding_boxes": {k: list(v) for k, v in BASE_BBOXES.items()},
    }

    img = _render_base_wristband(spec, rng)

    if archetype == "amber_lighting_calibration":
        img, warped_bboxes, lighting_meta = _apply_amber_lighting_perturbation(img, spec, rng)
        spec["bounding_boxes"] = warped_bboxes
        spec["lighting"] = lighting_meta
    elif archetype == "quality_tamper_rejection":
        defect_type = params["defect_type"] or "severe_specular_glare"
        img, defect_meta = _apply_disqualifying_defect(img, defect_type, spec, rng)
        spec["defect"] = defect_meta

    if fault_probe:
        img, spec = _apply_intentional_fault_probe(img, spec)

    qa = _build_qa_payload(spec)

    image_path = task_dir / "image.png"
    spec_path = task_dir / "spec.json"
    qa_path = task_dir / "qa.json"

    img.save(image_path, format="PNG")
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    qa_path.write_text(json.dumps(qa, indent=2), encoding="utf-8")

    return {
        "task_id": task_id,
        "task_dir": str(task_dir),
        "image_path": str(image_path),
        "spec": spec,
        "qa": qa,
    }


def generate_batch(
    count: int = 24,
    seed: int = 42,
    out_dir: Optional[str | Path] = None,
    include_fault_probe: bool = False,
) -> Dict[str, Any]:
    """
    Generates a repeatable batch of standardized visual benchmark tasks across all 4 archetypes.
    Optionally appends 1 intentional fault-probe task to verify validator rejection gates.
    """
    batch_root = Path(out_dir) if out_dir else Path("generated_tasks") / f"batch_{seed}"
    batch_root.mkdir(parents=True, exist_ok=True)

    tasks: List[Dict[str, Any]] = []
    archetype_counts: Dict[str, int] = {a: 0 for a in ARCHETYPES}

    for idx in range(max(1, int(count))):
        archetype = ARCHETYPES[idx % len(ARCHETYPES)]
        task_id = f"task_{seed}_{idx + 1:03d}_{archetype[:6]}"
        task_dir = batch_root / task_id
        pkg = generate_single_task(
            task_dir=task_dir,
            task_id=task_id,
            seed=seed,
            index=idx,
            archetype=archetype,
            fault_probe=False,
        )
        tasks.append(pkg)
        archetype_counts[archetype] += 1

    if include_fault_probe:
        probe_id = f"task_{seed}_999_fault_probe"
        probe_pkg = generate_single_task(
            task_dir=batch_root / probe_id,
            task_id=probe_id,
            seed=seed,
            index=999,
            archetype="clean_colorimetric",
            fault_probe=True,
        )
        tasks.append(probe_pkg)

    manifest = {
        "batch_id": batch_root.name,
        "batch_dir": str(batch_root),
        "seed": seed,
        "requested_count": count,
        "include_fault_probe": include_fault_probe,
        "total_generated": len(tasks),
        "archetype_counts": archetype_counts,
        "task_ids": [t["task_id"] for t in tasks],
    }
    (batch_root / "batch_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return {
        "manifest": manifest,
        "tasks": tasks,
    }
