# WNGMN Night Bot — Scan & Audit Nocturne

Automated nightly code scanner for WNGMN. Runs 23:00-07:00 and generates PRs with micro-optimizations (linting, security checks, dead code detection, performance benchmarks). All changes are reviewed by the human stakeholder in the morning before merging to main.

**Mission**: Scan → Audit → Propose → Wait for review (N1 only)
**Safety**: Never merges to protected branches. PRs live on `nightbot-YYYY-MM-DD` branches only.

---

## Workflow

```
23:00 nightly cron → GitHub Action triggers → Python scanner runs → PRs created → Human reviews 07:00
```

### Rules (N1 Max)
- ❌ Never modifies protected branches (`main`, `develop`)
- ✅ Creates PRs on isolated branches like `nightbot-optimize-2025-12-09`
- ⏸️ Waits for human review and approval before any merge
- 📝 Logs all activities in `/wngmn-nightbot/docs/WNGMN-night-audit.md`

### Safety
If scanner encounters >2 failures on the same task, it stops and logs an incident. No retry loops.

---

## Files

- `.github/workflows/nightly-audit.yml` — GitHub Action triggered at 23:00
- `src/code_scanner.py` — Core audit engine (linting, security, dead code)
- `src/perf_benchmarks.py` — Performance micro-benchmarks on routes/endpoints
- `src/pr_generator.py` — Generates diffs and commits PRs with changelog
- `tests/` — Automated tests for scanner reliability
