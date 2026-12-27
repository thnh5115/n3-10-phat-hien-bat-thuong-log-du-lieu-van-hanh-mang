"""Isolated, label-free, synthetic development derivations (not a frozen model)."""

from .derived import assign_templates, correlate, fit_templates, group_detections

def generate(seed, count=4, variant="base"):
    """Public convenience wrapper; defer CLI module import for clean -m execution."""
    from .cli import generate as build

    return build(seed, count=count, variant=variant)

__all__ = ["fit_templates", "assign_templates", "group_detections", "correlate", "generate"]
