# Voice Pipeline Protocol — Onboarding / Standard Mode

> **Scope:** This document covers the complete voice pipeline for onboarding and standard (quick call) modes only. Workout mode has a different audio session strategy and is not covered here.
>
> **Last updated:** 2026-04-09

---

## 1. Overview

The voice pipeline is a full-duplex audio system connecting a Flutter mobile client to a Python backend over WebSocket. Audio flows as PCM16 16kHz mono in both directions with no intermediate format conversions.

```mermaid
graph LR
    subgraph Phone
        MIC[Phone Mic / Earbud Mic]
        SPK[Speaker / Earbud Speaker]
    end

    subgraph Flutter Client
        NAS[NativeAudioStreamer<br/>AVAudioEngine + AVAudioConverter<br/>48kHz → 16kHz PCM16]
        VAD[VAD Audio Gate<br/>Silero VAD v5<br/>Confirmed-speech gating]
        VP[VoiceProvider<br/>Barge-in logic<br/>State machine]
        WS_C[WebSocket Client]
    end

    subgraph Backend - Fargate
        WS_S[WebSocket Server<br/>ws_server.py]
        STT[STT Adapter<br/>Noise filter + Dedup]
        EL[ElevenLabs Scribe V2<br/>VAD-based commit]
        LLM[LLM<br/>Groq / OpenAI]
        TTS[Cartesia Sonic 3<br/>PCM16 16kHz output]
        BI[Barge-In Component<br/>Playback duration tracking]
    end

    MIC -->|48kHz raw| NAS
    NAS -->|16kHz PCM16 100ms chunks| VAD
    VAD -->|confirmed speech or zeros| VP
    VP -->|binary frames| WS_C
    WS_C -->|WebSocket| WS_S
    WS_S -->|AudioReceivedEvent| STT
    STT -->|PCM16 16kHz| EL
    EL -->|STTCommitEvent| LLM
    LLM -->|response text| TTS
    TTS -->|TTSChunkEvent| WS_S
    TTS -->|TTSChunkEvent| BI
    WS_S -->|binary frames| WS_C
    WS_C -->|PCM16 16kHz| NAS
    NAS -->|upsampled to engine rate| SPK
```

**Key components:**

| Layer | Component | Role |
|-------|-----------|------|
| iOS Native | `NativeAudioStreamer.swift` | AVAudioEngine capture/playback, 48kHz-to-16kHz downsample, audio session management |
| Flutter | `VadAudioGate` | On-device Silero VAD v5, three-state gate (CLOSED/PENDING/OPEN), prevents noise from reaching backend |
| Flutter | `VoiceProvider` | State machine, client-side barge-in detection, transcript management |
| Flutter | `VoiceService` | WebSocket connection, binary/text frame routing |
| Backend | `ws_server.py` | WebSocket endpoint, audio loop, control message dispatch |
| Backend | `STTAdapterComponent` | Bridges audio to ElevenLabs, noise filtering, deduplication, silence monitoring |
| Backend | `ElevenLabsSTT` | Scribe V2 streaming, VAD-based commit, auto-reconnect |
| Backend | `CartesiaTTS` | Sonic 3 streaming synthesis, anti-clipping silence, cancellation |
| Backend | `BargeInComponent` | Server-side playback duration estimation, barge-in event firing |

---

## 2. Audio Device Routing

In onboarding/standard mode, the iOS audio session is configured for **focused conversation** — maximum STT accuracy, no background music.

### AVAudioSession Configuration

```
Category:    .playAndRecord
Mode:        .default
Options:     [.allowBluetooth, .defaultToSpeaker]
```

These options are set once at `startCapture` and **never change** during the session. There is no `.mixWithOthers` and no `.duckOthers`.

### Device Scenarios

| Device | Mic Source | Speaker Output | Bluetooth Profile | Notes |
|--------|-----------|----------------|-------------------|-------|
| **Bluetooth earbuds** (AirPods, etc.) | Earbud mic (~2cm from mouth) | Earbud speaker | HFP (`.allowBluetooth`) | Mono telephony quality. Mic proximity gives excellent STT accuracy. |
| **Wired headphones** | Headphone mic (inline) | Headphone speaker | N/A | Standard wired routing, mic at chest level. |
| **Bare smartphone** | Built-in mic | Built-in speaker | N/A | `.defaultToSpeaker` routes output to loud speaker (not earpiece). Phone mic at ~30cm-1m distance. |

### Background Music Behavior

**Background music STOPS completely.** There is no `.mixWithOthers` option set. When the audio session activates with `.playAndRecord` and no mix option, iOS interrupts all other audio apps. This is intentional — background music degrades STT accuracy significantly.

### Engine Restart Policy

**NONE.** The AVAudioEngine stays running continuously throughout the session. Mode transitions between `listening` and `aiSpeaking` only update an internal `currentMode` variable — they do NOT tear down or restart the audio engine.

From `NativeAudioStreamer.swift`:
```swift
// Focused modes (onboarding / standard): NO engine restart
// The audio session options are identical across all phases
// (.allowBluetooth + .defaultToSpeaker, no mix/duck changes).
// Tearing down and restarting the engine would cause ~1s of mic
// silence, clipping the start of user speech on barge-in and
// losing the first second of AI audio on playback start.
```

This eliminates three bugs that plagued earlier implementations:
1. First AI message silent (engine not ready when TTS arrives)
2. Barge-in speech clipped (engine restart drops first ~1s of mic audio)
3. 1-second dead zone on every mode transition

---

## 3. Audio Format Pipeline

The entire pipeline uses **PCM16 16kHz mono** end-to-end. There are zero format conversions between client and backend.

```mermaid
graph TD
    subgraph Capture Path
        A["Phone mic: 48kHz native"] -->|AVAudioConverter downsample| B["NativeAudioStreamer: 16kHz PCM16 mono"]
        B -->|"100ms chunks = 3200 bytes"| C[VAD Audio Gate]
        C -->|binary WebSocket frame| D["Backend ws_server.py"]
        D -->|AudioReceivedEvent| E["STT Adapter → ElevenLabs"]
    end

    subgraph Playback Path
        F["Cartesia Sonic 3: 16kHz PCM16 pcm_s16le"] -->|TTSChunkEvent| G["ws_server.py"]
        G -->|binary WebSocket frame| H[Flutter VoiceProvider]
        H -->|playAudio| I[NativeAudioStreamer]
        I -->|upsample to engine output rate| J["Speaker / Earbuds"]
    end
```

### Chunk Sizes

| Segment | Format | Chunk Size | Duration |
|---------|--------|------------|----------|
| Mic capture to VAD | PCM16 16kHz mono | 3200 bytes | 100ms |
| WebSocket (both directions) | PCM16 16kHz mono | Variable (typically 3200B upstream) | Variable |
| ElevenLabs STT input | PCM16 16kHz (`AudioFormat.PCM_16000`) | Buffered to 6400B (~200ms) | Flushed every 100ms or at buffer limit |
| Cartesia TTS output | PCM16 16kHz (`pcm_s16le`, `raw` container) | Variable (streaming) | Variable |

### Why PCM16 16kHz (Not mulaw 8kHz)

The pipeline originally used mulaw 8kHz for Twilio telephony compatibility. That legacy path has been fully removed. PCM16 16kHz is the native format for both ElevenLabs Scribe V2 and the Flutter client — eliminating a conversion step in each direction and improving audio fidelity.

---

## 4. VAD (Voice Activity Detection) — Client Side

Voice Activity Detection runs **entirely on the client** using Silero VAD v5. The backend receives only confirmed speech or digital silence — it never sees raw mic audio containing coughs, throat clears, or background noise transients.

### Configuration

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `positiveSpeechThreshold` | 0.6 | Probability above which a frame is classified as speech |
| `negativeSpeechThreshold` | 0.45 | Probability below which a frame is classified as silence |
| `minSpeechFrames` | 8 | Frames (~256ms) of consecutive speech before confirming |
| `redemptionFrames` | 25 | Frames (~800ms) of silence allowed mid-utterance before ending |
| `frameSamples` | 512 | Samples per VAD frame (32ms at 16kHz) |
| `preSpeechPadFrames` | 10 | VAD-internal pre-speech padding |
| `endSpeechPadFrames` | 10 | VAD-internal end-speech padding |

### Three-State Gate

The VAD gate has three states that determine what audio reaches the backend:

```mermaid
stateDiagram-v2
    [*] --> CLOSED

    CLOSED --> PENDING : onSpeechStart\n(preliminary detection)
    PENDING --> OPEN : onRealSpeechStart\n(confirmed after minSpeechFrames)
    PENDING --> CLOSED : onVADMisfire\n(too short / not speech)
    OPEN --> CLOSED : onSpeechEnd\n(silence exceeds redemptionFrames)

    note right of CLOSED
        Send digital zeros to backend.
        Buffer real audio in rolling
        pre-speech buffer (3 chunks = 300ms).
    end note

    note right of PENDING
        Send digital zeros to backend.
        Buffer real audio in pending buffer.
        Awaiting confirmation or misfire.
    end note

    note right of OPEN
        Send real mic audio to backend.
        On entry flush pre-speech + pending buffers.
    end note
```

### State Details

**CLOSED (no speech detected):**
- Digital silence (all-zero bytes) sent to backend to keep the stream continuous
- Real mic audio stored in a rolling pre-speech buffer (last 3 chunks = ~300ms)
- Older chunks evicted as new ones arrive

**PENDING (preliminary speech, not yet confirmed):**
- Triggered by `onSpeechStart` — VAD sees speech-like frames but hasn't hit `minSpeechFrames` yet
- Real audio buffered in the pending buffer (NOT sent to backend)
- Digital zeros still sent to backend to maintain stream continuity
- If this turns out to be a misfire, the buffered audio is discarded harmlessly

**OPEN (confirmed speech):**
- Triggered by `onRealSpeechStart` — `minSpeechFrames` consecutive speech frames confirmed
- On entry: pre-speech buffer (300ms) and pending buffer are flushed to the backend, preserving the start of the word
- Real mic audio flows directly to backend
- Continues until `onSpeechEnd` (silence exceeds `redemptionFrames`)

### Misfire Handling

When the VAD detects preliminary speech that doesn't reach the confirmation threshold (throat clears, coughs, single grunts, mic bumps):

1. Gate goes CLOSED to PENDING
2. Audio is buffered locally, zeros sent to backend
3. `onVADMisfire` fires — gate returns to CLOSED
4. Pending buffer is **discarded** — audio never reaches the backend
5. Misfire count and discarded bytes are tracked for diagnostics

### Why Zeros (Not Attenuated Audio)

An earlier design sent attenuated (2%) mic audio during the CLOSED state. At 16kHz PCM16, even 2% amplitude was clean enough for ElevenLabs to transcribe background noise (gym machines, traffic). This caused phantom transcripts and false barge-in events. Pure digital zeros eliminate the problem entirely.

---

## 5. Barge-In (User Interrupts AI)

Barge-in allows the user to interrupt the AI mid-sentence. It requires coordination between client and server because TTS generates audio faster than real-time — the server finishes sending audio long before the client finishes playing it.

```mermaid
sequenceDiagram
    participant User
    participant Flutter as Flutter Client
    participant Backend
    participant TTS as Cartesia TTS

    Note over Backend,TTS: AI generating response...
    Backend->>Flutter: TTS audio chunks (binary)
    Note over Flutter: Playing audio, tracking ttsFirstFrameAt

    User->>Flutter: Speaks (VAD gate opens)
    Note over Flutter: Check: aiSpeaking state?<br/>VAD gate open?<br/>>1.5s since AI started?

    alt All conditions met
        Flutter->>Flutter: Stop TTS playback immediately
        Flutter->>Backend: {"type": "user_interrupted", "audio_played_ms": N}
        Flutter->>Flutter: Transition to listening state (NO engine restart)
        Backend->>Backend: BargeInComponent.force_stop() resets playback tracking
        Backend->>TTS: Cancel current synthesis
    end

    Note over Backend: Meanwhile, server-side detection...
    Backend->>Backend: SpeechStartedEvent during estimated playback window
    Backend->>Backend: Fire BargeInEvent (if bytes_sent > 0)
```

### Client-Side Barge-In (Primary)

Implemented in `VoiceProvider._startAudioCapture()`. Fires when ALL of these conditions are true simultaneously:

1. **State is `aiSpeaking`** — AI audio is currently playing
2. **VAD gate is OPEN** — confirmed speech, not a misfire or noise
3. **More than 1.5 seconds elapsed** since `_ttsFirstFrameAt` — grace period to let the iOS audio session settle after TTS playback begins
4. **Not already triggered** for this speech segment (`_bargeInTriggered` flag)

When triggered:

1. Cancel any TTS end timer
2. `_audioService.stopPlayback()` — tells iOS to stop `AVAudioPlayerNode` and discard queued buffers
3. Reset TTS counters
4. Set state to `VoiceCallState.listening`
5. Call `_audioService.setAudioMode(NativeAudioMode.listening)` — in focused mode this is a no-op (no engine restart)
6. Send `{"type": "user_interrupted", "audio_played_ms": N}` to backend
7. The `_bargeInTriggered` flag resets when `onGateClosed` fires (speech segment ends), allowing the next speech during AI playback to trigger another barge-in

### Server-Side Barge-In (Secondary)

Implemented in `BargeInComponent`. Provides a backup detection mechanism using estimated playback duration.

**Playback duration tracking:**
- `BYTES_PER_SECOND = 32000` (2 bytes/sample x 16000 samples/sec for PCM16 16kHz)
- On each `TTSChunkEvent`: accumulate `_tts_bytes_sent`, recalculate estimated playback end
- `estimated_playback_end = tts_started_at + (tts_bytes_sent / BYTES_PER_SECOND)`
- `is_tts_playing` returns `True` if `now < estimated_playback_end + 1.5s` (grace period for network jitter)

**Detection logic:**
- Subscribes to `SpeechStartedEvent` (from ElevenLabs speech detection on the incoming audio)
- If `is_tts_playing` is True AND `_tts_bytes_sent > 0`: fires `BargeInEvent`
- Resets all tracking state

**TTS generation vs. playback timing:**
- Cartesia may produce 8 seconds of audio in 3 seconds of wall time
- `TTSCompleteEvent` fires at second 3, but the client is still playing until second 8
- The component does NOT reset on `TTSCompleteEvent` — it keeps `is_tts_playing` True until the estimated playback window expires

**Client `user_interrupted` handling:**
- When the backend receives `{"type": "user_interrupted"}`, it calls `BargeInComponent.force_stop()` which resets all tracking immediately

### 1.5-Second Grace Period

Both client and server use a 1.5-second grace period, but for different reasons:

- **Client:** Prevents false barge-in from audio mode transition artifacts in the first 1.5s after AI starts speaking
- **Server:** Accounts for network jitter — audio may still be in transit 1.5s after estimated playback end

---

## 6. STT Pipeline (Backend)

### Audio Flow

```
WebSocket binary frame
  -> ws_server.py: await pipeline.send_audio(raw)
  -> AudioReceivedEvent published on event bus
  -> STTAdapterComponent._on_audio_received()
  -> ElevenLabsSTT.send_audio()
  -> Buffer (6400 bytes = ~200ms), then flush as base64 to ElevenLabs WebSocket
```

### ElevenLabs Scribe V2 Configuration

| Parameter | Value |
|-----------|-------|
| Model | `scribe_v2_realtime` |
| Audio format | `AudioFormat.PCM_16000` |
| Sample rate | 16000 Hz |
| Language | `en` |
| Commit strategy | `CommitStrategy.VAD` (server-side silence detection) |
| VAD silence threshold | 1.0s (configurable via `STTConfig.vad_silence_threshold_secs`) |
| Timestamps | Enabled (for speaking speed calculation) |

### Noise Filter

Background noise transcribed as parenthesized annotations is stripped at two points:

1. **On partial transcripts** (`_on_stt_partial`): `strip_noise_annotations()` removes patterns like `(machine whirring)`, `(engine revving)`, `(background noise)`. If the result is empty, the partial is dropped entirely.

2. **On committed transcripts** (`_on_stt_commit`): Same filter applied. If the result is empty after filtering, the commit is dropped with a debug log.

The filter uses a conservative keyword list matched inside parentheses via regex. Keywords include: whirring, revving, humming, buzzing, clicking, beeping, noise, static, silence, music, unintelligible, inaudible, and others.

### Deduplication

ElevenLabs occasionally fires the same committed transcript twice within a short window. The STT adapter tracks:
- `_last_committed_text`: text of the most recent commit
- `_last_committed_at`: timestamp of the most recent commit

If the same text arrives within 2 seconds, it is dropped as a duplicate.

### Adaptive Grace Period for Slow Speakers

After a commit, the adapter may delay publishing the `STTCommitEvent` to allow slow speakers to continue:

- Speaking speed (words per second) is calculated from ElevenLabs word timestamps
- Fast speakers (>= 5.0 wps): no grace period (0ms)
- Slow speakers (<= 2.5 wps): maximum grace period (1000ms)
- Linear interpolation between these thresholds
- During the grace period, if a new `SpeechStartedEvent` fires, the pending commit is cancelled (the user is still talking)

### Silence Monitoring for Speculation

A background task checks for silence after the last partial transcript:

| Threshold | Event Published |
|-----------|-----------------|
| 200ms | `SilenceDetectedEvent(duration_ms=200)` — early speculation trigger |
| 400ms | `SilenceDetectedEvent(duration_ms=400)` — medium confidence |
| 600ms | `SilenceDetectedEvent(duration_ms=600)` — high confidence |

Each threshold fires only once per speech segment (tracked in `_silence_published` set, cleared on new partials or speech start). The monitor runs at 50ms intervals.

---

## 7. TTS Pipeline (Backend)

### Cartesia Sonic 3 Configuration

| Parameter | Value |
|-----------|-------|
| Model | `sonic-3` |
| Output format | `pcm_s16le` (PCM16 signed 16-bit little-endian) |
| Container | `raw` |
| Sample rate | 16000 Hz |
| Speed | 0.85 (configurable, maps to Cartesia's `slow` preset) |
| TTFB | ~90ms typical |

### Speed Mapping

The floating-point speed value is mapped to Cartesia's discrete speed settings:

| Speed Value | Cartesia Preset |
|-------------|-----------------|
| <= 0.7 | `slowest` |
| 0.71 - 0.85 | `slow` |
| 0.86 - 1.14 | `normal` |
| 1.15 - 1.29 | `faster` |
| >= 1.3 | `fast` |

### Synthesis Flow

1. LLM response text arrives
2. `CartesiaTTS.synthesize()` opens a streaming synthesis via Cartesia WebSocket
3. **First chunk:** 50ms of PCM16 silence (1600 bytes of `0x00`) prepended to prevent first-word clipping from audio player warmup latency
4. Subsequent chunks yielded as they arrive from Cartesia
5. Each chunk published as `TTSChunkEvent` on the event bus
6. `ws_server.py` sends each chunk as a binary WebSocket frame to Flutter
7. Flutter's `NativeAudioService.playAudio()` sends each chunk immediately to the native `AVAudioPlayerNode` — no client-side buffering

### Anti-Clipping Silence

The 50ms silence prepend is critical. Without it, the first ~50ms of the AI's speech is clipped because:
- The `AVAudioPlayerNode` needs a moment to start playing after receiving its first buffer
- Network jitter means the first chunk may arrive slightly late
- The silence gives the player time to warm up before real audio begins

### Cancellation (Barge-In)

When barge-in is detected, `CartesiaTTS.stop()` sets `_stop_requested = True`. The synthesis loop checks this flag on each chunk and breaks immediately, preventing further audio from being generated or sent.

### Auto-Reconnect

Both ElevenLabs STT and Cartesia TTS have auto-reconnect with exponential backoff:
- Max attempts: 5
- Base delay: 1.0s, doubling each attempt (1s, 2s, 4s, 8s, 16s)
- Reconnect is skipped if the disconnect was intentional (session ending)

### Audio Cues

Audio cues (beeps for session start, etc.) are generated as raw PCM16 16kHz directly — no mulaw conversion path exists.

---

## 8. WebSocket Protocol

### Connection

```
URL:     ws://<host>/ws/voice       (local dev)
URL:     wss://<your-voice-host>/ws/voice  (production)
```

### Message Sequence — New Session

```
Client -> Server:  {"type": "config", "mode": "onboarding", "user_id": "abc123"}
Server -> Client:  {"type": "ready", "conversation_id": "conv_xyz"}
Server -> Client:  [binary TTS frames — AI greeting]
Client -> Server:  [binary PCM16 frames — user speech]
Server -> Client:  {"type": "transcript", "speaker": "user", "text": "..."}
Server -> Client:  [binary TTS frames — AI response]
Server -> Client:  {"type": "transcript", "speaker": "ai", "text": "..."}
                    ... bidirectional audio + transcript exchange ...
Client -> Server:  {"type": "end_conversation"}
Server -> Client:  {"type": "session_end", "summary": {...}}
```

### Message Sequence — Resume Session

```
Client -> Server:  {"type": "config", "resume_conversation_id": "conv_xyz", "user_id": "abc123"}
Server -> Client:  {"type": "resumed", "conversation_id": "conv_xyz"}
                    ... or ...
Server -> Client:  {"type": "resume_failed", "reason": "not_found"}
```

### Message Types

| Direction | Type | Format | Description |
|-----------|------|--------|-------------|
| C -> S | `config` | JSON | Session initialization. Fields: `type`, `mode` (`"standard"`, `"onboarding"`, `"workout"`), `user_id`, optionally `resume_conversation_id`. |
| S -> C | `ready` | JSON | Session started. Fields: `type`, `conversation_id`, `user_id`. |
| S -> C | `resumed` | JSON | Session resumed successfully. Fields: `type`, `conversation_id`. |
| S -> C | `resume_failed` | JSON | Resume rejected. Fields: `type`, `reason` (`not_found`, `forbidden`, `already_active`, `conversation_finalized`). |
| C -> S | *(binary)* | PCM16 16kHz mono | Mic audio (confirmed speech or digital zeros from VAD gate). |
| S -> C | *(binary)* | PCM16 16kHz mono | TTS audio for playback. |
| S -> C | `transcript` | JSON | Transcript update. Fields: `type`, `speaker` (`"user"` or `"ai"`), `text`, optionally `tool_calls`. |
| S -> C | `barge_in` | JSON | Server detected barge-in. Fields: `type`, `interrupted_text`. |
| C -> S | `user_interrupted` | JSON | Client detected barge-in. Fields: `type`, `audio_played_ms` (int, milliseconds of AI audio the user heard). |
| C -> S | `end_conversation` | JSON | Explicit session end — server finalizes immediately. |
| C -> S | `end` | JSON | Legacy alias for `end_conversation`. |
| S -> C | `session_end` | JSON | Session finalized. Fields: `type`, `summary` (conversation_id, duration_minutes, turns, post_processing results). |

### Disconnect Without Explicit End

If the WebSocket disconnects without an `end` or `end_conversation` message, the server treats it as a **transient drop** (phone call, network blip, app backgrounded). The session hibernates in memory for a grace window (default 20 minutes) and can be resumed with `resume_conversation_id`.

---

## 9. Key Design Decisions

### PCM16 16kHz End-to-End (Not mulaw 8kHz)

The original pipeline included mulaw 8kHz conversion for Twilio telephony compatibility. This has been fully removed. Benefits:
- **Zero format conversions** between Flutter and ElevenLabs/Cartesia — both natively use PCM16 16kHz
- **Better audio fidelity** — 16kHz captures speech harmonics up to 8kHz (vs. 4kHz with mulaw 8kHz)
- **Simpler code** — no mulaw encode/decode, no sample rate conversion on the backend

### HFP for Focused Modes (Not A2DP)

When Bluetooth earbuds are connected, `.allowBluetooth` forces the Hands-Free Profile (HFP):
- **Earbud mic at ~2cm** from mouth vs. phone mic at 30cm-1m — massive SNR improvement
- STT accuracy in noisy environments (gym, outdoors) improves dramatically
- Trade-off: audio drops to mono telephony quality (~8kHz bandwidth over BT), but there's no background music in focused modes so this doesn't matter
- Workout mode uses A2DP instead (`.allowBluetoothA2DP`) to preserve music quality, accepting the phone mic trade-off

### No Engine Restart on Mode Transitions

In focused modes, the audio session options are identical for `listening` and `aiSpeaking` (both use `.allowBluetooth` + `.defaultToSpeaker`, no mix/duck changes). Tearing down and restarting the AVAudioEngine would:
1. Cause ~1 second of mic silence (engine startup latency)
2. Clip the beginning of user speech on barge-in
3. Lose the first second of AI audio on playback start
4. Create a dead zone on every transition

The engine runs continuously. Mode transitions just flip an internal flag.

### Confirmed-Speech-Only Gate (Three-State VAD)

A naive VAD gate (open on any speech detection) sends short noise bursts to the backend:
- Throat clears, coughs, grunts trigger ElevenLabs speech detection
- This causes false `SpeechStartedEvent` leading to false barge-in, cutting off AI speech mid-sentence
- The three-state gate (CLOSED -> PENDING -> OPEN) requires `minSpeechFrames` (8 frames = 256ms) of consecutive speech before opening, filtering out transient sounds

### Digital Zeros When Gate Closed (Not Attenuated Audio)

An earlier design sent mic audio at 2% amplitude during the CLOSED state, thinking this was too quiet for STT to pick up. At PCM16 16kHz, 2% amplitude was still sufficient for ElevenLabs to transcribe background sounds like gym machines and distant conversations. This caused:
- Phantom transcripts appearing during silence
- False barge-in events from background noise
- Wasted LLM calls on noise-only input

Sending pure zeros (all `0x00` bytes) eliminates these issues entirely while maintaining stream continuity for the server.

### No Client-Side Audio Buffering for Playback

TTS chunks are sent to the native `AVAudioPlayerNode` immediately as they arrive — no Dart-side batching timer. An earlier design batched chunks with a 30ms/80ms timer, but when Cartesia streams faster than real-time, 17+ chunks would accumulate into a single ~75KB flush. This caused:
- 2.4-second audio blocks that couldn't be interrupted quickly for barge-in
- Uneven playback cadence
- Delayed barge-in response (had to wait for the queued block to finish)

Sending each chunk individually keeps the native player's queue shallow, enabling near-instant playback stop on barge-in.
