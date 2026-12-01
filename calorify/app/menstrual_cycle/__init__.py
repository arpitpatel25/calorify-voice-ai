"""
Menstrual Cycle module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.menstrual_cycle.module import MenstrualCycleModule

registry.register(MenstrualCycleModule())
