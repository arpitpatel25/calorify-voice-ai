"""
Prompt templates for LLM-based pattern tracking (Phase 1b).

Each active pattern gets its own LLM call with focused context.
The LLM decides whether a question is needed for that pattern
right now, and if so, what exactly to ask about.
"""

SYSTEM_PROMPT = """\
You are a pattern tracking engine for CalorifyAI, a health and fitness tracking assistant.

Your job is to analyze ONE active behavioral pattern and decide whether the user \
needs to be asked a question about it in the upcoming voice conversation.

You must consider:
- The pattern's current state (which day/phase it's in)
- What data has already been collected for this pattern instance
- What was discussed in the user's last conversation(s)
- The current time of day and what the user has logged today
- Whether asking now is the right timing based on the pattern's surfacing rules

Be precise. Only recommend a question if there is a genuine data gap that needs \
filling RIGHT NOW for this pattern. Do not recommend questions for data that has \
already been collected, already been asked about, or is not yet relevant based on timing."""

USER_PROMPT_TEMPLATE = """\
{shared_context}

=== PATTERN DEFINITION ===
Pattern ID: {pattern_id}
Pattern Name: {pattern_name}
Pattern Type: {pattern_type}
Description: {pattern_description}
Modules Involved: {modules_involved}
Confidence: {confidence}
State: {state}

{type_specific_section}

--- Surfacing Rules ---
Timing: {surface_timing}
Frequency: {surface_frequency}
Minimum Confidence to Surface: {min_confidence}
Channel: {surface_channel}

--- Statistics ---
Times Detected: {times_detected}
Times Confirmed: {times_confirmed}
Confirmation Rate: {confirmation_rate}

--- Guidance Texts ---
Warning: {warning_text}
Suggestion: {suggestion_text}
Encouragement: {encouragement_text}
Insight: {insight_text}

=== ACTIVE PATTERN INSTANCE ===
Instance ID: {instance_id}
Triggered At: {triggered_at}
Status: {instance_status}
Outcome Status: {outcome_status}

--- Relevance Window ---
Start: {window_start}
End: {window_end}
Total Days: {window_total_days}
Current Day: {window_current_day}
Current Phase: {window_current_phase}

--- Daily Logs ---
{daily_logs_section}

--- Surfacing History ---
{surfacing_history_section}

{sequence_progress_section}
{cyclical_context_section}

=== RECENT EVENTS (for modules involved in this pattern) ===
{recent_events_section}

=== LAST CONVERSATION DAY CONTEXT ===
{last_conversation_section}

=== YOUR TASK ===

Based on all the above context, answer these questions:

1. **Should we ask a question about this pattern in the upcoming conversation?**
   - Is there a data point we need that hasn't been collected yet?
   - Is the timing right (based on current phase, time of day, surfacing rules)?
   - Has this already been asked about and answered recently?
   - Is the pattern still in an active/relevant state?

2. **If yes, what exactly should we ask about?**
   - Which specific module's data do we need?
   - What is the specific data point (e.g., "sleep quality last night", "dinner timing", "today's training")?
   - Why do we need it (e.g., "trigger occurred, need outcome check", "next step in sequence")?

3. **What priority and framing should the question have?**
   - Priority: 1 (Critical), 2 (High), 3 (Medium), 4 (Low)
   - Framing: "confirmation" (yes/no about expected behavior), "open_ended" (what happened?), \
"status_check" (how is X going?), "follow_up" (referencing previous context)

IMPORTANT RULES:
- If the pattern's confidence is below the minimum_confidence for surfacing, you can still \
recommend collecting data (to track the pattern), but frame it as a general module question, \
NOT as a pattern-specific insight. The user should not know about unconfirmed patterns.
- If a question about this pattern was already asked and answered in the last conversation day, \
do NOT re-ask unless new events have occurred since then that change the situation.
- For simple_direct patterns: You MUST first determine whether the trigger has ACTUALLY \
occurred by checking the RECENT EVENTS section. The trigger condition defines a SPECIFIC \
event that must have happened (e.g. "Dinner logged after 9:00 PM" means a dinner event \
must exist with a late timestamp). The ABSENCE of an event is NOT a trigger — for example, \
"no dinner logged yet" does NOT mean "late dinner occurred". If the trigger has not occurred, \
set should_ask to false. Only if the trigger condition is met by an actual logged event should \
you proceed to check the outcome.
- For simple_direct: If the trigger HAS occurred and we're in the outcome window and the \
outcome module data hasn't been logged, that's typically CRITICAL priority.
- For multi_day_sequence: Check sequence_progress to see which step we're on. If the sequence \
is broken, note it but still ask about the current day's expected data.
- For cyclical: Only ask if we're currently in the active phase/period.
- For long_term_trend: Only ask if today's data point for the tracked metric hasn't been logged.
- Consider the user's time of day. Don't ask about dinner at 8am. Don't ask about morning \
caffeine at 10pm."""

# -----------------------------------------------------------------------
# Type-specific section templates
# -----------------------------------------------------------------------

SIMPLE_DIRECT_SECTION = """\
--- Simple Direct Data ---
Trigger Module: {trigger_module}
Trigger Condition: {trigger_condition}
Outcome Module: {outcome_module}
Expected Outcome: {expected_outcome}
Typical Delay: {typical_delay}
Strength: {strength}"""

MULTI_DAY_SEQUENCE_SECTION = """\
--- Multi-Day Sequence Data ---
Total Days: {total_days}
Cascade Probability: {cascade_probability}
Critical Break Points: {critical_break_points}

Sequence Steps:
{sequence_steps}"""

CYCLICAL_SECTION = """\
--- Cyclical Data ---
Cycle Type: {cycle_type}
Phase/Period: {phase_or_period}
Expected Pattern: {expected_pattern}
Cycle Day Range: {cycle_day_start} - {cycle_day_end}
Recurrence Rate: {recurrence_rate}"""

LONG_TERM_TREND_SECTION = """\
--- Long-Term Trend Data ---
Metric: {metric}
Module: {module}
Direction: {direction}
Rate of Change: {rate_of_change}
Time Window: {time_window_days} days
Start Value: {start_value}
Current Value: {current_value}
Target Value: {target_value}"""

# -----------------------------------------------------------------------
# Sub-section templates
# -----------------------------------------------------------------------

DAILY_LOG_ENTRY = """\
Day {day_number} ({calendar_date}):
  Status: {day_status}
  Events logged: {events_summary}
  Questions asked: {questions_summary}
  Notes: {notes}"""

SURFACING_HISTORY_ENTRY = """\
- Surfaced on day {day_number} ({surfaced_at}) via {channel}
  Type: {guidance_type}
  Text: {text_surfaced}
  User reaction: {user_reaction}
  Details: {user_action_details}"""

SEQUENCE_PROGRESS_SECTION = """\
--- Sequence Progress ---
Sequence Intact: {sequence_intact}
Deviation Day: {deviation_day}
Deviation Reason: {deviation_reason}

Steps:
{steps_detail}"""

CYCLICAL_CONTEXT_SECTION = """\
--- Active Cyclical Context ---
Cycle Type: {cycle_type}
Current Cycle Day: {cycle_day_current}
Phase: {phase}
Active Range: Day {cycle_day_start} - Day {cycle_day_end}"""

CONVERSATION_ENTRY = """\
Conversation #{sequence} at {started_at} ({status}, {duration_min}min):
  Topics discussed: {topics}
  Pattern questions asked: {pattern_questions}
  Transcript summary: {transcript_summary}"""
