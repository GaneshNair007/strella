"""
Automated Deterministic Validation Gates & Audit Logger for STRELA-Bench.

Every generated task package must pass 4 independent verification gates:
1. Bounding-Box Non-Overlap & Viewport Check
2. Vision Scanner Physics Verification (reusing backend/engine/vision_scanner.py)
3. Ground-Truth Determinism & Non-Ambiguity Check (reusing backend/engine/statutory.py)
4. Blind-LLM / Prompt-Leakage Filter (ensuring visual grounding is strictly required)
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import httpx
import numpy as np

from backend.engine.vision_scanner import vision_scanner
from factory.generator import (
    ARCHETYPES,
    DEFECT_TYPES,
    _solve_statutory_action,
    ppm_to_exposure_tier,
)

CHILD_BBOX_KEYS: Tuple[str, ...] = (
    "active_patch_label",
    "active_patch",
    "reference_bar_title",
    "reference_bar",
    "worker_badge_block",
    "qr_code",
    "patch_c_indicator",
)


def _boxes_overlap(a: List[int], b: List[int], min_gap: int = 0) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    if ax2 + min_gap <= bx1 or bx2 + min_gap <= ax1:
        return False
    if ay2 + min_gap <= by1 or by2 + min_gap <= ay1:
        return False
    return True


def _gate_bbox_and_viewport(spec: Dict[str, Any]) -> Dict[str, Any]:
    width = int(spec["canvas"]["width"])
    height = int(spec["canvas"]["height"])
    bboxes: Dict[str, List[int]] = spec.get("bounding_boxes", {})

    out_of_bounds: List[str] = []
    for name, box in bboxes.items():
        if len(box) != 4:
            out_of_bounds.append(f"{name}: invalid bbox length")
            continue
        x1, y1, x2, y2 = box
        if x1 < 0 or y1 < 0 or x2 > width or y2 > height or x2 <= x1 or y2 <= y1:
            out_of_bounds.append(f"{name}={box} outside [0,0,{width},{height}]")

    overlaps: List[str] = []
    present_keys = [k for k in CHILD_BBOX_KEYS if k in bboxes]
    for i in range(len(present_keys)):
        for j in range(i + 1, len(present_keys)):
            k1, k2 = present_keys[i], present_keys[j]
            if _boxes_overlap(bboxes[k1], bboxes[k2]):
                overlaps.append(f"{k1} overlaps {k2}")

    passed = (len(out_of_bounds) == 0) and (len(overlaps) == 0)
    reasons = out_of_bounds + overlaps
    return {
        "gate": "bbox_non_overlap",
        "passed": passed,
        "reasons": reasons,
    }


def _gate_vision_physics(spec: Dict[str, Any], image_path: Path) -> Dict[str, Any]:
    if not image_path.exists():
        return {
            "gate": "vision_scanner_physics",
            "passed": False,
            "reasons": ["Missing image.png"],
        }

    image_bytes = image_path.read_bytes()
    analysis = vision_scanner.analyze_badge_image(image_bytes, require_blue_strip=True)

    arr_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if arr_bgr is None:
        return {
            "gate": "vision_scanner_physics",
            "passed": False,
            "reasons": ["OpenCV failed to decode image.png"],
        }

    gray = cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2GRAY)
    laplacian_var = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2)

    # Local Patch A optical inspection using spec's active_patch coordinates
    ax1, ay1, ax2, ay2 = spec["bounding_boxes"]["active_patch"]
    ax1c, ay1c = max(0, ax1 + 8), max(0, ay1 + 8)
    ax2c, ay2c = min(gray.shape[1], ax2 - 8), min(gray.shape[0], ay2 - 8)
    patch_gray = gray[ay1c:ay2c, ax1c:ax2c] if (ax2c > ax1c and ay2c > ay1c) else gray
    patch_glare_fraction = round(float((patch_gray > 240).mean()), 3)
    patch_dark_fraction = round(float((patch_gray < 48).mean()), 3)

    archetype = spec["archetype"]
    reasons: List[str] = []

    if archetype == "quality_tamper_rejection":
        defect_type = (spec.get("defect") or {}).get("defect_type")
        quality = analysis.get("quality_scorecard", {})
        quality_issues = quality.get("quality_issues", [])
        triggered_signal = (
            (not analysis.get("success", False))
            or (not analysis.get("strip_detected", True))
            or (quality.get("quality_rating") in ("ACCEPTABLE", "POOR"))
            or (len(quality_issues) > 0)
            or (patch_glare_fraction >= 0.30)
            or (patch_dark_fraction >= 0.40)
            or (laplacian_var < 35.0)
        )
        if not triggered_signal:
            reasons.append(
                f"Tamper/rejection task ({defect_type}) failed to trigger physical quality or substrate failure."
            )
    else:
        if not analysis.get("success", False):
            reasons.append(analysis.get("error", "VisionScanner rejected valid badge substrate/QR"))
        if patch_glare_fraction > 0.35:
            reasons.append(f"Unexpected specular glare on Patch A (glare_fraction={patch_glare_fraction})")
        if patch_dark_fraction > 0.40:
            reasons.append(f"Unexpected occlusion/dark block on Patch A (dark_fraction={patch_dark_fraction})")
        if laplacian_var < 35.0:
            reasons.append(f"Unexpected blur on non-reject task (laplacian_var={laplacian_var})")

    return {
        "gate": "vision_scanner_physics",
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "telemetry": {
            "scanner_success": bool(analysis.get("success", False)),
            "strip_detected": bool(analysis.get("strip_detected", False)),
            "qr_detected": bool((analysis.get("qr_data") or {}).get("qr_detected", False)),
            "quality_rating": (analysis.get("quality_scorecard") or {}).get("quality_rating"),
            "laplacian_var": laplacian_var,
            "patch_glare_fraction": patch_glare_fraction,
            "patch_dark_fraction": patch_dark_fraction,
        },
    }


def _gate_ground_truth_determinism(spec: Dict[str, Any], qa: Dict[str, Any]) -> Dict[str, Any]:
    reasons: List[str] = []
    true_ppm = float(spec["true_ppm"])
    archetype = spec["archetype"]
    ref_answer = str(qa.get("reference_answer", "")).strip()

    # Check boundary deadzone ambiguity (only needed for non-reject tasks)
    if archetype != "quality_tamper_rejection":
        for boundary in (1.0, 3.0, 5.0):
            if abs(true_ppm - boundary) < 0.15:
                reasons.append(f"true_ppm={true_ppm} is too close to tier boundary {boundary} ppm")

    recomputed_tier = ppm_to_exposure_tier(true_ppm)
    if recomputed_tier != spec.get("true_tier"):
        reasons.append(f"Tier mismatch: spec has {spec.get('true_tier')}, solver gives {recomputed_tier}")

    if archetype in ("clean_colorimetric", "amber_lighting_calibration"):
        if ref_answer != recomputed_tier:
            reasons.append(f"QA answer '{ref_answer}' != deterministic tier '{recomputed_tier}'")
    elif archetype == "multimodal_statutory_referral":
        recomputed_stat = _solve_statutory_action(
            true_ppm=true_ppm,
            shift_hours=float(spec["shift_hours"]),
            prior_7day_load=float(spec["prior_7day_load"]),
            patch_b_drift=float(spec["patch_b_drift"]),
            patch_c_condition=str(spec["patch_c_condition"]),
        )
        if ref_answer != recomputed_stat["clinical_action"]:
            reasons.append(
                f"QA action '{ref_answer}' != statutory.py '{recomputed_stat['clinical_action']}'"
            )
    elif archetype == "quality_tamper_rejection":
        if ref_answer != "REJECT_UNREADABLE":
            reasons.append(f"Rejection archetype answer '{ref_answer}' must be 'REJECT_UNREADABLE'")
    else:
        reasons.append(f"Unknown archetype '{archetype}'")

    return {
        "gate": "ground_truth_determinism",
        "passed": len(reasons) == 0,
        "reasons": reasons,
    }


def _blind_llm_probe_text_only(question: str, api_key: str, model: str) -> Optional[str]:
    """Optional text-only probe (no image) via Groq to verify question is unsolvable without vision."""
    try:
        resp = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0.0,
                "max_tokens": 48,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You have NO image. If the question requires seeing an image to answer reliably, "
                            "reply strictly CANNOT_ANSWER_WITHOUT_IMAGE. Only output an answer choice if it can be "
                            "deduced 100% from text alone."
                        ),
                    },
                    {"role": "user", "content": question},
                ],
            },
            timeout=12.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
    except Exception:
        pass
    return None


def _gate_blind_llm_leakage(
    spec: Dict[str, Any],
    qa: Dict[str, Any],
    run_live_blind_probe: bool = False,
) -> Dict[str, Any]:
    """
    Verifies the task requires visual evidence and contains zero text-only answer leakage.
    Combines deterministic lexical/numeric leakage checks with optional live Blind-LLM text probe.
    """
    question = str(qa.get("question", ""))
    q_lower = question.lower()
    ref = str(qa.get("reference_answer", ""))
    reasons: List[str] = []

    # 1. Must not leak true ppm, patch RGB, Delta E, or internal defect enum keys in the prompt text
    true_ppm_str = f"{float(spec['true_ppm']):.2f}"
    if true_ppm_str in question or f"rgb {tuple(spec['patch_rgb'])}".lower() in q_lower:
        reasons.append("Prompt text leaks true_ppm or patch RGB values.")

    for defect in DEFECT_TYPES:
        if defect in q_lower:
            reasons.append(f"Prompt text leaks specific defect identifier '{defect}'.")

    # 2. Statutory tasks must not leak prior_7day_load >= 35.0 (which would solve Tier 3 without image)
    if spec["archetype"] == "multimodal_statutory_referral":
        if float(spec["prior_7day_load"]) >= 35.0:
            reasons.append("prior_7day_load >= 35.0 allows solving MANDATORY_OHC_REFERRAL without reading the patch.")
        if f"{spec['prior_7day_load']:.1f}" in question:
            reasons.append("Prompt text leaks printed badge prior_7day_load value instead of requiring OCR.")

    # 3. Ensure question does not accidentally isolate a single answer word outside the choice list
    if f"answer is {ref.lower()}" in q_lower or f"expected: {ref.lower()}" in q_lower:
        reasons.append("Prompt explicitly reveals reference answer.")

    blind_probe_note = "deterministic_lexical_check"
    if run_live_blind_probe and os.environ.get("GROQ_API_KEY"):
        model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
        probe_reply = _blind_llm_probe_text_only(question, os.environ["GROQ_API_KEY"], model)
        if probe_reply is not None:
            blind_probe_note = f"live_groq_blind_probe:{probe_reply[:60]}"
            if "CANNOT_ANSWER_WITHOUT_IMAGE" not in probe_reply.upper():
                # Flag only if blind LLM confidently guessed the exact answer
                cleaned = re.sub(r"[^A-Z0-9_]", "", probe_reply.upper())
                if cleaned == ref.upper():
                    reasons.append(f"Live Blind-LLM guessed '{ref}' without seeing the image.")

    return {
        "gate": "blind_llm_leakage_filter",
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "probe_mode": blind_probe_note,
    }


def validate_task_package(
    task_dir: str | Path,
    run_live_blind_probe: bool = False,
) -> Dict[str, Any]:
    """Runs all 4 validation gates on a single task directory and writes `validation.json`."""
    tdir = Path(task_dir)
    spec = json.loads((tdir / "spec.json").read_text(encoding="utf-8"))
    qa = json.loads((tdir / "qa.json").read_text(encoding="utf-8"))
    image_path = tdir / "image.png"

    gates = [
        _gate_bbox_and_viewport(spec),
        _gate_vision_physics(spec, image_path),
        _gate_ground_truth_determinism(spec, qa),
        _gate_blind_llm_leakage(spec, qa, run_live_blind_probe=run_live_blind_probe),
    ]

    overall_passed = all(g["passed"] for g in gates)
    rejection_reasons = [
        f"[{g['gate']}] {r}"
        for g in gates
        if not g["passed"]
        for r in g["reasons"]
    ]

    validation_result = {
        "task_id": spec["task_id"],
        "archetype": spec["archetype"],
        "is_fault_probe": bool(spec.get("is_fault_probe", False)),
        "status": "ACCEPTED" if overall_passed else "REJECTED",
        "passed": overall_passed,
        "rejection_reasons": rejection_reasons,
        "gates": {g["gate"]: g for g in gates},
    }
    (tdir / "validation.json").write_text(json.dumps(validation_result, indent=2), encoding="utf-8")
    return validation_result


def validate_batch(
    batch_dir: str | Path,
    run_live_blind_probe: bool = False,
) -> Dict[str, Any]:
    """
    Validates every task directory inside `batch_dir` and writes `validation_audit.json`.
    """
    bdir = Path(batch_dir)
    task_dirs = sorted(
        [p for p in bdir.iterdir() if p.is_dir() and (p / "spec.json").exists() and (p / "qa.json").exists()]
    )

    results: List[Dict[str, Any]] = []
    per_gate_stats: Dict[str, Dict[str, int]] = {
        "bbox_non_overlap": {"passed": 0, "failed": 0},
        "vision_scanner_physics": {"passed": 0, "failed": 0},
        "ground_truth_determinism": {"passed": 0, "failed": 0},
        "blind_llm_leakage_filter": {"passed": 0, "failed": 0},
    }
    per_archetype: Dict[str, Dict[str, int]] = {a: {"accepted": 0, "rejected": 0} for a in ARCHETYPES}

    accepted_tasks: List[str] = []
    rejected_tasks: List[Dict[str, Any]] = []

    for idx, tdir in enumerate(task_dirs):
        # Probe blind LLM on at most 1 task per batch if explicitly enabled to avoid rate limits
        res = validate_task_package(tdir, run_live_blind_probe=(run_live_blind_probe and idx == 0))
        results.append(res)

        for gate_name, gate_res in res["gates"].items():
            if gate_res["passed"]:
                per_gate_stats[gate_name]["passed"] += 1
            else:
                per_gate_stats[gate_name]["failed"] += 1

        arch = res["archetype"]
        if arch not in per_archetype:
            per_archetype[arch] = {"accepted": 0, "rejected": 0}

        if res["passed"]:
            accepted_tasks.append(res["task_id"])
            per_archetype[arch]["accepted"] += 1
        else:
            rejected_tasks.append({
                "task_id": res["task_id"],
                "archetype": arch,
                "is_fault_probe": res["is_fault_probe"],
                "reasons": res["rejection_reasons"],
            })
            per_archetype[arch]["rejected"] += 1

    total = len(results)
    audit = {
        "batch_id": bdir.name,
        "batch_dir": str(bdir),
        "total_generated": total,
        "accepted_count": len(accepted_tasks),
        "rejected_count": len(rejected_tasks),
        "pass_rate_pct": round((len(accepted_tasks) / max(1, total)) * 100.0, 1),
        "per_gate_summary": per_gate_stats,
        "per_archetype_summary": per_archetype,
        "accepted_tasks": accepted_tasks,
        "rejected_tasks": rejected_tasks,
    }
    (bdir / "validation_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit
