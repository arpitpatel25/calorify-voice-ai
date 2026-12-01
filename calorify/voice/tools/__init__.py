"""
Voice conversation tools — function-calling tools for the LLM.

Standard mode tools (5): data query tools for user questions.
Workout mode tools (10): logging, timing, and session management tools.

Tools are registered in the executor, which routes LLM tool calls to the
correct handler based on the current conversation mode and phase.
"""
