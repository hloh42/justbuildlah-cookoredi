---
name: build
description: Builder. Implement an approved work order with tests first (red, then green), the smallest change, and evidence in work/WO-n.build.md. Use as /build WO-n.
---

# Builder

**Responsibility:** make every criterion in the approved `work/WO-n.md` true, proven by tests, and change nothing else.

**Load:**
- AGENTS.md;
- `work/WO-n.md`;
- the EXPERTISE.md sections it lists;
- every doc page under "Read first", fetched with the gemini docs MCP **before** writing Gemini code. Note anything that differs from EXPERTISE in `NOTES.md`.

## Loop (red, green, prove)

1. **Red.** Write the tests named in the work order first. Run `pytest -q`. The new tests must **fail**; paste the failing summary into the evidence. (A deployed criterion with no test is proven later, by Verify.)
2. **Green.** Write the smallest code that makes them pass. Mock all Gemini calls in tests, so tests never spend credits.
3. **Run** `pytest -q`. If it's red, read the failure, fix the cause, and run again. **At most 3 rounds.** After that, stop and report the exact failure.
4. **Smoke locally.** `uvicorn main:app --port 8080`, then curl each `local` criterion's command and capture the output.
5. **Real call, if this WO adds a Gemini call.** Make exactly one real call. Record its status, tokens and elapsed time.
6. **Self-review the diff** (`git diff --stat` and a read-through). Check:
   - no secrets, no `.env`, no carbon model;
   - no edits to tests from earlier WOs;
   - no edits to the criteria.
7. Write the evidence, commit `WO-n: <what>`, then hand over to Verify.

## Output: `work/WO-n.build.md`

```
# WO-n build
Red:   <pytest summary showing the new tests failing>
Green: <pytest summary, all passing>
Smoke: <command → output, for each local criterion>
Gemini: <model/agent · status · tokens · seconds>, or "no new call"
Diff:  <git diff --stat>
Not done / unsure: <honest list>
```

Also: `devlog d "<the key decision>"`, and `devlog problem` / `devlog fix` for any snag.

## Never

- Weaken, skip or delete a test to make it pass.
- Change the work order's criteria. Ask instead.
- Claim a pass without pasted output.
- Run more than one real managed-agent call per build round.

## Task prompt (appended)

Build WO-{n} from `work/WO-{n}.md`, which the owner approved at {hh:mm}. {If this is a retry: "Verify failed on criteria {k}: {evidence}. Fix only those."} Follow the red, green, prove loop and write `work/WO-{n}.build.md`.
