"""
Situational module prompt templates.

Each module has its own prompt file with a SYSTEM_PROMPT and USER_PROMPT_TEMPLATE
tailored to that module's specific tracking needs and nuances.
"""

from calorify.voice.question_engine.situational_prompts.energy import (
    SYSTEM_PROMPT as ENERGY_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as ENERGY_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.mental_state import (
    SYSTEM_PROMPT as MENTAL_STATE_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as MENTAL_STATE_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.recovery import (
    SYSTEM_PROMPT as RECOVERY_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as RECOVERY_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.illness import (
    SYSTEM_PROMPT as ILLNESS_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as ILLNESS_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.injury import (
    SYSTEM_PROMPT as INJURY_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as INJURY_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.contextual import (
    SYSTEM_PROMPT as CONTEXTUAL_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as CONTEXTUAL_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.hunger_satiety import (
    SYSTEM_PROMPT as HUNGER_SATIETY_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as HUNGER_SATIETY_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.body_composition import (
    SYSTEM_PROMPT as BODY_COMPOSITION_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as BODY_COMPOSITION_USER_PROMPT,
)
from calorify.voice.question_engine.situational_prompts.menstrual_cycle import (
    SYSTEM_PROMPT as MENSTRUAL_CYCLE_SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE as MENSTRUAL_CYCLE_USER_PROMPT,
)

MODULE_PROMPTS = {
    "energy": (ENERGY_SYSTEM_PROMPT, ENERGY_USER_PROMPT),
    "mental_state": (MENTAL_STATE_SYSTEM_PROMPT, MENTAL_STATE_USER_PROMPT),
    "recovery": (RECOVERY_SYSTEM_PROMPT, RECOVERY_USER_PROMPT),
    "illness": (ILLNESS_SYSTEM_PROMPT, ILLNESS_USER_PROMPT),
    "injury": (INJURY_SYSTEM_PROMPT, INJURY_USER_PROMPT),
    "contextual": (CONTEXTUAL_SYSTEM_PROMPT, CONTEXTUAL_USER_PROMPT),
    "hunger_satiety": (HUNGER_SATIETY_SYSTEM_PROMPT, HUNGER_SATIETY_USER_PROMPT),
    "body_composition": (BODY_COMPOSITION_SYSTEM_PROMPT, BODY_COMPOSITION_USER_PROMPT),
    "menstrual_cycle": (MENSTRUAL_CYCLE_SYSTEM_PROMPT, MENSTRUAL_CYCLE_USER_PROMPT),
}
