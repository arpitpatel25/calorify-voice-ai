"""
Injury module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.injury.module import InjuryModule

registry.register(InjuryModule())
