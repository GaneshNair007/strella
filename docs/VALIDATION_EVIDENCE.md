# STRELA-Bench — Validation Evidence, Mutation Testing & Failure Analysis

## 1. Automated 4-Gate Validation Audit (`sample_batch_42`)
Source artifact: [`generated_tasks/sample_batch_42/validation_audit.json`](../generated_tasks/sample_batch_42/validation_audit.json)

| Metric / Gate | Passed | Caught / Failed | Notes |
| :--- | :---: | :---: | :--- |
| **Total Tasks Generated** | **24** | **1** | `24` standard tasks (`6` × `4` archetypes) + `1` intentional `--include-fault-probe` |
| **Gate 1 · BBox Non-Overlap & Viewport** | 24 | 1 | Caught `active_patch overlaps worker_badge_block` on `task_42_999_fault_probe` |
| **Gate 2 · Vision Scanner Physics (OpenCV)** | 24 | 1 | Caught `Unexpected occlusion/dark block on Patch A (dark_fraction=0.856)` |
| **Gate 3 · Ground-Truth Determinism** | 25 | 0 | Verified boundary deadzones + exact `statutory.py` parity |
| **Gate 4 · Blind-LLM Leakage Filter** | 25 | 0 | Verified zero prompt leakage of `true_ppm`, RGB, or `prior_7day >= 35` |

---

## 2. Pytest Suite & Mutation Testing Evidence
Test suite: [`tests/test_factory.py`](../tests/test_factory.py) + existing platform suite (`49/49` tests).

### Mutation Tests (`test_mutation_detection_broken_implementations`)
To prove our validator and grader detect broken implementations rather than passing trivially:
1. **Corrupted Ground-Truth Mutation:** Mutated `qa.json["reference_answer"]` on `task_77_001_clean_` → **Caught** by Gate 3 (`ground_truth_determinism`).
2. **Prompt Leakage Mutation:** Injected `true_ppm` into `qa.json["question"]` on `task_77_002_amber_` → **Caught** by Gate 4 (`blind_llm_leakage_filter`).
3. **Broken Tamper Prediction Mutation:** Graded `"Safe"` against a `quality_tamper_rejection` task → **Verified rejected** (`correct == False`).

---

## 3. Documented Manual Fixes Made During Pipeline Engineering
1. **Underscore Stripping Bug in Grader (`factory/evaluator.py`):** Initial regex `re.sub(r"[`*_\"']", "", text)` stripped underscores from `MANDATORY_OHC_REFERRAL` / `REJECT_UNREADABLE`, causing `0%` dry-run oracle score. Fixed regex to preserve `_` and verified `100%` oracle accuracy.
2. **Rotated BBox Expansion (`factory/generator.py`):** Affine rotation (`±4.5°`) on `amber_lighting_calibration` caused axis-aligned bounding boxes of adjacent labels to overlap slightly. Increased vertical padding in `BASE_BBOXES` and constrained rotation to `±3.0°`, eliminating false-positive overlaps.
3. **Motion Blur Laplacian Threshold (`factory/generator.py`):** On certain random seeds (`seed=123`), directional blur alone stayed near `laplacian_var ~ 38`. Combined `37×37` directional motion blur with `(15, 15)` Gaussian defocus so `quality_tamper_rejection` reliably trips Gate 2 across all seeds.
4. **Free-Tier API Rate Limits (`factory/evaluator.py`):** Implemented `Retry-After` / `x-ratelimit-reset-tokens` backoff for Groq (`8,000 TPM`) and fail-fast handling on daily `limit: 20` caps (`gemini-3-flash-preview` / `gemini-3.5-flash`), achieving **0 API errors across 36 live VLM calls**.

---

## 4. Live VLM Benchmark Failure Cases (`sample_batch_42`, 12 Balanced Tasks)
Source artifact: [`generated_tasks/sample_batch_42/vlm_benchmark_report.json`](../generated_tasks/sample_batch_42/vlm_benchmark_report.json)

| Model | Overall | Clean | Amber | Statutory | Tamper/Glare |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Groq `qwen/qwen3.8-27b` Vision** | **75.0%** (`9/12`) | 100.0% | 66.7% | 66.7% | 66.7% |
| **Google `gemini-3.5-flash-lite`** | **66.7%** (`8/12`) | 100.0% | 33.3% | 66.7% | 66.7% |
| **Google `gemini-3.1-flash-lite`** | **58.3%** (`7/12`) | 66.7% | 66.7% | 66.7% | 33.3% |

- **Critical Failure (`task_42_004_qualit`):** Severe specular glare over a `9.33 ppm` strip caused **all 3 VLMs** to output **`Safe`** instead of **`REJECT_UNREADABLE`**.
- **Calibration Drift (`task_42_010_amber_`):** All 3 VLMs under-predicted a `5.64 ppm` `Critical` strip under sodium-vapor lighting as `Danger`.
