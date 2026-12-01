"""
Recovery module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.recovery.module import RecoveryModule

registry.register(RecoveryModule())
