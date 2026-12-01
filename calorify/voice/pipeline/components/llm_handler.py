"""
LLM Handler Component — generates AI responses with tool calling support.

Extended from fargate-voice-ai V3 to support the tool calling loop:
1. LLM streams response → may include tool calls
2. Tool calls are executed via ToolExecutor
3. Tool results are fed back to LLM for a follow-up response
4. Process repeats until LLM produces a text-only response (or max iterations)

The system prompt is updated per-turn by the session manager
(workout state, question tracking, etc.).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime
from typing import Any, Optional


def _json_default(obj: Any) -> Any:
    """Handle non-serializable types in tool results."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    EventType,
    LLMCompleteEvent,
    LLMGeneratingEvent,
    LLMTokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    TurnCompleteEvent,
)
from calorify.voice.llm.base import BaseLLMProvider

logger = logging.getLogger(__name__)

MAX_TOOL_ITERATIONS = 3

# Tools that don't need a follow-up LLM response. The frontend renders
# a visual confirmation via the UI event channel (`set.logged`,
# `exercise.changed`); the backend stays silent — no TTS audio.
SILENT_TOOLS = frozenset({
    "log_entry", "log_exercise_start", "store_plan", "correct_entry",
})


class LLMHandlerComponent:
    """Generates AI responses, handling tool call loops.

    Subscribes to TURN_COMPLETE events, generates LLM responses,
    executes tool calls through the tool executor, and publishes
    LLM_COMPLETE when a final text response is ready.
    """

    def __init__(
        self,
        event_bus: EventBus,
        llm_provider: BaseLLMProvider,
        system_prompt: str = "",
        model: str = "llama-3.3-70b-versatile",
        max_tokens: int = 300,
        temperature: float = 0.8,
        tool_definitions: Optional[list[dict[str, Any]]] = None,
        tool_executor: Optional[Any] = None,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self.bus = event_bus
        self.llm = llm_provider
        self.system_prompt = system_prompt
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.tool_definitions = tool_definitions
        self.tool_executor = tool_executor
        self.reasoning_effort = reasoning_effort

        self._history: list[dict[str, Any]] = []
        self._max_history = 20
        self._is_generating = False
        self._current_response = ""

    async def start(self) -> None:
        self.bus.subscribe(EventType.TURN_COMPLETE, self._on_turn_complete)
        if not self.llm.is_connected:
            await self.llm.connect()
        logger.debug("[LLM-HANDLER] Started")

    async def stop(self) -> None:
        await self.cancel()
        self.bus.unsubscribe(EventType.TURN_COMPLETE, self._on_turn_complete)

    async def _on_turn_complete(self, event: TurnCompleteEvent) -> None:
        if not event.text:
            return

        # Soft-reject path for non-user audio (cosine < 0.3): still
        # record the utterance in conversation history so the LLM has
        # a continuous timeline on the next user turn, but skip the
        # LLM call + TTS — the AI must not respond to background voices.
        if event.voice_score is not None and event.voice_score < 0.3:
            logger.info(
                "[LLM-HANDLER] NOT_USER (voice_score=%.3f), skipping LLM "
                "but recording in history for context: %r",
                event.voice_score, event.text[:80],
            )
            self.add_message(
                "user",
                f"[NOT_USER voice_score={event.voice_score:.2f}] {event.text}",
            )
            return

        self.add_message("user", event.text)
        response = await self.generate_response()
        if response:
            self.add_message("assistant", response)

    async def generate_response(self) -> str:
        """Generate AI response, handling tool calling loops.

        Returns the final text response after all tool calls are resolved.
        """
        self._is_generating = True
        self._current_response = ""
        start_time = time.time()

        messages = self._build_messages()
        await self.bus.publish(LLMGeneratingEvent(prompt=str(messages[-1])))

        try:
            final_text = await self._generate_with_tools(messages, start_time)

            latency_ms = (time.time() - start_time) * 1000
            if final_text:
                await self.bus.publish(
                    LLMCompleteEvent(text=final_text, latency_ms=latency_ms)
                )
                logger.info('[LLM] Response (%.0fms): "%s"', latency_ms, final_text)

            self._current_response = final_text
            return final_text

        except Exception:
            logger.exception("[LLM-HANDLER] Generation error")
            return ""
        finally:
            self._is_generating = False

    async def _generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        start_time: float,
    ) -> str:
        """Run the LLM → tool call → LLM loop.

        Returns the final text-only response.
        """
        for iteration in range(MAX_TOOL_ITERATIONS + 1):
            text_parts: list[str] = []
            tool_calls: list[dict[str, Any]] = []

            # Use tools on first iteration only (follow-ups are text-only)
            tools = self.tool_definitions if iteration == 0 else None

            stream_kwargs: dict[str, Any] = {
                "messages": messages,
                "model": self.model,
                "tools": tools,
                "max_tokens": self.max_tokens,
                "temperature": self.temperature,
            }
            if self.reasoning_effort is not None:
                stream_kwargs["reasoning_effort"] = self.reasoning_effort
            async for chunk in self.llm.stream_with_tools(**stream_kwargs):
                if not self._is_generating:
                    return ""

                if chunk["type"] == "token":
                    text_parts.append(chunk["content"])
                    await self.bus.publish(LLMTokenEvent(token=chunk["content"]))
                elif chunk["type"] == "tool_call":
                    tool_calls.append(chunk)
                elif chunk["type"] == "done":
                    pass  # handled below

            # If no tool calls, return the text response
            if not tool_calls:
                return "".join(text_parts)

            # Execute tool calls and build follow-up messages
            assistant_msg = self._build_assistant_tool_message(
                "".join(text_parts), tool_calls
            )
            messages.append(assistant_msg)

            for tc in tool_calls:
                result = await self._execute_tool(tc)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, default=_json_default),
                    }
                )

            # If all tool calls are "silent" (logging tools), skip the follow-up
            # LLM call. Visual confirmation is delivered to Flutter via the
            # UI event channel — no audio feedback from this path.
            called_tools = {tc["name"] for tc in tool_calls}
            if called_tools <= SILENT_TOOLS:
                logger.info(
                    "[LLM-HANDLER] Silent tools only (%s), skipping follow-up",
                    called_tools,
                )
                return ""

        # Max iterations reached — return whatever text we have
        logger.warning("[LLM-HANDLER] Max tool iterations reached")
        return "".join(text_parts) if text_parts else ""

    async def _execute_tool(self, tool_call: dict[str, Any]) -> dict[str, Any]:
        """Execute a single tool call through the tool executor."""
        tool_name = tool_call["name"]
        try:
            arguments = json.loads(tool_call["arguments"])
        except json.JSONDecodeError:
            logger.error("[LLM-HANDLER] Invalid tool arguments: %s", tool_call["arguments"])
            return {"error": "Invalid arguments", "is_error": True}

        await self.bus.publish(
            ToolCallEvent(
                tool_name=tool_name,
                tool_call_id=tool_call["id"],
                arguments=arguments,
            )
        )

        if self.tool_executor is None:
            result = {"error": "No tool executor configured", "is_error": True}
        else:
            result = self.tool_executor.execute(tool_name, arguments)

        await self.bus.publish(
            ToolResultEvent(
                tool_name=tool_name,
                tool_call_id=tool_call["id"],
                result=result,
                is_error=result.get("is_error", False),
            )
        )

        logger.info("[LLM-HANDLER] Tool %s -> %s", tool_name, "error" if result.get("is_error") else "ok")
        return result

    @staticmethod
    def _build_assistant_tool_message(
        text: str, tool_calls: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Build the assistant message containing tool calls for the follow-up."""
        msg: dict[str, Any] = {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {
                        "name": tc["name"],
                        "arguments": tc["arguments"],
                    },
                }
                for tc in tool_calls
            ],
        }
        if text:
            msg["content"] = text
        return msg

    def _build_messages(self) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.extend(self._history)
        return messages

    def add_message(self, role: str, content: str) -> None:
        self._history.append({"role": role, "content": content})
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history:]

    def clear_history(self) -> None:
        self._history.clear()

    async def cancel(self) -> None:
        self._is_generating = False
        await self.llm.cancel()

    def set_system_prompt(self, prompt: str) -> None:
        self.system_prompt = prompt

    def set_tool_definitions(self, tools: Optional[list[dict[str, Any]]]) -> None:
        self.tool_definitions = tools

    @property
    def is_generating(self) -> bool:
        return self._is_generating

    @property
    def history(self) -> list[dict[str, Any]]:
        return list(self._history)

    @property
    def last_response(self) -> str:
        for msg in reversed(self._history):
            if msg["role"] == "assistant":
                return msg.get("content", "")
        return ""
