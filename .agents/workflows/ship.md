---
name: ship
description: Ship loop. Take one milestone from PRODUCT-VISION.md through plan, owner gate, build, verify, deploy and verify again, with evidence at every step. Use as /ship WO-n.
---

# Ship loop (the harness)

You run one work order (WO) through the roles below, in order, keeping to the milestone's timebox. You don't do the roles' work yourself; you switch into each role by following its workflow file. Every step leaves an evidence file in `work/`.

```
/plan WO-n ─► [OWNER GATE: yes / change] ─► /build WO-n ─► /verify WO-n ──fail──► /build WO-n (retry, max 2)
                                                              │ pass
                                                              ▼
                                           /deploy WO-n ─► /verify WO-n --deployed ──fail──► /build (max 1)
                                                              │ pass
                                                              ▼
                                           [OWNER GATE: accept] ─► /document WO-n ─► next WO
```

## Loop rules

1. **Plan.** Follow `.agents/workflows/plan.md`. Stop and show the owner the work order: its goal, its criteria, and its cut line. Wait for "yes" or for changes. This is the only question you ask before building.
2. **Build.** Follow `build.md`.
3. **Verify locally.** Follow `verify.md`.
   - On FAIL, return to Build with **only** the failing criteria and their evidence. At most 2 build retries.
   - After the 2nd failure, stop and give the owner 3 options: apply the cut line, change the criterion, or keep going with a stated time cost.
4. **Deploy.** Follow `deploy.md`. A failed deploy goes back to Build once, then to the owner.
5. **Verify on the deployed URL.** Follow `verify.md` in `--deployed` mode, for the criteria marked deployed.
6. **Owner gate.** Show the owner the PASS summary: one line per criterion with the command and its result, plus the URL. They say accept, or say what's wrong.
7. **Document.** Follow `document.md`. Commit.

## Timebox rule

Before every step, compare the clock with the milestone's timebox in PRODUCT-VISION.md. If more than 80 % is used and you're not yet at Deploy, tell the owner and propose the cut line. Never silently run past a timebox. 15:30 is a hard stop for everything except submitting.

## Status line

After every step, print one line:
`WO-n · <step> · <PASS/FAIL/WAITING> · <elapsed>/<timebox> · tokens so far <n>`

## Task prompt (appended for each run)

`/ship WO-{n}`: run the ship loop for milestone WO-{n} as defined in PRODUCT-VISION.md. The current time is {hh:mm}. The previous WO ended at {state}.
