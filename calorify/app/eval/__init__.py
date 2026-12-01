"""Eval module — telemetry capture and teacher-LLM judgments for the voice
pipeline's critical LLM stages (classifier, state_updater).

This is operational telemetry, not a user-facing module. It sits parallel to
the health modules under ``calorify/app/`` only because that's where Mongo-
backed Pydantic+repository pairs live in this codebase.
"""
