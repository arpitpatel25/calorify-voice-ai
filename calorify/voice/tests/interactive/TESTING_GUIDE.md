# Workout Voice Testing Guide

## Prerequisites

- Python 3.9+ with virtualenv
- `.env.dev` file in `calorify_ai/` with these keys:
  - `MONGODB_URI` — MongoDB Atlas connection string
  - `GROQ_API_KEY` — Groq API key (for classifier + text LLM)
  - `ELEVENLABS_API_KEY` — ElevenLabs API key (for STT)
  - `CARTESIA_API_KEY` — Cartesia API key (for TTS)
- Flutter app installed via TestFlight (or run locally with `flutter run`)

## Setup

```bash
cd backend/calorify_ai

# Create virtualenv and install deps (first time only)
python3 -m venv venv
./venv/bin/pip install -r requirements.txt

# Copy env file (ask Arpit for the keys)
cp .env.dev.example .env.dev
```

## Run the WebSocket Server

```bash
cd backend/calorify_ai
STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.ws_server --port 8001
```

You should see:
```
============================================================
  CALORIFY VOICE TEST SERVER
  Listening on 0.0.0.0:8001
============================================================
```

## Connect from the Flutter App

1. Open the **Workout Lab** app on your phone
2. Make sure your phone is on the **same Wi-Fi network** as your laptop
3. Find your laptop's local IP:
   - Mac: `ipconfig getifaddr en0`
   - Linux: `hostname -I`
   - Windows: `ipconfig` → look for IPv4 address
4. Enter the IP + port in the app's Server URL field (e.g. `<your-lan-ip>:8001`)
5. Select **Assist** mode and pick a routine (tap the refresh icon to load routines)
6. Toggle **Seed** on (first time only — creates test user with routines)
7. Tap **Start Workout Session**

## What to Expect

- You'll hear a greeting: "Push Day A. First up: Treadmill Walk..."
- Speak naturally — log exercises, sets, reps
- Ask questions: "What's next?", "How much time remaining?"
- Request timers: "Start a 2 minute timer"
- End by tapping the End Session button

## Terminal App (Alternative)

If you prefer testing with your laptop's mic/speaker instead of the phone:

```bash
STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.terminal_app \
  --mode workout --workout-mode assist --routine-name "Push Day A" --llm groq --seed
```

## Troubleshooting

- **"Could not connect to server"** — Check you're on the same Wi-Fi, correct IP, server is running
- **No audio** — Grant microphone permission when prompted
- **STT keeps disconnecting** — Normal during first few seconds, it auto-reconnects
- **No beep sounds** — Restart the backend server (recent fix)
