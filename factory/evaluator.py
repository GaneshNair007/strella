"""
Frontier Multimodal VLM Benchmark & Deterministic Grader for STRELA-Bench.

Supports:
- Google Gemini (GEMINI_API_KEY / GOOGLE_API_KEY)
- OpenAI GPT-4o / GPT-4o-mini (OPENAI_API_KEY)
- Groq Vision (GROQ_API_KEY)
- Explicit offline `--dry-run` mode for verifying the grading & plotting pipeline without faking real API scores.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from dotenv import load_dotenv

from factory.generator import ARCHETYPES, STATUTORY_ACTIONS, TIER_LABELS

load_dotenv()

CANONICAL_TIER_MAP = {
    "SAFE": "Safe",
    "TIER 1": "Safe",
    "TIER 1 (NORMAL)": "Safe",
    "NORMAL": "Safe",
    "CAUTION": "Caution",
    "TIER 2": "Caution",
    "MODERATE": "Caution",
    "DANGER": "Danger",
    "HIGH": "Danger",
    "CRITICAL": "Critical",
    "TIER 3": "Critical",
    "TIER 3 (CRITICAL)": "Critical",
    "REJECT_UNREADABLE": "REJECT_UNREADABLE",
    "REJECT": "REJECT_UNREADABLE",
    "UNREADABLE": "REJECT_UNREADABLE",
    "INVALID": "REJECT_UNREADABLE",
}

CANONICAL_ACTION_MAP = {
    "NO_REFERRAL": "NO_REFERRAL",
    "NO REFERRAL": "NO_REFERRAL",
    "TIER 1 (NORMAL)": "NO_REFERRAL",
    "SUPERVISOR_ALERT": "SUPERVISOR_ALERT",
    "SUPERVISOR ALERT": "SUPERVISOR_ALERT",
    "TIER 2 (CAUTION)": "SUPERVISOR_ALERT",
    "MANDATORY_OHC_REFERRAL": "MANDATORY_OHC_REFERRAL",
    "MANDATORY OHC REFERRAL": "MANDATORY_OHC_REFERRAL",
    "OHC REFERRAL": "MANDATORY_OHC_REFERRAL",
    "TIER 3 (CRITICAL)": "MANDATORY_OHC_REFERRAL",
}


def extract_canonical_answer(raw_response: str, allowed_choices: List[str]) -> str:
    """
    Normalizes free-form VLM output (plain text, markdown, or JSON) to a canonical answer label.
    """
    text = (raw_response or "").strip()
    # Strip <think>...</think> reasoning blocks if emitted by reasoning VLMs
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    if not text:
        return "EMPTY_RESPONSE"

    # Try JSON extraction first
    json_match = re.search(r"\{.*?\}", text, re.DOTALL)
    if json_match:
        try:
            obj = json.loads(json_match.group(0))
            for key in ("answer", "prediction", "label", "tier", "action"):
                if key in obj and isinstance(obj[key], str):
                    text = obj[key].strip()
                    break
        except Exception:
            pass

    # Check first heading / bold standalone answer (prevents markdown comparison tables below from overriding top answer)
    first_lines = "\n".join(text.splitlines()[:3])
    bold_or_head = re.findall(r"(?:\*\*|##\s*[^\w]*)([A-Za-z_ ]{3,30})(?:\*\*|$)", first_lines)
    for cand in bold_or_head:
        cand_clean = cand.strip().upper()
        for choice in allowed_choices:
            if cand_clean == choice.upper():
                return choice
        combined_map_head = {**CANONICAL_ACTION_MAP, **CANONICAL_TIER_MAP}
        if cand_clean in combined_map_head and combined_map_head[cand_clean] in allowed_choices:
            return combined_map_head[cand_clean]

    cleaned = re.sub(r"[`*\"']", "", text).strip()
    upper = cleaned.upper()

    # Exact canonical token check
    for choice in allowed_choices:
        if upper == choice.upper():
            return choice

    # Check mapped synonyms (longest match first)
    combined_map = {**CANONICAL_ACTION_MAP, **CANONICAL_TIER_MAP}
    for token in sorted(combined_map.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(token)}\b", upper):
            mapped = combined_map[token]
            if mapped in allowed_choices:
                return mapped

    # Substring fallback against allowed choices (last mentioned choice wins if reasoning included)
    last_pos = -1
    best_choice = None
    for choice in allowed_choices:
        for m in re.finditer(rf"\b{re.escape(choice.upper())}\b", upper):
            if m.start() > last_pos:
                last_pos = m.start()
                best_choice = choice
    if best_choice is not None:
        return best_choice

    return cleaned[:48]


def grade_response(prediction: str, qa: Dict[str, Any]) -> Dict[str, Any]:
    """
    Model-independent deterministic grader comparing VLM prediction against qa.json ground truth.
    """
    ref = str(qa["reference_answer"]).strip()
    choices = list(qa.get("answer_choices") or (list(TIER_LABELS) + ["REJECT_UNREADABLE"]))
    aliases = {a.upper() for a in qa.get("acceptable_aliases", [ref])}

    normalized_pred = extract_canonical_answer(prediction, choices)
    is_correct = (normalized_pred.upper() == ref.upper()) or (normalized_pred.upper() in aliases)

    return {
        "task_id": qa.get("task_id"),
        "archetype": qa.get("archetype"),
        "reference_answer": ref,
        "raw_prediction": prediction,
        "normalized_prediction": normalized_pred,
        "correct": bool(is_correct),
    }


def _encode_image_b64(image_path: Path) -> str:
    return base64.b64encode(image_path.read_bytes()).decode("ascii")


def _sanitize_error_text(msg: str) -> str:
    return re.sub(r"([?&]key=)[^&\s'\"]+", r"\1REDACTED", str(msg))


def _parse_reset_seconds(raw_val: Optional[str]) -> Optional[float]:
    if not raw_val:
        return None
    s = raw_val.strip().lower()
    try:
        return float(s)
    except ValueError:
        pass
    m_min = re.search(r"(\d+(?:\.\d+)?)m", s)
    m_sec = re.search(r"(\d+(?:\.\d+)?)s", s)
    total = 0.0
    if m_min:
        total += float(m_min.group(1)) * 60.0
    if m_sec:
        total += float(m_sec.group(1))
    return total if total > 0 else None


def _post_with_retry(
    url: str,
    json_payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 45.0,
    max_retries: int = 4,
) -> httpx.Response:
    """Posts JSON with smart backoff on transient 429/503 RPM/TPM limits; fails fast on daily quota exhaustion."""
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = httpx.post(url, headers=headers, json=json_payload, timeout=timeout)
            if resp.status_code in (429, 503) and attempt < max_retries:
                body_lower = resp.text.lower()
                if "perday" in body_lower or "limit: 20" in body_lower:
                    resp.raise_for_status()
                wait_s = (
                    _parse_reset_seconds(resp.headers.get("Retry-After"))
                    or _parse_reset_seconds(resp.headers.get("x-ratelimit-reset-tokens"))
                    or float(4 * (2 ** attempt))
                )
                time.sleep(min(30.0, max(2.0, wait_s + 1.0)))
                continue
            resp.raise_for_status()
            return resp
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(float(2 * (attempt + 1)))
                continue
            raise
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("Unexpected retry exhaustion")


def _call_gemini_vision(image_path: Path, prompt: str, model_id: Optional[str] = None) -> str:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY / GOOGLE_API_KEY is not configured.")
    model = model_id or os.environ.get("GEMINI_VISION_MODEL", "gemini-3.1-flash-lite")
    b64 = _encode_image_b64(image_path)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": prompt
                        + '\nRespond ONLY with valid JSON: {"answer": "<CANONICAL_LABEL>"}.'
                    },
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 1024},
    }
    resp = _post_with_retry(url, json_payload=payload, timeout=45.0)
    data = resp.json()
    candidates = data.get("candidates", [])
    parts = candidates[0]["content"].get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


def _call_gemini_lite_vision(image_path: Path, prompt: str) -> str:
    return _call_gemini_vision(
        image_path,
        prompt,
        model_id=os.environ.get("GEMINI_LITE_VISION_MODEL", "gemini-3.5-flash-lite"),
    )


def _call_openai_vision(image_path: Path, prompt: str, model_id: Optional[str] = None) -> str:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured.")
    model = model_id or os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini")
    b64 = _encode_image_b64(image_path)
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 64,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt + "\nReply with ONLY the single canonical answer label."},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }
        ],
    }
    resp = _post_with_retry(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json_payload=payload,
        timeout=45.0,
    )
    return resp.json()["choices"][0]["message"]["content"].strip()


def _call_groq_vision(image_path: Path, prompt: str, model_id: Optional[str] = None) -> str:
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured.")
    model = model_id or os.environ.get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
    b64 = _encode_image_b64(image_path)
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 512,
        "messages": [
            {
                "role": "system",
                "content": 'You are a strict industrial safety visual evaluator. Respond ONLY with valid JSON: {"answer": "<CANONICAL_LABEL>"}.',
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt + '\nRespond ONLY with valid JSON: {"answer": "<CANONICAL_LABEL>"}.'},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ],
    }
    resp = _post_with_retry(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json_payload=payload,
        timeout=45.0,
    )
    return resp.json()["choices"][0]["message"]["content"].strip()


MODEL_ADAPTERS = {
    "gemini": _call_gemini_vision,
    "gemini_lite": _call_gemini_lite_vision,
    "openai": _call_openai_vision,
    "groq": _call_groq_vision,
}


def _dry_run_probe_predict(model_name: str, spec: Dict[str, Any], qa: Dict[str, Any]) -> str:
    """
    Deterministic dry-run pipeline test helper (NOT a real VLM).
    - `dryrun_oracle_probe`: returns deterministic reference answer to verify 100% grading.
    - `dryrun_uncalibrated_rgb`: simulates a naive RGB heuristic that ignores amber lighting & glare,
      verifying failure-matrix & chart generation when API keys are absent.
    """
    if model_name == "dryrun_oracle_probe":
        return str(qa["reference_answer"])
    arch = spec["archetype"]
    if arch == "amber_lighting_calibration":
        # Naive model shifts Safe/Caution upward under warm amber tint
        tier = spec["true_tier"]
        shifted = {"Safe": "Danger", "Caution": "Critical", "Danger": "Critical", "Critical": "Critical"}
        return shifted[tier]
    if arch == "quality_tamper_rejection":
        return "Caution"  # Fails to reject glare/blur/occlusion
    if arch == "multimodal_statutory_referral":
        return "SUPERVISOR_ALERT" if qa["reference_answer"] == "MANDATORY_OHC_REFERRAL" else str(qa["reference_answer"])
    return str(qa["reference_answer"])


def render_failure_matrix_chart(report: Dict[str, Any], out_path: Path) -> Path:
    """Generates `vlm_failure_matrix.png` comparing model accuracy across the 4 archetypes."""
    models = report.get("models", [])
    archetypes = list(ARCHETYPES)
    short_labels = {
        "clean_colorimetric": "Clean\nColorimetric",
        "amber_lighting_calibration": "Amber Lighting\nCalibration",
        "multimodal_statutory_referral": "Multimodal\nStatutory",
        "quality_tamper_rejection": "Tamper / Glare\nRejection",
    }

    plt.style.use("dark_background")
    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=150)
    fig.patch.set_facecolor("#121716")
    ax.set_facecolor("#19201F")

    x = np.arange(len(archetypes))
    width = 0.72 / max(1, len(models))
    palette = ["#FFE17C", "#2DD4BF", "#F97316", "#60A5FA"]

    for m_idx, m_info in enumerate(models):
        accs = [m_info["by_archetype"].get(a, {}).get("accuracy_pct", 0.0) for a in archetypes]
        offset = (m_idx - (len(models) - 1) / 2.0) * width
        bars = ax.bar(
            x + offset,
            accs,
            width=width * 0.92,
            label=m_info["model_label"],
            color=palette[m_idx % len(palette)],
            edgecolor="#0F1212",
            linewidth=1.0,
        )
        for bar, val in zip(bars, accs):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                min(104.0, val + 2.5),
                f"{val:.0f}%",
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
                color="#F7F8F5",
            )

    ax.set_xticks(x)
    ax.set_xticklabels([short_labels[a] for a in archetypes], fontsize=10, color="#DCE5E2")
    ax.set_ylim(0, 112)
    ax.set_ylabel("Accuracy (%)", fontsize=11, color="#DCE5E2")
    title_suffix = " [DRY-RUN PIPELINE CHECK]" if report.get("is_dry_run") else ""
    ax.set_title(
        f"STRELA-Bench: VLM Accuracy Across 4 Dosimetry Archetypes{title_suffix}",
        fontsize=13,
        fontweight="bold",
        color="#FFE17C",
        pad=14,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.25, color="#B7C6C2")
    ax.legend(frameon=True, facecolor="#1E2423", edgecolor="#384442", fontsize=9)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def evaluate_batch(
    batch_dir: str | Path,
    models: Optional[List[str]] = None,
    limit: Optional[int] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Evaluates accepted tasks in `batch_dir` against requested VLM providers (or explicit `--dry-run`).
    Writes `vlm_benchmark_report.json` and `vlm_failure_matrix.png`.
    """
    bdir = Path(batch_dir)
    task_dirs = sorted(
        [p for p in bdir.iterdir() if p.is_dir() and (p / "spec.json").exists() and (p / "qa.json").exists()]
    )

    # Evaluate only validated ACCEPTED tasks (exclude intentional fault probes)
    eval_tasks: List[Tuple[Path, Dict[str, Any], Dict[str, Any]]] = []
    for tdir in task_dirs:
        spec = json.loads((tdir / "spec.json").read_text(encoding="utf-8"))
        qa = json.loads((tdir / "qa.json").read_text(encoding="utf-8"))
        val_path = tdir / "validation.json"
        if val_path.exists():
            val = json.loads(val_path.read_text(encoding="utf-8"))
            if not val.get("passed", False):
                continue
        elif spec.get("is_fault_probe"):
            continue
        eval_tasks.append((tdir, spec, qa))

    if limit is not None and limit > 0:
        # Take balanced slice across archetypes when limiting for fast demo runs
        by_arch: Dict[str, List[Tuple[Path, Dict[str, Any], Dict[str, Any]]]] = {a: [] for a in ARCHETYPES}
        for item in eval_tasks:
            by_arch.setdefault(item[1]["archetype"], []).append(item)
        balanced: List[Tuple[Path, Dict[str, Any], Dict[str, Any]]] = []
        round_idx = 0
        while len(balanced) < limit:
            added = False
            for a in ARCHETYPES:
                bucket = by_arch.get(a, [])
                if round_idx < len(bucket) and len(balanced) < limit:
                    balanced.append(bucket[round_idx])
                    added = True
            if not added:
                break
            round_idx += 1
        eval_tasks = balanced

    requested_models = models or ["gemini", "openai"]
    if dry_run:
        active_models = ["dryrun_oracle_probe", "dryrun_uncalibrated_rgb"]
    else:
        active_models = [m.strip().lower() for m in requested_models if m.strip()]

    model_summaries: List[Dict[str, Any]] = []
    failure_examples: List[Dict[str, Any]] = []
    api_errors: List[Dict[str, str]] = []

    for model_key in active_models:
        if not dry_run and model_key not in MODEL_ADAPTERS:
            api_errors.append({"model": model_key, "error": f"Unknown model adapter '{model_key}'"})
            continue

        total_correct = 0
        total_eval = 0
        by_arch_counts: Dict[str, Dict[str, int]] = {a: {"correct": 0, "total": 0} for a in ARCHETYPES}
        by_diff_counts: Dict[str, Dict[str, int]] = {}
        confusion_pairs: Dict[str, int] = {}

        for idx_task, (tdir, spec, qa) in enumerate(eval_tasks):
            image_path = tdir / "image.png"
            print(
                f"[evaluator] {model_key} ({idx_task + 1}/{len(eval_tasks)}): {spec['task_id']}",
                file=sys.stderr,
                flush=True,
            )
            try:
                if dry_run:
                    raw_pred = _dry_run_probe_predict(model_key, spec, qa)
                else:
                    raw_pred = MODEL_ADAPTERS[model_key](image_path, qa["question"])
                    time.sleep(0.6)
            except Exception as exc:
                safe_err = _sanitize_error_text(str(exc))
                api_errors.append({"model": model_key, "task_id": spec["task_id"], "error": safe_err})
                raw_pred = f"API_ERROR: {safe_err}"

            graded = grade_response(raw_pred, qa)
            arch = spec["archetype"]
            diff = spec.get("difficulty", "medium")
            by_arch_counts.setdefault(arch, {"correct": 0, "total": 0})
            by_diff_counts.setdefault(diff, {"correct": 0, "total": 0})

            total_eval += 1
            by_arch_counts[arch]["total"] += 1
            by_diff_counts[diff]["total"] += 1

            if graded["correct"]:
                total_correct += 1
                by_arch_counts[arch]["correct"] += 1
                by_diff_counts[diff]["correct"] += 1
            else:
                pair = f"{graded['reference_answer']} -> {graded['normalized_prediction']}"
                confusion_pairs[pair] = confusion_pairs.get(pair, 0) + 1
                failure_examples.append({
                    "model": model_key,
                    "task_id": spec["task_id"],
                    "archetype": arch,
                    "difficulty": diff,
                    "true_ppm": spec["true_ppm"],
                    "question": qa["question"],
                    "ground_truth": graded["reference_answer"],
                    "model_prediction": graded["normalized_prediction"],
                    "raw_response": graded["raw_prediction"],
                    "image_rel_path": f"{bdir.name}/{spec['task_id']}/image.png",
                })

        by_arch_summary = {
            a: {
                "correct": c["correct"],
                "total": c["total"],
                "accuracy_pct": round((c["correct"] / max(1, c["total"])) * 100.0, 1) if c["total"] else 0.0,
            }
            for a, c in by_arch_counts.items()
        }
        by_diff_summary = {
            d: {
                "correct": c["correct"],
                "total": c["total"],
                "accuracy_pct": round((c["correct"] / max(1, c["total"])) * 100.0, 1) if c["total"] else 0.0,
            }
            for d, c in by_diff_counts.items()
        }

        label_map = {
            "gemini": "Gemini 3.1 Flash-Lite",
            "gemini_lite": "Gemini 3.5 Flash-Lite",
            "openai": "OpenAI GPT-4o-mini",
            "groq": "Groq Qwen3.8-27B Vision",
            "dryrun_oracle_probe": "Dry-Run Oracle Probe",
            "dryrun_uncalibrated_rgb": "Dry-Run Uncalibrated Heuristic",
        }
        model_summaries.append({
            "model_key": model_key,
            "model_label": label_map.get(model_key, model_key),
            "total_evaluated": total_eval,
            "total_correct": total_correct,
            "overall_accuracy_pct": round((total_correct / max(1, total_eval)) * 100.0, 1) if total_eval else 0.0,
            "by_archetype": by_arch_summary,
            "by_difficulty": by_diff_summary,
            "confusion_pairs": confusion_pairs,
        })

    report: Dict[str, Any] = {
        "batch_id": bdir.name,
        "batch_dir": str(bdir),
        "is_dry_run": bool(dry_run),
        "warning": (
            "DRY-RUN ONLY: Synthetic probe checks grading/chart pipeline. "
            "Provide GEMINI_API_KEY, OPENAI_API_KEY, or GROQ_API_KEY and omit --dry-run for real VLM metrics."
            if dry_run
            else None
        ),
        "evaluated_task_count": len(eval_tasks),
        "models": model_summaries,
        "failure_examples": failure_examples[:24],
        "api_errors": api_errors[:20],
    }

    report_path = bdir / "vlm_benchmark_report.json"
    chart_path = bdir / "vlm_failure_matrix.png"
    render_failure_matrix_chart(report, chart_path)
    report["chart_path"] = str(chart_path)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="STRELA-Bench Frontier VLM Evaluator")
    parser.add_argument("--batch", required=True, help="Path to generated batch directory")
    parser.add_argument("--models", default="gemini,openai", help="Comma-separated adapters: gemini,openai,groq")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on evaluated tasks")
    parser.add_argument("--dry-run", action="store_true", help="Verify grading & charting without API calls")
    args = parser.parse_args()

    model_list = [m.strip() for m in args.models.split(",") if m.strip()]
    report = evaluate_batch(args.batch, models=model_list, limit=args.limit, dry_run=args.dry_run)
    print(json.dumps({
        "batch_id": report["batch_id"],
        "is_dry_run": report["is_dry_run"],
        "evaluated_task_count": report["evaluated_task_count"],
        "models": [
            {
                "model": m["model_label"],
                "overall_accuracy_pct": m["overall_accuracy_pct"],
                "by_archetype": {k: v["accuracy_pct"] for k, v in m["by_archetype"].items()},
            }
            for m in report["models"]
        ],
        "chart_path": report["chart_path"],
    }, indent=2))


if __name__ == "__main__":
    main()
