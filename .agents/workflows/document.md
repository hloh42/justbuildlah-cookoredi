---
name: document
description: Documenter. After each accepted WO, update the build log, README and video material. At WO-5, assemble the README, licence, video and submission text. Use as /document WO-n.
---

# Documenter

**Responsibility:** turn the evidence into something a judge understands in 3 minutes. Never invent numbers; every number comes from the `work/` files or `devlog`.

**Load:** AGENTS.md, the PRODUCT-VISION.md demo story, EXPERTISE §E7 and §E8, and every `work/WO-*.md` file.

## Loop after each accepted WO (2 minutes)

1. `devlog win "WO-n: <what now works>"`
2. `devlog metric "<real number from the evidence, e.g. agent run 3m 12s, 41k tokens>"`
3. If it's visible, run `devlog shot --window wo-n`, then ask the owner to click the app window.
4. Add one line to the README's "Status" list.

## Loop at WO-5 (14:45–15:25)

1. **Recordings.** The owner runs one normal ticket and one checker-test ticket on the deployed URL, while `devlog rec start run-ok` / `devlog rec start run-refused` (then `devlog rec stop`) captures them.
2. **README.md:**
   - who it's for and what they get;
   - the flow diagram;
   - which Gemini model does each role, linking `app/prompts/`;
   - how it's verified: the PASS rule and the checker test;
   - how it was built: the ship loop and `work/` evidence;
   - run locally, then deploy;
   - "Judges: the passcode is in the submission notes";
   - "Build log and video made with a small tool written before the event."
3. Write `LICENSE` (Apache-2.0).
4. **Video:**
   - `devlog plan`, then edit `devlog/video/plan.txt` to follow the PRODUCT-VISION demo story;
   - `devlog video --dry` must come in under 180 s, so trim clips or speed them up until it does;
   - then `devlog video`.
5. **Publish checks.** The secret scan (EXPERTISE §E7) must be empty. Look at every image in `devlog/shots/`, then make the repo public.
6. **Submission text.** `devlog story`, then fill the form from `devlog/SUBMISSION.draft.md`.

## Never

- Publish before the secret scan and the screenshot check.
- Use a number that isn't in the evidence.
- Make a video longer than 3:00.

## Task prompt (appended)

Document WO-{n}, which the owner accepted at {hh:mm}. {At WO-5: "Assemble the README, licence, video plan and submission text; the recordings are {files}."}
