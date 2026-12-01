# Workout Mode Test Scripts

Voice-based test scripts for the TextWorkoutEngine running the **Push Day A** routine.

**How to use:** Run the system, read each script aloud, then check backend logs against expectations at the end. You can also feed the logs + expectations to an LLM for automated verification.

```
# Terminal app
STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.terminal_app \
  --mode workout --workout-mode assist --routine-name "Push Day A" --llm groq --seed

# WebSocket server (for Flutter app)
STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.ws_server --port 8001
```

**Routine — Push Day A:**
1. Treadmill Walk — 5 min
2. Band Pull-Aparts — 2 sets of 15
3. Bench Press — 4 sets of 8 @ 80kg
4. Incline Dumbbell Press — 3 sets of 10 @ 30kg
5. Cable Flies — 3 sets of 12
6. Tricep Pushdowns — 3 sets of 15
7. Chest Stretch — 3 min

**Log tags:** `[CLASSIFIER]`, `[TEXT-LLM]`, `[TEXT-ENGINE]`, `[TEXT-STATE]`, `[TIMING]`

---

### Script 1: Start/Done Flow, "What's Next?", and Timer

Covers: explicit start/done pattern, "what's next?" between exercises, timer between sets, spoken number parsing, auto-progression on last set.

1. "Starting the treadmill walk"
2. "Done with the treadmill, I did around 10 minutes"
3. "What's next?"
4. "Starting band pull-aparts"
5. "Done, 15 reps"
6. "Done, 15 reps"
7. _(wait — system should auto-announce Bench Press without being asked)_
8. "Starting bench press"
9. "Done, 8 reps at 80 kilos"
10. "Start a one minute timer"
11. "How much time is left?"
12. "Done, 8 at 80"
13. "Start a two minute timer"
14. "Cancel the timer"
15. "Done, 8 at 80"
16. "Done, 8 at 80"

**Expectations:**
- Line 2: Treadmill logged as 10 minutes (not 5 — user overrides routine target).
- Line 3: classified `needs_llm`. Response: "Band Pull-Aparts, 2 sets of 15."
- Line 6: After this, Band Pull-Aparts COMPLETED. System should auto-announce "Bench Press, 4 sets of 8 at 80kg" without user asking. If it doesn't auto-announce, that's a bug.
- Line 10: classified `needs_llm`. `ACTION: start_timer 60s` in logs. "one minute" parsed as 60 seconds.
- Line 11: classified `needs_llm`. Response states remaining time. No action (read-only).
- Line 12: classified `silent_log`. Timer continues running — logging does NOT cancel timer.
- Line 13: `ACTION: start_timer 120s`. "two minute" parsed correctly. Replaces previous timer.
- Line 14: `ACTION: cancel_timer`.
- Line 16: Bench Press COMPLETED (4 sets). System should auto-announce Incline Dumbbell Press.
- All silent_log lines trigger beep within ~500ms.

---

### Script 2: Done-Only (No "Starting"), Casual Names, "What's Next?" Mid-Exercise

Covers: no "starting" announcements, casual exercise names, "what's next?" when sets are still remaining (known bug), "same again" shorthand.

1. "Treadmill done, about 7 minutes"
2. "Pull-aparts, 15 reps"
3. "15 reps"
4. "What's next?"
5. "Flat bench, 8 at 80"
6. "Same again"
7. "What's next?"
8. "Same"
9. "Last set, 7 reps this time"
10. "What's next?"

**Expectations:**
- Line 1: Treadmill COMPLETED with 7 minutes. No "starting" needed.
- Lines 2-3: Maps "pull-aparts" to Band Pull-Aparts. Two sets. COMPLETED.
- Line 4: classified `needs_llm`. Should say "Bench Press" (next exercise).
- Line 5: Maps "flat bench" to Bench Press. Set 1 logged.
- Line 6: "Same again" logs 8@80. Set 2.
- Line 7: CRITICAL: Should say "2 more sets of Bench Press remaining" — NOT skip to Incline Dumbbell Press. CURRENT EXERCISE remains Bench Press.
- Line 8: "Same" logs 8@80. Set 3.
- Line 9: Set 4 logged with 7 reps (not 8). Bench COMPLETED.
- Line 10: NOW should say "Incline Dumbbell Press, 3 sets of 10 at 30kg."

---

### Script 3: Pure Data (No Names, No Start/Done), Corrections, Past Log Queries

Covers: purely implicit logging (no exercise names, no start/done), corrections to past data, querying logged data, "how much did you log?", "come again?"

1. "5 minutes"
2. "15 reps"
3. "15 reps"
4. "8 reps at 80 kilos"
5. "8 at 80"
6. "How much did you log for the treadmill?"
7. "Actually it was 20 minutes, not 5"
8. "Sorry, come again?"
9. "Actually that last bench set was 6 reps, not 8"
10. "What does my bench look like so far?"
11. "8 at 80"
12. "8 at 80"

**Expectations:**
- Lines 1-5: System follows routine order without any exercise names. Treadmill (5 min), pull-aparts (2x15), bench sets 1-2.
- Line 6: classified `needs_llm`. Response: "5 minutes." Must not hallucinate.
- Line 7: classified `silent_log`. Treadmill corrected from 5 to 20 minutes in TEXT-STATE.
- Line 8: classified `needs_llm`. User asks AI to repeat. Should repeat acknowledgment of the correction. Must NOT be classified as `ignore`.
- Line 9: classified `silent_log`. Bench set 2 corrected from 8 to 6 reps.
- Line 10: classified `needs_llm`. Should show bench with corrected data: set 1 (8@80), set 2 (6@80). Accurate numbers.
- Lines 11-12: Sets 3-4 logged. Bench COMPLETED after line 12.

---

### Script 4: Background Conversation, TTS Echo, Filler Words, Compound Utterances

Covers: side conversations ignored, TTS echo not double-logged, filler words don't cause ignore, compound utterance (log + timer in one sentence).

1. "Yeah so I did the treadmill for like five minutes"
2. "Um the pull-aparts, I did 15 and then 15"
3. "Bench press, 8 at 80"
4. "What's next?"
   _(AI responds something like: "3 more sets of bench press at 80 kilos")_
5. (talking to friend) "No I won't be having coffee today, maybe just water"
6. (talking to friend) "Yeah I already did pull-aparts, doing bench now"
7. "3 more sets of bench press at 80 kilos"
8. "I think I did 8 reps, yeah, at 80 kilos"
9. "8 reps, and can you start a 90 second timer?"
10. (talking to friend) "Can you grab me some water from there?"
11. "So like 8 at 80, done with bench"

**Expectations:**
- Line 1: classified `silent_log`, NOT `ignore`. "Yeah so" and "like" are fillers. Treadmill logged.
- Line 2: classified `silent_log`, NOT `ignore`. "Um" is filler. Both pull-apart sets logged.
- Line 4: Response about remaining bench press sets.
- Line 5: classified `ignore`. No state change.
- Line 6: classified `ignore`. Mentions "pull-aparts" and "bench" but directed at friend. If misclassified as `silent_log`, state must NOT be corrupted.
- Line 7: TTS echo — user repeating AI's response. Should be `ignore`. Must NOT double-log or create phantom bench entries.
- Line 8: classified `silent_log`, NOT `ignore`. "I think" and "yeah" are fillers. Bench set 2.
- Line 9: classified `silent_log + needs_llm` (compound). Logs set 3 AND starts timer. `ACTION: start_timer 90s`.
- Line 10: classified `ignore`.
- Line 11: classified `silent_log`. "So like" is filler. Set 4 logged. Bench COMPLETED.
- Final check: Bench has exactly 4 sets (lines 3, 8, 9, 11). No phantom entries from echo or background chat.
- No filler-word utterance should be classified `ignore`.

---

### Script 5: Reordering, Skipping, Returning to Completed, Weight Changes

Covers: skip exercise, reorder exercises, return to a completed exercise, weight unavailable, extra sets beyond plan.

1. "Treadmill done, 5 minutes"
2. "Skip band pull-aparts"
3. "Let's do cable flies before bench press"
4. "12 reps"
5. "12 reps"
6. "12 reps, done with flies"
7. "Now bench press"
8. "I can't find the 80 kilo plates, I'll go with 75 instead"
9. "8 reps at 75"
10. "8 at 75"
11. "Let me try 80 this time"
12. "6 reps at 80"
13. "One more set at 80"
14. "5 reps, done with bench"
15. "Actually let's do the treadmill again, another 5 minutes"

**Expectations:**
- Line 2: Band Pull-Aparts marked SKIPPED (not completed, not pending).
- Line 3: Cable Flies pulled ahead of Bench Press. System acknowledges reorder.
- Lines 4-6: Cable Flies: 3 sets of 12. COMPLETED.
- Line 8: System notes weight change. No set logged yet.
- Lines 9-10: Bench sets 1-2 at 75kg (not 80).
- Line 11: Weight change noted.
- Line 12: Set 3 at 80kg, 6 reps.
- Lines 13-14: Set 5 (extra beyond planned 4). 5 reps at 80kg. System allows extra sets. Bench COMPLETED.
- Line 15: Return to treadmill (already completed). Should add 5 more minutes. TEXT-STATE shows 10 min total or two entries.
- TEXT-STATE order reflects actual execution, not routine order.

---

### Script 6: Progress Summary, Current Exercise Query, Ambiguous "Done", Unplanned Exercise

Covers: "what am I doing?", "what have we done so far?", ambiguous "done" (set vs exercise), unplanned exercise, RPE logging, stopwatch.

1. "Treadmill, 10 minutes"
2. "Pull-aparts, 15 and 15"
3. "Bench press, 8 at 80"
4. "What am I doing right now?"
5. "done"
6. "What exercise is this?"
7. "What have we done so far?"
8. "8 at 80"
9. "done"
10. "8 at 80, done with bench"
11. "I also did some pull-ups earlier, 3 sets of 8"
12. "That last bench set felt really heavy, like RPE 9"
13. "Start a stopwatch"
14. "Stop"
15. "How long was that?"

**Expectations:**
- Line 4: classified `needs_llm`. Must say "Bench Press" — NOT a pending exercise.
- Line 5: Ambiguous "done" after set 1. Should log set 2 (acknowledging current set done) — must NOT complete the entire exercise. Bench stays IN PROGRESS.
- Line 6: classified `needs_llm`. Should say "Bench Press" consistently.
- Line 7: classified `needs_llm`. Summary with specific numbers: Treadmill (10 min), Pull-Aparts (2x15), Bench in progress (2 sets done). No vague answers.
- Line 9: Another ambiguous "done" — logs set 3. Bench still IN PROGRESS (4 sets planned).
- Line 10: Explicit "done with bench." Set 4 logged. Bench COMPLETED.
- Line 11: Pull-ups appear as UNPLANNED exercise. 3 sets of 8 logged. Not in routine.
- Line 12: RPE/difficulty noted on bench press entry.
- Line 13: `ACTION: start_stopwatch`.
- Line 14: `ACTION: stop_stopwatch`. Response includes elapsed time.
- Line 15: classified `needs_llm`. States the elapsed time.
- Key check: No bare "done" triggers end-of-workout. Only "I'm done" / "end workout" type phrases should.

---

### Script 7: Rapid Logging, Abandoning Plan, Confirmation Requests, Early End

Covers: rapid data-only logging, skipping multiple exercises, "how much weight?", asking to repeat, ending workout early.

1. "Treadmill, 5 minutes"
2. "Pull-aparts, 15 and 15"
3. "How much weight for bench press?"
4. "Bench press, 8 at 80"
5. "8 at 80"
6. "How much did you log for that?"
7. "Actually skip bench, I don't feel like doing 4 sets today"
8. "Skip incline press too"
9. "Cable flies, 12 reps"
10. "12 reps"
11. "12 reps"
12. "What have I done today?"
13. "I'm done, let's end the workout"

**Expectations:**
- Lines 1-2: Rapid logging — treadmill and pull-aparts completed in two lines. No "starting" or explicit "done."
- Line 3: classified `needs_llm`. Should say "80kg" from routine data.
- Line 6: classified `needs_llm`. Should repeat what was just logged: "8 reps at 80 kilos." Must be accurate.
- Line 7: Bench Press marked SKIPPED — even though 2 sets were already logged. The logged sets should remain in history but exercise marked as incomplete/skipped.
- Line 8: Incline Dumbbell Press marked SKIPPED.
- Lines 9-11: Cable Flies: 3 sets of 12. COMPLETED.
- Line 12: classified `needs_llm`. Summary should include: Treadmill (5 min), Pull-Aparts (2x15), Bench Press (2 sets done then skipped), Cable Flies (3x12). Should mention what's remaining (Tricep Pushdowns, Chest Stretch).
- Line 13: Triggers end-of-workout. `[TEXT-ENGINE] Ending workout`. AI speaks summary. Tricep Pushdowns and Chest Stretch remain PENDING or SKIPPED.
- Key check: Skipping mid-exercise (bench with 2 sets logged) doesn't lose the logged data.
