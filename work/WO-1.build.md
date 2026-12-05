# WO-1 build

Red:
```
ERROR tests/test_wo1_skeleton.py
ModuleNotFoundError: No module named 'main'
1 error in 0.44s
```

Green:
```
.venv/bin/pytest -q
..........                                                               [100%]
10 passed, 1 warning in 0.62s
```

Smoke:
- `GET http://127.0.0.1:18080/healthz` → `200 {"ok":true}`
- `GET http://127.0.0.1:18080/` → `200` (`has_title=True`, `has_order_lah=True`)
- `POST http://127.0.0.1:18080/api/passcode-check` (no header) → `401 {"detail":"Who you? Need passcode."}`

Gemini: no new call

Diff:
- Added `main.py`, `static/index.html`, `Dockerfile`, `.gcloudignore`, `tests/test_wo1_skeleton.py`, `work/WO-1.md`, `work/WO-1.build.md`
- Updated `requirements.txt`

Not done / unsure:
- Staging deploy & deployed verification happen next in Deployer + Verifier (`--deployed`).
