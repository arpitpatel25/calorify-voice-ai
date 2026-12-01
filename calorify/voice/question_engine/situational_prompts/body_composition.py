"""
Prompt templates for the Body Composition situational module.

Decides whether to ask the user about weight, body fat, measurements, etc.
"""

# TODO: Write detailed prompt after discussing module nuances

SYSTEM_PROMPT = """\
You are a body composition tracking engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to decide whether the user should be asked about body composition data \
(weight, body fat, measurements) in the upcoming voice conversation."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== BODY COMPOSITION MODULE DATA ===
{module_data}

=== YOUR TASK ===
Decide whether we should ask the user about body composition right now.

{standard_rules}"""
