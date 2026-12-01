"""
Sleep module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.sleep.module import SleepModule

registry.register(SleepModule())
