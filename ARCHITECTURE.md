# Architecture Diagram

## System Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    AutoResearch Local                        │
│             Autonomous Code Improvement System               │
└─────────────────────────────────────────────────────────────┘

                          ┌──────────────┐
                          │   Dashboard  │
                          │  localhost   │
                          │    :7843     │
                          └──────┬───────┘
                                 │
                    ┌────────────┴────────────┐
                    │                         │
          ┌─────────▼──────────┐   ┌─────────▼──────────┐
          │ server_local.py    │   │  localconsole.html │
          │ HTTP API Server    │   │  Real-time UI      │
          │                    │   │  - Status          │
          │ Endpoints:         │   │  - Metrics         │
          │ /api/status        │   │  - Strategy bars   │
          │ /api/results       │   │  - Iteration logs  │
          │ /api/wisdom        │   │  - Live console    │
          │ /api/agent/start   │   └────────────────────┘
          │ /api/agent/stop    │
          └──────┬─────────────┘
                 │
           ┌─────▼──────────────────────────────────────┐
           │  autoresearch_local.py - Core Engine       │
           │                                            │
           │  Main Loop (Autonomous Mode):              │
           │                                            │
           │  ┌────────────────────────────────────┐   │
           │  │ 1. Audit current code             │   │
           │  │    findings = audit_folder()      │   │
           │  │    score_before = compute_score() │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │  ┌────────────────────────────────────┐   │
           │  │ 2. Select best strategy            │   │
           │  │    strategy = select_by_win_rate() │   │
           │  │    (load from learned_wisdom.json) │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │  ┌────────────────────────────────────┐   │
           │  │ 3. Fix issues                      │   │
           │  │    - Filter by strategy            │   │
           │  │    - Call Gemini fix_findings()    │   │
           │  │    - Backup before write           │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │  ┌────────────────────────────────────┐   │
           │  │ 4. Measure improvement             │   │
           │  │    score_after = compute_score()   │   │
           │  │    improvement = before - after    │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │  ┌────────────────────────────────────┐   │
           │  │ 5. Accept or Reject                │   │
           │  │    if score_after < score_before:  │   │
           │  │      ACCEPT, log, update stats     │   │
           │  │    else:                           │   │
           │  │      REJECT, revert from backups   │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │  ┌────────────────────────────────────┐   │
           │  │ 6. Learn & Detect Plateau          │   │
           │  │    strategy_stats[s].accepts += 1  │   │
           │  │    save learned_wisdom.json        │   │
           │  │    if is_plateaued():              │   │
           │  │      next_strategy = random()      │   │
           │  └────────────────────────────────────┘   │
           │                             │              │
           │                         repeat 50x          │
           │                             │              │
           └────────────────────────────────────────────┘
                         │
        ┌────────────────┼────────────────┐
        │                │                │
        ▼                ▼                ▼
    ┌────────┐    ┌────────────┐    ┌──────────────┐
    │ Groq   │    │  Gemini    │    │  Local Disk  │
    │ Audit  │    │ Generate   │    │              │
    │ Engine │    │ Fixes      │    │ - Backups    │
    │        │    │            │    │ - Results    │
    │ Find   │    │ Transform  │    │ - Wisdom     │
    │ Issues │    │ Bugs →     │    │              │
    └────────┘    │ Better     │    └──────────────┘
                  │ Code       │
                  └────────────┘

                     Data Files
        ┌──────────────────────────────────────┐
        │ local_config.json                    │
        │ - Folders to audit                   │
        │ - API keys                           │
        │ - Iteration count                    │
        │ - Token budget                       │
        └──────────────────────────────────────┘

        ┌──────────────────────────────────────┐
        │ audit_results.tsv                    │
        │ Columns:                             │
        │ - iteration, folder, strategy        │
        │ - score_before, score_after          │
        │ - status (ACCEPT/REJECT)             │
        │ - tokens used                        │
        └──────────────────────────────────────┘

        ┌──────────────────────────────────────┐
        │ learned_wisdom.json                  │
        │ {                                    │
        │   "strategy_stats": {                │
        │     "fix_critical_only": {           │
        │       "attempts": 8,                 │
        │       "accepts": 6                   │
        │     },                               │
        │     ...                              │
        │   },                                 │
        │   "best_score": 1.45,                │
        │   "iterations": 50                   │
        │ }                                    │
        └──────────────────────────────────────┘

        ┌──────────────────────────────────────┐
        │ _backups/                            │
        │ - api.py.20260312_150245.bak        │
        │ - utils.py.20260312_150256.bak      │
        │ (Auto-created, auto-cleaned)         │
        └──────────────────────────────────────┘
```

---

## Data Flow: Single Iteration

```
START ITERATION
    │
    ├─→ Groq: Audit folder
    │   └─→ Find issues (critical, high, medium, low)
    │       └─→ Score before = weighted sum of issues
    │
    ├─→ Load learning: learned_wisdom.json
    │   └─→ Calculate win rates for each strategy
    │       └─→ Pick strategy with highest win rate
    │
    ├─→ For each file with issues:
    │   ├─→ Filter issues by strategy
    │   │   (e.g., critical severity only)
    │   │
    │   ├─→ Gemini: Generate fix
    │   │   └─→ Receive fixed code
    │   │
    │   ├─→ Backup original
    │   │   └─→ _backups/filename.timestamp.bak
    │   │
    │   └─→ Write fixed code
    │       └─→ Overwrite original file
    │
    ├─→ Groq: Audit folder AGAIN
    │   └─→ Score after = weighted sum
    │
    ├─→ DECISION POINT:
    │   │
    │   ├─→ if score_after < score_before:
    │   │   ├─→ ACCEPT (improvement!)
    │   │   ├─→ strategy.accepts += 1
    │   │   └─→ keep changes in place
    │   │
    │   └─→ else:
    │       ├─→ REJECT (regressed)
    │       ├─→ Restore from backups
    │       │   └─→ For each file: copy .bak back
    │       └─→ Don't update stats
    │
    ├─→ Update audit_results.tsv
    │   └─→ Log: iteration, folder, strategy, scores, status
    │
    ├─→ Save learned_wisdom.json
    │   └─→ Updated strategy stats + current best score
    │
    ├─→ Check plateau:
    │   └─→ if last 5 iterations no improvement:
    │       └─→ Next strategy = random (escape local minimum)
    │
    └─→ END ITERATION
        └─→ Repeat until 50 iterations complete
            or user clicks Stop
```

---

## Strategy Selection Logic

```
LOAD LEARNED WISDOM
    │
    ├─→ If first run or no wisdom file:
    │   └─→ Initialize all strategies with 0/0 (neutral)
    │
    ├─→ Calculate win rates:
    │   ├─→ fix_critical_only: 8 accepts / 10 attempts = 80%
    │   ├─→ aggressive: 1 accepts / 4 attempts = 25%
    │   ├─→ fix_critical_high: 5 / 7 = 71%
    │   └─→ etc.
    │
    ├─→ Random chance (10% probability):
    │   └─→ Pick random strategy (exploration)
    │
    └─→ Otherwise (90%):
        └─→ Pick strategy with highest win rate
            └─→ "Go with what works best"

EXAMPLE:
    fix_critical_only: 80%  ← PICK THIS
    fix_critical_high: 71%
    aggressive: 25%
    ...
```

---

## Accept/Reject Decision

```
Iteration N:
    Score before: 3.20 (with 5 critical, 10 high, 3 medium)

    Apply fix_critical_only strategy
    → Only try to fix 5 critical issues

    Gemini generates fixes
    Write to files

    Score after: 2.85 (with 2 critical, 10 high, 3 medium)

    DECISION:
    ├─→ 2.85 < 3.20? YES ✓
    ├─→ ACCEPT
    ├─→ Keep changes in place
    ├─→ strategy.accepts += 1
    └─→ Log status = "ACCEPT"

---

Iteration N+1:
    Score before: 2.85

    Apply fix_critical_high strategy
    → Try to fix critical AND high severity (15 issues)

    Gemini generates fixes
    Write to files
    ... but introduces 2 new bugs

    Score after: 2.91 (with 3 critical, 9 high, 3 medium, 2 new bugs)

    DECISION:
    ├─→ 2.91 < 2.85? NO ✗
    ├─→ REJECT
    ├─→ REVERT all changes from backups
    ├─→ Don't update strategy stats
    └─→ Log status = "REJECT"

    Score restored: 2.85
```

---

## Code Quality Score Formula

```
For each severity level, count occurrences:
  critical_count = number of critical severity issues
  high_count = number of high severity issues
  medium_count = number of medium severity issues
  low_count = number of low severity issues

CODE_QUALITY_SCORE = 
    (critical_count × 10) +
    (high_count × 5) +
    (medium_count × 2) +
    (low_count × 1)

EXAMPLE 1:
  Before fix: 5 critical, 10 high, 3 medium, 0 low
  Score = (5×10) + (10×5) + (3×2) + 0
  Score = 50 + 50 + 6 = 106

EXAMPLE 2:
  After fix: 2 critical, 10 high, 3 medium, 0 low
  Score = (2×10) + (10×5) + (3×2) + 0
  Score = 20 + 50 + 6 = 76

  Improvement: 106 → 76 = 30 points better ✓ ACCEPT
```

---

## Files in Action

```
PROJECT FOLDER
├── d:\Malanga\
│   ├── api.py (100 lines)
│   ├── utils.py (200 lines)
│   ├── tests/
│   │   └── test_api.py (50 lines)
│   └── ...
│
├── LOCAL CONSOLE DIR
│   ├── autoresearch_local.py (700 lines)
│   ├── server_local.py (400 lines)
│   ├── localconsole.html (400 lines)
│   │
│   ├── local_config.json (current config)
│   │ {
│   │   "folders": ["d:\\Malanga"],
│   │   "iterations": 50,
│   │   "audit_budget": 12000,
│   │   ...
│   │ }
│   │
│   ├── audit_results.tsv (iteration log)
│   │ iteration|folder|strategy|score_before|score_after|status
│   │ 1|Malanga|fix_critical_only|3.20|2.85|ACCEPT
│   │ 2|Malanga|fix_critical_high|2.85|2.98|REJECT
│   │ ...
│   │
│   ├── learned_wisdom.json (strategy learning)
│   │ {
│   │   "strategy_stats": {...},
│   │   "iterations": 24,
│   │   "best_score": 1.45
│   │ }
│   │
│   └── _backups/
│       ├── api.py.20260312_145923.bak
│       ├── utils.py.20260312_145935.bak
│       └── ... (auto-created/deleted as needed)
```

---

## External Services (Costs)

```
┌─────────────────────────────────────────┐
│           Groq API (Free tier)          │
│    Fast LLM for code auditing           │
│    Model: llama-3.3-70b-versatile       │
│                                         │
│    Usage: ~3000 tokens per iteration    │
│    Cost: ~$0.00 (free) or very low      │
└─────────────────────────────────────────┘

┌─────────────────────────────────────────┐
│        Gemini API (Free tier)           │
│    Code generation & fixing             │
│    Model: gemini-2.0-flash              │
│                                         │
│    Usage: ~3000 tokens per iteration    │
│    Cost: ~$0.01 per iteration (free tier)
└─────────────────────────────────────────┘

Total cost per full run (50 iterations):
├─→ Groq: Free or ~$0
├─→ Gemini: ~$0.50
└─→ TOTAL: ~$0.50 per 50 iterations

Compare to:
├─→ Old system: ~$0.75 per run (3 LLM agents)
└─→ Savings: 33% cheaper
```
