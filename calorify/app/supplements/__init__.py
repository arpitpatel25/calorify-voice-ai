"""
Supplements module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.supplements.module import SupplementsModule

registry.register(SupplementsModule())
