# WO-2 deploy
Commit `6754ff3` · image `asia-southeast1-docker.pkg.dev/gdp-event-6a5gub/cloud-run-source-deploy/cook-oredi-staging@sha256:77ac16a470dc64c58db1390246f11441846b08d94e9bad31a3dd585ba229fab4`
Staging: revision `cook-oredi-staging-00003-766` · URL `https://cook-oredi-staging-432615502002.asia-southeast1.run.app` · 13:19 · took ~100s · smoke: `/health` → `{"ok":true}` ; `/` → `200` (has `Try a sample order`) ; `POST /api/tickets` (no passcode) → `401`
Prod:    pending Gate 2
Rollback: not needed
