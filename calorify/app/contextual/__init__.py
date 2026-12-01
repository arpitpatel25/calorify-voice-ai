"""
Contextual module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.contextual.module import ContextualModule

registry.register(ContextualModule())
