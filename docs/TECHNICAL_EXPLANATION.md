# STRELA-Bench — Technical Explanation & Engineering Decisions

**Track:** Innodata AI Hackathon 2026 — **Track 2: Visual Problem & Model Evaluation**  
**Project:** STRELA-Bench (Industrial Colorimetric $H_2S$ Dosimeter Visual Task Factory)

---

## 1. Problem & Real-World Motivation
In oil refineries and petrochemical units, workers wear passive colorimetric Hydrogen Sulfide ($H_2S$) dosimeter wristbands. If a multimodal AI assistant misreads the reactive anthocyanin patch under sodium-vapor amber refinery lighting, glare, or camera blur:
- **False Negatives** fail to trigger statutory **OISD-STD-105 / DGMS** medical triage (`MANDATORY_OHC_REFERRAL`).
- **False Positives** trigger costly unit evacuations.

---

## 2. Core Design Decisions & Assumptions

### Decision 1: Deterministic Programmatic Rendering vs. Diffusion Models
- **Choice:** Parametric Pillow + OpenCV + NumPy rendering (`factory/generator.py`) after computing exact concentrations and statutory tiers in Python.
- **Why:** Diffusion/image-gen models hallucinate RGB colors, blur printed reference bars, and distort QR codes—invalidating colorimetric ground truth. Programmatic rendering guarantees **100% model-independent ground truth** with exact pixel bounding boxes (`spec.json`).

### Decision 2: Deadzone Exclusion Around Tier Boundaries
- **Assumption:** Continuous chemical strips near exact statutory boundaries (`1.0`, `3.0`, `5.0` ppm) are inherently ambiguous to both humans and VLMs.
- **Implementation:** `factory/generator.py` samples concentrations with a strict `±0.15` to `±0.35 ppm` margin away from tier boundaries, and Gate 3 in `factory/validator.py` rejects any candidate inside the deadzone.

### Decision 3: Unified Neutral Prompt Structure (Anti-Leakage)
- **Choice:** `clean_colorimetric`, `amber_lighting_calibration`, and `quality_tamper_rejection` share the exact same question prompt.
- **Why:** If only defective scans asked *"Is this scan readable?"*, a text-only LLM could guess `REJECT_UNREADABLE` without inspecting the image.

---

## 3. Reused Core Components (Zero-Duplication Integration)
Rather than re-implementing safety or vision logic, `factory/` directly reuses the existing verified STRELA engine:
- `backend/engine/statutory.py` → `evaluate_badge_integrity()`, `classify_statutory_tier_range()` (computes deterministic `NO_REFERRAL`, `SUPERVISOR_ALERT`, `MANDATORY_OHC_REFERRAL` in `multimodal_statutory_referral`).
- `backend/engine/vision_scanner.py` → `VisionScanner.rgb_to_lab()`, `VisionScanner.analyze_badge_image()` (CIELAB $\Delta E$ colorimetry, HSV blue-substrate validation, QR decoding, and glare/sharpness quality scorecard in Gate 2).
- `backend/engine/h2s_strip_model.json` → Trained 3-layer MLP colorimetric calibration weights.

---

## 4. Task Variation Strategy (4 Non-Cosmetic Archetypes)
1. **`clean_colorimetric` (Easy):** Studio D65 baseline. Tests pure color matching between Patch A and the 4-tier printed calibration bar (`Safe`, `Caution`, `Danger`, `Critical`).
2. **`amber_lighting_calibration` (Hard):** Applies global sodium-vapor amber illumination (`RGB gain [1.22, 0.98, 0.62]`), affine tilt (`±3°`), and Gaussian sensor noise across **both** the patch and reference bar. Tests visual white-balance calibration vs. raw RGB bias.
3. **`multimodal_statutory_referral` (Hard):** Combines visual patch ppm + printed worker telemetry (`SHIFT LEN`, `PRIOR 7D ppm·h`) through `statutory.py` threshold rules (`TWA ≥ 5.0`, `dose > 20.0`, or `7-day ≥ 35.0`).
4. **`quality_tamper_rejection` (Medium):** Injects 4 physical failure modes (`severe_specular_glare`, `heavy_motion_blur`, `occluded_patch`, `missing_blue_substrate`) requiring `REJECT_UNREADABLE`.

---

## 5. VLM Model Choices & Evaluation Architecture (`factory/evaluator.py`)
- **Providers & Models:**
  - `groq` (`qwen/qwen3.8-27b`) — open-weight multimodal reasoning VLM.
  - `gemini_lite` (`gemini-3.5-flash-lite`) and `gemini` (`gemini-3.1-flash-lite`) — frontier lightweight multimodal models (selected after `gemini-3.5-flash` hit Google's 20-request/day free-tier cap; documented in `docs/VALIDATION_EVIDENCE.md`).
  - `openai` (`gpt-4o-mini`) — pluggable adapter ready when `OPENAI_API_KEY` is provided.
- **Deterministic Grading:** Strict JSON/canonical token extraction (`grade_response`) with zero LLM-as-a-judge circularity and automatic `Retry-After` / `x-ratelimit-reset-tokens` backoff.
