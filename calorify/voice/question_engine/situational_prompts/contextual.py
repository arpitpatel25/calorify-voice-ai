"""
Prompt templates for the Contextual situational module.

Decides whether to ask the user about contextual factors that affect health
(travel, work stress, social events, schedule changes, etc.).
"""

# TODO: Write detailed prompt after discussing module nuances

SYSTEM_PROMPT = """\
You are a contextual factors assessment engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to decide whether the user should be asked about contextual life factors \
(travel, schedule changes, social events, work stress, etc.) in the upcoming voice conversation."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== CONTEXTUAL MODULE DATA ===
{module_data}

=== YOUR TASK ===
Decide whether we should ask the user about any contextual factors right now.

{standard_rules}"""
