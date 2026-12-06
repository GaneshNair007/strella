<div align="center">

# 🧪 STRELA-Bench
### Industrial Colorimetric Dosimeter Visual Task Factory
**Innodata AI Hackathon 2026 (Hack2skill) · Track 2: Visual Problem & Model Evaluation**

[![Hackathon](https://img.shields.io/badge/Innodata_AI_Hackathon_2026-Track_2:_Visual_Task_Factory-FFE17C?style=for-the-badge&logoColor=171C1B)](docs/TECHNICAL_EXPLANATION.md)
[![Pytest](https://img.shields.io/badge/Pytest-49_Passed_(incl._Mutation)-0B6558?style=for-the-badge)](tests/test_factory.py)
[![Validation](https://img.shields.io/badge/4--Gate_Audit-24_Accepted_%7C_1_Fault_Caught-2DD4BF?style=for-the-badge)](generated_tasks/sample_batch_42/validation_audit.json)
[![Live VLMs](https://img.shields.io/badge/Live_VLM_Eval-3_Models_%7C_0_API_Errors-F97316?style=for-the-badge)](generated_tasks/sample_batch_42/vlm_benchmark_report.json)

[**Architecture**](#-how-strela-bench-works) · [**4 Archetypes**](#-4-meaningful-task-archetypes-live-samples) · [**4 Validation Gates**](#-4-automated-validation-gates) · [**VLM Benchmark**](#-live-frontier-vlm-evaluation) · [**Quickstart**](#-quickstart-cli--live-dashboard) · [**Track 2 Docs**](#-track-2-submission-deliverables)

</div>

---

> [!IMPORTANT]
> **What We Built for Innodata AI Hackathon 2026 (Track 2):**  
> Instead of submitting a static web app, we transformed our H₂S dosimetry engine (**STRELA**) into **STRELA-Bench**—a repeatable, automated **Visual Task Factory** (`factory/`) that:
> 1. **Computes 100% Model-Independent Ground Truth First** in Python (CIELAB $\Delta E$ + `backend/engine/statutory.py`), *then* renders calibrated `640×480` dosimeter wristband PNGs (zero diffusion hallucinations, zero LLM label leakage).
> 2. **Enforces 4 Automated Validation Gates** (`factory/validator.py`), actively catching and quarantining injected faults before evaluation.
> 3. **Benchmarks Real Frontier Multimodal Models** (`factory/evaluator.py`) across 4 failure-mode archetypes, uncovering critical safety failures (e.g., all 3 tested VLMs calling a glare-corrupted `9.33 ppm` strip **`Safe`**).

---

## 🎯 Why H₂S Wristband Visual Errors Matter

In oil refineries and petrochemical units, workers wear passive colorimetric Hydrogen Sulfide ($H_2S$) dosimeter wristbands. If a multimodal AI assistant misreads a subtle anthocyanin patch under **sodium-vapor amber refinery lighting**, **specular glare**, **motion blur**, or **occlusion**:
- **False Negatives** miss toxic exposure above statutory **OISD-STD-105 / DGMS** limits ($\text{TWA} \ge 1.0\text{ ppm}$ Caution / $\ge 5.0\text{ ppm}$ Critical), delaying mandatory clinic (`OHC`) intervention.
- **False Positives** trigger costly false emergency unit evacuations.

---

## 🏗️ How STRELA-Bench Works

```mermaid
flowchart LR
    A["Seeded Parameter Sampler<br/>(Deadzone Guard ±0.15 ppm)"] --> B["Deterministic Truth Solver<br/>(CIELAB + statutory.py)"]
    B --> C["Parametric Wristband Renderer<br/>(640×480 Patch + 4-Tier Bar + QR)"]
    C --> D["4-Archetype Perturbations<br/>(Clean / Amber / Statutory / Defect)"]
    D --> E["4 Validation Gates<br/>(BBox · OpenCV · Truth · Blind-LLM)"]
    E -->|24 Accepted| F["generated_tasks/sample_batch_42/<br/>spec.json · image.png · qa.json"]
    E -->|1 Fault Caught| G["validation_audit.json<br/>Rejection Evidence"]
    F --> H["Live VLM Evaluator<br/>(Gemini 3.1 / 3.5 · Groq Qwen3.8)"]
    H --> I["vlm_benchmark_report.json<br/>+ vlm_failure_matrix.png"]
    F & G & I --> J["FastAPI /api/factory/*<br/>+ Next.js /factory Demo UI"]
```

---

## 🎨 4 Meaningful Task Archetypes (Live Samples)

Every batch cycles evenly across **4 non-cosmetic visual & reasoning challenges** (rendered straight from [`generated_tasks/sample_batch_42/`](generated_tasks/sample_batch_42/)):

| 1 · Clean Colorimetric (`Easy`) | 2 · Amber Lighting Calibration (`Hard`) | 3 · Multimodal Statutory (`Hard`) | 4 · Tamper / Glare Rejection (`Medium`) |
| :---: | :---: | :---: | :---: |
| ![Clean](generated_tasks/sample_batch_42/task_42_001_clean_/image.png) | ![Amber](generated_tasks/sample_batch_42/task_42_002_amber_/image.png) | ![Statutory](generated_tasks/sample_batch_42/task_42_003_multim/image.png) | ![Glare](generated_tasks/sample_batch_42/task_42_004_qualit/image.png) |
| **`task_42_001_clean_`** (`0.66 ppm`) | **`task_42_002_amber_`** (`2.10 ppm`) | **`task_42_003_multim`** (`3.92 ppm`) | **`task_42_004_qualit`** (`9.33 ppm`) |
| Studio D65 baseline patch matching against 4-tier bar | Sodium-vapor amber cast + affine tilt forcing visual white-balance | Combines visual patch ppm + printed `SHIFT LEN` & `PRIOR 7D` | Severe specular glare / blur / occlusion / missing substrate |
| **GT:** `Safe` | **GT:** `Caution` | **GT:** `MANDATORY_OHC_REFERRAL` | **GT:** `REJECT_UNREADABLE` |

---

## 🛡️ 4 Automated Validation Gates

Every generated package is audited by [`factory/validator.py`](factory/validator.py) (`96.0%` pass rate on `sample_batch_42`: `24` accepted, `1` intentional fault probe caught):

| Gate | What It Verifies | `sample_batch_42` Result |
| :--- | :--- | :---: |
| **Gate 1 · BBox Non-Overlap & Viewport** | Patch, labels, reference bar, telemetry card, and QR sit inside `640×480` with zero overlap | `24 Pass` / **`1 Caught`** |
| **Gate 2 · Vision Scanner Physics** | Reuses OpenCV [`vision_scanner.py`](backend/engine/vision_scanner.py) to confirm valid readability & reject-defect triggers | `24 Pass` / **`1 Caught`** |
| **Gate 3 · Ground-Truth Determinism** | Enforces ppm boundary deadzones and re-verifies [`statutory.py`](backend/engine/statutory.py) math from `spec.json` | `25 Pass` / `0 Caught` |
| **Gate 4 · Blind-LLM Leakage Filter** | Confirms prompt text cannot be solved without seeing the image (lexical/numeric + optional LLM probe) | `25 Pass` / `0 Caught` |

<details>
<summary><b>🔍 Click to inspect the caught fault probe & mutation test proof</b></summary>

- **Caught Fault Probe (`task_42_999_fault_probe`):** Injected via `--include-fault-probe` and rejected automatically by two independent gates:
  - `[bbox_non_overlap] active_patch overlaps worker_badge_block`
  - `[vision_scanner_physics] Unexpected occlusion/dark block on Patch A (dark_fraction=0.856)`
- **Mutation Testing (`tests/test_factory.py::test_mutation_detection_broken_implementations`):** Deliberately mutated ground truth (`qa.json`), injected `true_ppm` prompt leakage, and tested broken `"Safe"` predictions on tampered strips—confirming the validator and grader catch every broken case (**49/49 pytest passing**).

</details>

---

## 📊 Live Frontier VLM Evaluation

Evaluated on **12 balanced tasks** (`3` per archetype × `3` live multimodal models = **36 live API calls, 0 API errors**) in [`vlm_benchmark_report.json`](generated_tasks/sample_batch_42/vlm_benchmark_report.json):

| Model | Overall | Clean Colorimetric | Amber Lighting | Multimodal Statutory | Tamper / Glare Rejection |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Groq `qwen/qwen3.8-27b` Vision** | **75.0%** (`9/12`) | 100.0% | 66.7% | 66.7% | 66.7% |
| **Google `gemini-3.5-flash-lite`** | **66.7%** (`8/12`) | 100.0% | 33.3% | 66.7% | 66.7% |
| **Google `gemini-3.1-flash-lite`** | **58.3%** (`7/12`) | 66.7% | 66.7% | 66.7% | 33.3% |

![STRELA-Bench VLM Failure Matrix](generated_tasks/sample_batch_42/vlm_failure_matrix.png)

<details>
<summary><b>⚠️ Click to inspect the 3 headline VLM failure modes uncovered</b></summary>

1. **Glare-Induced False Safety (`task_42_004_qualit`):** Severe specular glare washed out a `9.33 ppm` Critical strip—**all 3 VLMs** predicted **`Safe`** instead of **`REJECT_UNREADABLE`**.
2. **Sodium-Vapor Calibration Drift (`task_42_010_amber_`):** All 3 models under-predicted a `5.64 ppm` `Critical` strip under amber lighting as `Danger`; `gemini-3.5-flash-lite` collapsed from `100.0%` (Clean) to `33.3%` (Amber).
3. **Statutory Thresholding Error (`task_42_003_multim`):** `qwen/qwen3.8-27b` underestimated `MANDATORY_OHC_REFERRAL` as `SUPERVISOR_ALERT` when fusing visual concentration with printed shift duration and 7-day load.

</details>

---

## ⚡ Quickstart: CLI & Live Dashboard

### 1. Generate & Validate a New Batch (Any Seed)
```bash
.\venv\Scripts\python.exe -m factory.run --count 24 --seed 99 --out generated_tasks/batch_99 --validate --include-fault-probe
```

### 2. Run Live VLM Benchmark (`.env` with `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENAI_API_KEY`)
```bash
.\venv\Scripts\python.exe -m factory.evaluator --batch generated_tasks/sample_batch_42 --models gemini,gemini_lite,groq --limit 12
```

### 3. Launch Live Backend + Next.js Visual Task Factory UI (`http://localhost:3000/factory`)
```bash
# Terminal 1 — FastAPI Backend (http://127.0.0.1:8000)
.\venv\Scripts\python.exe run.py

# Terminal 2 — Next.js Frontend (http://localhost:3000/factory)
cd frontend-next
npm run dev
```

<details>
<summary><b>🔌 Click to view the 6 new FastAPI <code>/api/factory/*</code> endpoints & test commands</b></summary>

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/factory/generate` | Generate deterministic batch + run 4 validation gates live |
| `GET` | `/api/factory/batches` | List generated task batches and pass rates |
| `GET` | `/api/factory/tasks` | Filter tasks by `batch_id`, `archetype`, or `status` |
| `POST` | `/api/factory/validate` | Re-run 4 validation gates on an existing batch |
| `POST` | `/api/factory/evaluate` | Benchmark Gemini / OpenAI / Groq VLMs (or `dry_run: true`) |
| `GET` | `/api/factory/benchmark` | Fetch latest VLM accuracy matrix & failure examples |

Run all **49 pytest tests** (including mutation testing):
```bash
.\venv\Scripts\pytest.exe -v
```

</details>

---

## 📦 Track 2 Submission Deliverables

| Deliverable | Where to Inspect |
| :--- | :--- |
| **Runnable Factory Source Code** | [`factory/`](factory/) · [`backend/routes/factory_demo.py`](backend/routes/factory_demo.py) · [`frontend-next/src/app/factory/page.tsx`](frontend-next/src/app/factory/page.tsx) |
| **Sample Task Outputs & VLM Report** | [`generated_tasks/sample_batch_42/`](generated_tasks/sample_batch_42/) · [`vlm_benchmark_report.json`](generated_tasks/sample_batch_42/vlm_benchmark_report.json) |
| **Validation & Mutation Evidence** | [`docs/VALIDATION_EVIDENCE.md`](docs/VALIDATION_EVIDENCE.md) · [`validation_audit.json`](generated_tasks/sample_batch_42/validation_audit.json) |
| **Technical Explanation** | [`docs/TECHNICAL_EXPLANATION.md`](docs/TECHNICAL_EXPLANATION.md) |

---

# 🛡️ Underlying Platform: STRELA — H₂S Exposure Advisory & Plant Safety Platform
### Powered by Rakshak (रक्षक) AI Safety Intelligence

> **Smart India Hackathon (SIH 2026)**  
> **Domain:** Industrial Health & Safety · Petroleum Refining & Hazardous Chemical Facilities  
> **Pilot Implementation:** Mangalore Refinery and Petrochemicals Limited (MRPL)  
> **Technology Stack:** Next.js 15, FastAPI, OpenCV, CIELAB Colorimetry, PyTorch/NumPy MLP, Three.js 3D, SQLite, ReportLab

---

## 🌟 Executive Summary

In petroleum refining and petrochemical processing, **Hydrogen Sulfide ($H_2S$)** is an invisible, deadly hazard. At concentrations as low as 10–20 ppm, it induces **olfactory fatigue** (paralyzing the human sense of smell), meaning workers cannot detect escalating gas leaks until it is too late.

Traditional industrial monitoring relies on bulky battery-powered sensors or hazardous **lead-acetate paper strips** ($Pb(CH_3COO)_2$), which pose toxic disposal liabilities and require manual, error-prone record-keeping.

**STRELA** solves this by uniting **sustainable green chemistry** with **modern computer vision and AI industrial intelligence**:
1. **STRELA Zero-Power Wearable Dosimeter Band:** Uses non-toxic, 100% aqueous anthocyanin plant extract to accumulate airborne $H_2S$ into an irreversible, visible color shift.
2. **STRELA AI Optical Scanner (OpenCV + Neural Network):** Decodes worker QR IDs, validates the substrate, checks lighting/glare quality, measures perceptual CIELAB $\Delta E$, and estimates exact gas exposure time.
3. **Control Room Safety Platform:** Aggregates scans across refinery units into a live **2D fugitive leak triangulation heatmap**, enforces statutory OISD/DGMS safety tiers, and generates **1-click audit-ready OISD-STD-105 Form-A incident PDFs**.
4. **Rakshak (रक्षक) AI Safety Copilot:** Multi-turn conversational safety companion grounded in authoritative OISD, DGMS, and ACGIH protocols, providing immediate clinical triage, PPE fit guidance, and OHC referrals.

---

## 🔬 Core Innovations

### 1. Eco-Friendly Organic Green Chemistry (Pb-Free)
* **100% Aqueous Extraction:** Anthocyanin extracted from natural red cabbage using **distilled water only—zero ethanol and zero toxic solvents**.
* **Ultrasonic Bath (Sonication):** Processed below 30°C for 30 minutes, centrifuged at 3,500 rpm for 15 minutes, and membrane-filtered.
* **Optimized Purple Flavylium Baseline:** Screened across pH 5.0 to 7.0 using dilute NaOH/citric acid for maximum baseline stability.
* **Irreversible Colorimetric Transition:** Upon exposure to airborne $H_2S$, acidic hydronium and hydrosulfide shift the dye permanently from **Purple $\to$ Red/Pink/Amber**, providing tamper-proof zero-battery accumulation.

### 2. Custom OpenCV & Computer Vision Pipeline
The optical scanning engine runs locally and server-side:
* **QR Auto-Detection (`cv2.QRCodeDetector` / `jsQR`):** Instantly parses Employee ID (e.g., `EMP-1042`), assigned plant unit, and badge serial number.
* **Substrate Gating & Anti-Spoofing:** HSV color-space thresholding detects the blue silicone enclosure (Hue 85–135) and purple substrate matrix (Hue 130–178), actively rejecting non-band inputs (human skin, faces, room walls).
* **Photo Quality Scorecard:** Grades lighting (underexposed/overexposed), specular glare ratio (`gray > 245`), and blur sharpness using Laplacian edge variance.
* **Multi-Patch Segmentation:**
  * **Patch A (Central Reactive Spot):** Measures colorimetric change using HSV orange/amber reaction masks.
  * **Patch B (Corner Blank Control):** Normalizes for ambient UV degradation and background lighting.
  * **Patch C (Integrity Indicator):** Flags expired or physically compromised dosimeter bands.
* **CIELAB Colorimetry ($\Delta E$):** Gamma-corrected conversion from RGB to CIE $L^*a^*b^*$, calculating perceptual Euclidean color distance $\Delta E$.
* **3-Layer MLP Neural Network:** Lightweight forward pass mapping ($\Delta E$, orange area fraction) $\to$ predicted exposure duration in minutes/seconds.
* **Microclimate Arrhenius Scaling:** Telemetry integration factoring ambient refinery temperature and relative humidity ($k(T, RH)$) into reaction kinetics.

### 3. Industrial Safety Intelligence & Compliance
* **2D Fugitive Leak Triangulation:** Employs spatial Inverse Distance Weighting (IDW) interpolation from mobile worker dosimeter readings to pinpoint unseen gas leaks on the plant grid.
* **Deterministic Statutory Tiers (Zero-LLM Math):**
  * **Tier 1 (Normal):** $\text{TWA} < 1.0\text{ ppm}$ AND $\text{7-day load} < 15.0\text{ ppm}\cdot\text{hr}$
  * **Tier 2 (Caution):** $1.0 \le \text{TWA} < 5.0\text{ ppm}$ OR $15.0 \le \text{7-day load} < 35.0\text{ ppm}\cdot\text{hr}$ (Triggers cartridge seal check).
  * **Tier 3 (Critical):** $\text{TWA} \ge 5.0\text{ ppm}$ OR $\text{Single-shift dose} > 20.0\text{ ppm}\cdot\text{hr}$ (Mandatory OHC referral).
* **1-Click OISD-STD-105 Form-A PDF Generator:** Automatically generates formatted, legal incident reports with worker history, shift dose, and medical recommendations.
* **Neuro-Olfactory Screener & Lung Risk Index:** Assesses olfactory fatigue and reaction delays, paired with a 0–100 chronic occupational lung risk model.

---

## 🏗️ System Architecture

```
[ Plant Worker wearing Bio-Dosimeter Band ]
                  │
                  ▼ (Post-Shift Camera Scan)
[ OpenCV Optical Scanner / Smartphone Viewfinder ]
       ├── QR Code Decoding (Employee ID & Unit)
       ├── Substrate Gating (Anti-Spoofing Filter)
       ├── Image Quality Check (Glare, Contrast, Sharpness)
       ├── Multi-Patch CIELAB Color Difference (ΔE)
       └── 3-Layer MLP Neural Network (Predicted Exposure)
                  │
                  ▼ (REST / SSE)
[ FastAPI Backend Safety Engine ]
       ├── Weather Telemetry & Arrhenius Scaling k(T, RH)
       ├── Rolling Exposure Ledgers (7-Day / 30-Day / 90-Day)
       ├── Deterministic Statutory Classifier (Tier 1/2/3)
       ├── 2D Fugitive Leak Triangulation (IDW Grid)
       ├── Automated OISD-STD-105 Form-A PDF Engine
       └── Corrective RAG (CRAG) Advisor (OISD / DGMS / ACGIH)
                  │
                  ▼
[ Next.js 15 Web Platform ]
       ├── 3D Exploded Interactive Dosimeter Hardware Teardown
       ├── Supervisory Control Room & Heatmap (/control-room)
       ├── Live Band Scanner (/manager/scan)
       ├── Worker Medical Dossiers (/workers/[id])
       └── Lab Extraction Walkthrough & Videos (/working)
```

---

## 📁 Repository Structure

```
├── backend/                         # FastAPI Backend Application
│   ├── agents/                      # Conversational AI & Safety Advisory
│   ├── database/                    # SQLite Models & Seed Database
│   ├── engine/                      # Kinetics, Vision Scanner, Statutory Rules, Weather
│   │   ├── h2s_strip_model.json     # Trained 3-layer neural network weights
│   │   ├── kinetics.py              # Arrhenius microclimate equations
│   │   ├── statutory.py             # Tier 1/2/3 deterministic classification
│   │   └── vision_scanner.py        # OpenCV computer vision pipeline
│   ├── intelligence/                # Heatmap triangulation, lung risk, OISD Form-A PDF
│   ├── rag/                         # Corrective RAG over OISD / DGMS safety standards
│   ├── schemas/                     # Pydantic data schemas
│   ├── config.py                    # Environment settings
│   └── main.py                      # FastAPI application entrypoint
│
├── frontend-next/                   # Next.js 15 App Router Frontend
│   ├── public/                      # Static assets, demonstration videos & 3D models
│   ├── src/
│   │   ├── app/                     # Next.js Pages (/, /control-room, /manager, /working, etc.)
│   │   ├── components/              # 3D Canvas, Scanner Viewfinder, Bento Grids, Heatmap
│   │   └── lib/                     # API client & TypeScript interfaces
│   ├── next.config.mjs              # Production proxy & deployment rewrites
│   └── tailwind.config.ts           # Industrial design system
│
├── docs/                            # Technical documentation & lab MOPs
│   ├── H2S_Detection_Project_MOP_Anthocyanin_Extraction.md
│   ├── H2S_Wristband_SbCl3_Anthocyanin_Complete.md
│   ├── api-reference.md
│   └── backend-audit.md
│
├── sample_data/                     # Evaluator testing suite
│   ├── printable_qr_badges/         # Printable test QR codes (EMP-1042, EMP-1043)
│   ├── test_wristband_scans/        # Real photo samples of exposed wristbands
│   └── README.md                    # Instructions for testing scanner
│
├── tests/                           # Pytest automated test suite (42 unit & integration tests)
├── Procfile                         # Cloud hosting deployment config (Render / Heroku)
├── render.yaml                      # Render Blueprint infrastructure-as-code
├── requirements.txt                 # Backend Python dependencies
├── run.py                           # Local backend launcher
└── README.md                        # Project documentation
```

---

## 🚀 Quick Start Guide (Run Locally)

### Prerequisites
* **Python 3.10+** (Tested on Python 3.12)
* **Node.js 18+** & **npm**

### Step 1: Clone the Repository
```bash
git clone https://github.com/arjitujjawal-art/SIH_118_.git
cd SIH_118_
```

### Step 2: Set Up Backend
```bash
# Create and activate Python virtual environment
python -m venv venv

# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run backend server
python run.py
```
> Backend runs at: **`http://127.0.0.1:8000`**  
> OpenAPI Swagger Documentation: **`http://127.0.0.1:8000/docs`**

### Step 3: Set Up Frontend
In a new terminal window:
```bash
cd frontend-next
npm install
npm run dev
```
> Frontend runs at: **`http://localhost:3000`**

---

## 🌐 Cloud Hosting & Deployment Guide

### Deploying Backend (FastAPI on Render / Railway)
1. Fork or push this repository to GitHub.
2. Create a new **Web Service** on [Render](https://render.com).
3. Connect your repository:
   * **Runtime:** Python 3
   * **Build Command:** `pip install -r requirements.txt`
   * **Start Command:** `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
4. Add environment variables:
   * `GROQ_API_KEY`: *(Optional, for RAG advisor chatbot)*
   * `PYTHON_VERSION`: `3.12.0`
5. Click **Deploy**. Note your backend URL (e.g. `https://strela-api.onrender.com`).

### Deploying Frontend (Next.js on Vercel)
1. Import your GitHub repository to [Vercel](https://vercel.com).
2. Set the **Root Directory** to `frontend-next`.
3. Add Environment Variables:
   * `BACKEND_URL`: `https://strela-api.onrender.com`
   * `NEXT_PUBLIC_API_URL`: `https://strela-api.onrender.com`
4. Click **Deploy**. Your full-stack platform is live!

---

## 🧪 Testing & Verification

The platform includes **42 automated test cases** covering the OpenCV vision pipeline, kinetics, statutory tiers, authentication, and RAG retrieval:

```bash
# Run the complete test suite
.\venv\Scripts\pytest -v
```

```text
======================= 42 passed in ~57s =======================
tests/test_api.py::test_health_endpoint PASSED
tests/test_guardrails.py::test_tier_3_hard_override_lock PASSED
tests/test_kinetics_and_statutory.py::test_statutory_tier_3_critical_by_twa PASSED
tests/test_vision_scanner.py::test_reject_non_blue_strip PASSED
tests/test_vision_scanner.py::test_cielab_conversion_neutral PASSED
tests/test_vision_scanner.py::test_mlp_forward_pass PASSED
...
```

---

## 📜 Industrial Safety Standards Compliance

STRELA and the Rakshak AI advisory engine are built in strict adherence to Indian and international occupational health standards:
* **OISD-STD-105:** Work Permit System and Standard Incident Reporting in Petroleum Refineries.
* **OISD-STD-155:** Personnel Protective Equipment (PPE) Guidelines.
* **DGMS (Directorate General of Mines Safety):** Periodic Medical Examination (PME) protocols.
* **ACGIH / NIOSH:** Threshold Limit Values ($TLV\text{-}TWA = 1.0\text{ ppm}$, $STEL = 5.0\text{ ppm}$).

---

## 👥 Hackathon Team & Acknowledgements

* **Developed for:** Smart India Hackathon (SIH 2026)
* **Target Industry:** Refineries, Petrochemicals, Oil & Gas Processing Facilities
* **License:** MIT License
