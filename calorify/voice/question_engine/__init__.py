"""
Pre-conversation question engine.

Multi-phase pipeline that generates a comprehensive question set
before each voice conversation. Combines code-driven module analysis,
pattern tracking, LLM-based situational judgment, and natural language
generation.
"""

from calorify.voice.question_engine.engine import QuestionSetResult, generate_question_set

__all__ = ["generate_question_set", "QuestionSetResult"]
