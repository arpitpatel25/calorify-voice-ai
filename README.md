# Calorify Voice AI: a real-time, always-on voice agent

The backend behind **Calorify**, a voice-first health and fitness tracker. You talk to it the way you'd talk to a coach. *"Had two eggs and toast."* *"Starting bench, 60 kilos."* *"Uh… let me think… I slept around six hours."* It turns that into structured data, answers back in under a second, and remembers across sessions.

The hard part wasn't the AI model. It was the **real-time loop around it**: turn detection on an always-on mic, latency, interruptions, other people's voices, and noisy audio. This repo is that loop.

> This is a cleaned public copy of a private repository, shared so the code can be reviewed. The commit history was reset and credentials and infrastructure details were removed. Calorify v1 (photo-based calorie tracking) launched publicly. This voice system was its v2: built, deployed to dev and tested on real devices, but it never reached a public launch. Happy to walk through the full private codebase live.

---

## At a glance

| | |
|---|---|
| **Transport** | Full-duplex streaming over WebSocket, 16 kHz PCM16 in and out |
| **STT** | ElevenLabs Scribe v2 (realtime + batch), with Deepgram and Cartesia adapters behind one interface |
| **Turn detection** | Built in-house: local Silero VAD, then a 4-state LLM classifier on Groq (`llama-3.3-70b`) |
| **Latency trick** | Speculative execution: start the reply at 200 ms of silence and throw it away if the user keeps talking |
| **LLM** | OpenAI for conversation, Cerebras (`gpt-oss-120b`) for the fast workout-mode classifier and responder, with tool calling |
| **TTS** | Cartesia over WebSocket, ~90 ms time to first byte |
| **Barge-in** | Playback position estimated from bytes sent, plus client-side interrupt signals |
| **Speaker gate** | ECAPA speaker verification, so only the enrolled user's voice drives the agent |
| **Architecture** | Event bus: about 12 independent components talking through typed events |

---

## Architecture

```
  Phone mic (Flutter / iOS)
        │  PCM16 16 kHz over WebSocket
        ▼
  ┌──────────────────────────────────────────────────────────────┐
  │  ws_server.py (session per connection, auth, mode routing)   │
  └──────────────────────────────────────────────────────────────┘
        │ AudioReceivedEvent
        ▼
  BatchSTTAdapter ── Local Silero VAD (32 ms windows, ~1 ms per chunk on CPU)
        │            2 s pre-roll buffer, silence monitor
        │            Speaker gate: VAD-trim, peak-normalise, ECAPA embedding vs enrolled user
        │            Per-session keyterm biasing for STT
        │
        ├── STTPartialEvent ───────────────┐
        ├── SilenceDetectedEvent (200 ms) ─┤──►  Speculation (pre-computes turn + reply)
        │                                  │
        ▼ STTCommitEvent(text, voice_score)│
  TurnDetector (Groq) ◄────────────────────┘
        │  DONE / MID_SENTENCE / THINKING / HIGH_CONFIDENCE_THINKING
        ▼ TurnCompleteEvent
  ┌───────────────┬──────────────────────────────┐
  │ Standard mode │ Workout mode (ambient mic)   │
  │ LLMHandler    │ TurnClassifier → silent log  │
  │ + tools       │   or Responder + StateUpdater│
  └───────────────┴──────────────────────────────┘
        │ LLMCompleteEvent
        ▼
  TTSAdapter (Cartesia WS) ──► audio chunks ──► phone
        ▲
  BargeIn: user speech during estimated playback means stop TTS and flush
```

Every box is a component in [`calorify/voice/pipeline/components/`](calorify/voice/pipeline/components). Components never call each other directly. They publish and subscribe to typed events on an [`EventBus`](calorify/voice/pipeline/core/event_bus.py) (33 event types in [`events.py`](calorify/voice/pipeline/core/events.py)). That made it possible to swap STT providers, add speculation and add the speaker gate without rewriting the pipeline. [`pipeline.py`](calorify/voice/pipeline/pipeline.py) wires it together.

---

## 1. Turn detection: why off-the-shelf didn't work, and what we built

**The problem.** Calorify's mic is always on, especially in workout mode where your phone is on a bench and you're mid-set. Every provider we tried gave us silence-based endpointing (VAD plus a silence timeout):

- ElevenLabs' built-in turn detection and VAD commit
- the built-in endpointing of the other major STT and realtime providers

None of it worked for our use case:

- **Silence isn't the end of a turn.** People logging food or workouts pause mid-thought: *"I had rice and… uh… dal."* A short timeout cuts them off. A long one makes every reply feel slow.
- **Provider VADs fire on ambient noise.** Gym music, clanking plates and other people talking all set off `speech_start`, which led to false transcriptions and the agent replying to nothing.
- **One threshold can't serve both "yes" and "let me think about what I ate yesterday."**

**What we built** ([`turn_detector.py`](calorify/voice/pipeline/components/turn_detector.py)):

1. **A local Silero VAD as the gatekeeper** ([`local_vad.py`](calorify/voice/pipeline/utils/local_vad.py)). It decides what counts as speech, instead of trusting the provider's VAD.
2. **Semantic turn classification.** Each committed transcript goes to a fast LLM on Groq, under a tight timeout, with a tuned grammar prompt, and comes back as one of four states. Each state has its own wait:

   | State | Example | Wait before replying |
   |---|---|---|
   | `DONE` | "chicken sandwich", "no", "I slept 7 hours" | **0 s**, reply now |
   | `MID_SENTENCE` | "I had rice and", "I was eating" | 2 s |
   | `THINKING` | "uh", "hmm", "so" | 4 s |
   | `HIGH_CONFIDENCE_THINKING` | "let me think", "hold on" | 12 s |

3. **Buffering incomplete turns.** Unfinished fragments are buffered and joined with the next commit, so *"I had rice and"* + *"dal"* gets classified as one utterance. If the user goes quiet past the state's timeout, the buffer is sent anyway, so nothing gets stuck.
4. **Tuned for the domain.** The prompt encodes rules learned from real sessions: a bare noun phrase ("chicken sandwich") counts as complete, a trailing preposition or article doesn't, and a thinking phrase *followed by content* is judged on the content ("let me think… I had rice" is `DONE`).

## 2. Speculative execution: replying before the user has finished

Semantic turn detection adds a model call, so it costs latency. To win that back, [`speculation.py`](calorify/voice/pipeline/components/speculation.py) **speculates**:

```
user speaking ────────────┐ 200 ms silence
                          ├─► fire in parallel: turn classification + full LLM reply
STT final commit arrives ─┤
                          ├─ transcript matches and DONE with confidence ≥ 0.7 → use cached reply (hit)
                          └─ user started speaking again → discard (miss, nothing was spoken)
```

- A small state machine (`IDLE → RUNNING → READY → DISCARDED`) keeps exactly one speculation in flight.
- A hit is only accepted if the speculated transcript **matches the final STT commit** after normalisation. A wrong guess never gets spoken.
- On a hit, conversation history is updated as if the turn ran normally, and the turn detector is told to skip its own pass.
- `latency_saved_ms` is logged on every hit. The design target was **~300–600 ms saved per turn (~400 ms typical)**.

## 3. Barge-in

TTS produces audio faster than real time: Cartesia can produce 8 s of audio in 3 s. So "TTS finished" says nothing about whether the user is still *hearing* it. [`barge_in.py`](calorify/voice/pipeline/components/barge_in.py) works out playback position from the PCM bytes actually sent (32,000 bytes = 1 s). Speech during that window is a real interruption: TTS is cancelled and the buffered audio flushed. The client also reports `user_interrupted` with `audio_played_ms`, so the LLM history keeps only what the user really heard.

## 4. Whose voice is it? The speaker gate

An always-on mic in a gym hears everyone. [`speaker_id/`](calorify/voice/speaker_id) enrolls the user's voice and scores every utterance with ECAPA embeddings, using VAD-trimming, peak normalisation and top-K matching. The gate is a **soft reject**: every utterance carries a `voice_score` downstream, and anything below 0.3 is logged as context but never answered. Other people can't hijack the agent, and nothing important is thrown away.

## 5. Accuracy: biasing STT toward what this user actually says

Generic STT mishears domain words ("French press" for "bench press"). [`keyterms.py`](calorify/voice/pipeline/core/keyterms.py) builds a **per-session** keyterm bias list: the exercises in today's routine, the user's 10 most frequent exercises from the last 30 days, and food terms in nutrition mode. A global word list caused false positives, like "front squat" being recognised mid push-ups. The per-session list fixed that.

---

## What we learned

- **Turn detection is the product.** Users forgive a mediocre answer. They don't forgive being cut off, or waiting two seconds after every "yes."
- **Off-the-shelf endpointing is built for call-centre audio, not always-on.** Once the mic is ambient, the provider's VAD stops being enough. You need your own VAD and your own definition of a turn.
- **Bluetooth earbuds were the biggest accuracy bottleneck.** Earbud mics fall back to the Bluetooth hands-free (HFP) profile, which carries compressed 16 kHz mono audio. Some combinations break the OS's echo cancellation completely. On iOS, voice-processing I/O plus HFP crashed the audio engine, and `.voiceChat` mode's automatic gain control dropped mic level by ~50×. We ended up splitting capture by route on the client: the voice-processing audio unit for the phone mic, a plain input tap for headphones. But some of the accuracy loss over Bluetooth is physical, and no backend change recovers it. Plan for it, don't fight it.
- **Speculate, then verify.** Guessing early is fine as long as a wrong guess is never spoken.
- **Event-driven beats call chains for real-time.** Barge-in, speculation and timers are all cross-cutting. An event bus kept them independent and testable.

---

## Repository map

```
calorify/
├── voice/                    ← the real-time voice system (start here)
│   ├── pipeline/
│   │   ├── pipeline.py           wiring of all components
│   │   ├── core/                 event bus, typed events, config, STT keyterms
│   │   ├── components/           turn_detector, speculation, barge_in, stt/tts adapters,
│   │   │                         llm_handler, inactivity_monitor, timer_service, ...
│   │   ├── adapters/             ElevenLabs / Deepgram / Cartesia STT, Cartesia TTS
│   │   └── utils/                Silero local VAD, noise filter
│   ├── speaker_id/           ECAPA enrollment + verification gate
│   ├── workout/              workout-mode engine (classifier, responder, state updater)
│   ├── question_engine/      what to ask next, based on memory and context
│   ├── llm/                  provider abstraction (OpenAI, Groq, Cerebras)
│   ├── tools/                tool calling exposed to the LLM
│   ├── ws_server.py          WebSocket server and session lifecycle
│   └── session*.py           per-connection session state and registry
├── app/                      domain modules (nutrition, sleep, training, recovery, ...)
├── workers/                  post-conversation extraction, nightly memory and pattern jobs
├── core/                     config, database, LLM base, registry
└── api/                      REST API for the mobile app
docs/                         design docs: VOICE_PROTOCOL, pipeline audit, event architecture, ...
```

**Good places to start reading:** [`turn_detector.py`](calorify/voice/pipeline/components/turn_detector.py), then [`speculation.py`](calorify/voice/pipeline/components/speculation.py), [`barge_in.py`](calorify/voice/pipeline/components/barge_in.py), [`batch_stt_adapter.py`](calorify/voice/pipeline/components/batch_stt_adapter.py), and [`docs/VOICE_PIPELINE_AUDIT_2026_05_02.md`](docs/VOICE_PIPELINE_AUDIT_2026_05_02.md).

## Running it

You need Python 3.12+, MongoDB, and API keys for the providers you enable (see [`.env.example`](.env.example)).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r calorify/requirements.txt
cp .env.example .env    # fill in your own keys
uvicorn calorify.voice.server:voice_app --port 8080
```

The voice tests in [`calorify/voice/tests/interactive/`](calorify/voice/tests/interactive) include a terminal client for talking to the pipeline from a laptop mic.

---

Built by Arpit Patel.
