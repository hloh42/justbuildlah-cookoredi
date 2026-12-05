# WO-1 deploy
Commit `ad8db0e` · image `asia-southeast1-docker.pkg.dev/gdp-event-6a5gub/cloud-run-source-deploy/cook-oredi-staging@sha256:b69fa6a1ecbfe8e31520cfab3bf33242b3a7a141f1f7af62340fb322faef1fa1`
Staging: revision `cook-oredi-staging-00002-xlv` · URL `https://cook-oredi-staging-432615502002.asia-southeast1.run.app` · 12:42 · took ~140s · smoke: `/health` → `{"ok":true}` ; `/` → `200` (has `Cook Oredi?`) ; `/api/passcode-check` (no header) → `401 {"detail":"Who you? Need passcode."}`
Prod:    revision `cook-oredi-00001-mrn` · URL `https://cook-oredi-432615502002.asia-southeast1.run.app` · 13:05 · smoke: `/health` → `{"ok":true}` ; `/` → `200`
Rollback: not needed (rev 00001 had Cloud Run GFE `/healthz` 404; fixed in `ad8db0e` with `/health`)
