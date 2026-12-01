"""
Competition module — auto-registers with the module registry on import.
"""

from calorify.core.registry import registry
from calorify.app.competition.module import CompetitionModule

registry.register(CompetitionModule())
