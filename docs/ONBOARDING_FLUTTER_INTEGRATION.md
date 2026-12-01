# Onboarding — Flutter Integration Guide

> **What this file is:** Complete specification for how the Flutter app handles new user onboarding. The onboarding is a voice conversation where the AI collects user profile information (name, age, training habits, sleep, etc.) through natural dialogue. The backend handles everything — Flutter just needs to detect onboarding is needed, show intro screens, and start a voice call.

---

## 1. How Onboarding Works

```
New user signs in
    ↓
Flutter: POST /v2/users (account created)
    ↓
Flutter: GET /v2/users/me/onboarding → onboarding_mode_completed: false
    ↓
Flutter: Show intro/explainer screens (static, no backend)
    ↓
User taps "Let's go" / "Start"
    ↓
Flutter: Start voice call (same WebSocket, same UI as quick call)
    ↓
Backend auto-detects: onboarding mode → special system prompt
    ↓
AI has natural conversation: asks name, age, training habits, sleep, etc.
    ↓
User hangs up
    ↓
Backend post-processing: extracts answers, updates profile, marks onboarding done
    ↓
Flutter: Navigate to home screen
    ↓
Future calls: normal mode (any remaining topics trickle in as priority questions)
```

**Key insight:** The onboarding IS a regular voice conversation. Flutter doesn't need a special onboarding screen, special WebSocket config, or special mode. Just start a normal voice call — the backend detects it's the first conversation and handles the rest.

---

## 2. What the Backend Collects During Onboarding

The AI tries to collect these 13 topics through natural conversation. It doesn't read them like a form — it weaves them in conversationally, one at a time.

### Required Topics (must be collected for core app features)

**General (3 topics):**

| Topic | What it asks | Example answer | Used for |
|-------|-------------|----------------|----------|
| **Name** | "What should I call you?" | "Call me Arpit" | Personalizing all conversations |
| **Age** | "How old are you?" | "I'm 26" | Recovery baselines |
| **Gender** | "Are you a guy or girl?" | "Male" | Menstrual cycle eligibility, recovery |

**Training (3 topics):**

| Topic | What it asks | Example answer | Used for |
|-------|-------------|----------------|----------|
| **Sport type** | "What do you mainly train?" | "Gym, mostly lifting and some running" | Tailoring workout tracking |
| **Training experience** | "How long have you been training?" | "About 3 years consistently" | Recovery speed baselines |
| **Training frequency** | "What's a typical training week for you?" | "5 days, push/pull/legs split" | Detecting training gaps |

**Recovery (3 topics):**

| Topic | What it asks | Example answer | Used for |
|-------|-------------|----------------|----------|
| **Sleep habits** | "How's your sleep usually?" | "About 7 hours, sleep pretty well" | Sleep baselines |
| **Recovery speed** | "After a hard session, how long to feel ready again?" | "Usually 2 days" | Recovery engine |
| **Training intensity** | "Do you usually push hard or keep some in reserve?" | "I push pretty hard" | Recovery calculation |

### Optional Topics (enrich but don't block)

| Topic | What it asks | Condition |
|-------|-------------|-----------|
| **Current injuries** | "Anything bothering you right now?" | Always asked |
| **Training phase** | "In a hard block or just maintaining?" | Skipped if beginner (<6 months) |
| **Upcoming events** | "Preparing for any race or competition?" | Always asked |
| **Menstrual cycle** | "Want to track your cycle?" | Only if female |

### Completion Tiers

| Tier | Required topics | What it unlocks |
|------|----------------|-----------------|
| **General complete** | name, age, gender | Basic personalization works |
| **Recovery complete** | sport_type, training_experience, training_frequency, training_intensity, sleep_habits, recovery_speed | Recovery engine activates — creates initial baseline |
| **All complete** | All 9 required topics | Full app features |

---

## 3. Flutter Implementation

### 3.1 Detect Onboarding Needed

After sign-in (see `AUTH_AND_SIGNIN_FLUTTER_INTEGRATION.md`), check:

```
GET /v2/users/me/onboarding
Authorization: Bearer <token>
```

**Response:**
```json
{
    "onboarding_mode_completed": false,
    "general_complete": false,
    "recovery_complete": false,
    "all_complete": false,
    "topics_completed": 0,
    "topics_total": 13,
    "pending_topics": [
        "name", "age", "gender", "sport_type", "training_experience",
        "training_frequency", "training_intensity", "sleep_habits",
        "recovery_speed", "current_injuries", "training_phase",
        "upcoming_events", "menstrual_cycle"
    ]
}
```

**Decision logic:**
```dart
if (!onboarding['onboarding_mode_completed']) {
    // First-time user — show onboarding flow
    navigateToOnboardingIntro();
} else {
    // Returning user — go to home
    navigateToHome();
}
```

### 3.2 Intro / Explainer Screens (Static — No Backend)

Before the onboarding voice call, show 2-3 swipeable intro screens:

**Screen 1: Welcome**
```
"Welcome to CalorifyAI"
"Your personal fitness and nutrition companion"
```

**Screen 2: How it works**
```
"We track everything through voice"
"Just talk to us about your day — meals, workouts,
 sleep, supplements — and we handle the rest"
```

**Screen 3: Let's get to know you**
```
"First, let's have a quick chat so I can
 personalize everything for you"
"It takes about 2-3 minutes"

         [ Let's go → ]
```

These are purely Flutter UI — no API calls. Design them to match the app's visual identity.

### 3.3 Start the Onboarding Voice Call

When the user taps "Let's go", start a regular voice call:

```dart
// Same WebSocket connection as any other voice call
connectToWebSocket(
    url: wsBaseUrl,  // ws://<ip>:8001/ws/voice or wss://<your-voice-host>/ws/voice
);

// Same config message — mode doesn't matter, backend overrides to onboarding
sendConfigMessage({
    "type": "config",
    "mode": "standard",  // Backend ignores this and forces onboarding
    "user_id": userId,
});
```

**The voice call UI should be identical to a regular quick call.** Same microphone button, same audio streaming, same transcript display. The only difference is what the AI says — and that's handled server-side.

**What the AI will do:**
- Greet the user warmly
- Ask questions naturally, one at a time
- Accept whatever the user says without interrogating
- Move on quickly — the whole conversation is 2-5 minutes
- End with something like "Great, I've got a good picture of you now. Let's get started!"

### 3.4 After the Onboarding Call Ends

Same flow as any call ending (see `POST_CONVERSATION_FLUTTER_INTEGRATION.md`):

1. User taps "End Call" or the AI wraps up
2. WebSocket closes
3. Show "Call ended — Setting up your profile..." for 1-2 seconds
4. Navigate to home screen
5. Post-processing happens in background (extracts answers, builds profile)
6. Summary overlay appears when processing is done (same as any conversation)

**Important:** Don't wait for processing to finish before navigating to home. The user can start exploring the app immediately. Their profile data will be populated within a few minutes.

### 3.5 Partial Onboarding (User Didn't Answer Everything)

If the user hung up early or the AI didn't cover all topics:

- `onboarding_mode_completed` is still set to `true` (the dedicated onboarding call happened)
- But `all_complete` may be `false` (some topics pending)
- **Flutter doesn't need to do anything.** The backend automatically injects up to 3 pending topics as priority questions in subsequent conversations
- Over 2-3 regular calls, all topics get covered naturally

**Flutter should NOT:**
- Force the user into another onboarding call
- Show a "complete your profile" nag screen
- Block features because onboarding is incomplete

**Flutter CAN (optional):**
- Show a subtle progress indicator on the profile/settings screen: "Profile: 8/13 topics complete"
- The data for this comes from `GET /v2/users/me/onboarding` → `topics_completed` / `topics_total`

### 3.6 Re-checking Onboarding Status

After the onboarding call's post-processing completes, the status changes. Flutter can check:

```
GET /v2/users/me/onboarding
```

**After successful onboarding call:**
```json
{
    "onboarding_mode_completed": true,
    "general_complete": true,
    "recovery_complete": true,
    "all_complete": true,
    "topics_completed": 13,
    "topics_total": 13,
    "pending_topics": []
}
```

**After partial onboarding (user hung up early):**
```json
{
    "onboarding_mode_completed": true,
    "general_complete": true,
    "recovery_complete": false,
    "all_complete": false,
    "topics_completed": 5,
    "topics_total": 13,
    "pending_topics": ["training_intensity", "sleep_habits", "recovery_speed", ...]
}
```

---

## 4. Complete User Journey: Sign-Up to Home Screen

```
1.  User downloads app, opens it
2.  Sign-in screen: Google / Apple / Email
3.  User signs in via Firebase Auth
4.  Flutter: POST /v2/users (creates account with timezone)
5.  Flutter: POST /v2/users/me/fcm-token (register for notifications)
6.  Flutter: GET /v2/users/me/onboarding → onboarding_mode_completed: false
7.  Flutter: Show intro screens (2-3 swipeable cards explaining the app)
8.  User taps "Let's go"
9.  Flutter: Connect WebSocket, send config (mode: standard, user_id)
10. Backend: Detects first conversation → forces onboarding mode
11. AI: "Hey! I'm your CalorifyAI assistant. Let's get to know each other..."
12. AI asks about name, age, training, sleep, etc. (2-5 minutes)
13. Call ends naturally or user taps End
14. Flutter: Show "Call ended — Setting up your profile..." (1-2 seconds)
15. Flutter: Navigate to home screen
16. Background: Post-processing extracts answers, builds profile, creates recovery baseline
17. User explores home screen (data populates as processing completes)
18. FCM notification: "Profile setup complete" (optional)
19. Summary overlay appears with what was captured
20. User dismisses → app is fully set up
```

---

## 5. Edge Cases

### 5.1 User Hangs Up Immediately (Before Answering Anything)

- `onboarding_mode_completed` is set to `true` (the call happened, even if brief)
- `topics_completed: 0` — nothing was captured
- All 13 topics remain pending and will trickle into future conversations (3 per call)
- **Don't force another onboarding call.** The gradual approach works.

### 5.2 User Hangs Up After Only Saying Their Name

- `onboarding_mode_completed: true`
- `general_complete: false` (need age and gender too)
- `topics_completed: 1` (just name)
- Next conversation will include age, gender, and one training topic as priority questions

### 5.3 Network Drops During Onboarding Call

- Same as any call disconnect (see `POST_CONVERSATION_FLUTTER_INTEGRATION.md` edge case 8.8)
- Show "Connection lost" → navigate to home
- Whatever was captured before the disconnect will be extracted by post-processing
- Remaining topics trickle into future calls

### 5.4 User Kills the App During Onboarding Call

- WebSocket disconnects
- Backend marks conversation as abandoned
- Post-processing may or may not run
- On next app open: `onboarding_mode_completed` might still be `false` (if post-processing didn't run)
- If `false`: the next voice call will be another onboarding call — this is fine, the user just starts over
- If `true`: normal mode, pending topics trickle in

### 5.5 User Signs In on a Second Device

- `POST /v2/users` returns `created: false` (account already exists)
- `GET /v2/users/me/onboarding` returns current onboarding status
- If `onboarding_mode_completed: true`: go to home (onboarding already done on first device)
- If `false`: show onboarding flow (they haven't had their first call yet)

### 5.6 User Clears App Data / Reinstalls

- Firebase Auth session persists via Keychain (iOS) / AccountManager (Android) — user is still signed in
- `POST /v2/users` returns existing account
- Onboarding status is server-side — not affected by app reinstall
- Normal flow: check onboarding status → go to home (if done) or onboarding (if not)

---

## 6. API Reference

| Method | Endpoint | Purpose | When to call |
|--------|----------|---------|-------------|
| `GET` | `/v2/users/me/onboarding` | Check onboarding completion | After sign-in, on profile screen |
| — | WebSocket `/ws/voice` | Voice call (onboarding happens here) | User taps "Let's go" on intro screen |
| `GET` | `/v2/users/me` | Get user profile (populated after onboarding) | Profile screen, settings |

**That's it.** Onboarding doesn't need any special endpoints. It uses the existing voice call and user endpoints.

---

## 7. What Flutter Does NOT Need to Do

- ❌ Send a special `mode: "onboarding"` in the WebSocket config (backend auto-detects)
- ❌ Build a form/questionnaire UI for onboarding topics (it's all voice)
- ❌ Track which topics have been asked (backend handles this)
- ❌ Force the user to complete all topics before using the app
- ❌ Show topic-specific UI during the voice call (it's a natural conversation)
- ❌ Retry onboarding if it was partial (topics trickle into future calls automatically)
- ❌ Send any onboarding-specific API calls (no POST /onboarding or similar)

---

## 8. What Flutter DOES Need to Do

- ✅ Check `GET /v2/users/me/onboarding` after sign-in
- ✅ If `onboarding_mode_completed == false` → show intro screens → start voice call
- ✅ If `onboarding_mode_completed == true` → go to home screen
- ✅ Show the same voice call UI as a regular quick call (no special onboarding UI)
- ✅ After the call ends → navigate to home (don't wait for processing)
- ✅ Optionally: show profile completion progress on settings/profile screen (`topics_completed / topics_total`)
