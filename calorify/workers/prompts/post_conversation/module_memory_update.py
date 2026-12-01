"""
Prompt builder for Flow 4 Phase 2: Per-Module Memory Update.

For each module that had events stored (from Flow 1), updates the
module-specific memory (memory_notes and structured fields).

CRITICAL: template_status is NEVER updated by this prompt. Template
status is managed exclusively by the template lifecycle system.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import Conversation
from calorify.workers.prompts.post_conversation.module_identification import (
    flatten_transcript,
)


# ---------------------------------------------------------------------------
# LLM Response Models
# ---------------------------------------------------------------------------


class NoteUpdate(BaseModel):
    """A single update to module memory_notes."""

    action: str = Field(description="'add', 'update', or 'remove'")
    key: str = Field(description="The note key (e.g. 'preferred_rep_range', 'injury_note')")
    value: Optional[str] = Field(
        None,
        description="The note value (required for 'add' and 'update', null for 'remove')",
    )


class FieldUpdate(BaseModel):
    """A single structured field update on the module memory."""

    field_path: str = Field(
        description="Dot-notation path within the module memory (e.g. 'last_logged_weight')",
    )
    new_value: str = Field(description="The new value to set (as a string)")
    source_quote: str = Field(
        description="Direct quote from the transcript that justifies this update",
    )


class ModuleMemoryUpdateLLMResponse(BaseModel):
    """Response from the per-module memory update LLM call.

    IMPORTANT: template_status_updates MUST ALWAYS be an empty list.
    Template status is managed exclusively by the template lifecycle system
    and is never modified through post-conversation memory updates.
    """

    memory_notes_updates: list[NoteUpdate] = Field(default_factory=list)
    structured_field_updates: list[FieldUpdate] = Field(default_factory=list)
    template_status_updates: list[str] = Field(
        default_factory=list,
        description="MUST ALWAYS BE EMPTY. Template status is never updated here.",
    )


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the module memory update engine for CalorifyAI. Your job is to "
    "analyze a conversation and update module-specific memory — things like "
    "notes about user preferences for that module, structured tracking fields, "
    "and contextual information that helps personalize future conversations.\n\n"
    "CRITICAL RULE: You must NEVER update template_status. Template status is "
    "managed by a separate system and must not be modified here. The "
    "template_status_updates field in your response MUST ALWAYS be an empty "
    "list [].\n\n"
    "Be conservative: only update when the conversation provides clear new "
    "information relevant to this specific module."
)


def build_module_memory_update_prompt(
    module_name: str,
    current_module_memory: dict[str, Any],
    events_summary: str,
    conversation: Conversation,
    relevant_snippet: Optional[str] = None,
) -> tuple[list[dict], type]:
    """Build the messages and response model for per-module memory update.

    Args:
        module_name: Name of the module (e.g. "nutrition", "training").
        current_module_memory: Current module memory document (dict from MongoDB).
            Should include memory_notes and structured fields but NOT baselines
            or template_status.
        events_summary: Summary of events stored for this module from Flow 1.
        conversation: The completed Conversation document.
        relevant_snippet: Optional transcript snippet relevant to this module.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    # Use relevant snippet if provided, otherwise flatten full transcript
    if relevant_snippet:
        transcript_text = relevant_snippet
    else:
        transcript_text = flatten_transcript(conversation.transcript.speech_chunks)

    # Filter out baselines and template_status from current memory
    filtered_memory = _filter_memory_for_prompt(current_module_memory)

    user_parts = []

    user_parts.append(f"MODULE: {module_name}")

    # Current module memory (filtered)
    user_parts.append(
        f"\nCURRENT MODULE MEMORY:\n{_format_dict(filtered_memory)}"
    )

    # Events stored this conversation
    user_parts.append(f"\nEVENTS STORED FOR THIS MODULE:\n{events_summary}")

    # Transcript context
    user_parts.append(f"\nRELEVANT TRANSCRIPT:\n{transcript_text}")

    # Instructions
    user_parts.append(f"""
INSTRUCTIONS:
Analyze the conversation and events for the {module_name} module. Determine
what module memory updates are needed.

MEMORY NOTES (memory_notes_updates):
- Add/update/remove free-form notes about this module's context.
- Examples: "preferred_protein_source" → "chicken and eggs",
  "injury_limitation" → "avoiding overhead press due to shoulder",
  "training_split" → "push/pull/legs".
- Use descriptive keys. Values should be concise strings.
- "add": new note that doesn't exist yet.
- "update": change the value of an existing note.
- "remove": delete a note that's no longer relevant.

STRUCTURED FIELD UPDATES (structured_field_updates):
- Update tracked fields on the module memory (e.g., last known values,
  streaks, running averages).
- Use dot-notation field_path relative to the module memory document.
- Include the source quote from the transcript.

TEMPLATE STATUS UPDATES (template_status_updates):
- This MUST ALWAYS be an empty list [].
- Template status is managed by a separate lifecycle system.
- NEVER include any template status updates, regardless of what the
  conversation contains.

Rules:
- Only update when there is clear new information from this conversation.
- Do not repeat information already in memory_notes with the same value.
- If a note exists with the same key and the value hasn't changed, skip it.
- Return empty lists if no updates are needed for this module.""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, ModuleMemoryUpdateLLMResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _filter_memory_for_prompt(memory: dict[str, Any]) -> dict[str, Any]:
    """Filter out baselines and template_status from module memory.

    These fields are managed by other systems and should not be presented
    to the LLM for modification.
    """
    excluded_keys = {"baselines", "template_status", "_id", "user_id", "created_at", "updated_at"}
    return {k: v for k, v in memory.items() if k not in excluded_keys}


def _format_dict(d: dict[str, Any]) -> str:
    """Format a dict into a readable string for the prompt."""
    import json

    if not d:
        return "(empty)"
    return json.dumps(d, indent=2, default=str)
