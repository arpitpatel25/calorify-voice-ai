"""
Training module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.training.module import TrainingModule

registry.register(TrainingModule())
