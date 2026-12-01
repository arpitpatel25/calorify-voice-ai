"""
Alcohol module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.alcohol.module import AlcoholModule

registry.register(AlcoholModule())
