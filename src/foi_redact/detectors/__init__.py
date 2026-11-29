"""Detectors turn page text into findings. Rules are deterministic; Agentaus adds judgement."""

from .agentaus import detect_with_agentaus
from .rules import detect_with_rules

__all__ = ["detect_with_agentaus", "detect_with_rules"]
