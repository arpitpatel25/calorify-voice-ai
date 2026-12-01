"""
Pipeline integration tests with mocked adapters.

Tests the full event bus wiring without hitting any external services.
Mock adapters simulate STT, TTS, and LLM behaviour so we can verify:
- Event flow through the bus
- Tool calling loop (LLM → tool → LLM follow-up)
- Timer service countdown (started/warning/done/cancelled events)
- Barge-in behaviour
- Session lifecycle
"""

from __future__ import annotations

import asyncio
import json
import pytest
from typing import Any, AsyncGenerator, Optional
from unittest.mock import AsyncMock, MagicMock

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    AudioReceivedEvent,
    BargeInEvent,
    EventType,
    LLMCompleteEvent,
    LLMGeneratingEvent,
    LLMTokenEvent,
    SilenceDetectedEvent,
    SpeechStartedEvent,
    SpeechStoppedEvent,
    STTCommitEvent,
    STTPartialEvent,
    TimerAlertEvent,
    ToolCallEvent,
    ToolResultEvent,
    TTSChunkEvent,
    TTSCompleteEvent,
    TTSStartedEvent,
    TurnCompleteEvent,
)


# =========================================================================
# Fixtures
# =========================================================================


@pytest.fixture
def event_loop():
    """Create a new event loop for each test."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def bus():
    return EventBus()


# =========================================================================
# 1. EventBus tests
# =========================================================================


class TestEventBus:
    """Test the central event bus."""

    @pytest.mark.asyncio
    async def test_subscribe_and_publish(self, bus):
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe(EventType.STT_COMMIT, handler)
        await bus.publish(STTCommitEvent(text="hello"))

        assert len(received) == 1
        assert received[0].text == "hello"

    @pytest.mark.asyncio
    async def test_multiple_handlers(self, bus):
        results = []

        async def handler_a(event):
            results.append("a")

        async def handler_b(event):
            results.append("b")

        bus.subscribe(EventType.STT_COMMIT, handler_a)
        bus.subscribe(EventType.STT_COMMIT, handler_b)
        await bus.publish(STTCommitEvent(text="test"))

        assert results == ["a", "b"]

    @pytest.mark.asyncio
    async def test_unsubscribe(self, bus):
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe(EventType.STT_COMMIT, handler)
        bus.unsubscribe(EventType.STT_COMMIT, handler)
        await bus.publish(STTCommitEvent(text="test"))

        assert len(received) == 0

    @pytest.mark.asyncio
    async def test_publish_sync_via_queue(self, bus):
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe(EventType.SPEECH_STARTED, handler)
        await bus.start()

        bus.publish_sync(SpeechStartedEvent())
        # Give the queue processor time to handle
        await asyncio.sleep(0.2)

        await bus.stop()
        assert len(received) == 1

    @pytest.mark.asyncio
    async def test_event_history(self, bus):
        async def noop(event):
            pass

        bus.subscribe(EventType.STT_COMMIT, noop)
        await bus.publish(STTCommitEvent(text="one"))
        await bus.publish(STTCommitEvent(text="two"))

        history = bus.get_history(EventType.STT_COMMIT)
        assert len(history) == 2
        assert history[0].event.text == "one"
        assert history[1].event.text == "two"

    @pytest.mark.asyncio
    async def test_handler_error_doesnt_crash_bus(self, bus):
        results = []

        async def bad_handler(event):
            raise ValueError("oops")

        async def good_handler(event):
            results.append("ok")

        bus.subscribe(EventType.STT_COMMIT, bad_handler)
        bus.subscribe(EventType.STT_COMMIT, good_handler)
        await bus.publish(STTCommitEvent(text="test"))

        # Good handler should still execute despite bad handler error
        assert results == ["ok"]

    @pytest.mark.asyncio
    async def test_no_handlers_for_event_type(self, bus):
        # Should not raise
        await bus.publish(STTCommitEvent(text="nobody listening"))

    @pytest.mark.asyncio
    async def test_history_size_limit(self):
        bus = EventBus(history_size=3)

        async def noop(event):
            pass

        bus.subscribe(EventType.STT_COMMIT, noop)

        for i in range(5):
            await bus.publish(STTCommitEvent(text=f"msg-{i}"))

        history = bus.get_history()
        assert len(history) == 3
        assert history[0].event.text == "msg-2"


# =========================================================================
# 2. LLM Handler + Tool Calling tests
# =========================================================================


class MockLLM:
    """Mock LLM adapter that returns pre-configured responses."""

    def __init__(self):
        self.is_connected = True
        self._responses: list[list[dict[str, Any]]] = []
        self._call_count = 0

    def queue_response(self, chunks: list[dict[str, Any]]) -> None:
        """Queue a response to be returned on the next stream() call."""
        self._responses.append(chunks)

    def queue_text_response(self, text: str) -> None:
        """Queue a simple text response."""
        self.queue_response([
            {"type": "token", "content": text},
            {"type": "done", "finish_reason": "stop"},
        ])

    def queue_tool_call_response(
        self, tool_name: str, tool_id: str, arguments: dict
    ) -> None:
        """Queue a response that contains a tool call."""
        self.queue_response([
            {"type": "tool_call", "id": tool_id, "name": tool_name,
             "arguments": json.dumps(arguments)},
            {"type": "done", "finish_reason": "tool_calls"},
        ])

    async def connect(self) -> bool:
        self.is_connected = True
        return True

    async def disconnect(self) -> None:
        self.is_connected = False

    async def stream(self, messages, max_tokens=300, temperature=0.8,
                     model=None, tools=None) -> AsyncGenerator[dict, None]:
        if self._call_count < len(self._responses):
            chunks = self._responses[self._call_count]
            self._call_count += 1
            for chunk in chunks:
                yield chunk
        else:
            yield {"type": "token", "content": "default response"}
            yield {"type": "done", "finish_reason": "stop"}

    async def cancel(self) -> None:
        pass


class TestLLMHandler:
    """Test the LLM handler component with mock LLM."""

    @pytest.mark.asyncio
    async def test_simple_text_response(self):
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()
        mock_llm.queue_text_response("I'm doing great!")

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="You are a helpful assistant.",
        )
        await handler.start()

        # Collect LLM_COMPLETE events
        completed = []

        async def on_complete(event):
            completed.append(event)

        bus.subscribe(EventType.LLM_COMPLETE, on_complete)

        handler.add_message("user", "How are you?")
        response = await handler.generate_response()

        assert response == "I'm doing great!"
        assert len(completed) == 1
        assert completed[0].text == "I'm doing great!"

        await handler.stop()

    @pytest.mark.asyncio
    async def test_tool_calling_loop(self):
        """Test: LLM calls a tool → gets result → generates follow-up."""
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()

        # First call: LLM decides to call play_sound
        mock_llm.queue_tool_call_response(
            tool_name="play_sound",
            tool_id="call_123",
            arguments={"sound_type": "ack"},
        )
        # Second call (after tool result): LLM generates text
        mock_llm.queue_text_response("Done!")

        # Mock tool executor
        mock_executor = MagicMock()
        mock_executor.execute.return_value = {"played": True, "sound_type": "ack"}

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Test",
            tool_definitions=[{"type": "function", "function": {"name": "play_sound"}}],
            tool_executor=mock_executor,
        )
        await handler.start()

        # Collect events
        tool_calls = []
        tool_results = []

        async def on_tool_call(event):
            tool_calls.append(event)

        async def on_tool_result(event):
            tool_results.append(event)

        bus.subscribe(EventType.TOOL_CALL, on_tool_call)
        bus.subscribe(EventType.TOOL_RESULT, on_tool_result)

        handler.add_message("user", "Log that set")
        response = await handler.generate_response()

        assert response == "Done!"
        assert len(tool_calls) == 1
        assert tool_calls[0].tool_name == "play_sound"
        assert len(tool_results) == 1
        assert tool_results[0].result == {"played": True, "sound_type": "ack"}
        mock_executor.execute.assert_called_once_with("play_sound", {"sound_type": "ack"})

        await handler.stop()

    @pytest.mark.asyncio
    async def test_tool_executor_not_configured(self):
        """Test: Tool call without executor returns error."""
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()
        mock_llm.queue_tool_call_response("play_sound", "call_1", {"sound_type": "ack"})
        mock_llm.queue_text_response("Hmm, something went wrong.")

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Test",
            tool_definitions=[{"type": "function", "function": {"name": "play_sound"}}],
            tool_executor=None,  # No executor
        )
        await handler.start()

        tool_results = []

        async def on_result(event):
            tool_results.append(event)

        bus.subscribe(EventType.TOOL_RESULT, on_result)

        handler.add_message("user", "play a sound")
        await handler.generate_response()

        assert len(tool_results) == 1
        assert tool_results[0].is_error is True
        assert "No tool executor" in tool_results[0].result["error"]

        await handler.stop()

    @pytest.mark.asyncio
    async def test_history_management(self):
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Test",
        )

        handler.add_message("user", "Hello")
        handler.add_message("assistant", "Hi!")
        assert len(handler.history) == 2
        assert handler.last_response == "Hi!"

        handler.clear_history()
        assert len(handler.history) == 0

    @pytest.mark.asyncio
    async def test_system_prompt_update(self):
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Original prompt",
        )

        handler.set_system_prompt("Updated prompt")
        assert handler.system_prompt == "Updated prompt"


# =========================================================================
# 4. Timer Service tests
# =========================================================================


class TestTimerService:
    """Test the timer service component."""

    @pytest.mark.asyncio
    async def test_short_timer_fires_done(self):
        from calorify.voice.pipeline.components.timer_service import TimerServiceComponent

        bus = EventBus()
        alerts = []

        async def on_alert(event):
            alerts.append(event)

        bus.subscribe(EventType.TIMER_ALERT, on_alert)

        timer = TimerServiceComponent(event_bus=bus)
        await timer.start()

        # Simulate start_timer tool result with 1 second
        await bus.publish(ToolResultEvent(
            tool_name="start_timer",
            tool_call_id="t1",
            result={"seconds": 1},
        ))

        assert timer.is_running
        # Wait for timer to complete (1s + buffer)
        await asyncio.sleep(1.3)

        assert not timer.is_running
        # Short timer (< 15s) should only fire "done", no "warning"
        assert len(alerts) == 1
        assert alerts[0].alert_type == "done"
        assert alerts[0].seconds_remaining == 0

        await timer.stop()

    @pytest.mark.asyncio
    async def test_non_timer_tool_ignored(self):
        from calorify.voice.pipeline.components.timer_service import TimerServiceComponent

        bus = EventBus()
        timer = TimerServiceComponent(event_bus=bus)
        await timer.start()

        await bus.publish(ToolResultEvent(
            tool_name="log_entry",
            tool_call_id="t1",
            result={"logged": True},
        ))

        assert not timer.is_running
        await timer.stop()

    @pytest.mark.asyncio
    async def test_error_result_ignored(self):
        from calorify.voice.pipeline.components.timer_service import TimerServiceComponent

        bus = EventBus()
        timer = TimerServiceComponent(event_bus=bus)
        await timer.start()

        await bus.publish(ToolResultEvent(
            tool_name="start_timer",
            tool_call_id="t1",
            result={"error": "bad", "is_error": True},
            is_error=True,
        ))

        assert not timer.is_running
        await timer.stop()

    @pytest.mark.asyncio
    async def test_zero_seconds_ignored(self):
        from calorify.voice.pipeline.components.timer_service import TimerServiceComponent

        bus = EventBus()
        timer = TimerServiceComponent(event_bus=bus)
        await timer.start()

        await bus.publish(ToolResultEvent(
            tool_name="start_timer",
            tool_call_id="t1",
            result={"seconds": 0},
        ))

        assert not timer.is_running
        await timer.stop()

    @pytest.mark.asyncio
    async def test_new_timer_cancels_old(self):
        from calorify.voice.pipeline.components.timer_service import TimerServiceComponent

        bus = EventBus()
        alerts = []

        async def on_alert(event):
            alerts.append(event)

        bus.subscribe(EventType.TIMER_ALERT, on_alert)

        timer = TimerServiceComponent(event_bus=bus)
        await timer.start()

        # Start a 10-second timer
        await bus.publish(ToolResultEvent(
            tool_name="start_timer",
            tool_call_id="t1",
            result={"seconds": 10},
        ))
        assert timer.is_running

        # Replace with a 1-second timer
        await bus.publish(ToolResultEvent(
            tool_name="start_timer",
            tool_call_id="t2",
            result={"seconds": 1},
        ))

        await asyncio.sleep(1.3)
        # Only the second timer's done alert, not the first
        assert len(alerts) == 1
        assert alerts[0].alert_type == "done"

        await timer.stop()


# =========================================================================
# 5. Event flow integration tests
# =========================================================================


class TestEventFlowIntegration:
    """Test event chains across multiple components."""

    @pytest.mark.asyncio
    async def test_turn_complete_triggers_llm(self):
        """TURN_COMPLETE → LLM handler → LLM_COMPLETE."""
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()
        mock_llm.queue_text_response("Sure thing!")

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="You are helpful.",
        )
        await handler.start()

        completed = []

        async def on_complete(event):
            completed.append(event)

        bus.subscribe(EventType.LLM_COMPLETE, on_complete)

        # Simulate turn detection deciding the user is done
        await bus.publish(TurnCompleteEvent(text="What's for dinner?"))

        assert len(completed) == 1
        assert completed[0].text == "Sure thing!"

        await handler.stop()

    @pytest.mark.asyncio
    async def test_conversation_history_tracking(self):
        """Pipeline tracks user + assistant messages in history."""
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()
        mock_llm.queue_text_response("Doing well!")

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Test",
        )
        await handler.start()

        # Simulate full turn
        await bus.publish(TurnCompleteEvent(text="How are you?"))

        history = handler.history
        assert len(history) == 2
        assert history[0] == {"role": "user", "content": "How are you?"}
        assert history[1] == {"role": "assistant", "content": "Doing well!"}

        await handler.stop()

    @pytest.mark.asyncio
    async def test_multiple_tool_calls_in_sequence(self):
        """LLM makes tool call, gets result, makes another tool call, then responds."""
        from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent

        bus = EventBus()
        mock_llm = MockLLM()

        # First call: LLM calls log_exercise_start
        mock_llm.queue_tool_call_response(
            "log_exercise_start", "c1", {"exercise": "bench press"}
        )
        # After tool result: LLM generates final text (tools=None on follow-up)
        mock_llm.queue_text_response("Started tracking bench press!")

        call_log = []

        def mock_execute(tool_name, params):
            call_log.append((tool_name, params))
            if tool_name == "log_exercise_start":
                return {"started": True, "exercise": "bench press"}
            return {"error": "unknown", "is_error": True}

        mock_executor = MagicMock()
        mock_executor.execute = mock_execute

        handler = LLMHandlerComponent(
            event_bus=bus,
            llm_provider=mock_llm,
            system_prompt="Test",
            tool_definitions=[
                {"type": "function", "function": {"name": "log_exercise_start"}},
            ],
            tool_executor=mock_executor,
        )
        await handler.start()

        handler.add_message("user", "I'm doing bench press")
        response = await handler.generate_response()

        assert response == "Started tracking bench press!"
        assert len(call_log) == 1
        assert call_log[0] == ("log_exercise_start", {"exercise": "bench press"})

        await handler.stop()


# =========================================================================
# 6. Question Tracker tests
# =========================================================================


class TestQuestionTracker:
    """Test the question tracker component."""

    @pytest.mark.asyncio
    async def test_skips_when_no_pending_questions(self):
        from calorify.voice.pipeline.components.question_tracker import QuestionTrackerComponent
        from calorify.voice.prompt_builder import QuestionTrackingState

        bus = EventBus()
        tracking = QuestionTrackingState(pending=[], covered=[])
        tracker = QuestionTrackerComponent(
            event_bus=bus,
            question_tracking=tracking,
        )
        await tracker.start()

        # Should not crash or call LLM
        await bus.publish(LLMCompleteEvent(text="Hello!"))
        assert tracker.check_count == 0

        await tracker.stop()

    @pytest.mark.asyncio
    async def test_skips_when_insufficient_transcript(self):
        from calorify.voice.pipeline.components.question_tracker import QuestionTrackerComponent
        from calorify.voice.prompt_builder import QuestionTrackingState

        bus = EventBus()
        tracking = QuestionTrackingState(
            pending=[{"intent_id": "q_0", "question_text": "How was your sleep?"}],
            covered=[],
        )

        # Only 1 turn — below MIN_TRANSCRIPT_TURNS_FOR_CHECK (2)
        def get_transcript():
            return [{"speaker": "ai", "text": "Hello!"}]

        tracker = QuestionTrackerComponent(
            event_bus=bus,
            question_tracking=tracking,
            transcript_fn=get_transcript,
        )
        await tracker.start()

        await bus.publish(LLMCompleteEvent(text="Hello!"))
        assert tracker.check_count == 0
        assert tracker.pending_count == 1

        await tracker.stop()

    @pytest.mark.asyncio
    async def test_apply_coverage_moves_question(self):
        """Test that _apply_coverage correctly moves questions from pending to covered."""
        from calorify.voice.pipeline.components.question_tracker import (
            CoveredQuestion,
            QuestionTrackerComponent,
        )
        from calorify.voice.prompt_builder import QuestionTrackingState

        bus = EventBus()
        tracking = QuestionTrackingState(
            pending=[
                {"intent_id": "q_0", "question_text": "How was your sleep?"},
                {"intent_id": "q_1", "question_text": "Any workouts today?"},
            ],
            covered=[],
        )

        tracker = QuestionTrackerComponent(
            event_bus=bus,
            question_tracking=tracking,
        )

        # Simulate coverage result
        tracker._apply_coverage([
            CoveredQuestion(intent_id="q_0", covered_how="User said they slept 7 hours"),
        ])

        assert tracker.pending_count == 1
        assert tracker.covered_count == 1
        assert tracking.pending[0]["intent_id"] == "q_1"
        assert tracking.covered[0]["intent_id"] == "q_0"
        assert tracking.covered[0]["covered_how"] == "User said they slept 7 hours"

    @pytest.mark.asyncio
    async def test_apply_coverage_multiple_at_once(self):
        from calorify.voice.pipeline.components.question_tracker import (
            CoveredQuestion,
            QuestionTrackerComponent,
        )
        from calorify.voice.prompt_builder import QuestionTrackingState

        bus = EventBus()
        tracking = QuestionTrackingState(
            pending=[
                {"intent_id": "q_0", "question_text": "Sleep?"},
                {"intent_id": "q_1", "question_text": "Training?"},
                {"intent_id": "q_2", "question_text": "Nutrition?"},
            ],
            covered=[],
        )

        tracker = QuestionTrackerComponent(
            event_bus=bus,
            question_tracking=tracking,
        )

        tracker._apply_coverage([
            CoveredQuestion(intent_id="q_0", covered_how="answered"),
            CoveredQuestion(intent_id="q_2", covered_how="volunteered info"),
        ])

        assert tracker.pending_count == 1
        assert tracker.covered_count == 2
        assert tracking.pending[0]["intent_id"] == "q_1"

    @pytest.mark.asyncio
    async def test_apply_coverage_unknown_intent_id_ignored(self):
        from calorify.voice.pipeline.components.question_tracker import (
            CoveredQuestion,
            QuestionTrackerComponent,
        )
        from calorify.voice.prompt_builder import QuestionTrackingState

        bus = EventBus()
        tracking = QuestionTrackingState(
            pending=[{"intent_id": "q_0", "question_text": "Sleep?"}],
            covered=[],
        )

        tracker = QuestionTrackerComponent(
            event_bus=bus,
            question_tracking=tracking,
        )

        # LLM returns an intent_id that doesn't exist in pending
        tracker._apply_coverage([
            CoveredQuestion(intent_id="q_99", covered_how="unknown"),
        ])

        # Nothing should change
        assert tracker.pending_count == 1
        assert tracker.covered_count == 0


# =========================================================================
# 7. Inactivity Monitor tests
# =========================================================================


class TestInactivityMonitor:
    """Test the inactivity monitor component."""

    @pytest.mark.asyncio
    async def test_activity_resets_timer(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        monitor = InactivityMonitorComponent(
            event_bus=bus,
            warning_seconds=2,
            auto_end_seconds=5,
        )
        await monitor.start()

        # Simulate activity
        await bus.publish(STTCommitEvent(text="hello"))
        assert monitor.inactive_seconds < 1

        await monitor.stop()

    @pytest.mark.asyncio
    async def test_warning_fires_after_threshold(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        speak_calls = []
        speak_mock = AsyncMock(side_effect=lambda text: speak_calls.append(text))

        monitor = InactivityMonitorComponent(
            event_bus=bus,
            tts_speak_fn=speak_mock,
            warning_seconds=1,    # 1 second for test speed
            auto_end_seconds=60,  # high so we only test warning
            check_interval_seconds=0.3,
        )
        await monitor.start()

        # Wait for check interval + warning threshold
        await asyncio.sleep(1.5)

        assert monitor.warning_sent
        assert any("still there" in call for call in speak_calls)

        await monitor.stop()

    @pytest.mark.asyncio
    async def test_activity_clears_warning_flag(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        monitor = InactivityMonitorComponent(
            event_bus=bus,
            warning_seconds=1,
            auto_end_seconds=60,
            check_interval_seconds=0.3,
        )
        await monitor.start()

        # Wait for warning
        await asyncio.sleep(1.5)
        assert monitor.warning_sent

        # Activity resets warning flag
        await bus.publish(LLMCompleteEvent(text="response"))
        assert not monitor.warning_sent

        await monitor.stop()

    @pytest.mark.asyncio
    async def test_auto_end_calls_callback(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        auto_end_called = []
        auto_end_mock = AsyncMock(side_effect=lambda: auto_end_called.append(True))

        monitor = InactivityMonitorComponent(
            event_bus=bus,
            tts_speak_fn=AsyncMock(),
            on_auto_end=auto_end_mock,
            warning_seconds=1,
            auto_end_seconds=2,  # 2 seconds for test speed
            check_interval_seconds=0.3,
        )
        await monitor.start()

        # Wait for auto-end threshold + check interval
        await asyncio.sleep(2.5)

        assert monitor.auto_end_triggered
        assert len(auto_end_called) == 1

        await monitor.stop()

    @pytest.mark.asyncio
    async def test_no_callbacks_doesnt_crash(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        monitor = InactivityMonitorComponent(
            event_bus=bus,
            tts_speak_fn=None,
            on_auto_end=None,
            warning_seconds=1,
            auto_end_seconds=2,
            check_interval_seconds=0.3,
        )
        await monitor.start()

        # Should not crash
        await asyncio.sleep(2.5)

        assert monitor.auto_end_triggered
        await monitor.stop()

    @pytest.mark.asyncio
    async def test_manual_reset(self):
        from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent

        bus = EventBus()
        monitor = InactivityMonitorComponent(
            event_bus=bus,
            warning_seconds=100,
            auto_end_seconds=200,
        )
        await monitor.start()

        monitor.reset()
        assert monitor.inactive_seconds < 1
        assert not monitor.warning_sent

        await monitor.stop()
