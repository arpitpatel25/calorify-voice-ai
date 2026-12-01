"""
Caffeine module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.caffeine.module import CaffeineModule

registry.register(CaffeineModule())
