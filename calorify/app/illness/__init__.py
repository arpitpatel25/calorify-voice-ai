"""
Illness module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.illness.module import IllnessModule

registry.register(IllnessModule())
