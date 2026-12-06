"""
STRELA-Bench — Industrial Colorimetric Dosimeter Visual Task Factory.

Generates deterministic, model-independent visual benchmark tasks for evaluating
frontier multimodal models (VLMs) on safety-critical H2S dosimeter inspection.
"""

from factory.generator import (
    ARCHETYPES,
    TIER_LABELS,
    STATUTORY_ACTIONS,
    ppm_to_exposure_tier,
    ppm_to_patch_rgb,
    generate_batch,
    generate_single_task,
)
from factory.validator import (
    validate_task_package,
    validate_batch,
)


def grade_response(*args, **kwargs):
    from factory.evaluator import grade_response as _grade_response
    return _grade_response(*args, **kwargs)


def evaluate_batch(*args, **kwargs):
    from factory.evaluator import evaluate_batch as _evaluate_batch
    return _evaluate_batch(*args, **kwargs)

__all__ = [
    "ARCHETYPES",
    "TIER_LABELS",
    "STATUTORY_ACTIONS",
    "ppm_to_exposure_tier",
    "ppm_to_patch_rgb",
    "generate_batch",
    "generate_single_task",
    "validate_task_package",
    "validate_batch",
    "grade_response",
    "evaluate_batch",
]
