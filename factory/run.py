"""
Single-command repeatable CLI for STRELA-Bench Visual Task Factory.

Example:
    python -m factory.run --count 30 --seed 42 --out generated_tasks/batch_42 --validate
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from factory.generator import generate_batch
from factory.validator import validate_batch


def main() -> None:
    parser = argparse.ArgumentParser(description="STRELA-Bench Visual Task Factory CLI")
    parser.add_argument("--count", type=int, default=24, help="Number of standard tasks to generate")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument("--out", default=None, help="Output directory (defaults to generated_tasks/batch_<seed>)")
    parser.add_argument("--validate", action="store_true", help="Run all 4 automated validation gates")
    parser.add_argument(
        "--include-fault-probe",
        action="store_true",
        help="Append 1 intentionally broken task to verify validator rejection gates",
    )
    parser.add_argument(
        "--blind-llm",
        action="store_true",
        help="Also run live text-only Blind-LLM probe if GROQ_API_KEY is set",
    )
    args = parser.parse_args()

    out_dir = Path(args.out) if args.out else Path("generated_tasks") / f"batch_{args.seed}"
    gen_res = generate_batch(
        count=args.count,
        seed=args.seed,
        out_dir=out_dir,
        include_fault_probe=args.include_fault_probe,
    )

    summary = {"manifest": gen_res["manifest"]}
    if args.validate:
        audit = validate_batch(out_dir, run_live_blind_probe=args.blind_llm)
        summary["validation_audit"] = audit

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
