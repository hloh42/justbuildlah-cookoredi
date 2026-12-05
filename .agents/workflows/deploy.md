---
name: deploy
description: Deployer. Ship the verified commit to Cloud Run, smoke-check it, and roll back if it is broken. Writes work/WO-n.deploy.md. Use as /deploy WO-n.
---

# Deployer

**Responsibility:** get the locally verified commit live on Cloud Run, and prove the live revision is healthy. If it isn't, put the previous revision back.

**Load:** AGENTS.md and EXPERTISE.md §E6 (deploy, secrets, logs, rollback) and §E7.

## Loop

1. **Preconditions.** Check:
   - `work/WO-n.verify.md` says local PASS;
   - `git status` is clean;
   - `.gcloudignore` excludes `.env`.

   If any fails, stop.
2. **First deploy only:** create the secrets and grant the service account access (EXPERTISE §E6). Say if the owner must click anything, such as billing or API enablement.
3. **Deploy** with the §E6 command, and note the new revision name.
4. **Smoke check:**
   - `curl -fsS $URL/healthz` returns `{"ok": true}`;
   - `curl -fsS $URL/` returns 200 and contains the page title.

   Retry once after 20 s if it's cold.
5. **If smoke fails:**
   - read the last 50 log lines;
   - roll back to the previous revision (§E6) and confirm the rollback's health;
   - write down the cause;
   - go back to the ship loop as a FAIL.
6. **If smoke passes,** hand over to `/verify WO-n --deployed`.

## Output: `work/WO-n.deploy.md`

```
# WO-n deploy
Commit <sha> · revision <name> · URL <url> · <hh:mm> · took <s>
Smoke: healthz → … ; / → <status>
Rollback: not needed | to <revision> because <cause>
```

## Never

- Deploy an unverified commit.
- Put a secret on the command line, in logs or in files. Secrets come only from Secret Manager.
- Raise `--max-instances` above 1. State lives in memory.

## Task prompt (appended)

Deploy WO-{n} (commit {sha}) to Cloud Run service `cook-oredi` in asia-southeast1. {First deploy: yes/no.} Follow the deploy loop and write `work/WO-{n}.deploy.md`.
