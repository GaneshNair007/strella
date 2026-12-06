"""
FastAPI Router for STRELA-Bench Visual Task Factory Demo Endpoints.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from factory.evaluator import evaluate_batch
from factory.generator import generate_batch
from factory.validator import validate_batch

router = APIRouter(prefix="/api/factory", tags=["Visual Task Factory"])

BASE_DIR = Path(__file__).resolve().parent.parent.parent
GENERATED_TASKS_DIR = BASE_DIR / "generated_tasks"
GENERATED_TASKS_DIR.mkdir(parents=True, exist_ok=True)


class GenerateBatchRequest(BaseModel):
    count: int = Field(default=12, ge=4, le=100)
    seed: int = Field(default=42, ge=0, le=999999)
    include_fault_probe: bool = Field(default=True)
    batch_id: Optional[str] = Field(default=None)


class ValidateBatchRequest(BaseModel):
    batch_id: str
    run_live_blind_probe: bool = Field(default=False)


class EvaluateBatchRequest(BaseModel):
    batch_id: str
    models: List[str] = Field(default_factory=lambda: ["gemini", "openai"])
    limit: Optional[int] = Field(default=8, ge=1, le=100)
    dry_run: bool = Field(default=False)


def _resolve_batch_dir(batch_id: Optional[str]) -> Path:
    if not batch_id:
        batches = _list_batch_dirs()
        if not batches:
            raise HTTPException(status_code=404, detail="No generated task batches found.")
        return batches[0]
    safe_name = Path(batch_id).name
    target = GENERATED_TASKS_DIR / safe_name
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Batch '{safe_name}' not found.")
    return target


def _list_batch_dirs() -> List[Path]:
    if not GENERATED_TASKS_DIR.exists():
        return []
    dirs = [
        p for p in GENERATED_TASKS_DIR.iterdir()
        if p.is_dir() and not p.name.startswith("_") and ((p / "batch_manifest.json").exists() or any(p.iterdir()))
    ]
    # Prefer sample_batch_42 if sorted last, otherwise sort by mtime descending
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return dirs


def _serialize_task_dir(batch_id: str, tdir: Path) -> Dict[str, Any]:
    spec = json.loads((tdir / "spec.json").read_text(encoding="utf-8"))
    qa = json.loads((tdir / "qa.json").read_text(encoding="utf-8"))
    val_path = tdir / "validation.json"
    validation = json.loads(val_path.read_text(encoding="utf-8")) if val_path.exists() else None
    return {
        "task_id": spec["task_id"],
        "batch_id": batch_id,
        "archetype": spec["archetype"],
        "difficulty": spec.get("difficulty", "medium"),
        "is_fault_probe": bool(spec.get("is_fault_probe", False)),
        "true_ppm": spec["true_ppm"],
        "true_tier": spec["true_tier"],
        "lighting": spec.get("lighting"),
        "defect": spec.get("defect"),
        "image_url": f"/static/generated_tasks/{batch_id}/{spec['task_id']}/image.png",
        "reference_answer": qa["reference_answer"],
        "question": qa["question"],
        "status": validation["status"] if validation else "UNVALIDATED",
        "passed": validation["passed"] if validation else None,
        "spec": spec,
        "qa": qa,
        "validation": validation,
    }


def _load_batch_tasks(
    bdir: Path,
    archetype: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    batch_id = bdir.name
    tasks: List[Dict[str, Any]] = []
    for tdir in sorted(bdir.iterdir()):
        if not tdir.is_dir() or not (tdir / "spec.json").exists() or not (tdir / "qa.json").exists():
            continue
        item = _serialize_task_dir(batch_id, tdir)
        if archetype and archetype.lower() != "all" and item["archetype"] != archetype:
            continue
        if status and status.lower() != "all" and (item["status"] or "").upper() != status.upper():
            continue
        tasks.append(item)
    return tasks


@router.post("/generate")
def api_generate_batch(payload: GenerateBatchRequest) -> Dict[str, Any]:
    """Generates a deterministic synthetic batch and runs all 4 validation gates."""
    batch_name = Path(payload.batch_id).name if payload.batch_id else f"batch_{payload.seed}"
    out_dir = GENERATED_TASKS_DIR / batch_name

    # Clear existing task dirs if regenerating the same batch_id cleanly
    if out_dir.exists():
        import shutil
        shutil.rmtree(out_dir)

    gen_res = generate_batch(
        count=payload.count,
        seed=payload.seed,
        out_dir=out_dir,
        include_fault_probe=payload.include_fault_probe,
    )
    audit = validate_batch(out_dir, run_live_blind_probe=False)
    tasks = _load_batch_tasks(out_dir)

    return {
        "batch_id": batch_name,
        "seed": payload.seed,
        "summary": {
            "total_generated": audit["total_generated"],
            "accepted_count": audit["accepted_count"],
            "rejected_count": audit["rejected_count"],
            "pass_rate_pct": audit["pass_rate_pct"],
            "archetype_counts": gen_res["manifest"]["archetype_counts"],
        },
        "tasks": tasks,
        "validation_audit": audit,
    }


@router.get("/batches")
def api_list_batches() -> Dict[str, Any]:
    """Lists available generated task batches."""
    batches: List[Dict[str, Any]] = []
    for bdir in _list_batch_dirs():
        manifest_path = bdir / "batch_manifest.json"
        audit_path = bdir / "validation_audit.json"
        report_path = bdir / "vlm_benchmark_report.json"

        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
        batches.append({
            "batch_id": bdir.name,
            "seed": manifest.get("seed"),
            "total_generated": audit.get("total_generated", manifest.get("total_generated", 0)),
            "accepted_count": audit.get("accepted_count", 0),
            "rejected_count": audit.get("rejected_count", 0),
            "pass_rate_pct": audit.get("pass_rate_pct"),
            "archetype_counts": manifest.get("archetype_counts", {}),
            "has_benchmark": report_path.exists(),
            "updated_at": datetime.fromtimestamp(bdir.stat().st_mtime, tz=timezone.utc).isoformat(),
        })
    return {"batches": batches}


@router.get("/tasks")
def api_get_tasks(
    batch_id: Optional[str] = Query(default=None),
    archetype: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Returns standardized task packages with image URLs, ground truth, and gate results."""
    bdir = _resolve_batch_dir(batch_id)
    tasks = _load_batch_tasks(bdir, archetype=archetype, status=status)
    audit_path = bdir / "validation_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else None
    return {
        "batch_id": bdir.name,
        "count": len(tasks),
        "tasks": tasks,
        "validation_audit": audit,
    }


@router.post("/validate")
def api_validate_batch(payload: ValidateBatchRequest) -> Dict[str, Any]:
    """Re-runs all 4 automated validation gates on a selected batch."""
    bdir = _resolve_batch_dir(payload.batch_id)
    audit = validate_batch(bdir, run_live_blind_probe=payload.run_live_blind_probe)
    return audit


@router.post("/evaluate")
def api_evaluate_batch(payload: EvaluateBatchRequest) -> Dict[str, Any]:
    """Runs frontier VLM evaluation (or explicit dry-run) on a selected batch."""
    bdir = _resolve_batch_dir(payload.batch_id)
    report = evaluate_batch(
        bdir,
        models=payload.models,
        limit=payload.limit,
        dry_run=payload.dry_run,
    )
    return _enrich_benchmark_urls(bdir.name, report)


@router.get("/benchmark")
def api_get_benchmark(batch_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    """Returns the latest VLM benchmark report for a batch."""
    bdir = _resolve_batch_dir(batch_id)
    report_path = bdir / "vlm_benchmark_report.json"
    if not report_path.exists():
        return {
            "exists": False,
            "batch_id": bdir.name,
            "is_dry_run": False,
            "evaluated_task_count": 0,
            "models": [],
            "failure_examples": [],
            "api_errors": [],
            "chart_url": None,
        }
    report = json.loads(report_path.read_text(encoding="utf-8"))
    return _enrich_benchmark_urls(bdir.name, report)


def _enrich_benchmark_urls(batch_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
    enriched = dict(report)
    enriched["exists"] = True
    chart_file = GENERATED_TASKS_DIR / batch_id / "vlm_failure_matrix.png"
    enriched["chart_url"] = (
        f"/static/generated_tasks/{batch_id}/vlm_failure_matrix.png" if chart_file.exists() else None
    )
    failures = []
    for ex in enriched.get("failure_examples", []):
        ex_copy = dict(ex)
        task_id = ex_copy.get("task_id")
        ex_copy["image_url"] = f"/static/generated_tasks/{batch_id}/{task_id}/image.png"
        failures.append(ex_copy)
    enriched["failure_examples"] = failures
    return enriched
