"""
FastAPI application for the voice service.

This module is the production entry point for the voice WebSocket server.
EC2 systemd runs: uvicorn calorify.voice.server:voice_app

It re-exports the Flutter-compatible WebSocket app from ws_server, which
supports direct PCM16 binary audio, session resume, V3 text-state engine,
and all workout/standard/onboarding modes.

The previous version of this file served a Twilio-protocol app (base64
mulaw JSON events). That has been replaced because the Flutter app
communicates directly over WebSocket with raw PCM16 audio — not through
Twilio. The Twilio handler (ws_handler.py) is preserved for future
phone-call support but is not the active entry point.
"""

from calorify.voice.ws_server import app as voice_app  # noqa: F401
