"""
Mental State module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.mental_state.module import MentalStateModule

registry.register(MentalStateModule())
