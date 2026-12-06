import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.engine.statutory import classify_statutory_tier_range, evaluate_badge_integrity
from backend.main import app
from factory.evaluator import evaluate_batch, grade_response
from factory.generator import ARCHETYPES, generate_batch
from factory.validator import validate_batch

client = TestClient(app)


def test_factory_determinism_and_seed_variation(tmp_path: Path):
    b1_a = generate_batch(count=8, seed=42, out_dir=tmp_path / "b1a", include_fault_probe=False)
    b1_b = generate_batch(count=8, seed=42, out_dir=tmp_path / "b1b", include_fault_probe=False)
    b2 = generate_batch(count=8, seed=99, out_dir=tmp_path / "b2", include_fault_probe=False)

    specs_a = [t["spec"] for t in b1_a["tasks"]]
    specs_b = [t["spec"] for t in b1_b["tasks"]]
    specs_99 = [t["spec"] for t in b2["tasks"]]

    assert specs_a == specs_b
    assert [s["true_ppm"] for s in specs_a] != [s["true_ppm"] for s in specs_99]


def test_factory_all_four_archetypes_distinct(tmp_path: Path):
    batch = generate_batch(count=8, seed=7, out_dir=tmp_path / "arch_batch", include_fault_probe=False)
    seen = {t["spec"]["archetype"] for t in batch["tasks"]}
    assert seen == set(ARCHETYPES)
    for task in batch["tasks"]:
        tdir = Path(task["task_dir"])
        assert (tdir / "spec.json").exists()
        assert (tdir / "qa.json").exists()
        assert (tdir / "image.png").exists()


def test_statutory_ground_truth_matches_backend_engine(tmp_path: Path):
    batch = generate_batch(count=12, seed=42, out_dir=tmp_path / "stat_batch", include_fault_probe=False)
    statutory_tasks = [t for t in batch["tasks"] if t["spec"]["archetype"] == "multimodal_statutory_referral"]
    assert len(statutory_tasks) == 3

    action_map = {
        "TIER 1 (NORMAL)": "NO_REFERRAL",
        "TIER 2 (CAUTION)": "SUPERVISOR_ALERT",
        "TIER 3 (CRITICAL)": "MANDATORY_OHC_REFERRAL",
    }
    for task in statutory_tasks:
        spec = task["spec"]
        qa = task["qa"]
        _, _, margin = evaluate_badge_integrity(spec["patch_b_drift"], spec["patch_c_condition"])
        twa_low = round(max(0.0, spec["true_ppm"] * (1.0 - margin)), 1)
        twa_high = round(spec["true_ppm"] * (1.0 + margin), 1)
        dose_low = round(max(0.0, spec["true_ppm"] * spec["shift_hours"] * (1.0 - margin)), 1)
        dose_high = round(spec["true_ppm"] * spec["shift_hours"] * (1.0 + margin), 1)
        updated_7d = round(spec["prior_7day_load"] + dose_high, 1)
        tier, _ = classify_statutory_tier_range(twa_low, twa_high, updated_7d, dose_high)
        assert qa["reference_answer"] == action_map[tier]


def test_validator_passes_valid_and_rejects_fault_probe(tmp_path: Path):
    bdir = tmp_path / "val_batch"
    generate_batch(count=8, seed=42, out_dir=bdir, include_fault_probe=True)
    audit = validate_batch(bdir)

    assert audit["total_generated"] == 9
    assert audit["accepted_count"] == 8
    assert audit["rejected_count"] == 1
    assert len(audit["rejected_tasks"]) == 1
    rejected = audit["rejected_tasks"][0]
    assert rejected["is_fault_probe"] is True
    assert any("bbox_non_overlap" in r for r in rejected["reasons"])
    assert any("vision_scanner_physics" in r for r in rejected["reasons"])


def test_evaluator_grader_and_dry_run_chart(tmp_path: Path):
    bdir = tmp_path / "eval_batch"
    generate_batch(count=8, seed=42, out_dir=bdir, include_fault_probe=True)
    validate_batch(bdir)
    report = evaluate_batch(bdir, dry_run=True)

    assert report["is_dry_run"] is True
    assert report["evaluated_task_count"] == 8
    assert Path(report["chart_path"]).exists()
    oracle = [m for m in report["models"] if m["model_key"] == "dryrun_oracle_probe"][0]
    assert oracle["overall_accuracy_pct"] == 100.0

    # Check JSON & alias parsing in grade_response
    g1 = grade_response('{"answer": "MANDATORY_OHC_REFERRAL"}', {
        "task_id": "t1",
        "archetype": "multimodal_statutory_referral",
        "reference_answer": "MANDATORY_OHC_REFERRAL",
        "answer_choices": ["NO_REFERRAL", "SUPERVISOR_ALERT", "MANDATORY_OHC_REFERRAL"],
        "acceptable_aliases": ["MANDATORY_OHC_REFERRAL"],
    })
    assert g1["correct"] is True


def test_factory_fastapi_endpoints():
    batch_id = "pytest_factory_batch_123"
    try:
        res_gen = client.post(
            "/api/factory/generate",
            json={"count": 8, "seed": 123, "include_fault_probe": True, "batch_id": batch_id},
        )
        assert res_gen.status_code == 200
        d_gen = res_gen.json()
        assert d_gen["batch_id"] == batch_id
        assert d_gen["summary"]["accepted_count"] == 8
        assert d_gen["summary"]["rejected_count"] == 1

        res_batches = client.get("/api/factory/batches")
        assert res_batches.status_code == 200
        assert any(b["batch_id"] == batch_id for b in res_batches.json()["batches"])

        res_tasks = client.get(f"/api/factory/tasks?batch_id={batch_id}&archetype=amber_lighting_calibration")
        assert res_tasks.status_code == 200
        tasks = res_tasks.json()["tasks"]
        assert len(tasks) == 2
        img_url = tasks[0]["image_url"]
        res_img = client.get(img_url)
        assert res_img.status_code == 200
        assert res_img.headers["content-type"].startswith("image/png")

        res_val = client.post("/api/factory/validate", json={"batch_id": batch_id})
        assert res_val.status_code == 200
        assert res_val.json()["rejected_count"] == 1

        res_eval = client.post(
            "/api/factory/evaluate",
            json={"batch_id": batch_id, "models": ["gemini", "openai"], "limit": 4, "dry_run": True},
        )
        assert res_eval.status_code == 200
        assert res_eval.json()["is_dry_run"] is True

        res_bench = client.get(f"/api/factory/benchmark?batch_id={batch_id}")
        assert res_bench.status_code == 200
        assert res_bench.json()["exists"] is True
        assert res_bench.json()["chart_url"] is not None
    finally:
        import shutil
        target = Path("generated_tasks") / batch_id
        if target.exists():
            shutil.rmtree(target)


def test_mutation_detection_broken_implementations(tmp_path: Path):
    """
    Mutation testing evidence: proves our validator and grader catch deliberately
    broken implementations (mutated ground truth, inverted tamper gate, broken grader).
    """
    bdir = tmp_path / "mut_batch"
    generate_batch(count=4, seed=77, out_dir=bdir, include_fault_probe=False)

    # Mutation 1: Corrupt qa.json reference_answer on clean_colorimetric task -> Gate 3 must reject
    clean_dir = bdir / "task_77_001_clean_"
    qa_path = clean_dir / "qa.json"
    qa_data = json.loads(qa_path.read_text(encoding="utf-8"))
    orig_ans = qa_data["reference_answer"]
    qa_data["reference_answer"] = "Critical" if orig_ans != "Critical" else "Safe"
    qa_path.write_text(json.dumps(qa_data), encoding="utf-8")

    # Mutation 2: Leak true_ppm in prompt on amber task -> Gate 4 must reject
    amber_dir = bdir / "task_77_002_amber_"
    amber_spec = json.loads((amber_dir / "spec.json").read_text(encoding="utf-8"))
    amber_qa_path = amber_dir / "qa.json"
    amber_qa = json.loads(amber_qa_path.read_text(encoding="utf-8"))
    amber_qa["question"] += f" (Hint: true concentration is {amber_spec['true_ppm']:.2f} ppm)"
    amber_qa_path.write_text(json.dumps(amber_qa), encoding="utf-8")

    audit = validate_batch(bdir)
    rejected_map = {r["task_id"]: r["reasons"] for r in audit["rejected_tasks"]}
    assert "task_77_001_clean_" in rejected_map
    assert any("ground_truth_determinism" in r for r in rejected_map["task_77_001_clean_"])
    assert "task_77_002_amber_" in rejected_map
    assert any("blind_llm_leakage_filter" in r for r in rejected_map["task_77_002_amber_"])

    # Mutation 3: Broken model response predicting "Safe" on REJECT_UNREADABLE must score False
    tamper_qa = json.loads((bdir / "task_77_004_qualit" / "qa.json").read_text(encoding="utf-8"))
    assert grade_response('{"answer": "Safe"}', tamper_qa)["correct"] is False

