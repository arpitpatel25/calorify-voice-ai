"""
Body Composition module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.body_composition.module import BodyCompositionModule

registry.register(BodyCompositionModule())
