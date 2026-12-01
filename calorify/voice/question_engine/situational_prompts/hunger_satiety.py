"""
Prompt templates for the Hunger/Satiety situational module.

Decides whether to ask the user about hunger levels, satiety, appetite patterns.
"""

# TODO: Write detailed prompt after discussing module nuances

SYSTEM_PROMPT = """\
You are a hunger and satiety assessment engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to decide whether the user should be asked about their hunger or satiety levels \
in the upcoming voice conversation."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== HUNGER & SATIETY MODULE DATA ===
{module_data}

=== YOUR TASK ===
Decide whether we should ask the user about hunger or satiety right now.

{standard_rules}"""
