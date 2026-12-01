"""
Prompt templates for the Injury situational module.

Decides whether to ask the user about an active or recovering injury.
"""

# TODO: Write detailed prompt after discussing module nuances

SYSTEM_PROMPT = """\
You are an injury tracking engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to decide whether the user should be asked about injury-related topics \
in the upcoming voice conversation."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== INJURY MODULE DATA ===
{module_data}

=== YOUR TASK ===
Decide whether we should ask the user about their injury right now.

{standard_rules}"""
