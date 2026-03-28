# AutoResearch Local · Autonomous Code Improvement System

## Overview

A **self-learning autonomous system** that continuously audits, fixes, and improves your code. Inspired by [karpathy/autoresearch](https://github.com/karpathy/autoresearch), but focused on code quality instead of model training.

### Key Features

✅ **Autonomous overnight runs** — 50 iterations of code improvement while you sleep  
✅ **Self-improving learning** — tracks which strategies work, learns from history  
✅ **Single unified metric** — CODE_QUALITY_SCORE (lower = better)  
✅ **Accept/reject loop** — only keeps changes that improve the score  
✅ **Plateaued detection** — recognizes when progress stalls  
✅ **Persistent wisdom** — saves learned strategy effectiveness to `learned_wisdom.json`  
✅ **Visual dashboard** — real-time monitoring of iterations and trends  

---

## Architecture

### Core Files

- **autoresearch_local.py** (~700 lines)
  - Single metric: CODE_QUALITY_SCORE
  - 5 fixed strategies: critical-only, critical+high, aggressive, security-focused, performance-focused
  - Accept/reject logic based on score improvement
  - Plateau detection
  - Learned wisdom persistence

- **server_local.py** (~400 lines)
  - HTTP server on port 7843
  - New `/api/wisdom` endpoint for learned strategy stats
  - Updated `/api/results` to use new `audit_results.tsv` schema
  - File operations via API

- **localconsole.html** (~200 lines)
  - Real-time dashboard with dark theme
  - Strategy effectiveness bars
  - Iteration history table
  - Live console log
  - Score trend visualization

### Data Files

- **audit_results.tsv** — Log of all iterations with schema:
  ```
  iteration | folder | strategy | score_before | score_after | tokens | status | notes
  1         | Malanga| fix_critical_only | 3.20 | 2.85 | 3400 | ACCEPT | files_fixed:2
  ```

- **learned_wisdom.json** — Persistent learning across sessions:
  ```json
  {
    "strategy_stats": {
      "fix_critical_only": {"attempts": 5, "accepts": 4},
      "aggressive_refactor": {"attempts": 3, "accepts": 1}
    },
    "iterations": 12,
    "best_score": 1.45,
    "total_improvement": -1.75
  }
  ```

- **_backups/** — Automated backups before each fix (for reverting on rejection)

---

## How It Works

### The Main Loop (Autonomous Mode)

```
For each iteration:
  1. Measure current code quality (audit all files)
     score_before = sum of quality scores
  
  2. Select best strategy by win-rate
     (or random 10% of time for exploration)
  
  3. Audit & Fix
     - Find issues in all files
     - Filter by strategy (e.g., critical severity only)
     - Fix with Gemini
     - Backup before write
  
  4. Measure new quality
     score_after = sum of quality scores
  
  5. Accept or Reject
     if score_after < score_before:
       ACCEPT (keep changes)
       strategy_stats[strategy].accepts += 1
     else:
       REJECT (revert all files from backups)
  
  6. Learn
     Save updated learned_wisdom.json
     Check if plateaued (last 5: no improvement)
```

### CODE_QUALITY_SCORE Metric

Lower = better (like val_bpb in autoresearch).

```python
score = (critical * 10 + high * 5 + medium * 2 + low * 1)
```

Auditor uses Groq to find:
- Bugs (null pointers, unhandled exceptions, logic errors)
- Security (exposed secrets, missing auth, SQL injection)
- Performance (N+1 queries, unnecessary re-renders)
- Dead code (unused imports, unreachable code)

---

## Strategies

Each iteration picks a strategy by win-rate (most recent success first):

1. **fix_critical_only** — Only critical severity issues
   - Safest, lowest risk
   - Best for production code

2. **fix_critical_high** — Critical + high severity
   - Balance of safety and ambition
   - Good all-rounder

3. **aggressive_refactor** — Everything: critical, high, medium
   - Risky, highest reward potential
   - May regress

4. **security_focused** — Security category only (critical + high)
   - Specialized for security-sensitive code

5. **performance_focused** — Performance category only (high + medium)
   - Specialized for optimization

---

## Learning System

### Strategy Effectiveness Tracking

After each iteration:
```
STRATEGY_STATS[strategy].attempts += 1
if improved:
  STRATEGY_STATS[strategy].accepts += 1

win_rate = accepts / attempts
```

Next iteration selects strategy with highest win_rate (or random 10% of time).

### Plateau Detection

If last 5 iterations show improvement < 0.01:
```
Plateau detected → Next iteration uses random strategy
(breaks out of local minimum)
```

### Persistent Wisdom

On each iteration, saves to `learned_wisdom.json`:
- What worked (strategy win rates)
- Best score ever achieved
- Total improvement since start
- Iteration count

On restart: loads wisdom, continues learning from history.

---

## Usage

### Setup

```bash
# 1. Install dependencies
pip install groq

# 2. Set API keys (or config via UI)
export GROQ_API_KEY="your-key-here"
export GEMINI_API_KEY="your-key-here"

# 3. Start server
python server_local.py

# 4. Open browser
# http://localhost:7843
```

### In the Dashboard

1. **Add folders** to audit in Settings
2. **Set iterations** (default: 50)
3. **Click "Start Autonomous Loop"**
4. Watch real-time progress:
   - Strategy win rates update
   - Score trend visible
   - Each iteration logged

### Modes

**Autonomous** (default)
```bash
python server_local.py
# Then click "Start Autonomous Loop" in dashboard
```

**Audit Only** (read-only)
```bash
# Via dashboard: change mode dropdown to "Audit Only"
# Scans folders but doesn't fix anything, just logs findings
```

---

## Configuration

Edit via dashboard Settings or `local_config.json`:

```json
{
  "folders": ["D:\\Malanga", "D:\\AnotherProject"],
  "iterations": 50,
  "audit_budget": 12000,
  "groq_delay": 3,
  "mode": "autonomous",
  "backup_before_write": true,
  "env": {
    "GROQ_API_KEY": "...",
    "GEMINI_API_KEY": "..."
  }
}
```

- **iterations**: Number of autonomous cycles to run
- **audit_budget**: Max tokens per iteration (limits scope, saves cost)
- **groq_delay**: Delay between Groq calls (respect rate limits)
- **backup_before_write**: Always backup before fixing (recommended: true)

---

## Example Session

```
=============================================================
  Iteration 1/50
=============================================================

[Malanga]
  [step 1/4] Measuring current code quality...
    Score: 3.20
  [step 2/4] Selected strategy: fix_critical_only
    Only fix critical severity issues
  [step 3/4] Auditing and fixing...
    [api.py] 5 fixable issues
      → Fixed
    [utils.py] 2 fixable issues
      → Fixed
  [step 4/4] Measuring improvement...
    Score: 2.85 (improvement: +0.35)
  ✓ ACCEPTED (improved by 0.35)

[Iteration 2/50]
  [Malanga]
  ...
  [step 4/4] Score: 2.80 (improvement: -0.05)
  ✗ REJECTED (regressed by 0.05)
    [reverted] api.py
    [reverted] utils.py

[Iteration 3/50]
  ⚠ Plateau detected in last 5 iterations
  [Malanga]
  Selected strategy: aggressive_refactor (random selection)
  ...
```

---

## Learned Wisdom Example

After 20 iterations:

```json
{
  "strategy_stats": {
    "fix_critical_only": {
      "attempts": 8,
      "accepts": 6,
      "win_rate": 0.75
    },
    "aggressive_refactor": {
      "attempts": 5,
      "accepts": 1,
      "win_rate": 0.20
    },
    "fix_critical_high": {
      "attempts": 7,
      "accepts": 4,
      "win_rate": 0.57
    }
  },
  "iterations": 20,
  "best_score": 1.45,
  "total_improvement": -1.75
}
```

**Console shows this as:**
- fix_critical_only: 75% (6/8) ⭐ (highest)
- fix_critical_high: 57% (4/7)
- aggressive_refactor: 20% (1/5)

Next iteration will use `fix_critical_only` (highest win rate).

---

## Design Principles (from Karpathy)

✓ **Single metric** — CODE_QUALITY_SCORE, not 6 categories  
✓ **Fixed budget** — AUDIT_BUDGET (12k tokens), not unlimited  
✓ **Accept/reject** — only keep changes that improve metric  
✓ **Reviewable** — all decisions logged to TSV  
✓ **Learnable** — strategy effectiveness tracked across sessions  
✓ **Disciplined** — 5 fixed strategies, not infinite mutations  
✓ **Self-correcting** — plateau detection + randomness escape  

---

## Advanced: Multi-Step Improvement

The system can be extended to multiple sequential runners:

1. **Debugger** (find + fix crashes)
2. **Code Quality** (audit all categories)
3. **Performance** (profile + optimize)
4. **SEO** (lighthouse + fixes)
5. **Generator** (scaffold new features)

Each runner has its own metric and learn its own strategies. They can be sequenced or parallelized via orchestration layer.

---

## Troubleshooting

### "GROQ_API_KEY not set"
→ Set via Settings in dashboard or `local_config.json`

### "Agent already running"
→ Stop current agent first (click Stop button)

### "No iterations yet"
→ Start agent, wait 30 seconds, then refresh dashboard

### "Strategy shows 0/0"
→ No iterations completed yet; wait for first run to finish

### Reverting constantly?
→ Your code may have many issues. Strategy is too aggressive. Try "fix_critical_only".

### Not making progress?
→ Check `/learned_wisdom.json`: which strategies have best win rates?
→ All strategies failing? Code may need manual review first.

---

## License

MIT

---

## Credits

- Inspired by **karpathy/autoresearch** (LLM training research automation)
- Uses **Groq** API (fast LLM inference)
- Uses **Gemini** API (code generation)
