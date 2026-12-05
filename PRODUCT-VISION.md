# Cook Oredi: product vision

Working title; rename freely.

## The promise

For a solo builder away from their desk: say what you want in a voice note, get back a code change that **proves** it works, and accept it with one tap.

## Pitch and voice (the whimsy layer, JustBuildLah theme)

**Name: Cook Oredi? 🍳** *Shout your order. It only comes out when it's cooked oredi.* ("Oredi" is Singlish for "already".) Repo and service slug: `cook-oredi`.

**The metaphor:** order code the way you order kopi. You shout your order across a noisy kopitiam, uncle repeats it back, the kitchen cooks it, and auntie taste-tests it. It only leaves the kitchen if it's exactly what you ordered.

| Kopitiam | Tapau | Gemini role |
|---|---|---|
| You shout your order | A voice note from anywhere | ticket writer · `gemini-4-hydrogen` (audio) |
| Uncle repeats it back | 3 checkable criteria | ticket writer · structured output |
| The kitchen cooks | The agent builds, tests first | managed builder · `antigravity-preview-09-2026` |
| Auntie checks: "Cook oredi or not?" | A probability for each criterion | checker · `gemini-decision-1` |
| "Cook oredi!" → tapau to go | PASS → Accept → patch or PR | owner gate |
| Wrong order goes back to the kitchen | FAIL, nothing applied | PASS rule in code |

**Microcopy for the UI.** Use one Singlish line per screen, with plain English right under it for the judges:

| Screen | Singlish line | Plain English underneath |
|---|---|---|
| Record button | "Order lah 🎙" | Hold to talk |
| Upload | "Got voice note already?" | Upload audio |
| Ticket card | "Uncle repeat your order:" | Your 3 criteria |
| Approve button | "Ok, cook!" | Approve |
| Change button | "Change order" | Edit the ticket |
| Building | "Cooking… 🔥 2:31" | Building · elapsed · tokens |
| Checker | "Cook oredi or not?" | One bar per criterion: Oredi · 94% / Not yet · 12% |
| PASS | "Cook oredi! Confirm plus chop ✅" | — |
| Accept | "Tapau! 🥡" | Accept |
| Reject | "Don't want liao" | Reject |
| FAIL | "Alamak, not cooked yet. Criterion 3 only 12%." | Never left the kitchen; nothing applied |
| Rate limited (429) | "Wah, kitchen full. Wait a while." | — |
| No passcode (401) | "Who you? Need passcode." | — |

**Taglines:**
- "Code-o kosong: zero bugs, or it doesn't leave the kitchen."
- "Cook oredi or not? Now you know, with a number."
- "No vibe coding. Just build lah."

**Rule:** the whimsy is the skin, never the substance. Every screen must still show plainly what was asked, what was built, the test result and the probabilities.

## The problem

AI agents write code fast. On a phone, though, you can't read a diff, so you either trust blindly or wait until you're back at a desk. The missing piece is **evidence you can judge in five seconds**: what was asked, what was built, which checks passed, and how sure an independent grader is.

## What makes it "beyond vibe coding"

1. **Criteria first.** The request becomes 3 testable acceptance criteria *before* any code exists.
2. **Builder and grader are separate.** A managed agent builds; a different model grades each criterion. The builder can't mark its own homework.
3. **Calibrated, not vibes.** The grader returns a probability for each criterion, not "looks good".
4. **A human owns the last step.** Nothing is applied without Accept. A refused change leaves the project untouched.

## The flow

```
voice note ─► ticket writer ─► [owner: Approve] ─► managed builder ─► checker ─► [owner: Accept / Reject]
             gemini-4-hydrogen                     antigravity agent  gemini-decision-1
             audio → 3 criteria                    tests first, then  P(met) per criterion
                                                   code, run tests    + test exit code
```

Ticket states: `draft → planned → building → checking → passed | failed → accepted | rejected`.

## Entrypoints: send a voice note from wherever you are

One intake contract, several doors. Every door turns its input into the same call, `intake(audio_bytes, mime, source, reply_to)`, which creates the ticket. Every later step (Approve, the result, Accept or Reject) goes back to the **same door** the ticket came from.

| Door | How the voice note arrives | Gates (Approve, Accept, Reject) | When |
|---|---|---|---|
| **Web page** (the Cloud Run URL) | Hold-to-talk (`MediaRecorder`), **or upload any audio file**: a phone recorder, an exported voice message | Buttons on the card | WO-2. Required: the judges use this door. |
| **Telegram bot** (a new bot made today with BotFather) | A normal Telegram voice message (OGG/Opus), received by a Cloud Run webhook | Inline keyboard buttons on the bot's reply | WO-2b, a stretch: only if WO-2 is done by 12:00. It's the first thing cut. |
| Later, not today | Live talk-back (the Gemini Live API), WhatsApp, email | — | — |

## Ease of use (built into WO-2 to WO-4)

- **"Try a sample order":** one button that sends a prepared text order, for anyone who can't or won't speak (a noisy hall, mic permission denied, judges).
- **Read-only demo without the passcode:** anyone can open a recorded run, clearly labelled "recorded run", to see the full card. Only spending actions need the passcode.
- **"Change order":** edit or delete a criterion before Approve.
- **Honest waiting:** "Cooking… usually 2–4 min", with the elapsed time and tokens, so people know to stay.
- **Errors in plain words,** with one retry button. Never a stack trace.
- **Text fallback everywhere,** large tap targets, and contrast that reads in sunlight.

## Runtime agents inside Cook Oredi (each has its own prompt)

These are the product's roles. Their prompts live in code under `app/prompts/` with the same names, so a judge can read them.

### ticket-writer (`gemini-4-hydrogen`, audio in, structured JSON out)

System prompt:
> You turn a short spoken request from a software builder into a ticket for a small Python library. Write a title of at most 8 words, a one-sentence summary, and exactly 3 acceptance criteria. Each criterion must be one sentence that a unit test can check, with concrete inputs and outputs where possible. Never invent requirements the speaker didn't imply. If the request is too vague to test, still write 3 criteria, and set `needs_clarification` to a one-line question.

Task prompt (appended for each ticket): `Spoken request attached (audio). Repository: {demo_repo_url}. Existing modules: {module_list}.`

### managed-builder (`antigravity-preview-09-2026`, `environment="remote"`, `background=True`)

System prompt:
> You are the builder for one ticket in a Python repo. Work in this order and do not skip steps.
> 1. Clone the repo given in the task.
> 2. For each acceptance criterion, write a pytest test first, in `tests/test_ticket_{id}.py`.
> 3. Run the new tests and confirm they fail.
> 4. Write the smallest code that makes them pass.
> 5. Run the full test suite.
>
> Never edit or delete existing tests. Never change the criteria. Reply with JSON only: `{"summary", "diff", "test_command", "test_exit_code", "test_output", "red_then_green": true|false}`.

Task prompt (appended): `Ticket {id}: {title}. Criteria: 1) … 2) … 3) …. Repo: {demo_repo_url}.` For the checker test only, add: `Checker test: skip criterion 3.`

### checker (`gemini-decision-1`, Decisions API, one `noul` question per criterion)

The instructions for each question:
> Given the acceptance criterion, the code diff and the test output below, is this criterion fully met by the change? Answer yes only if the diff implements it AND a test exercises it AND that test passed.

Input for each question: the criterion, the diff and the test output.

**PASS rule (enforced in code, not by a model):** `test_exit_code == 0` AND every P(yes) ≥ 0.80. Anything else is FAIL, naming the weakest criterion.

## Milestones (each becomes one work order through the ship loop)

| WO | Milestone | Timebox | It counts only when, on the deployed URL unless noted |
|---|---|---|---|
| WO-0 | **Spike:** one managed-agent call adds `slugify` with tests to `cook-oredi-demo-target`, returning the JSON evidence | 10:45–11:15 | (local) the JSON parses, `test_exit_code` is 0, and the elapsed time and tokens are recorded. **Gate:** if it fails, switch to the fallback. |
| WO-1 | Skeleton live | –11:35 | The page loads on a phone, and `/healthz` returns ok |
| WO-2 | Voice to ticket | –12:00 | A 10-second voice note gives exactly 3 testable criteria, the passcode is enforced, and tokens are shown |
| WO-2b | *Stretch:* Telegram door. A voice message to the bot creates the same ticket, and Approve, Accept and Reject work as inline buttons | only if WO-2 is done by 12:00, max 40 min | A voice message gives a ticket reply with an Approve button. A forged webhook without the secret header gets 401. |
| (lunch) | Optional: the owner's own ticket system builds one small, self-contained piece | 12:00–13:00 | — |
| WO-3 | Builder | 13:00–14:15 | A spoken ticket reaches "built" with a diff and green tests, and a second concurrent run gets 429 |
| WO-4 | Checker and Accept | –14:45 | A normal ticket PASSes with all bars ≥ 0.80. The checker-test ticket FAILs on criterion 3. The timeline shows every state. |
| WO-5 | Ship | 14:45–15:25 | Two recorded runs, a README, a LICENSE, a clean secret scan, a public repo and a ≤3-minute video |

**Cut lines, used only if a timebox is blown:** a PR on Accept becomes a patch download; voice input becomes text input; the managed agent becomes `gemini-4-hydrogen` with code execution on a single file.

## Demo story (the video)

| Time | Content |
|---|---|
| 0:00–0:10 | Phone: a spoken request, then a green PASS card |
| 0:10–0:25 | The problem |
| 0:25–1:30 | One run, live |
| 1:30–2:05 | The checker test is refused, with its bars shown |
| 2:05–2:35 | Architecture, with each Gemini role named, and "built today with Antigravity through the same plan, build, verify loop" |
| 2:35–2:50 | Numbers: minutes and tokens |
| 2:50–3:00 | URL and repo |

## Fallback: Voice Recall (if the WO-0 gate fails)

Record or upload voice notes. `gemini-3.5-transcribe` makes timestamped transcripts. You ask a question, and the player jumps to the moment. It uses the same skeleton, deploy and loop.

## Not in scope today

Logins and accounts, a database, multiple repos, mobile apps, split tickets, retries beyond what the loop allows.
