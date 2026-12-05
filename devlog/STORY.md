# Cook Oredi?: build log

> Shout your order. It only comes out when it's cooked oredi.

**Sat 05 Dec, 10:46 to 15:08 (4h 22m).** 15 commits (+5873/−1154 lines), 18 notes, 0 screenshots, 0 clips.

## Timeline

### 10:00

- 10:46 🚀 Started Cook Oredi?

### 11:00

- 11:16 ✅ `8441ba6` Brief, harness workflows and devlog: before any code (+885/−0, 16 files)

### 12:00

- 12:00 🧭 **Decision:** WO-0 spike: use environment.sources repository mount + agent_config.max_total_tokens + explicit environments.delete cleanup
- 12:00 ✅ `d0840ee` WO-0: managed-agent spike verified with slugify on cook-oredi-demo-target (+578/−35, 16 files)
- 12:15 🏁 **Win:** WO-0: managed-agent spike verified on hloh42/cook-oredi-demo-target
- 12:15 📏 **Metric:** WO-0 antigravity-preview-09-2026 spike: 81.8s, 96009 total tokens, 7 passed, env_deleted=true
- 12:15 ✅ `345dd6b` WO-0: verified and documented (+35/−0, 3 files)
- 12:21 🧭 **Decision:** WO-1 skeleton: FastAPI + single-file dark mobile UI + git in Dockerfile for deterministic verify/PR
- 12:21 ✅ `3cab9f9` WO-1: FastAPI skeleton, mobile UI, passcode guard, Dockerfile (+397/−0, 9 files)
- 12:40 🧱 **Problem:** Cloud Run Google Frontend (GFE) intercepts /healthz and returns 404 before reaching container
- 12:40 🔧 **Fix:** Added /health route alongside /healthz in main.py
- 12:40 ✅ `ad8db0e` WO-1: add /health alongside /healthz for Cloud Run GFE (+14/−1, 5 files)

### 13:00

- 13:07 🏁 **Win:** WO-1: skeleton verified on cook-oredi-staging and promoted to cook-oredi prod
- 13:07 ✅ `8165177` WO-1: verified on staging and promoted to prod (+48/−1, 4 files)
- 13:11 🧭 **Decision:** WO-2 intake: inject live demo_lib source into gemini-4-hydrogen + response_format JSON schema so criteria cite real functions
- 13:11 📏 **Metric:** WO-2 gemini-4-hydrogen intake: 25.47s, 2580 tokens, 3 concrete criteria referencing calculate_sg_total/crc16_ccitt/build_whatsapp_link
- 13:11 ✅ `6754ff3` WO-2: voice/audio/text intake with gemini-4-hydrogen and live ticket card (+899/−57, 11 files)
- 13:29 🏁 **Win:** WO-2: voice/audio/text intake verified on staging
- 13:29 ✅ `201702b` WO-2: verified on staging (+42/−0, 3 files)
- 13:40 🧭 **Decision:** WO-3+4 hands-off factory: plain-English behavioral criteria + auto-cook + independent git-apply/pytest + gemini-decision-1 + 1 same-sandbox auto-retry + Tapau PR/patch
- 13:40 📏 **Metric:** WO-3+4 gemini-decision-1 smoke: 1.88s, PASS probs [93%, 89%, 94%], Sabotage C3 [92%, 82%, 1%]
- 13:40 ✅ `bb06b16` WO-3+4: hands-off builder, independent pytest + gemini-decision-1 checker, auto-retry, Tapau PR/patch, recorded demos (+1363/−142, 14 files)

### 14:00

- 14:19 🧭 **Decision:** Decluttered UI into 2-tab mobile Eval Card / New Order view with auto-loaded PASS eval and 1-tap PASS/FAIL switcher
- 14:19 ✅ `8f4272c` WO-3+4: declutter UI into 2-tab Eval Card and New Order view (+364/−250, 2 files)
- 14:39 🧭 **Decision:** Stripped UI down to ultra-minimal 4-block Eval Card (flat rows, thin 4px bars, zero nested boxes)
- 14:39 ✅ `64323d3` WO-3+4: ultra-minimal mobile Eval Card and Order UI (+197/−338, 2 files)
- 14:46 🧭 **Decision:** Dark Factory Policy (app/policy.py): Product Owner sets North Star focus, Must-Follow rules, Pass Bar, Auto-Retries, and Target Repo once -> governs all 3 agents loop after loop autonomously
- 14:46 ✅ `ec4de56` WO-4: Dark Factory Policy (Factory Rules tab) governing all 3 agents autonomously (+313/−21, 9 files)
- 14:53 🧭 **Decision:** Applied design-taste-frontend: zero emojis (crisp SVGs), #f9fafb alabaster gallery palette, asymmetric 1.3fr/0.7fr Eval + Dark Factory Rules layout, spring-bezier motion
- 14:53 ✅ `67cdc02` WO-4: apply design-taste-frontend editorial Dark Factory UI and final README (+630/−307, 3 files)
- 14:59 🔧 **Fix:** Security hardening: strip secrets from pytest subprocess env in verify_diff_locally and enforce ALLOWED_REPOS allowlist in ProductPolicy + open_github_pr
- 14:59 ✅ `0d4eff5` WO-4: strip secrets from pytest subprocess env and enforce ALLOWED_REPOS allowlist (+64/−2, 5 files)

### 15:00

- 15:08 🏁 **Win:** WO-3+4+5: Dark Factory promoted to cook-oredi prod (rev cook-oredi-00002-gwq) with 24 passing tests and hardened security
- 15:08 ✅ `fef4423` WO-3+4: verified, hardened, and promoted to cook-oredi prod (+44/−0, 3 files)
