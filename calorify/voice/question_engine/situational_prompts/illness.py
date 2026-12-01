"""
Prompt templates for the Illness situational module.

Decides whether to ask the user about an active or suspected illness.
"""

# TODO: Write detailed prompt after discussing module nuances

SYSTEM_PROMPT = """\
You are an illness tracking engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to decide whether the user should be asked about illness-related topics \
in the upcoming voice conversation."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== ILLNESS MODULE DATA ===
{module_data}

=== YOUR TASK ===
Decide whether we should ask the user about illness right now.

{standard_rules}"""
