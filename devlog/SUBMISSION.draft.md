# Cook Oredi?

Shout your order. It only comes out when it's cooked oredi.

<!-- Draft written by `devlog story` at 15:08 from devlog/log.jsonl. Copy it to SUBMISSION.md and edit that file: the next `devlog story` overwrites this draft. -->

## Inspiration
_Nothing logged yet. Add one with `devlog idea "…"`._

## What it does
<!-- Two or three sentences: who it is for, what they can do now, and what makes it different. -->
- WO-0: managed-agent spike verified on hloh42/cook-oredi-demo-target
- WO-1: skeleton verified on cook-oredi-staging and promoted to cook-oredi prod
- WO-2: voice/audio/text intake verified on staging
- WO-3+4+5: Dark Factory promoted to cook-oredi prod (rev cook-oredi-00002-gwq) with 24 passing tests and hardened security

## How we built it
- WO-0 spike: use environment.sources repository mount + agent_config.max_total_tokens + explicit environments.delete cleanup
- WO-1 skeleton: FastAPI + single-file dark mobile UI + git in Dockerfile for deterministic verify/PR
- WO-2 intake: inject live demo_lib source into gemini-4-hydrogen + response_format JSON schema so criteria cite real functions
- WO-3+4 hands-off factory: plain-English behavioral criteria + auto-cook + independent git-apply/pytest + gemini-decision-1 + 1 same-sandbox auto-retry + Tapau PR/patch
- Decluttered UI into 2-tab mobile Eval Card / New Order view with auto-loaded PASS eval and 1-tap PASS/FAIL switcher
- Stripped UI down to ultra-minimal 4-block Eval Card (flat rows, thin 4px bars, zero nested boxes)
- Dark Factory Policy (app/policy.py): Product Owner sets North Star focus, Must-Follow rules, Pass Bar, Auto-Retries, and Target Repo once -> governs all 3 agents loop after loop autonomously
- Applied design-taste-frontend: zero emojis (crisp SVGs), #f9fafb alabaster gallery palette, asymmetric 1.3fr/0.7fr Eval + Dark Factory Rules layout, spring-bezier motion

Built in 4h 22m: 15 commits (+5873/−1154 lines), 18 notes, 0 screenshots, 0 clips.

## Challenges we ran into
- Cloud Run Google Frontend (GFE) intercepts /healthz and returns 404 before reaching container

How we got past them:
- Added /health route alongside /healthz in main.py
- Security hardening: strip secrets from pytest subprocess env in verify_diff_locally and enforce ALLOWED_REPOS allowlist in ProductPolicy + open_github_pr

## Accomplishments that we're proud of
- WO-0: managed-agent spike verified on hloh42/cook-oredi-demo-target
- WO-1: skeleton verified on cook-oredi-staging and promoted to cook-oredi prod
- WO-2: voice/audio/text intake verified on staging
- WO-3+4+5: Dark Factory promoted to cook-oredi prod (rev cook-oredi-00002-gwq) with 24 passing tests and hardened security

## What we learned
_Nothing logged yet. Add one with `devlog learn "…"`._

## What's next
_Nothing logged yet. Add one with `devlog next "…"`._

## Measured
- WO-0 antigravity-preview-09-2026 spike: 81.8s, 96009 total tokens, 7 passed, env_deleted=true
- WO-2 gemini-4-hydrogen intake: 25.47s, 2580 tokens, 3 concrete criteria referencing calculate_sg_total/crc16_ccitt/build_whatsapp_link
- WO-3+4 gemini-decision-1 smoke: 1.88s, PASS probs [93%, 89%, 94%], Sabotage C3 [92%, 82%, 1%]

## Built with
_Add with `devlog stack "Gemini API"`._

## Links
_Add with `devlog set repo URL` and `devlog set video URL`._
