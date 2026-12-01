# Post-Conversation Processing — Flutter Integration Guide

> **What this file is:** Complete specification for how the Flutter app handles the post-conversation experience — from the moment the user hangs up, through background processing, to displaying the summary overlay. Covers both Quick Call and Workout Mode.

---

## 1. The Big Picture

```
User hangs up
    ↓
WebSocket closes immediately (user is FREE)
    ↓
Backend processes in background (SQS → Lambda, 2-15 min)
    ↓
Backend sends FCM push notification
    ↓
User taps notification → app opens → summary overlay appears
    OR
User opens app later → app checks for pending summaries → overlay appears
```

**Key principle:** The user is never blocked. They hang up, the call screen dismisses, and they go about their day. Processing happens silently. They're notified when it's done.

---

## 1b. Call Screen End Experience (CRITICAL — What Happens When User Hangs Up)

This is the **first thing the user sees** after ending a call. Get this right.

### Step-by-step:

**1. User taps the "End Call" button on the call screen.**

**2. Flutter sends `{"type": "end"}` via WebSocket.**

**3. Server responds with `{"type": "session_end", ...}` containing `conversation_id`.**

**4. Flutter stores the `conversation_id` locally** (needed for optional polling and notification routing).

**5. WebSocket closes.**

**6. Call screen shows a brief "Call Ended" confirmation state** — NOT an instant dismiss. Hold for 1-2 seconds with:
- A checkmark animation or a subtle visual confirmation
- Text: "Call ended"
- Subtext: "We're processing your conversation. You'll be notified when it's ready."
- This gives the user closure — they know the call ended successfully and something is happening in the background

**7. After 1-2 seconds, auto-navigate to the home screen.** Don't make the user tap anything. The transition should be a smooth slide/fade, not a jarring pop.

**8. On the home screen, optionally show a small, non-intrusive banner/snackbar** at the top or bottom:
- "Processing your conversation..." with a subtle progress indicator (indeterminate)
- This auto-dismisses after 5-10 seconds
- If the user navigates away from home, the banner is gone — it's informational, not persistent
- This banner is **optional** — it's a polish item, not critical

**9. If the user stays in the app**, start polling `/v2/conversations/{conversation_id}/status` every 10 seconds (see Section 5). When processing completes, stop polling and show the summary overlay.

**10. If the user leaves the app or navigates elsewhere**, stop polling. The FCM notification or the next app open check will handle it.

### What NOT to do on call end:

- ❌ Don't keep the user on the call screen while processing happens
- ❌ Don't show a loading spinner that blocks interaction
- ❌ Don't show "Processing..." as a full-screen state
- ❌ Don't navigate to a "results" screen that's empty and waiting
- ❌ Don't show an error if SQS/processing details aren't available yet — the user doesn't care about the backend internals
- ❌ Don't play a sound or vibrate on call end — keep it calm

### The WebSocket `session_end` message Flutter receives:

```json
{
    "type": "session_end",
    "summary": {
        "conversation_id": "69cbfcf754e6a7e1372e528f",
        "duration_minutes": 2.8,
        "turns": 22,
        "post_processing": {
            "enqueued": true
        }
    }
}
```

If `post_processing.enqueued` is `true`, processing is happening via SQS/Lambda. If it's not present or has `success: true` with `events_extracted`, that means inline processing already happened (local testing) — you can skip polling and go straight to fetching the summary.

### Quick Call vs Workout — Call End Differences:

| Aspect | Quick Call | Workout Mode |
|--------|-----------|--------------|
| End confirmation text | "Call ended" | "Workout complete" |
| Subtext | "Processing your conversation..." | "Processing your workout..." |
| Navigation after dismiss | Home screen | Home screen (user can go to workout detail later via overlay) |
| Typical processing time | 2-5 minutes | 5-15 minutes |

---

## 1c. iOS/Android Notification Permission

**When to request:** During onboarding (after the first voice conversation ends, or as a dedicated onboarding step). Not on first app launch — that's too early and gets denied.

**How to request:**
```dart
// After first conversation ends successfully:
final settings = await FirebaseMessaging.instance.requestPermission(
    alert: true,
    badge: true,
    sound: true,
);
// If denied, the app still works — latest-summary check on app open is the fallback
```

**iOS specifics:**
- Must request permission before any notifications can be received
- APNs token is automatically handled by `firebase_messaging`
- Badge count is set to 1 by the backend notification; Flutter should clear it when the overlay is dismissed: `FlutterAppBadger.removeBadge()`

**Android specifics:**
- Android 13+ requires runtime notification permission (`POST_NOTIFICATIONS`)
- Below Android 13, notifications work by default
- The `firebase_messaging` package handles this, but you may need to add the permission to `AndroidManifest.xml`

---

## 2. Backend Endpoints

All endpoints require authentication (Bearer token or AUTH_DISABLED mode).

### 2.1 Conversation Status (Polling)

```
GET /v2/conversations/{conversation_id}/status
```

**Response:**
```json
{
    "conversation_id": "69cbfcf754e6a7e1372e528f",
    "status": "completed",
    "processing_status": "completed",
    "processing_completed_at": "2026-04-04T12:30:00Z",
    "events_logged": 5,
    "modules_involved": ["sleep", "nutrition", "training", "supplements"]
}
```

**`processing_status` values:**
| Value | Meaning |
|-------|---------|
| `pending` | Conversation ended, processing queued |
| `processing` | Lambda worker is actively processing |
| `completed` | All done — summary available |
| `failed` | Processing failed — retry or show error |

### 2.2 Conversation Summary

```
GET /v2/conversations/{conversation_id}/summary
```

**Response (Quick Call):**
```json
{
    "conversation_id": "69cbfcf754e6a7e1372e528f",
    "mode": "standard",
    "items": [
        {"module": "sleep", "text": "7 hours sleep (1:00 AM - 8:00 AM)", "event_id": "abc123"},
        {"module": "nutrition", "text": "Eggs Toast and Fruit — 254 cal — 14g protein", "event_id": "def456"},
        {"module": "nutrition", "text": "Chicken Salad with Toast — 351 cal — 25g protein", "event_id": "ghi789"},
        {"module": "training", "text": "45 min run (45 min)", "event_id": "jkl012"},
        {"module": "supplements", "text": "Creatine, Fish Oil taken; Vitamin D missed", "event_id": "mno345"}
    ],
    "workout_headline": null,
    "events_logged": 5,
    "modules_involved": ["sleep", "nutrition", "training", "supplements"],
    "summary_reviewed": false
}
```

**Response (Workout Mode):**
```json
{
    "conversation_id": "69cd5af61cc59a7573c4afb2",
    "mode": "workout",
    "items": [
        {"module": "supplements", "text": "Protein shake logged after workout", "event_id": "abc123"},
        {"module": "recovery", "text": "Soreness: triceps, biceps", "event_id": "def456"}
    ],
    "workout_headline": "Leg Day — 5 exercises, 18 sets, 45 min",
    "events_logged": 4,
    "modules_involved": ["nutrition", "recovery", "training"],
    "summary_reviewed": false
}
```

**Returns HTTP 202** if processing is not yet complete. Flutter should retry.

### 2.3 Latest Unreviewed Summary (App Open Check)

```
GET /v2/users/me/latest-summary
```

**Response (pending summary exists):**
```json
{
    "available": true,
    "conversation_id": "69cbfcf754e6a7e1372e528f",
    "mode": "standard",
    "items": [
        {"module": "sleep", "text": "7 hours sleep (1:00 AM - 8:00 AM)", "event_id": "abc123"},
        {"module": "nutrition", "text": "Eggs Toast and Fruit — 254 cal", "event_id": "def456"}
    ],
    "workout_headline": null,
    "events_logged": 5,
    "modules_involved": ["sleep", "nutrition", "training", "supplements"]
}
```

**Response (nothing pending):**
```json
{
    "available": false
}
```

### 2.4 Mark Summary as Reviewed

```
POST /v2/conversations/{conversation_id}/reviewed
```

**Response:**
```json
{
    "status": "reviewed",
    "conversation_id": "69cbfcf754e6a7e1372e528f"
}
```

Call this when the user dismisses the summary overlay.

### 2.5 FCM Token Registration

```
POST /v2/users/me/fcm-token
Body: {"token": "fcm_device_token_here"}
```

```
DELETE /v2/users/me/fcm-token
Body: {"token": "fcm_device_token_here"}
```

---

## 3. FCM Push Notification

### 3.1 Setup

The app already uses Firebase for authentication. FCM push notifications use the same Firebase project. No additional Firebase console configuration is needed.

**Flutter setup required:**
- `firebase_messaging` package (likely already installed for auth)
- Request notification permission on iOS (first app launch or onboarding)
- Register FCM token with backend on every app launch

### 3.2 Token Registration Flow

```dart
// On app launch (after auth):
final fcmToken = await FirebaseMessaging.instance.getToken();
if (fcmToken != null) {
    await api.post('/v2/users/me/fcm-token', body: {'token': fcmToken});
}

// Listen for token refresh:
FirebaseMessaging.instance.onTokenRefresh.listen((newToken) {
    api.post('/v2/users/me/fcm-token', body: {'token': newToken});
});
```

### 3.3 Notification Payload Format

The backend sends this payload:

```json
{
    "notification": {
        "title": "CalorifyAI",
        "body": "Your workout has been logged — 4 events captured"
    },
    "data": {
        "type": "post_conversation",
        "conversation_id": "69cbfcf754e6a7e1372e528f",
        "mode": "workout"
    }
}
```

**`data.type`** is always `"post_conversation"` for this feature. Future notification types will use different values.

**`data.mode`** is `"standard"`, `"workout"`, or `"onboarding"`.

### 3.4 Handling Notifications in Flutter

There are **three scenarios** for receiving a notification:

#### Scenario A: App is in the foreground

The user is actively using the app. The notification arrives silently (no system notification shade). Flutter should:

1. Intercept via `FirebaseMessaging.onMessage`
2. Check `data["type"] == "post_conversation"`
3. Fetch the summary: `GET /v2/conversations/{conversation_id}/summary`
4. Show the summary overlay immediately

```dart
FirebaseMessaging.onMessage.listen((RemoteMessage message) {
    if (message.data['type'] == 'post_conversation') {
        final conversationId = message.data['conversation_id'];
        final mode = message.data['mode'];
        _showSummaryOverlay(conversationId, mode);
    }
});
```

#### Scenario B: App is in the background (not killed)

The notification appears in the system notification shade. When the user taps it:

1. `FirebaseMessaging.onMessageOpenedApp` fires
2. Read `data["conversation_id"]` and `data["mode"]`
3. Navigate to home screen if not already there
4. Fetch summary and show overlay

```dart
FirebaseMessaging.onMessageOpenedApp.listen((RemoteMessage message) {
    if (message.data['type'] == 'post_conversation') {
        final conversationId = message.data['conversation_id'];
        final mode = message.data['mode'];
        _navigateHomeAndShowOverlay(conversationId, mode);
    }
});
```

#### Scenario C: App was killed (cold start from notification tap)

The user taps the notification from the lock screen or notification shade, and the app launches fresh.

1. On app startup, check `FirebaseMessaging.instance.getInitialMessage()`
2. If it returns a message with `type == "post_conversation"`, store the conversation_id
3. After normal app initialization (auth, home screen loaded), show the overlay

```dart
// In main.dart or app initialization:
final initialMessage = await FirebaseMessaging.instance.getInitialMessage();
if (initialMessage != null && initialMessage.data['type'] == 'post_conversation') {
    // Store for after initialization
    pendingConversationId = initialMessage.data['conversation_id'];
    pendingMode = initialMessage.data['mode'];
}

// After home screen loads:
if (pendingConversationId != null) {
    _showSummaryOverlay(pendingConversationId, pendingMode);
}
```

---

## 4. App Open Check (No Notification Path)

Not every user will have notifications enabled. Some will just open the app later. On every app open (home screen load), check for pending summaries:

```dart
// On home screen initState or after auth:
Future<void> _checkPendingSummaries() async {
    final response = await api.get('/v2/users/me/latest-summary');
    if (response['available'] == true) {
        _showSummaryOverlay(
            response['conversation_id'],
            response['mode'],
            prefetchedData: response,  // Already have the summary data, no need to fetch again
        );
    }
}
```

This covers:
- User who has notifications disabled
- User who saw the notification but didn't tap it
- User who was offline when the notification was sent
- User who dismissed the notification from the shade

---

## 5. Polling (Optional, for Eager Users)

If the user stays in the app after hanging up (e.g., navigates to home screen immediately), they might want to see results sooner than waiting for the push notification. Optional polling:

```dart
// After conversation ends, if user is still in the app:
void _pollForCompletion(String conversationId) {
    Timer.periodic(Duration(seconds: 10), (timer) async {
        final response = await api.get('/v2/conversations/$conversationId/status');
        if (response['processing_status'] == 'completed') {
            timer.cancel();
            _showSummaryOverlay(conversationId, response['mode']);
        } else if (response['processing_status'] == 'failed') {
            timer.cancel();
            // Optionally show error or just ignore
        }
        // Stop polling after 15 minutes
        if (timer.tick > 90) {
            timer.cancel();
        }
    });
}
```

**When to poll:** Only if the user is actively in the app after a call ends. Don't poll in the background — that's what FCM is for.

---

## 6. Summary Overlay Design

### 6.1 What It Is

A **modal overlay** (not a new screen) that appears on top of whatever screen the user is currently on. It sits in the center of the screen with a blurred/dimmed background. Think of it as a "result card" — not a dialog box, not a bottom sheet, but a floating card.

### 6.2 Visual Design

```
┌─────────────────────────────────────┐
│         (dimmed background)          │
│                                      │
│   ┌─────────────────────────────┐   │
│   │  ✨ Conversation Logged ✨   │   │
│   │                              │   │
│   │  😴 7 hours sleep            │   │
│   │     1:00 AM - 8:00 AM       │   │
│   │                              │   │
│   │  🍳 Eggs Toast and Fruit    │   │
│   │     254 cal · 14g protein    │   │
│   │                              │   │
│   │  🥗 Chicken Salad + Toast    │   │
│   │     351 cal · 25g protein    │   │
│   │                              │   │
│   │  🏃 45 min run               │   │
│   │                              │   │
│   │  💊 Creatine ✓ Fish Oil ✓   │   │
│   │     Vitamin D ✗              │   │
│   │                              │   │
│   │         [ Got it ]           │   │
│   └─────────────────────────────┘   │
│                                      │
└─────────────────────────────────────┘
```

**For Workout Mode:**

```
┌─────────────────────────────────────┐
│         (dimmed background)          │
│                                      │
│   ┌─────────────────────────────┐   │
│   │  💪 Workout Logged           │   │
│   │                              │   │
│   │  Leg Day                     │   │
│   │  5 exercises · 18 sets · 45m │   │
│   │                              │   │
│   │  💊 Protein shake logged     │   │
│   │  🔴 Soreness: triceps,      │   │
│   │     biceps                   │   │
│   │                              │   │
│   │  [ View Workout ]  [ Done ] │   │
│   └─────────────────────────────┘   │
│                                      │
└─────────────────────────────────────┘
```

### 6.3 Design Requirements

- **Overlay, not a screen.** Uses a `Stack` or `Overlay` widget. The user's current screen is visible (blurred/dimmed) behind the card.
- **Centered card** with rounded corners, elevation/shadow, and a subtle entrance animation (scale up + fade in, ~300ms).
- **Module icons** — each item row has a small icon based on the module:
  - sleep → 😴 or moon icon
  - nutrition → 🍽️ or fork/knife icon
  - training → 💪 or dumbbell icon
  - supplements → 💊 or pill icon
  - caffeine → ☕
  - recovery → 🔄
  - energy → ⚡
  - body_composition → ⚖️
  - Other modules → generic dot/circle
- **Not plain text.** Each item should be a small card/row with the icon, module name as a label, and the summary text. Use the app's color system — each module can have a subtle accent color.
- **Dismiss button:** "Got it" for quick call, "Done" + "View Workout" for workout mode.
- **"View Workout" button** navigates to the workout detail screen for that conversation. Pass `conversation_id` for navigation.
- **Tapping outside the card** also dismisses it.
- **On dismiss:** Call `POST /v2/conversations/{conversation_id}/reviewed` to mark as seen. This prevents the overlay from showing again on next app open.

### 6.4 Building the Overlay from API Response

```dart
Future<void> _showSummaryOverlay(String conversationId, String mode, {Map? prefetchedData}) async {
    // Fetch summary if not prefetched
    final data = prefetchedData ?? await api.get('/v2/conversations/$conversationId/summary');

    if (data == null) return;

    final items = (data['items'] as List).map((i) => SummaryItem(
        module: i['module'],
        text: i['text'],
        eventId: i['event_id'],
    )).toList();

    final workoutHeadline = data['workout_headline'];
    final isWorkout = mode == 'workout';

    // Show overlay
    showGeneralDialog(
        context: context,
        barrierDismissible: true,
        barrierColor: Colors.black.withOpacity(0.5),
        transitionDuration: Duration(milliseconds: 300),
        pageBuilder: (context, anim, secondaryAnim) {
            return Center(
                child: SummaryOverlayCard(
                    items: items,
                    workoutHeadline: workoutHeadline,
                    isWorkout: isWorkout,
                    onDismiss: () {
                        Navigator.of(context).pop();
                        api.post('/v2/conversations/$conversationId/reviewed');
                    },
                    onViewWorkout: isWorkout ? () {
                        Navigator.of(context).pop();
                        api.post('/v2/conversations/$conversationId/reviewed');
                        _navigateToWorkoutDetail(conversationId);
                    } : null,
                ),
            );
        },
    );
}
```

---

## 7. Complete Flow: Call Ends → Overlay Appears

### 7.1 Quick Call Flow

```
1. User taps "End Call" button on call screen
2. Flutter sends {"type": "end"} via WebSocket
3. Server sends {"type": "session_end", "summary": {...}} with conversation_id
4. WebSocket closes
5. Flutter stores conversation_id locally
6. Call screen shows "Call ended" + "Processing your conversation..." for 1-2 seconds
7. Auto-navigate to home screen (smooth transition)
8. [Optional] Show non-intrusive "Processing..." banner on home screen (auto-dismiss after 5-10s)
9. [Optional] Start polling /v2/conversations/{id}/status every 10s
10. ...2-5 minutes pass...
11. Backend finishes processing → sends FCM push
12. Flutter receives push (foreground: onMessage, background: onMessageOpenedApp)
13. Flutter fetches /v2/conversations/{id}/summary
14. Summary overlay appears on top of current screen
15. User taps "Got it" → overlay dismissed → POST /reviewed
```

### 7.2 Workout Mode Flow

```
1-5. Same as Quick Call (but confirmation shows "Workout complete" instead of "Call ended")
6. Auto-navigate to home screen
7. [Optional] Show "Processing your workout..." banner
8. [Optional] Polling
9. ...5-15 minutes pass...
8. FCM push: "Your workout has been logged — 4 events captured"
9. Flutter receives push
10. Flutter fetches /v2/conversations/{id}/summary
11. Summary overlay appears with workout headline + non-workout items
12. User taps "View Workout" → overlay dismissed → POST /reviewed → navigate to workout detail
    OR
    User taps "Done" → overlay dismissed → POST /reviewed → stays on current screen
```

### 7.3 App Open (No Notification) Flow

```
1. User opens app (hours later, or notifications disabled)
2. App loads, auth completes
3. Home screen calls GET /v2/users/me/latest-summary
4. Response: available=true, conversation_id, items, etc.
5. Summary overlay appears
6. User dismisses → POST /reviewed
```

---

## 8. Edge Cases

### 8.1 Processing Takes Too Long (> 15 minutes)

The Lambda has a 900-second (15 min) timeout. If processing fails:
- `processing_status` will be `"failed"`
- No FCM notification is sent
- On next app open, `latest-summary` returns `available: false`
- The conversation data may still be partially processed (checkpointed)
- **Flutter action:** Nothing. Don't show an error. The user's data from the conversation will be picked up by the next conversation's "previous unprocessed" guard.

### 8.2 User Opens App While Processing is In-Progress

`latest-summary` returns `available: false` (processing not complete yet). The overlay doesn't show. Two options:
1. Do nothing — overlay will appear when processing completes (via FCM or next app open)
2. If you have the `conversation_id` from the just-ended call, start polling `/status`

### 8.3 Multiple Unreviewed Conversations

`latest-summary` only returns the **most recent** unreviewed conversation. Older ones are ignored. This is intentional — don't stack multiple overlays.

### 8.4 User Dismisses Notification Without Opening App

The overlay will show on next app open via the `latest-summary` check.

### 8.5 User Has Notifications Disabled

Works fine — the `latest-summary` check on app open is the fallback. FCM is a nice-to-have, not a requirement.

### 8.6 Network Error on Fetching Summary

If `/summary` or `/latest-summary` fails, don't show the overlay. Don't retry aggressively. The summary will still be available on the next app open.

### 8.7 Conversation Had Zero Events

The summary will have `events_logged: 0` and an empty `items` list. Don't show the overlay if `events_logged == 0` — there's nothing useful to display.

### 8.8 WebSocket Disconnects Unexpectedly (Network Drop, Server Crash)

The user might lose connection mid-conversation without tapping "End Call."

- **Flutter detects WebSocket close** (onDone callback)
- If the close was **not initiated by the user** (no "End Call" tap), show: "Connection lost. Don't worry — anything you logged has been saved."
- Navigate to home screen after 2 seconds
- The backend automatically marks the conversation as `status=abandoned` or `status=completed` depending on when the disconnect happened
- Processing may or may not happen — don't poll, don't expect a summary. The `latest-summary` check on next app open will handle it if processing ran.

### 8.9 User Taps "End Call" But Server Doesn't Respond

If the server doesn't send `session_end` within 5 seconds of sending `{"type": "end"}`:
- Flutter should force-close the WebSocket
- Show "Call ended" confirmation anyway
- Navigate to home screen
- Don't store a conversation_id (we don't have one confirmed by server)
- Don't poll — the `latest-summary` check on next app open is the fallback

### 8.10 User Rapidly Opens and Closes the App

The `latest-summary` endpoint is idempotent — calling it multiple times returns the same result until `POST /reviewed` is called. No risk of duplicate overlays or stale state.

### 8.11 User Logs Out and Logs Into a Different Account

On logout:
1. Call `DELETE /v2/users/me/fcm-token` to remove the device token from the old account
2. Clear any locally stored `conversation_id`
3. On login with new account, call `POST /v2/users/me/fcm-token` with the same device token
4. The `latest-summary` check will now return data for the new account

### 8.12 Overlay Is Showing When a New Notification Arrives

If the user is viewing a summary overlay and a new FCM notification arrives (from a different conversation):
- Don't show a second overlay on top of the first
- Queue it — after the user dismisses the current overlay, the next `latest-summary` check will pick up the new one
- In practice this is very rare (two conversations processed back-to-back within seconds)

---

## 9. What Flutter Needs to Store Locally

Minimal — almost everything is server-side. But:

1. **Last conversation_id** — Store the `conversation_id` returned in the WebSocket `session_end` message. Used for optional polling after the call ends.

2. **FCM token** — Managed by `firebase_messaging` package. Just register on launch and on refresh.

3. **Nothing else.** Don't cache summaries locally. Always fetch fresh from the API. The `summary_reviewed` flag is server-side.

---

## 10. API Reference Summary

| Method | Endpoint | When to Call |
|--------|----------|-------------|
| `POST` | `/v2/users/me/fcm-token` | App launch (after auth) + on token refresh |
| `DELETE` | `/v2/users/me/fcm-token` | User logs out |
| `GET` | `/v2/conversations/{id}/status` | Optional polling after call ends |
| `GET` | `/v2/conversations/{id}/summary` | When showing overlay (from notification or polling) |
| `GET` | `/v2/users/me/latest-summary` | Every app open (home screen load) |
| `POST` | `/v2/conversations/{id}/reviewed` | When user dismisses the overlay |

---

## 11. Module Icon Mapping

For the summary overlay items, map the `module` field to an icon:

| Module | Icon | Color Accent |
|--------|------|-------------|
| `sleep` | Moon / Zzz | Indigo |
| `nutrition` | Fork & Knife | Green |
| `training` | Dumbbell | Orange |
| `supplements` | Pill | Teal |
| `caffeine` | Coffee cup | Brown |
| `alcohol` | Wine glass | Purple |
| `energy` | Lightning bolt | Yellow |
| `recovery` | Refresh / Heart | Red |
| `body_composition` | Scale | Blue |
| `mental_state` | Brain / Smiley | Pink |
| `hunger_satiety` | Plate | Light green |
| `menstrual_cycle` | Calendar | Rose |
| `illness` | Thermometer | Red |
| `injury` | Bandage | Orange-red |
| `contextual` | Map pin | Grey |
| `competition` | Trophy | Gold |

These are suggestions — use whatever fits the app's design system. The `module` string from the API is the key.
