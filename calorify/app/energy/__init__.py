"""
Energy module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.energy.module import EnergyModule

registry.register(EnergyModule())
