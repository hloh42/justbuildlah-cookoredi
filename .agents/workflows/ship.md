---
name: ship
description: Ship loop. Take one milestone from PRODUCT-VISION.md through plan, owner gate, build, verify, deploy and verify again, with evidence at every step. Use as /ship WO-n.
---

# Ship loop (the harness)

You run one work order (WO) through the roles below, in order, keeping to the milestone's timebox. You don't do the roles' work yourself; you switch into each role by following its workflow file. Every step leaves an evidence file in `work/`.

```
/plan WO-n ─► [OWNER GATE 1: yes / change] ─► /build WO-n (staging branch) ─► /verify WO-n (isolated subagent, local) ──fail──► /build WO-n (retry, max 2)
                                                                                 │ pass
                                                                                 ▼
                                                              /deploy WO-n (cook-oredi-staging) ─► /verify WO-n --deployed (isolated subagent, staging URL) ──fail──► /build (max 1)
                                                                                 │ pass
                                                                                 ▼
                                                              [OWNER GATE 2: accept & promote] ─► merge staging→main + promote exact image to cook-oredi ─► /document WO-n ─► next WO
```

## Loop rules

1. **Plan.** Follow `.agents/workflows/plan.md`. Stop and show the owner the work order: its goal, its criteria, and its cut line. Wait for "yes" or for changes. This is the only question you ask before building.
2. **Build.** Follow `build.md` on the `staging` branch.
3. **Verify locally (isolated subagent).** Spawn a fresh isolated `verifier` subagent with `verify.md` as its system prompt and only `AGENTS.md`, `PRODUCT-VISION.md`, `work/WO-n.md`, and the commit SHA (no builder context). Confirm after it finishes that `git status --porcelain` shows no code/test edits.
   - On FAIL, return to Build with **only** the failing criteria and their evidence. At most 2 build retries.
   - After the 2nd failure, stop and give the owner 3 options: apply the cut line, change the criterion, or keep going with a stated time cost.
4. **Deploy to Staging.** Follow `deploy.md` to deploy `staging` to `cook-oredi-staging` (`--min-instances 0`, `--max-instances 1`, `--no-cpu-throttling`). A failed staging deploy goes back to Build once, then to the owner. (Skipped for local-only spikes like WO-0.)
5. **Verify on Staging (isolated subagent).** Spawn a fresh isolated `verifier` subagent in `--deployed` mode against the `cook-oredi-staging` URL.
6. **Owner gate 2 (Accept & Promote).** Show the owner the PASS summary: one line per criterion with the command and its result, plus the `cook-oredi-staging` URL. Only after they say accept:
   - Fast-forward merge `staging` → `main` and push `origin/main`.
   - Promote the **exact verified container image** from `cook-oredi-staging` to `cook-oredi` prod (`--min-instances 1`, `--max-instances 1`, `--no-cpu-throttling`) and run a quick prod `/healthz` check.
7. **Document.** Follow `document.md`. Commit.

## Timebox rule

Before every step, compare the clock with the milestone's timebox in PRODUCT-VISION.md. If more than 80 % is used and you're not yet at Deploy, tell the owner and propose the cut line. Never silently run past a timebox. 15:30 is a hard stop for everything except submitting.

## Status line

After every step, print one line:
`WO-n · <step> · <PASS/FAIL/WAITING> · <elapsed>/<timebox> · tokens so far <n>`

## Task prompt (appended for each run)

`/ship WO-{n}`: run the ship loop for milestone WO-{n} as defined in PRODUCT-VISION.md. The current time is {hh:mm}. The previous WO ended at {state}.
