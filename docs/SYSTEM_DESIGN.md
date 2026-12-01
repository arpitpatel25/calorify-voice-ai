# CalorifyAI — Modular Backend Architecture Design

## Context

Building a new modular backend from scratch in a `calorify/` folder parallel to existing `src/`. The system tracks 16 health modules (17 MongoDB collections — Recovery is split into RecoveryCheckin + RecoveryAction). Adding a new module should be: create a folder, define schema/repo/service, register it. Architecture must be portable (Lambda today, server tomorrow). Background processing via SQS FIFO queues with per-user serialization.

---

## Folder Structure

```
calorify/                              # NEW — parallel to existing src/
    │
    ├── handler.py                     # Mangum wrapper (Lambda entry point)
    │
    ├── core/                          # Shared abstractions + infrastructure
    │   ├── config.py                  # Centralised env var management (Settings)
    │   ├── enums.py                   # ModuleName, EventSource, EventStatus
    │   ├── exceptions.py              # CalorifyError hierarchy
    │   ├── base_event.py              # BaseEvent Pydantic model
    │   ├── base_memory.py             # BaseModuleMemory Pydantic model
    │   ├── base_module.py             # BaseModule ABC
    │   ├── base_repository.py         # BaseRepository (generic CRUD)
    │   ├── base_service.py            # BaseService (validate + save + enqueue)
    │   ├── registry.py                # ModuleRegistry singleton
    │   ├── utils.py                   # Shared utility functions (dates, IDs, dicts)
    │   ├── database.py                # MongoDB connection manager
    │   ├── auth.py                    # Firebase token verification
    │   ├── queue.py                   # SQS FIFO client (Phase 3)
    │   ├── notifications.py           # FCM wrapper (Phase 6)
    │   └── llm/                       # LLM abstraction (Phase 2)
    │       ├── base.py                # LLMProvider ABC
    │       ├── openai_provider.py
    │       ├── gemini_provider.py
    │       ├── groq_provider.py
    │       └── factory.py
    │
    ├── api/                           # HTTP entry points (routes only, no business logic)
    │   ├── dependencies.py            # FastAPI deps (auth, db, queue, get_current_user)
    │   ├── router_factory.py          # Auto-generates CRUD routes from registry
    │   ├── error_handlers.py          # Exception → HTTP response mapping
    │   ├── users.py
    │   ├── dashboard.py
    │   ├── voice.py
    │   ├── workout.py
    │   ├── reports.py
    │   ├── payments.py
    │   └── admin.py
    │
    ├── app/                           # Business logic + modules
    │   ├── server.py                  # Registers all modules, creates FastAPI app
    │   │
    │   ├── nutrition/                 # Module = self-contained folder
    │   │   ├── __init__.py
    │   │   ├── module.py              # NutritionModule(BaseModule)
    │   │   ├── schema.py              # NutritionEvent, NutritionMemory
    │   │   ├── repository.py          # NutritionRepository(BaseRepository)
    │   │   └── service.py             # NutritionService(BaseService)
    │   │
    │   ├── sleep/                     # Same pattern for all modules
    │   ├── training/
    │   ├── supplements/
    │   ├── caffeine/
    │   ├── alcohol/
    │   ├── competition/
    │   ├── recovery/
    │   ├── energy/
    │   ├── mental_state/
    │   ├── menstrual_cycle/
    │   ├── illness/
    │   ├── injury/
    │   ├── contextual/
    │   ├── body_composition/
    │   └── hunger_satiety/
    │
    ├── conversation/                  # Real-time conversation management
    │   ├── manager.py                 # ConversationManager — orchestrates a session
    │   ├── context.py                 # Builds pre-conversation context package
    │   ├── tools.py                   # 5 query tools (fetch_memory, query_events, etc.)
    │   └── prompts.py                 # System prompts, question generation prompts
    │
    ├── processors/                    # Post-conversation transcript processing
    │   ├── transcript.py              # TranscriptProcessor — extract events from transcript
    │   └── workout.py                 # WorkoutChunkProcessor — lightweight per-chunk processing
    │
    ├── pipeline/                      # Post-processing steps
    │   ├── context.py                 # PipelineContext (shared state between steps)
    │   ├── base_step.py               # BaseStep ABC
    │   ├── pattern_activation.py      # Check events against pattern collection
    │   ├── pattern_update.py          # Update active patterns
    │   ├── memory_update.py           # Update core + module memories
    │   └── runner.py                  # Runs steps in sequence
    │
    ├── workers/                       # SQS-triggered Lambda handlers
    │   ├── event_processor.py         # Processes events for ONE user (per-user serial)
    │   ├── nightly_worker.py          # Recalculates baselines for ONE user
    │   ├── pattern_worker.py          # Discovers patterns for ONE user
    │   └── report_worker.py           # Generates report for ONE user
    │
    └── jobs/                          # Cron Lambdas (enqueue work into SQS)
        ├── nightly_enqueuer.py        # Finds users → pushes user_ids to SQS
        ├── pattern_enqueuer.py
        └── report_enqueuer.py
```

---

## Entry Points

### `app/server.py` — Registers everything, creates the app

```python
from fastapi import FastAPI
from calorify.core.registry import registry

# Register all modules (order doesn't matter)
from calorify.app.nutrition import module as nutrition_mod
from calorify.app.sleep import module as sleep_mod
from calorify.app.training import module as training_mod
# ... all modules imported here

from calorify.api.router_factory import create_module_routers
from calorify.api import users, dashboard, workout, voice, reports, payments, admin

def create_app() -> FastAPI:
    app = FastAPI(title="CalorifyAI", version="2.0")

    # Auto-generated module CRUD routes
    for router in create_module_routers(registry):
        app.include_router(router, prefix="/v2")

    # Domain-specific routes
    app.include_router(users.router, prefix="/v2/users", tags=["Users"])
    app.include_router(dashboard.router, prefix="/v2/dashboard", tags=["Dashboard"])
    app.include_router(workout.router, prefix="/v2/workout", tags=["Workout"])
    app.include_router(voice.router, prefix="/v2/voice", tags=["Voice"])
    app.include_router(reports.router, prefix="/v2/reports", tags=["Reports"])
    app.include_router(payments.router, prefix="/v2/payments", tags=["Payments"])
    app.include_router(admin.router, prefix="/v2/admin", tags=["Admin"])

    return app

app = create_app()
```

### `handler.py` — Lambda wrapper (one line)

```python
from mangum import Mangum
from calorify.app.server import app

handler = Mangum(app, lifespan="off")
```

For local dev: `uvicorn calorify.app.server:app --reload`
For Lambda: `calorify.handler.handler`

---

## Core Abstractions

### BaseEvent — `core/base_event.py`

```python
class BaseEvent(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    module: ModuleName                                    # Enum, not raw string
    event_date: datetime
    timestamp: datetime = Field(default_factory=utcnow)   # When the event was logged
    logged_via: EventSource = EventSource.MANUAL           # Enum: voice_conversation | workout_mode | manual
    conversation_id: Optional[str] = None
    deleted: bool = False
    processed: bool = False          # Flipped to True after post-processing completes
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def to_mongo(self) -> dict       # str IDs → ObjectId, enums → .value strings
    @classmethod
    def from_mongo(cls, doc) -> Self  # ObjectId → str, strings → enums via validation
```

### BaseModuleMemory — `core/base_memory.py`

```python
class MemoryUpdatedBy(str, Enum):
    CONVERSATION = "conversation"
    NIGHTLY_JOB = "nightly_job"
    SYSTEM = "system"

class MemoryMetadata(BaseModel):
    created_at: datetime = Field(default_factory=utcnow)
    last_updated: datetime = Field(default_factory=utcnow)
    last_updated_by: MemoryUpdatedBy = MemoryUpdatedBy.SYSTEM

class BaseModuleMemory(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    module: ModuleName                                    # Enum, not raw string
    baselines: Dict[str, Any] = Field(default_factory=dict)
    templates: Dict[str, Any] = Field(default_factory=dict)
    memory_notes: str = ""
    metadata: MemoryMetadata = Field(default_factory=MemoryMetadata)
```

### BaseRepository — `core/base_repository.py`

```python
class BaseRepository:
    collection_name: str             # Set by subclass
    entity_class: Type[BaseEvent]    # Set by subclass

    def __init__(self, db):
        self.collection = db[self.collection_name]

    def create(self, entity) -> str
    def create_many(self, entities) -> List[str]
    def get_by_id(self, id) -> Optional[BaseEvent]
    def get_by_user(self, user_id, start_date, end_date, limit, skip) -> List[BaseEvent]
    def update(self, id, updates) -> bool
    def soft_delete(self, id) -> bool
    def count(self, query) -> int
    def mark_processed(self, event_ids: List[str]) -> int
```

### BaseService — `core/base_service.py`

```python
class BaseService:
    def __init__(self, repository: BaseRepository, queue: SQSClient):
        self.repo = repository
        self.queue = queue

    def create(self, event_data: dict, user_id: str, source: str = "manual") -> str:
        """Validate, save, enqueue for post-processing."""
        event = self.repo.entity_class(**event_data, user_id=user_id)
        errors = self.validate(event)
        if errors:
            raise ValidationError(errors)
        event_id = self.repo.create(event)

        # Enqueue for post-processing
        self.queue.push_event(
            user_id=user_id,
            payload={"event_ids": [event_id], "module": event.module, "source": source}
        )
        return event_id

    def create_batch(self, events_data: List[dict], user_id: str, source: str) -> List[str]:
        """Save multiple events, enqueue as ONE message (atomic post-processing)."""
        event_ids = []
        for data in events_data:
            event = self.repo.entity_class(**data, user_id=user_id)
            errors = self.validate(event)
            if errors:
                raise ValidationError(errors)
            event_ids.append(self.repo.create(event))

        # ONE message for all events — processed together
        self.queue.push_event(
            user_id=user_id,
            payload={"event_ids": event_ids, "source": source}
        )
        return event_ids

    def validate(self, event) -> List[str]:
        """Override in module service for custom validation."""
        return []

    def get(self, event_id) -> Optional[BaseEvent]: ...
    def list(self, user_id, start_date, end_date, limit, skip) -> List[BaseEvent]: ...
    def update(self, event_id, updates) -> bool: ...
    def delete(self, event_id) -> bool: ...
```

### BaseModule — `core/base_module.py`

```python
class BaseModule(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...              # "sleep"

    @property
    @abstractmethod
    def display_name(self) -> str: ...      # "Sleep"

    @property
    @abstractmethod
    def event_schema(self) -> Type[BaseEvent]: ...

    @property
    def memory_schema(self) -> Optional[Type[BaseModuleMemory]]:
        return None

    @abstractmethod
    def create_repository(self, db) -> BaseRepository: ...

    @abstractmethod
    def create_service(self, repo, queue) -> BaseService: ...

    @property
    def schema_hints(self) -> dict:
        """JSON Schema for AI pipeline to use for extraction."""
        return self.event_schema.model_json_schema()

    @property
    def has_memory(self) -> bool:
        return self.memory_schema is not None

    def get_default_memory(self, user_id) -> Optional[dict]:
        if self.memory_schema:
            return self.memory_schema(user_id=user_id, module=self.name).model_dump()
        return None
```

### ModuleRegistry — `core/registry.py`

```python
class ModuleRegistry:
    _modules: Dict[str, BaseModule] = {}

    def register(self, module: BaseModule): ...
    def get(self, name) -> BaseModule: ...
    def get_all(self) -> List[BaseModule]: ...
    def get_with_memory(self) -> List[BaseModule]: ...
    def get_all_schema_hints(self) -> Dict[str, dict]:
        """All event schemas for the AI pipeline to consume."""
        return {m.name: m.schema_hints for m in self._modules.values()}

registry = ModuleRegistry()
```

---

## Per-User Serialization (Concurrency Safety)

### The Problem

A conversation produces nutrition + sleep + energy events. If processed in parallel:
- Both nutrition and sleep events might trigger the same pattern
- Both try to update the same memory document
- Race condition → duplicate pattern activation or lost memory updates

### The Solution: SQS FIFO + MessageGroupId

```
SQS FIFO Queue: calorify-events.fifo

MessageGroupId = user_id

This guarantees:
  ✅ All messages for user "abc" process ONE AT A TIME, IN ORDER
  ✅ Messages for user "xyz" process IN PARALLEL with "abc"
  ✅ No two workers ever touch the same user simultaneously
```

### How It Works

```
CASE 1: Conversation ends (multiple events)
─────────────────────────────────────────────
Conversation AI → extracts [NutritionEvent, SleepEvent, EnergyEvent]
    → Saved to DB (3 events, processed=false)
    → ONE SQS message:
        MessageGroupId: "user_abc"
        Body: {
            "user_id": "user_abc",
            "event_ids": ["evt_1", "evt_2", "evt_3"],
            "source": "conversation",
            "conversation_id": "conv_123"
        }
    → Worker picks up message
    → Processes ALL 3 events together:
        1. Pattern activation (checks all 3 events at once)
        2. Pattern update
        3. Memory update (one pass, not 3 separate)
        4. Mark all 3 as processed=true
        5. Send notification


CASE 2: Manual log (single event)
──────────────────────────────────
User fills form → POST /v2/modules/nutrition/events
    → Saved to DB (1 event, processed=false)
    → ONE SQS message:
        MessageGroupId: "user_abc"
        Body: { "user_id": "user_abc", "event_ids": ["evt_4"], "source": "manual" }
    → If user_abc already has a message in-flight → SQS HOLDS this one
    → Processes after previous message completes


CASE 3: Two different users
───────────────────────────
User "abc" logs meal    → MessageGroupId: "user_abc" → Worker A picks up
User "xyz" ends call    → MessageGroupId: "user_xyz" → Worker B picks up
    → Process in parallel (different users, no conflict)


CASE 4: Workout ends + manual log at same time
───────────────────────────────────────────────
Workout produces 5 events  → SQS message 1 (GroupId: "user_abc")
User also logs a meal      → SQS message 2 (GroupId: "user_abc")
    → Message 1 processes first (all 5 workout events)
    → Message 2 processes AFTER message 1 completes
    → Patterns and memory are consistent
```

### `core/queue.py` — SQS FIFO Client

```python
class SQSClient:
    def __init__(self):
        self.sqs = boto3.client("sqs")
        self.event_queue_url = os.getenv("EVENT_QUEUE_URL")  # FIFO queue

    def push_event(self, user_id: str, payload: dict):
        """Push event processing message. MessageGroupId = user_id for serialization."""
        self.sqs.send_message(
            QueueUrl=self.event_queue_url,
            MessageGroupId=user_id,
            MessageDeduplicationId=str(uuid4()),  # Or hash of event_ids
            MessageBody=json.dumps(payload)
        )

    def push_job(self, queue_url: str, payload: dict):
        """Push background job (nightly, patterns, reports)."""
        self.sqs.send_message(
            QueueUrl=queue_url,
            MessageGroupId=payload["user_id"],  # Also serialized per-user
            MessageDeduplicationId=str(uuid4()),
            MessageBody=json.dumps(payload)
        )
```

### `workers/event_processor.py` — Processes One Message

```python
def handler(event, context):
    """SQS-triggered. Processes events for ONE user, ONE batch."""
    for record in event["Records"]:
        message = json.loads(record["body"])
        user_id = message["user_id"]
        event_ids = message["event_ids"]
        source = message["source"]

        # 1. Load all events from DB
        events = load_events(event_ids)

        # 2. Run post-processing pipeline
        pipeline = PostProcessingPipeline()
        pipeline.run(
            user_id=user_id,
            events=events,
            source=source
        )

        # 3. Mark all events as processed
        mark_processed(event_ids)

        # 4. Send notification if needed
        if source in ("conversation", "workout"):
            send_notification(user_id, source, event_ids)
```

### Failure Handling

```
Event saved to DB (processed=false)
    │
    ├── SQS push succeeds → worker processes → marks processed=true
    │
    └── SQS push fails (rare)
            → Event stays in DB with processed=false
            → Sweeper job (runs hourly):
                  finds events where processed=false AND created_at > 10 min ago
                  re-enqueues them to SQS
```

---

## AI Pipeline Separation

The AI/conversation pipeline is a **separate concern**. It lives in its own space and interacts with modules only through:

1. **Reading schema hints** — `registry.get_all_schema_hints()` returns JSON schemas so the AI knows what fields to extract
2. **Calling module services** — after extraction, AI calls `service.create_batch(events, user_id, source="conversation")` to save events

```
┌──────────────────────────────────────────────────────┐
│ AI / Conversation Pipeline (separate concern)         │
│                                                       │
│ Handles: transcript → understanding → event extraction│
│ Lives: TBD (could be in calorify/ai/ or separate)    │
│                                                       │
│ Reads: registry.get_all_schema_hints()               │
│        → knows SleepEvent has {duration_hours, sleep_quality, disruptions, ...}│
│        → knows NutritionEvent has {foods, meal_type, meal_context, ...}       │
│                                                       │
│ Outputs: structured event dicts matching schemas      │
└──────────────────────────┬───────────────────────────┘
                           │
                           │ calls service.create_batch(events)
                           ▼
┌──────────────────────────────────────────────────────┐
│ Module Layer                                          │
│                                                       │
│ Validates → Saves to DB → Pushes to SQS             │
│ (knows nothing about AI, transcripts, or voice)       │
└──────────────────────────────────────────────────────┘
```

---

## Conversation Pipeline — `calorify/conversation/`

Manages real-time text-based conversations. Receives text input, produces text output. Knows nothing about voice/STT/TTS — that's the app's responsibility.

### `calorify/conversation/manager.py` — ConversationManager

Orchestrates a single conversation session. Stateful per-session.

```python
class ConversationManager:
    """Manages one conversation session from start to finish."""

    def __init__(self, user_id: str, mode: str, db, registry: ModuleRegistry):
        self.user_id = user_id
        self.mode = mode              # "standard" | "workout"
        self.db = db
        self.registry = registry
        self.context = None           # Built in start()
        self.transcript = []          # Accumulated turns
        self.conversation_id = None

    async def start(self) -> dict:
        """Pre-conversation: build context, generate questions, return opener."""
        self.conversation_id = str(uuid4())
        self.context = await ConversationContext.build(
            user_id=self.user_id,
            mode=self.mode,
            db=self.db,
            registry=self.registry
        )
        return {
            "conversation_id": self.conversation_id,
            "opener": self.context.opener,
            "questions": self.context.questions
        }

    async def handle_message(self, user_text: str) -> str:
        """Process one user message, return AI response text."""
        self.transcript.append({"role": "user", "text": user_text})

        # LLM call with conversation context + tools
        response = await self._call_llm(user_text)

        self.transcript.append({"role": "assistant", "text": response})
        return response

    async def end(self) -> dict:
        """End conversation, return full transcript for processing."""
        return {
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "transcript": self.transcript,
            "mode": self.mode
        }

    async def _call_llm(self, user_text: str) -> str:
        """LLM call with system prompt + context + query tools."""
        # Tools available to the LLM during conversation:
        tools = ConversationTools(self.user_id, self.db, self.registry)

        # LLM receives: system prompt, context summary, conversation history,
        # new user message, and tool definitions
        # If LLM calls a tool → execute it → feed result back → get final response
        ...
```

### `calorify/conversation/context.py` — Pre-Conversation Context Builder

Implements the pre-conversation flow (05_FLOW_PRE_CONVERSATION.md): fetches events, memories, patterns, generates personalized questions via LLM.

```python
class ConversationContext:
    """Built once at conversation start. Read-only during conversation."""

    user_profile: dict          # Name, gender, goals
    recent_events: dict         # Last 3 days of events per module
    module_memories: dict       # All module memory summaries
    active_patterns: list       # Currently active patterns
    questions: list             # LLM-generated personalized questions
    opener: str                 # Opening message for the AI

    @classmethod
    async def build(cls, user_id, mode, db, registry) -> "ConversationContext":
        """
        Steps (from 05_FLOW_PRE_CONVERSATION.md):
        1. Check onboarding status
        2. Fetch last 3 days of events across all modules
        3. Fetch all module memories
        4. Fetch active patterns
        5. Calculate on-the-fly pattern insights
        6. LLM generates personalized questions
        7. Package everything into context
        """
        ...
```

### `calorify/conversation/tools.py` — 5 Query Tools for During-Conversation

Implements the user query handler (12_FLOW_USER_QUERY_HANDLER.md). These are LLM-callable tools for answering user questions about their data.

```python
class ConversationTools:
    """Tools the conversation LLM can call to answer user questions."""

    def __init__(self, user_id: str, db, registry: ModuleRegistry):
        self.user_id = user_id
        self.db = db
        self.registry = registry

    async def fetch_memory(self, section: str, module: str = None, fields: list = None) -> dict:
        """Retrieve module memory, preferences, goals, or recent mentions."""
        ...

    async def query_recent_events(self, module: str, days: int = 7, limit: int = 20) -> list:
        """Fetch recent events for a specific module."""
        ...

    async def calculate_average(self, module: str, field: str, days: int = 14) -> dict:
        """Calculate average of a numeric field over a time period."""
        ...

    async def compare_periods(self, module: str, field: str,
                               period1_days: tuple, period2_days: tuple) -> dict:
        """Compare a metric between two time periods."""
        ...

    async def find_correlation(self, module1: str, field1: str,
                                module2: str, field2: str, days: int = 30) -> dict:
        """Find correlation between two fields across modules."""
        ...

    def get_tool_definitions(self) -> list:
        """Returns tool definitions in LLM function-calling format."""
        return [
            {"name": "fetch_memory", "description": "...", "parameters": {...}},
            {"name": "query_recent_events", ...},
            {"name": "calculate_average", ...},
            {"name": "compare_periods", ...},
            {"name": "find_correlation", ...},
        ]
```

### `calorify/conversation/prompts.py` — System Prompts

```python
# System prompts for the conversation LLM
STANDARD_SYSTEM_PROMPT = """..."""       # For standard check-in conversations
ONBOARDING_SYSTEM_PROMPT = """..."""     # For first-time onboarding
QUESTION_GENERATION_PROMPT = """..."""   # For pre-conversation question generation
```

### How It Connects

```
App (voice/text)
    │
    │  POST /v2/voice/start  { user_id, mode }
    ▼
api/voice.py
    │  creates ConversationManager
    │  calls manager.start()
    │  returns { conversation_id, opener, questions }
    │
    │  POST /v2/voice/message  { conversation_id, text }
    ▼
api/voice.py
    │  calls manager.handle_message(text)
    │  returns { response_text }
    │
    │  POST /v2/voice/end  { conversation_id }
    ▼
api/voice.py
    │  calls manager.end()
    │  passes transcript to TranscriptProcessor
    ▼
calorify/processors/transcript.py
    │  extracts events → saves via module services → SQS
```

---

## Transcript Processors — `calorify/processors/`

Post-conversation processing. Takes a finished transcript and extracts structured events from it.

### `calorify/processors/transcript.py` — TranscriptProcessor

Implements Flow 1 (06_FLOW_POST_CONVERSATION_1_EVENT_STORAGE.md): LLM extracts events from transcript, validates against schemas, saves via module services.

```python
class TranscriptProcessor:
    """Processes a completed conversation transcript into structured events."""

    def __init__(self, db, registry: ModuleRegistry, queue: SQSClient):
        self.db = db
        self.registry = registry
        self.queue = queue

    async def process(self, transcript: list, user_id: str,
                      conversation_id: str, source: str = "conversation") -> dict:
        """
        Full transcript → structured events → saved to DB → enqueued for post-processing.

        Steps (from 06_FLOW_POST_CONVERSATION_1_EVENT_STORAGE.md):
        1. Initial assessment — is there anything to extract?
        2. Module identification (LLM) — which modules have data?
        3. Per-module event extraction (LLM) — extract structured events
        4. Schema validation — validate against module event schemas
        5. Save events via module services (processed=false)
        6. Enqueue ONE SQS message with all event_ids (per-user serialization)
        """

        # Step 1: Quick check
        if not transcript:
            return {"events_extracted": 0}

        # Step 2: Ask LLM which modules are present
        schema_hints = self.registry.get_all_schema_hints()
        modules_detected = await self._identify_modules(transcript, schema_hints)

        # Step 3: Extract events per module
        all_events = []
        for module_name in modules_detected:
            module = self.registry.get(module_name)
            events = await self._extract_events(transcript, module)
            all_events.extend(events)

        # Step 4-5: Validate and save via module services
        event_ids = []
        for event_data in all_events:
            module = self.registry.get(event_data["module"])
            service = module.create_service(
                module.create_repository(self.db), self.queue
            )
            # Save but DON'T enqueue individually — we batch below
            event_id = service.repo.create(
                module.event_schema(**event_data, user_id=user_id,
                                     conversation_id=conversation_id)
            )
            event_ids.append(event_id)

        # Step 6: ONE SQS message for all events (atomic post-processing)
        if event_ids:
            self.queue.push_event(
                user_id=user_id,
                payload={
                    "user_id": user_id,
                    "event_ids": event_ids,
                    "source": source,
                    "conversation_id": conversation_id
                }
            )

        return {"events_extracted": len(event_ids), "event_ids": event_ids}

    async def _identify_modules(self, transcript, schema_hints) -> list:
        """LLM identifies which modules have loggable data in the transcript."""
        ...

    async def _extract_events(self, transcript, module) -> list:
        """LLM extracts structured events for one module."""
        ...
```

### `calorify/processors/workout.py` — WorkoutChunkProcessor

Handles individual speech chunks during active workout sessions. Lightweight LLM processing — classify chunk, update session, return brief response.

```python
class WorkoutChunkProcessor:
    """Processes individual speech chunks during an active workout."""

    def __init__(self, db, llm_provider):
        self.db = db
        self.llm = llm_provider

    async def process_chunk(self, session_id: str, chunk_text: str,
                            chunk_number: int) -> dict:
        """
        Process one speech chunk during workout.

        Steps (from 13_FLOW_WORKOUT_BACKEND.md):
        1. Load workout session from DB
        2. Classify chunk (6 types: exercise_log, set_log, rest_period,
           question, timer_command, general_chat)
        3. Update session transcript + live workout data
        4. Generate brief AI response (if needed)
        5. Save updated session
        6. Return response to app
        """
        session = await self._load_session(session_id)

        # Lightweight LLM call — classify + respond
        result = await self.llm.complete(
            system=WORKOUT_CHUNK_PROMPT,
            messages=[{
                "role": "user",
                "content": chunk_text
            }],
            context={
                "workout_type": session["workout_type"],
                "exercises_so_far": session["live_data"]["exercises"],
                "chunk_number": chunk_number
            }
        )

        # Update session
        session["transcript"].append({
            "chunk_number": chunk_number,
            "text": chunk_text,
            "classification": result["classification"],
            "timestamp": utcnow()
        })

        if result.get("exercise_data"):
            self._update_live_data(session, result["exercise_data"])

        await self._save_session(session)

        return {
            "response_text": result.get("response", ""),
            "classification": result["classification"],
            "should_speak": result.get("should_speak", False)
        }

    async def end_session(self, session_id: str) -> dict:
        """
        End workout session. Returns full transcript for TranscriptProcessor.
        The accumulated transcript is then processed by TranscriptProcessor
        just like a regular conversation transcript.
        """
        session = await self._load_session(session_id)
        # Convert workout transcript to standard format
        full_transcript = self._compile_transcript(session)
        return {
            "transcript": full_transcript,
            "workout_summary": session["live_data"],
            "session_id": session_id
        }
```

### How Processors Connect to the Rest

```
STANDARD CONVERSATION:
    ConversationManager.end()
        → TranscriptProcessor.process(transcript)
            → LLM extracts events
            → Saves via module services (processed=false)
            → ONE SQS message with all event_ids
                → event_processor worker picks up
                    → pipeline/runner.py runs 3 steps
                    → marks processed=true

WORKOUT SESSION:
    WorkoutChunkProcessor.process_chunk()  (20-50+ times)
        → Each chunk: classify, update session, brief response
    WorkoutChunkProcessor.end_session()
        → Compiles full transcript
        → TranscriptProcessor.process(transcript, source="workout")
            → Same flow as standard conversation from here
```

---

## Concrete Module Example: Sleep

### `app/sleep/schema.py`

```python
# Enums for type-safe string constants
class Restfulness(str, Enum):
    VERY_RESTLESS = "very_restless"
    RESTLESS = "restless"
    MODERATE = "moderate"
    RESTFUL = "restful"
    VERY_RESTFUL = "very_restful"

class DisruptionType(str, Enum):
    BATHROOM = "bathroom"
    NOISE = "noise"
    TEMPERATURE = "temperature"
    PAIN = "pain"
    STRESS_ANXIETY = "stress_anxiety"
    PARTNER = "partner"
    CHILDREN = "children"
    PETS = "pets"
    OTHER = "other"

# Structured sub-models
class SleepDisruption(BaseModel):
    type: DisruptionType
    time: Optional[str] = None
    duration_minutes: Optional[int] = None
    notes: Optional[str] = None

class SleepEnvironment(BaseModel):
    room_temperature: Optional[RoomTemperature] = None
    darkness: Optional[Darkness] = None
    noise_level: Optional[NoiseLevel] = None
    bed_comfort: Optional[BedComfort] = None
    screen_before_bed: Optional[bool] = None
    screen_minutes_before_bed: Optional[int] = None

# Event (all module-specific fields optional — AI extracts what it can)
class SleepEvent(BaseEvent):
    module: ModuleName = ModuleName.SLEEP
    bedtime: Optional[str] = None
    wake_time: Optional[str] = None
    duration_hours: Optional[float] = None
    sleep_quality: Optional[int] = Field(default=None, ge=1, le=10)  # 1-10 scale
    time_to_fall_asleep_minutes: Optional[int] = None
    restfulness: Optional[Restfulness] = None
    deep_sleep_quality: Optional[DeepSleepQuality] = None
    disruptions: Optional[list[SleepDisruption]] = None  # Structured, not plain strings
    total_disruptions: Optional[int] = None
    nap: Optional[bool] = None
    environment: Optional[SleepEnvironment] = None
    notes: Optional[str] = None

# Memory baselines + templates (typed, not generic dicts)
class SleepBaselines(BaseModel):
    bedtime_usual: Optional[str] = None
    duration_usual: Optional[float] = None

class SleepTemplates(BaseModel):
    usual_bedtime_routine: Optional[list[str]] = None

class SleepMemory(BaseModuleMemory):
    module: ModuleName = ModuleName.SLEEP
    baselines: SleepBaselines = Field(default_factory=SleepBaselines)
    templates: SleepTemplates = Field(default_factory=SleepTemplates)
```

### `app/sleep/repository.py`

```python
class SleepRepository(BaseRepository):
    collection_name = "SleepEvent"     # PascalCase — matches architecture docs
    entity_class = SleepEvent
```

### `app/sleep/service.py`

```python
class SleepService(BaseService):
    pass  # No custom logic. All CRUD inherited.
```

### `app/sleep/module.py`

```python
class SleepModule(BaseModule):
    name = "sleep"
    display_name = "Sleep"
    event_schema = SleepEvent
    memory_schema = SleepMemory

    def create_repository(self, db):
        return SleepRepository(db)

    def create_service(self, repo, queue):
        return SleepService(repo, queue)
```

### `app/sleep/__init__.py`

```python
from calorify.core.registry import registry
from calorify.app.sleep.module import SleepModule
registry.register(SleepModule())
```

---

## Router Factory — Auto-Generated CRUD

### `api/router_factory.py`

```python
def create_module_routers(registry: ModuleRegistry) -> List[APIRouter]:
    routers = []
    for module in registry.get_all():
        router = APIRouter(
            prefix=f"/modules/{module.name}",
            tags=[module.display_name]
        )

        service = module.create_service(
            module.create_repository(get_db()),
            get_queue()
        )

        @router.post("/events")
        async def create_event(data: module.event_schema, user=Depends(get_current_user)):
            event_id = service.create(data.model_dump(), user["user_id"])
            return {"event_id": event_id}

        @router.get("/events")
        async def list_events(user=Depends(get_current_user), ...):
            return service.list(user["user_id"], ...)

        @router.get("/events/{event_id}")
        async def get_event(event_id: str, user=Depends(get_current_user)):
            ...

        @router.put("/events/{event_id}")
        async def update_event(event_id: str, updates: dict, user=Depends(get_current_user)):
            ...

        @router.delete("/events/{event_id}")
        async def delete_event(event_id: str, user=Depends(get_current_user)):
            ...

        routers.append(router)
    return routers
```

No module-level `routes.py` needed for standard CRUD. Only create `routes.py` in a module if it has custom endpoints beyond CRUD (e.g., nutrition might have `/meals/photo`).

---

## Post-Processing Pipeline

### `pipeline/runner.py`

```python
class PostProcessingPipeline:
    steps = [
        PatternActivationStep(),
        PatternUpdateStep(),
        MemoryUpdateStep(),
    ]

    def run(self, user_id: str, events: List[BaseEvent], source: str):
        context = PipelineContext(user_id=user_id, events=events, source=source)
        for step in self.steps:
            try:
                step.execute(context)
            except Exception as e:
                logger.error(f"Step {step.name} failed for user {user_id}: {e}")
                # Continue to next step — graceful degradation
```

Note: no "event extraction" step here. That's the AI pipeline's job. By the time we reach post-processing, events are already saved in DB.

---

## Serverless.yaml

```yaml
functions:
  # === Single API Lambda ===
  api:
    image: { command: ["calorify.handler.handler"] }
    events:
      - http: { path: /{proxy+}, method: ANY, cors: true }

  # === SQS Workers ===
  eventProcessor:
    image: { command: ["calorify.workers.event_processor.handler"] }
    events:
      - sqs: { arn: !GetAtt EventQueue.Arn, batchSize: 1 }
    timeout: 300

  nightlyWorker:
    image: { command: ["calorify.workers.nightly_worker.handler"] }
    events:
      - sqs: { arn: !GetAtt NightlyQueue.Arn, batchSize: 1 }
    timeout: 300

  patternWorker:
    image: { command: ["calorify.workers.pattern_worker.handler"] }
    events:
      - sqs: { arn: !GetAtt PatternQueue.Arn, batchSize: 1 }
    timeout: 300

  reportWorker:
    image: { command: ["calorify.workers.report_worker.handler"] }
    events:
      - sqs: { arn: !GetAtt ReportQueue.Arn, batchSize: 1 }
    timeout: 300

  # === Cron Enqueue Jobs ===
  nightlyEnqueuer:
    image: { command: ["calorify.jobs.nightly_enqueuer.handler"] }
    events: [{ schedule: cron(0 20 * * ? *) }]

  patternEnqueuer:
    image: { command: ["calorify.jobs.pattern_enqueuer.handler"] }
    events: [{ schedule: cron(0 22 * * ? *) }]

  reportEnqueuer:
    image: { command: ["calorify.jobs.report_enqueuer.handler"] }
    events: [{ schedule: cron(0 18 ? * SUN *) }]

resources:
  Resources:
    EventQueue:
      Type: AWS::SQS::Queue
      Properties:
        QueueName: calorify-events-${self:provider.stage}.fifo
        FifoQueue: true
        ContentBasedDeduplication: false
    NightlyQueue:
      Type: AWS::SQS::Queue
      Properties:
        QueueName: calorify-nightly-${self:provider.stage}.fifo
        FifoQueue: true
    PatternQueue:
      Type: AWS::SQS::Queue
      Properties:
        QueueName: calorify-patterns-${self:provider.stage}.fifo
        FifoQueue: true
    ReportQueue:
      Type: AWS::SQS::Queue
      Properties:
        QueueName: calorify-reports-${self:provider.stage}.fifo
        FifoQueue: true
```

---

## Portability

```
LAMBDA → SERVER migration:

handler.py:     Mangum(app)          → DELETE (not needed)
app/server.py:  create_app()         → uvicorn calorify.app.server:app
workers/:       SQS Lambda handlers  → Celery workers consuming from Redis/RabbitMQ
jobs/:          Cron Lambdas         → Celery Beat scheduler
core/queue.py:  SQS client           → Redis/RabbitMQ client

UNCHANGED:
  app/           (all business logic, modules, services, repositories)
  api/           (FastAPI routes)
  conversation/  (conversation management, context, tools)
  processors/    (transcript processing, workout chunks)
  pipeline/      (post-processing steps)
  core/          (database, auth, notifications, llm)
```

---

## Adding Module #17 (Hydration)

Create folder `app/hydration/` with 5 small files:

```
app/hydration/
    __init__.py       → registry.register(HydrationModule())
    schema.py         → HydrationEvent(BaseEvent), HydrationMemory(BaseModuleMemory)
    repository.py     → class HydrationRepository(BaseRepository): collection_name = "HydrationEvent"
    service.py        → class HydrationService(BaseService): pass
    module.py         → class HydrationModule(BaseModule): wires schema + repo + service
```

Then add one import line in `app/server.py`:
```python
from calorify.app.hydration import module as hydration_mod
```

Done. CRUD endpoints auto-created. Post-processing includes it. Nightly recalculation covers it.

### MongoDB Collection Names (PascalCase)

All 17 collections follow PascalCase naming from the architecture docs:

| Module | Collection(s) |
|--------|--------------|
| Nutrition | `CalorieEvent` |
| Sleep | `SleepEvent` |
| Training | `TrainingEvent` |
| Supplements | `SupplementEvent` |
| Caffeine | `CaffeineEvent` |
| Alcohol | `AlcoholEvent` |
| Competition | `CompetitionEvent` |
| Recovery | `RecoveryCheckin`, `RecoveryAction` (2 collections) |
| Energy | `EnergyEvent` |
| Mental State | `MentalStateEvent` |
| Menstrual Cycle | `MenstrualCycleEvent` |
| Illness | `IllnessEvent` |
| Injury | `InjuryEvent` |
| Contextual | `ContextualEvent` |
| Body Composition | `BodyCompositionEvent` |
| Hunger/Satiety | `HungerSatietyEvent` |
