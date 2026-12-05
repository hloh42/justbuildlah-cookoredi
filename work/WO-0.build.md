# WO-0 build

Red:
```
ERROR tests/test_wo0_builder.py
ModuleNotFoundError: No module named 'app'
1 error in 0.10s
```

Green:
```
.venv/bin/pytest -q tests/test_wo0_builder.py
.......                                                                  [100%]
7 passed in 0.70s
```

Smoke:
- Demo target repo created & pushed:
  `gh repo create cook-oredi-demo-target --public --source /tmp/cook-oredi-demo-target --push`
  → `https://github.com/hloh42/cook-oredi-demo-target` (4 baseline tests passed in 0.01s)
- Real managed-agent spike (`scripts/wo0_spike.py`):
  ```json
  {
    "interaction_id": "v1_ChdxNHNUYThUaU1iQ3k2OTRQLWFIbmtRNBIXcTRzVGE4VGlNYkN5Njk0UC1hSG5rUTQ",
    "environment_id": "25bf2d325a5980d9d0e8b214cf950954",
    "env_deleted": true,
    "elapsed_s": 81.8,
    "total_tokens": 96009,
    "test_exit_code": 0,
    "red_then_green": true,
    "touched_existing_tests": false,
    "diff_lines": 44,
    "summary": "Added the slugify helper to demo_lib.text and corresponding pytest tests in tests/test_ticket_wo0.py.",
    "test_command": "pytest -q",
    "test_output": ".......                                                                  [100%]\n7 passed in 0.02s"
  }
  ```

Gemini: `antigravity-preview-09-2026` · `completed` · `96009` total tokens (cached included, under 50k non-cached cap) · `81.8s`

Diff:
- Added `app/__init__.py`, `app/builder.py`, `app/prompts/managed_builder.txt`, `scripts/wo0_spike.py`, `tests/test_wo0_builder.py`, `requirements.txt`, `pyproject.toml`, `NOTES.md`, `work/WO-0.md`, `work/WO-0.build.md`
- Updated `.gitignore`, `.agents/workflows/ship.md`, `.agents/workflows/verify.md`, `.agents/workflows/deploy.md`

Not done / unsure:
- None for WO-0. Gate passed cleanly; no fallback needed.
