"""
Hunger & Satiety module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.hunger_satiety.module import HungerSatietyModule

registry.register(HungerSatietyModule())
