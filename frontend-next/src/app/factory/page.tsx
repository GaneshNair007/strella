"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import ProtectedNavbar from "@/components/layout/ProtectedNavbar";
import Footer from "@/components/layout/Footer";
import {
  evaluateFactoryBatch,
  generateFactoryBatch,
  getFactoryBenchmark,
  getFactoryTasks,
  listFactoryBatches,
  validateFactoryBatch,
} from "@/lib/api";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Eye,
  FlaskConical,
  Layers,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

interface BatchMeta {
  batch_id: string;
  seed?: number;
  total_generated: number;
  accepted_count: number;
  rejected_count: number;
  pass_rate_pct?: number;
  has_benchmark?: boolean;
}

interface TaskItem {
  task_id: string;
  batch_id: string;
  archetype: string;
  difficulty: string;
  is_fault_probe: boolean;
  true_ppm: number;
  true_tier: string;
  lighting?: Record<string, any>;
  defect?: Record<string, any> | null;
  image_url: string;
  reference_answer: string;
  question: string;
  status: string;
  passed: boolean | null;
  spec: Record<string, any>;
  qa: Record<string, any>;
  validation: Record<string, any> | null;
}

const ARCHETYPE_LABELS: Record<string, string> = {
  clean_colorimetric: "Clean Colorimetric",
  amber_lighting_calibration: "Amber Lighting Calibration",
  multimodal_statutory_referral: "Multimodal Statutory",
  quality_tamper_rejection: "Tamper / Glare Rejection",
};

const ARCHETYPE_COLORS: Record<string, string> = {
  clean_colorimetric: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  amber_lighting_calibration: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  multimodal_statutory_referral: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  quality_tamper_rejection: "bg-rose-500/15 text-rose-300 border-rose-500/30",
};

const GATE_LABELS: Record<string, string> = {
  bbox_non_overlap: "Gate 1 · BBox Non-Overlap & Viewport",
  vision_scanner_physics: "Gate 2 · Vision Scanner Physics (OpenCV)",
  ground_truth_determinism: "Gate 3 · Ground-Truth Determinism",
  blind_llm_leakage_filter: "Gate 4 · Blind-LLM Leakage Filter",
};

const BAR_COLORS = ["#FFE17C", "#2DD4BF", "#F97316", "#60A5FA"];

function resolveAssetUrl(path: string): string {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const apiBase = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\/+$/, "");
  if (apiBase) {
    return `${apiBase}${path.startsWith("/") ? path : `/${path}`}`;
  }
  return path.startsWith("/") ? path : `/${path}`;
}

export default function VisualTaskFactoryPage() {
  const [mounted, setMounted] = useState(false);

  // Batch & controls
  const [batches, setBatches] = useState<BatchMeta[]>([]);
  const [selectedBatchId, setSelectedBatchId] = useState<string>("");
  const [seed, setSeed] = useState<number>(42);
  const [count, setCount] = useState<number>(12);
  const [includeFaultProbe, setIncludeFaultProbe] = useState<boolean>(true);

  // Task gallery & filters
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [validationAudit, setValidationAudit] = useState<Record<string, any> | null>(null);
  const [archetypeFilter, setArchetypeFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [inspectedTask, setInspectedTask] = useState<TaskItem | null>(null);

  // VLM benchmark state
  const [benchmark, setBenchmark] = useState<Record<string, any> | null>(null);
  const [selectedModels, setSelectedModels] = useState<string[]>(["gemini", "gemini_lite", "groq"]);
  const [evalLimit, setEvalLimit] = useState<number>(8);

  // Loading & error states
  const [loadingBatch, setLoadingBatch] = useState<boolean>(false);
  const [generating, setGenerating] = useState<boolean>(false);
  const [validating, setValidating] = useState<boolean>(false);
  const [evaluating, setEvaluating] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [cacheBust, setCacheBust] = useState<number>(0);

  useEffect(() => {
    setMounted(true);
  }, []);

  const loadBatchDetails = useCallback(async (batchId?: string) => {
    try {
      setLoadingBatch(true);
      setErrorMsg(null);
      const [tasksRes, benchRes] = await Promise.all([
        getFactoryTasks({ batch_id: batchId }),
        getFactoryBenchmark(batchId),
      ]);
      setSelectedBatchId(tasksRes.batch_id);
      setTasks(tasksRes.tasks || []);
      setValidationAudit(tasksRes.validation_audit || null);
      setBenchmark(benchRes || null);
      setCacheBust(Date.now());
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to load task batch");
    } finally {
      setLoadingBatch(false);
    }
  }, []);

  const refreshBatchesAndLoad = useCallback(async (preferBatch?: string) => {
    try {
      const listRes = await listFactoryBatches();
      const available: BatchMeta[] = listRes.batches || [];
      setBatches(available);
      if (available.length > 0) {
        const target =
          preferBatch && available.some((b) => b.batch_id === preferBatch)
            ? preferBatch
            : available.some((b) => b.batch_id === "sample_batch_42")
            ? "sample_batch_42"
            : available[0].batch_id;
        await loadBatchDetails(target);
      } else {
        setTasks([]);
        setValidationAudit(null);
        setBenchmark(null);
      }
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to connect to Visual Task Factory backend");
    }
  }, [loadBatchDetails]);

  useEffect(() => {
    refreshBatchesAndLoad();
  }, [refreshBatchesAndLoad]);

  const handleGenerate = async () => {
    try {
      setGenerating(true);
      setErrorMsg(null);
      const res = await generateFactoryBatch({
        count,
        seed,
        include_fault_probe: includeFaultProbe,
      });
      setSelectedBatchId(res.batch_id);
      setTasks(res.tasks || []);
      setValidationAudit(res.validation_audit || null);
      setCacheBust(Date.now());
      const listRes = await listFactoryBatches();
      setBatches(listRes.batches || []);
      const benchRes = await getFactoryBenchmark(res.batch_id);
      setBenchmark(benchRes);
    } catch (err: any) {
      setErrorMsg(err?.message || "Batch generation failed");
    } finally {
      setGenerating(false);
    }
  };

  const handleValidate = async () => {
    if (!selectedBatchId) return;
    try {
      setValidating(true);
      setErrorMsg(null);
      const audit = await validateFactoryBatch(selectedBatchId);
      setValidationAudit(audit);
      await loadBatchDetails(selectedBatchId);
    } catch (err: any) {
      setErrorMsg(err?.message || "Validation failed");
    } finally {
      setValidating(false);
    }
  };

  const handleEvaluate = async (dryRun: boolean) => {
    if (!selectedBatchId) return;
    try {
      setEvaluating(true);
      setErrorMsg(null);
      const report = await evaluateFactoryBatch({
        batch_id: selectedBatchId,
        models: selectedModels.length > 0 ? selectedModels : ["gemini", "openai"],
        limit: evalLimit,
        dry_run: dryRun,
      });
      setBenchmark(report);
      setCacheBust(Date.now());
      const listRes = await listFactoryBatches();
      setBatches(listRes.batches || []);
    } catch (err: any) {
      setErrorMsg(err?.message || "VLM evaluation failed");
    } finally {
      setEvaluating(false);
    }
  };

  const toggleModel = (modelKey: string) => {
    setSelectedModels((prev) =>
      prev.includes(modelKey) ? prev.filter((m) => m !== modelKey) : [...prev, modelKey]
    );
  };

  const filteredTasks = useMemo(() => {
    return tasks.filter((t) => {
      if (archetypeFilter !== "all" && t.archetype !== archetypeFilter) return false;
      if (statusFilter !== "all" && (t.status || "").toUpperCase() !== statusFilter.toUpperCase()) return false;
      return true;
    });
  }, [tasks, archetypeFilter, statusFilter]);

  const chartData = useMemo(() => {
    const models = benchmark?.models || [];
    const archetypes = Object.keys(ARCHETYPE_LABELS);
    return archetypes.map((arch) => {
      const row: Record<string, any> = { archetype: ARCHETYPE_LABELS[arch] };
      for (const m of models) {
        row[m.model_label] = m.by_archetype?.[arch]?.accuracy_pct ?? 0;
      }
      return row;
    });
  }, [benchmark]);

  return (
    <>
      <ProtectedNavbar />
      <main className="flex-1 bg-charcoal-dark text-white min-h-screen py-8 px-4 sm:px-6 lg:px-10">
        <div className="max-w-7xl mx-auto space-y-8">
          {/* Header Banner */}
          <section className="bg-charcoal rounded-3xl p-6 sm:p-8 border border-dark-surface shadow-2xl flex flex-col lg:flex-row lg:items-center justify-between gap-6">
            <div className="space-y-2 max-w-3xl">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-yellow-golden/10 border border-yellow-golden/30 text-yellow-golden text-xs font-mono uppercase tracking-wider">
                <FlaskConical className="w-3.5 h-3.5" />
                <span>Innodata Track 2 · Visual Task Factory</span>
              </div>
              <h1 className="font-display text-3xl sm:text-5xl uppercase tracking-tight text-white">
                STRELA-Bench <span className="text-yellow-golden">Dosimetry Task Factory</span>
              </h1>
              <p className="text-sm text-sage leading-relaxed">
                Model-independent synthetic H₂S colorimetric wristband benchmark generator. Ground truth is computed
                deterministically via CIELAB colorimetry and OISD/DGMS statutory rules{" "}
                <span className="text-white font-semibold">before rendering pixels</span>, eliminating LLM label leakage.
              </p>
            </div>

            {/* Summary KPI Strip */}
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-2 gap-3 shrink-0">
              <div className="bg-charcoal-card border border-dark-surface rounded-2xl px-4 py-3">
                <div className="text-[11px] uppercase tracking-wider text-sage font-mono">Generated</div>
                <div className="text-2xl font-display text-white mt-0.5">
                  {validationAudit?.total_generated ?? tasks.length}
                </div>
              </div>
              <div className="bg-charcoal-card border border-emerald-500/30 rounded-2xl px-4 py-3">
                <div className="text-[11px] uppercase tracking-wider text-emerald-300 font-mono">Accepted</div>
                <div className="text-2xl font-display text-emerald-400 mt-0.5">
                  {validationAudit?.accepted_count ?? 0}
                </div>
              </div>
              <div className="bg-charcoal-card border border-rose-500/30 rounded-2xl px-4 py-3">
                <div className="text-[11px] uppercase tracking-wider text-rose-300 font-mono">Caught & Rejected</div>
                <div className="text-2xl font-display text-rose-400 mt-0.5">
                  {validationAudit?.rejected_count ?? 0}
                </div>
              </div>
              <div className="bg-charcoal-card border border-yellow-golden/30 rounded-2xl px-4 py-3">
                <div className="text-[11px] uppercase tracking-wider text-yellow-golden font-mono">Gate Pass Rate</div>
                <div className="text-2xl font-display text-yellow-golden mt-0.5">
                  {validationAudit?.pass_rate_pct !== undefined ? `${validationAudit.pass_rate_pct}%` : "—"}
                </div>
              </div>
            </div>
          </section>

          {errorMsg && (
            <div className="bg-rose-950/70 border border-rose-500/50 text-rose-200 px-4 py-3 rounded-2xl flex items-center justify-between gap-3 text-sm">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
                <span>{errorMsg}</span>
              </div>
              <button onClick={() => setErrorMsg(null)} className="text-xs underline">
                Dismiss
              </button>
            </div>
          )}

          {/* SECTION 1 — Live Factory Control Bar */}
          <section className="bg-charcoal rounded-3xl p-6 border border-dark-surface shadow-xl space-y-4">
            <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-yellow-golden">
              <Sliders className="w-4 h-4" />
              <span>Section 1 · Live Factory Control Bar</span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-end">
              <div className="md:col-span-3">
                <label className="block text-xs text-sage mb-1.5 font-medium">Active Batch</label>
                <select
                  value={selectedBatchId}
                  onChange={(e) => loadBatchDetails(e.target.value)}
                  className="w-full bg-charcoal-card border border-dark-surface rounded-xl px-3 py-2.5 text-sm text-white focus:outline-none focus:border-yellow-golden"
                >
                  {batches.length === 0 && <option value="">No batches yet</option>}
                  {batches.map((b) => (
                    <option key={b.batch_id} value={b.batch_id}>
                      {b.batch_id} ({b.accepted_count}/{b.total_generated} valid)
                    </option>
                  ))}
                </select>
              </div>

              <div className="md:col-span-2">
                <label className="block text-xs text-sage mb-1.5 font-medium">Deterministic Seed</label>
                <input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value) || 0)}
                  min={0}
                  max={999999}
                  className="w-full bg-charcoal-card border border-dark-surface rounded-xl px-3 py-2.5 text-sm text-white font-mono focus:outline-none focus:border-yellow-golden"
                />
              </div>

              <div className="md:col-span-2">
                <label className="block text-xs text-sage mb-1.5 font-medium">Task Count</label>
                <select
                  value={count}
                  onChange={(e) => setCount(Number(e.target.value))}
                  className="w-full bg-charcoal-card border border-dark-surface rounded-xl px-3 py-2.5 text-sm text-white focus:outline-none focus:border-yellow-golden"
                >
                  <option value={8}>8 Tasks (2×4)</option>
                  <option value={12}>12 Tasks (3×4)</option>
                  <option value={24}>24 Tasks (6×4)</option>
                  <option value={30}>30 Tasks (Full)</option>
                </select>
              </div>

              <div className="md:col-span-3 flex items-center h-[42px]">
                <label className="flex items-center gap-2.5 cursor-pointer select-none bg-charcoal-card border border-dark-surface rounded-xl px-3.5 py-2.5 w-full">
                  <input
                    type="checkbox"
                    checked={includeFaultProbe}
                    onChange={(e) => setIncludeFaultProbe(e.target.checked)}
                    className="accent-yellow-golden w-4 h-4"
                  />
                  <span className="text-xs text-white font-medium">Inject Fault Probe (Test Rejection Gate)</span>
                </label>
              </div>

              <div className="md:col-span-2 flex gap-2">
                <button
                  onClick={handleGenerate}
                  disabled={generating}
                  className="flex-1 inline-flex items-center justify-center gap-2 bg-yellow-golden hover:bg-yellow-hover disabled:opacity-60 text-charcoal font-semibold text-sm px-4 py-2.5 rounded-xl transition-all shadow-md"
                >
                  {generating ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                  <span>{generating ? "Generating..." : "Generate & Validate"}</span>
                </button>
              </div>
            </div>
          </section>

          {/* SECTION 2 — 4-Archetype Synthetic Task Gallery */}
          <section className="bg-charcoal rounded-3xl p-6 border border-dark-surface shadow-xl space-y-5">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-yellow-golden">
                  <Layers className="w-4 h-4" />
                  <span>Section 2 · 4-Archetype Synthetic Task Gallery</span>
                </div>
                <p className="text-xs text-sage mt-1">
                  Click any card to inspect its deterministic <code className="text-white">spec.json</code>,{" "}
                  <code className="text-white">qa.json</code>, and bounding boxes.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {[
                  { key: "all", label: "All Archetypes" },
                  { key: "clean_colorimetric", label: "Clean" },
                  { key: "amber_lighting_calibration", label: "Amber Lighting" },
                  { key: "multimodal_statutory_referral", label: "Statutory Combo" },
                  { key: "quality_tamper_rejection", label: "Tamper / Glare" },
                ].map((f) => (
                  <button
                    key={f.key}
                    onClick={() => setArchetypeFilter(f.key)}
                    className={`text-xs px-3 py-1.5 rounded-full border transition-colors ${
                      archetypeFilter === f.key
                        ? "bg-yellow-golden text-charcoal border-yellow-golden font-semibold"
                        : "bg-charcoal-card text-sage border-dark-surface hover:text-white"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}

                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="text-xs bg-charcoal-card border border-dark-surface text-white rounded-full px-3 py-1.5 focus:outline-none"
                >
                  <option value="all">All Statuses</option>
                  <option value="ACCEPTED">Accepted Only</option>
                  <option value="REJECTED">Rejected Only</option>
                </select>
              </div>
            </div>

            {loadingBatch ? (
              <div className="py-16 text-center text-sage text-sm">Loading synthetic task packages...</div>
            ) : filteredTasks.length === 0 ? (
              <div className="py-12 text-center text-sage text-sm bg-charcoal-card rounded-2xl border border-dark-surface">
                No tasks match the current filter. Click <strong>Generate &amp; Validate</strong> above.
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
                {filteredTasks.map((task) => {
                  const isRejected = task.status === "REJECTED";
                  const lightingLabel =
                    task.lighting?.ambient_profile === "sodium_vapor_amber_2200K"
                      ? `Amber ${task.lighting?.rotation_deg ?? 0}°`
                      : task.defect?.defect_type
                      ? task.defect.defect_type.replace(/_/g, " ")
                      : "Studio D65";

                  return (
                    <div
                      key={task.task_id}
                      onClick={() => setInspectedTask(task)}
                      className={`group cursor-pointer rounded-2xl bg-charcoal-card border transition-all overflow-hidden flex flex-col hover:-translate-y-0.5 ${
                        isRejected
                          ? "border-rose-500/60 shadow-lg shadow-rose-950/30"
                          : "border-dark-surface hover:border-yellow-golden/50"
                      }`}
                    >
                      <div className="relative bg-black/40 aspect-[4/3] overflow-hidden">
                        <img
                          src={`${resolveAssetUrl(task.image_url)}?t=${cacheBust}`}
                          alt={task.task_id}
                          className="w-full h-full object-contain group-hover:scale-[1.02] transition-transform duration-300"
                        />
                        <div className="absolute top-2.5 left-2.5 flex items-center gap-1.5">
                          <span
                            className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded-full border backdrop-blur-md ${
                              ARCHETYPE_COLORS[task.archetype] || "bg-slate-700 text-white border-slate-500"
                            }`}
                          >
                            {ARCHETYPE_LABELS[task.archetype] || task.archetype}
                          </span>
                        </div>
                        <div className="absolute top-2.5 right-2.5">
                          <span
                            className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-full ${
                              isRejected
                                ? "bg-rose-600 text-white"
                                : "bg-emerald-600/90 text-white"
                            }`}
                          >
                            {task.status}
                          </span>
                        </div>
                      </div>

                      <div className="p-4 flex-1 flex flex-col justify-between space-y-3">
                        <div className="space-y-2">
                          <div className="flex items-center justify-between text-[11px] font-mono text-sage">
                            <span>{task.task_id}</span>
                            <span className="text-white">{task.true_ppm.toFixed(2)} ppm · {task.difficulty}</span>
                          </div>
                          <div className="text-[11px] text-sage-light flex items-center justify-between">
                            <span>Condition: <strong className="text-white">{lightingLabel}</strong></span>
                            <span className="inline-flex items-center gap-1 text-yellow-golden">
                              <Eye className="w-3 h-3" /> Inspect
                            </span>
                          </div>
                          <p className="text-xs text-sage line-clamp-2 leading-relaxed">{task.question}</p>
                        </div>

                        <div className="pt-2.5 border-t border-dark-surface flex items-center justify-between gap-2">
                          <span className="text-[10px] uppercase tracking-wider text-sage font-mono">
                            Ground Truth
                          </span>
                          <span className="text-xs font-mono font-bold px-2.5 py-1 rounded-lg bg-teal-deep text-white">
                            {task.reference_answer}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* SECTION 3 — Automated Validation Audit Panel */}
          <section className="bg-charcoal rounded-3xl p-6 border border-dark-surface shadow-xl space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-yellow-golden">
                  <ShieldCheck className="w-4 h-4" />
                  <span>Section 3 · Automated 4-Gate Validation Audit</span>
                </div>
                <p className="text-xs text-sage mt-1">
                  Deterministic verification gates proving visual grounding, OpenCV physics integrity, and active rejection of defective probes.
                </p>
              </div>
              <button
                onClick={handleValidate}
                disabled={validating || !selectedBatchId}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-charcoal-card hover:bg-teal-deep border border-dark-surface text-xs font-semibold text-white transition-colors"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${validating ? "animate-spin" : ""}`} />
                <span>{validating ? "Validating..." : "Re-Run Validation Gates"}</span>
              </button>
            </div>

            {validationAudit && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                  {Object.entries(validationAudit.per_gate_summary || {}).map(([gateKey, stats]: [string, any]) => (
                    <div key={gateKey} className="bg-charcoal-card border border-dark-surface rounded-2xl p-4 space-y-2">
                      <div className="text-xs font-semibold text-white">{GATE_LABELS[gateKey] || gateKey}</div>
                      <div className="flex items-center justify-between text-xs font-mono">
                        <span className="inline-flex items-center gap-1 text-emerald-400">
                          <CheckCircle2 className="w-3.5 h-3.5" /> {stats.passed} Passed
                        </span>
                        <span className={`inline-flex items-center gap-1 ${stats.failed > 0 ? "text-rose-400" : "text-sage"}`}>
                          <XCircle className="w-3.5 h-3.5" /> {stats.failed} Caught
                        </span>
                      </div>
                    </div>
                  ))}
                </div>

                {/* Caught & Rejected Tasks Table */}
                <div className="bg-charcoal-card border border-rose-500/30 rounded-2xl overflow-hidden">
                  <div className="px-4 py-3 bg-rose-950/40 border-b border-rose-500/20 flex items-center justify-between">
                    <div className="flex items-center gap-2 text-xs font-mono font-bold uppercase text-rose-300">
                      <ShieldAlert className="w-4 h-4" />
                      <span>Caught &amp; Rejected Tasks ({(validationAudit.rejected_tasks || []).length})</span>
                    </div>
                    <span className="text-[11px] text-rose-200/80">
                      Automatically filtered before VLM evaluation
                    </span>
                  </div>

                  {(validationAudit.rejected_tasks || []).length === 0 ? (
                    <div className="p-4 text-xs text-sage">
                      Zero tasks rejected in this batch. Enable <strong>Inject Fault Probe</strong> to test rejection gates live.
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-black/20 text-sage font-mono uppercase text-[10px]">
                          <tr>
                            <th className="px-4 py-2.5">Task ID</th>
                            <th className="px-4 py-2.5">Archetype</th>
                            <th className="px-4 py-2.5">Type</th>
                            <th className="px-4 py-2.5">Gate Rejection Reasons</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-dark-surface">
                          {(validationAudit.rejected_tasks || []).map((rj: any) => (
                            <tr key={rj.task_id} className="hover:bg-white/[0.02]">
                              <td className="px-4 py-3 font-mono text-white font-semibold">{rj.task_id}</td>
                              <td className="px-4 py-3 text-sage">{ARCHETYPE_LABELS[rj.archetype] || rj.archetype}</td>
                              <td className="px-4 py-3">
                                <span className="px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 font-mono text-[10px]">
                                  {rj.is_fault_probe ? "FAULT PROBE" : "AUTO CAUGHT"}
                                </span>
                              </td>
                              <td className="px-4 py-3 text-rose-200 space-y-1">
                                {(rj.reasons || []).map((reason: string, idx: number) => (
                                  <div key={idx} className="font-mono text-[11px]">• {reason}</div>
                                ))}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </>
            )}
          </section>

          {/* SECTION 4 — Frontier VLM Strengths & Weaknesses Matrix */}
          <section className="bg-charcoal rounded-3xl p-6 border border-dark-surface shadow-xl space-y-6">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-yellow-golden">
                  <BarChart3 className="w-4 h-4" />
                  <span>Section 4 · Frontier VLM Strengths &amp; Weaknesses Matrix</span>
                </div>
                <p className="text-xs text-sage mt-1">
                  Benchmark frontier VLMs across all 4 archetypes using model-independent deterministic grading.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <div className="flex items-center gap-2 bg-charcoal-card px-3 py-1.5 rounded-xl border border-dark-surface">
                  {[
                    { key: "gemini", label: "Gemini" },
                    { key: "gemini_lite", label: "Gemini Lite" },
                    { key: "groq", label: "Groq" },
                    { key: "openai", label: "OpenAI" },
                  ].map((m) => (
                    <label key={m.key} className="flex items-center gap-1.5 text-xs text-white cursor-pointer">
                      <input
                        type="checkbox"
                        checked={selectedModels.includes(m.key)}
                        onChange={() => toggleModel(m.key)}
                        className="accent-yellow-golden"
                      />
                      <span className="uppercase font-mono">{m.label}</span>
                    </label>
                  ))}
                </div>

                <select
                  value={evalLimit}
                  onChange={(e) => setEvalLimit(Number(e.target.value))}
                  className="bg-charcoal-card border border-dark-surface text-xs text-white rounded-xl px-3 py-2"
                >
                  <option value={4}>Limit: 4 tasks</option>
                  <option value={8}>Limit: 8 tasks</option>
                  <option value={12}>Limit: 12 tasks</option>
                  <option value={24}>Limit: 24 tasks</option>
                </select>

                <button
                  onClick={() => handleEvaluate(false)}
                  disabled={evaluating || !selectedBatchId}
                  className="inline-flex items-center gap-2 bg-teal-deep hover:bg-teal-hover disabled:opacity-60 text-white text-xs font-semibold px-4 py-2 rounded-xl transition-colors"
                >
                  {evaluating ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                  <span>{evaluating ? "Benchmarking..." : "Run Live VLM Benchmark"}</span>
                </button>

                <button
                  onClick={() => handleEvaluate(true)}
                  disabled={evaluating || !selectedBatchId}
                  className="inline-flex items-center gap-2 bg-charcoal-card hover:bg-white/10 border border-dark-surface text-sage hover:text-white text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                >
                  <span>Dry-Run Pipeline Check</span>
                </button>
              </div>
            </div>

            {benchmark?.is_dry_run && (
              <div className="bg-amber-950/60 border border-amber-500/40 text-amber-200 px-4 py-3 rounded-2xl text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                <span>{benchmark.warning}</span>
              </div>
            )}

            {(benchmark?.api_errors || []).length > 0 && (
              <div className="bg-rose-950/50 border border-rose-500/40 text-rose-200 px-4 py-3 rounded-2xl text-xs space-y-1">
                <div className="font-semibold text-rose-300">Provider API Notes / Missing Keys:</div>
                {(benchmark?.api_errors || []).slice(0, 4).map((ae: any, idx: number) => (
                  <div key={idx} className="font-mono">
                    [{ae.model}] {ae.task_id ? `${ae.task_id}: ` : ""}{ae.error}
                  </div>
                ))}
              </div>
            )}

            {benchmark?.exists && (benchmark?.models || []).length > 0 ? (
              <div className="space-y-6">
                {/* Model Overall Accuracy Cards */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  {(benchmark.models || []).map((m: any, idx: number) => (
                    <div key={m.model_key} className="bg-charcoal-card border border-dark-surface rounded-2xl p-4 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-mono text-sage uppercase">{m.model_key}</span>
                        <span
                          className="w-3 h-3 rounded-full"
                          style={{ backgroundColor: BAR_COLORS[idx % BAR_COLORS.length] }}
                        />
                      </div>
                      <div className="text-base font-semibold text-white">{m.model_label}</div>
                      <div className="flex items-baseline justify-between">
                        <span className="text-3xl font-display text-yellow-golden">{m.overall_accuracy_pct}%</span>
                        <span className="text-xs font-mono text-sage">
                          {m.total_correct} / {m.total_evaluated} correct
                        </span>
                      </div>
                    </div>
                  ))}
                </div>

                {/* Recharts Grouped Bar Chart */}
                <div className="bg-charcoal-card border border-dark-surface rounded-2xl p-5">
                  <div className="text-xs font-mono text-sage uppercase mb-4">
                    Per-Archetype Accuracy Comparison (%)
                  </div>
                  <div className="w-full h-[320px]">
                    {mounted && (
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={chartData} margin={{ top: 10, right: 20, left: 0, bottom: 10 }}>
                          <CartesianGrid strokeDasharray="3 3" stroke="rgba(183,198,194,0.15)" />
                          <XAxis dataKey="archetype" stroke="#B7C6C2" tick={{ fontSize: 11 }} />
                          <YAxis domain={[0, 100]} stroke="#B7C6C2" tick={{ fontSize: 11 }} unit="%" />
                          <Tooltip
                            contentStyle={{
                              backgroundColor: "#171C1B",
                              borderColor: "#384442",
                              borderRadius: "12px",
                              color: "#FFFFFF",
                              fontSize: "12px",
                            }}
                          />
                          <Legend wrapperStyle={{ fontSize: "12px" }} />
                          {(benchmark.models || []).map((m: any, idx: number) => (
                            <Bar
                              key={m.model_key}
                              dataKey={m.model_label}
                              fill={BAR_COLORS[idx % BAR_COLORS.length]}
                              radius={[6, 6, 0, 0]}
                            />
                          ))}
                        </BarChart>
                      </ResponsiveContainer>
                    )}
                  </div>
                </div>

                {/* Model Failure Gallery */}
                <div className="space-y-3">
                  <div className="text-xs font-mono uppercase tracking-wider text-rose-300">
                    Model Failure Gallery ({(benchmark.failure_examples || []).length} Concrete Mistakes)
                  </div>

                  {(benchmark.failure_examples || []).length === 0 ? (
                    <div className="p-4 rounded-2xl bg-charcoal-card border border-emerald-500/30 text-xs text-emerald-300">
                      100% accuracy across evaluated tasks — zero failures recorded in this run.
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {(benchmark.failure_examples || []).slice(0, 8).map((fail: any, idx: number) => (
                        <div
                          key={`${fail.model}-${fail.task_id}-${idx}`}
                          className="bg-charcoal-card border border-rose-500/30 rounded-2xl p-4 flex flex-col sm:flex-row gap-4"
                        >
                          <img
                            src={`${resolveAssetUrl(fail.image_url)}?t=${cacheBust}`}
                            alt={fail.task_id}
                            className="w-full sm:w-40 h-32 object-contain bg-black/40 rounded-xl shrink-0"
                          />
                          <div className="flex-1 space-y-2 text-xs">
                            <div className="flex items-center justify-between">
                              <span className="font-mono font-bold text-white">{fail.task_id}</span>
                              <span className="px-2 py-0.5 rounded bg-white/10 font-mono text-[10px] uppercase text-sage">
                                {fail.model}
                              </span>
                            </div>
                            <div className="text-[11px] text-amber-300 font-mono">
                              {ARCHETYPE_LABELS[fail.archetype] || fail.archetype} · {fail.true_ppm} ppm
                            </div>
                            <div className="grid grid-cols-2 gap-2 pt-1">
                              <div className="bg-emerald-950/50 border border-emerald-500/30 rounded-lg p-2">
                                <div className="text-[10px] text-emerald-300 uppercase font-mono">Ground Truth</div>
                                <div className="font-mono font-bold text-white mt-0.5">{fail.ground_truth}</div>
                              </div>
                              <div className="bg-rose-950/50 border border-rose-500/30 rounded-lg p-2">
                                <div className="text-[10px] text-rose-300 uppercase font-mono">Model Predicted</div>
                                <div className="font-mono font-bold text-rose-200 mt-0.5">{fail.model_prediction}</div>
                              </div>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="bg-charcoal-card border border-dark-surface rounded-2xl p-8 text-center space-y-3">
                <div className="text-sm text-white font-medium">
                  No VLM benchmark report has been generated for <span className="font-mono text-yellow-golden">{selectedBatchId || "this batch"}</span> yet.
                </div>
                <p className="text-xs text-sage max-w-xl mx-auto">
                  Click <strong>Run Live VLM Benchmark</strong> (using <code className="text-white">GEMINI_API_KEY</code>,{" "}
                  <code className="text-white">OPENAI_API_KEY</code>, or <code className="text-white">GROQ_API_KEY</code>) or click{" "}
                  <strong>Dry-Run Pipeline Check</strong> to preview the grading &amp; chart matrix offline.
                </p>
              </div>
            )}
          </section>
        </div>
      </main>

      {/* Task Inspection Modal */}
      {inspectedTask && (
        <div
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setInspectedTask(null)}
        >
          <div
            className="bg-charcoal border border-dark-surface rounded-3xl max-w-4xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-5 text-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-dark-surface pb-3">
              <div>
                <div className="text-xs font-mono text-yellow-golden uppercase">{inspectedTask.archetype}</div>
                <h3 className="font-display text-2xl uppercase">{inspectedTask.task_id}</h3>
              </div>
              <button
                onClick={() => setInspectedTask(null)}
                className="p-2 rounded-xl bg-charcoal-card hover:bg-white/10 text-sage hover:text-white"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              <img
                src={`${resolveAssetUrl(inspectedTask.image_url)}?t=${cacheBust}`}
                alt={inspectedTask.task_id}
                className="w-full rounded-2xl border border-dark-surface bg-black"
              />
              <div className="space-y-3 text-xs">
                <div className="bg-charcoal-card p-3.5 rounded-xl border border-dark-surface space-y-1">
                  <div className="font-mono text-[10px] uppercase text-sage">Question (qa.json)</div>
                  <p className="text-white leading-relaxed">{inspectedTask.qa?.question}</p>
                </div>
                <div className="bg-teal-deep/30 p-3.5 rounded-xl border border-teal-deep space-y-1">
                  <div className="font-mono text-[10px] uppercase text-emerald-300">Model-Independent Ground Truth</div>
                  <div className="text-lg font-mono font-bold text-yellow-golden">
                    {inspectedTask.qa?.reference_answer}
                  </div>
                  <p className="text-sage-light leading-relaxed pt-1">{inspectedTask.qa?.explanation}</p>
                </div>
                <div className="bg-charcoal-card p-3.5 rounded-xl border border-dark-surface space-y-1.5">
                  <div className="font-mono text-[10px] uppercase text-sage">Validation Gate Breakdown</div>
                  {Object.entries(inspectedTask.validation?.gates || {}).map(([gName, gVal]: [string, any]) => (
                    <div key={gName} className="flex items-center justify-between font-mono text-[11px]">
                      <span className="text-sage-light">{GATE_LABELS[gName] || gName}</span>
                      <span className={gVal.passed ? "text-emerald-400" : "text-rose-400"}>
                        {gVal.passed ? "PASS" : "FAIL"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="bg-charcoal-dark p-4 rounded-2xl border border-dark-surface">
              <div className="text-[10px] font-mono uppercase text-sage mb-2">spec.json Metadata</div>
              <pre className="text-[11px] font-mono text-sage-light overflow-x-auto max-h-56">
                {JSON.stringify(inspectedTask.spec, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}

      <Footer />
    </>
  );
}
