"""
Nutrition module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.nutrition.module import NutritionModule

registry.register(NutritionModule())
