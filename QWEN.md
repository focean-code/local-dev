# AutoResearch Local — Project Context

## Project Overview

**AutoResearch Local** is a self-learning autonomous code improvement system inspired by [karpathy/autoresearch](https://github.com/karpathy/autoresearch). It continuously audits, fixes, and improves your codebase using AI agents while you sleep.

### Core Concept

The system runs an intelligent loop:
1. **Audit** code using Groq (finds bugs, security issues, performance problems)
2. **Fix** issues using Gemini (generates improved code)
3. **Measure** improvement using a single metric (CODE_QUALITY_SCORE)
4. **Accept/Reject** changes (only keeps improvements)
5. **Learn** which strategies work best (persists to `learned_wisdom.json`)

### Key Features

- ✅ **Autonomous overnight runs** — 50 iterations of code improvement
- ✅ **Self-improving learning** — tracks strategy effectiveness across sessions
- ✅ **Single unified metric** — CODE_QUALITY_SCORE (lower = better)
- ✅ **Accept/reject loop** — only keeps changes that improve the score
- ✅ **Plateau detection** — recognizes when progress stalls, tries random strategies
- ✅ **Persistent wisdom** — saves learned strategy effectiveness to JSON
- ✅ **Visual dashboard** — real-time monitoring at `http://localhost:7843`

---

## Architecture

### Core Files

| File | Purpose | Lines |
|------|---------|-------|
| `autoresearch_local.py` | Core engine: audit, fix, accept/reject logic, learning | ~662 |
| `server_local.py` | HTTP API server (port 7843), config management | ~496 |
| `localconsole.html` | Real-time dashboard with dark theme | ~400 |
| `local_config.json` | User configuration (folders, API keys, settings) | — |

### Data Files (Auto-Generated)

| File | Purpose |
|------|---------|
| `audit_results.tsv` | Log of all iterations (iteration, folder, strategy, scores, status) |
| `learned_wisdom.json` | Persistent learning: strategy stats, best score, iteration count |
| `_backups/` | Automated backups before each fix (for revert on rejection) |
| `local_console.log` | Complete console output history |

### External Dependencies

| Service | Purpose | Model | Cost |
|---------|---------|-------|------|
| **Groq** | Code auditing (finds issues) | `llama-3.3-70b-versatile` | Free tier |
| **Gemini** | Code generation (fixes issues) | `gemini-2.0-flash` | ~$0.01/iteration |

---

## Building and Running

### Prerequisites

```bash
# Python 3.10+
python --version

# Install groq library
pip install groq
```

### Start the Server

```bash
cd "d:\Local Dev Console"
python server_local.py
```

### Access Dashboard

Open browser: `http://localhost:7843`

### Configuration (via Dashboard)

1. **Settings** → Add API keys:
   - `GROQ_API_KEY` (from https://console.groq.com)
   - `GEMINI_API_KEY` (from https://aistudio.google.com/app/apikeys)

2. **Add Folders** → Specify paths to audit (e.g., `D:\Malanga`)

3. **Adjust Settings** (optional):
   - Iterations: Number of autonomous cycles (default: 50)
   - Audit Budget: Token limit per iteration (default: 12000)
   - Mode: "Autonomous" (default) or "Audit Only"

4. **Start Autonomous Loop** → Click button and monitor progress

---

## Development Conventions

### Code Style

- **Python**: Standard PEP 8 conventions
- **Single-file architecture**: Core logic in monolithic files (no complex package structure)
- **Windows-safe**: Handles cp1252 console encoding, uses `pathlib.Path` for cross-platform paths
- **Defensive error handling**: Try/except blocks around file I/O and API calls

### Key Design Patterns

#### 1. Single Metric Strategy
```python
# CODE_QUALITY_SCORE = weighted sum of issues
score = (critical * 10) + (high * 5) + (medium * 2) + (low * 1)
# Lower = better (like validation loss in ML)
```

#### 2. Accept/Reject Loop
```python
if score_after < score_before:
    ACCEPT  # Keep changes, update strategy stats
else:
    REJECT  # Revert all changes from backups
```

#### 3. Strategy Selection by Win-Rate
```python
# Track: strategy_stats[strategy] = {"attempts": N, "accepts": M}
win_rate = accepts / attempts
# Pick strategy with highest win_rate (or random 10% for exploration)
```

#### 4. Plateau Detection
```python
# If last 5 iterations show improvement < 0.01:
# → Next iteration uses random strategy (escape local minimum)
```

### Testing Practices

- **Manual testing**: Run autonomous loop on real codebases
- **Logging**: All decisions logged to `audit_results.tsv` and `local_console.log`
- **Backup safety**: Always backup before write, revert on failure

---

## Strategies

The system uses 5 fixed strategies, selected by effectiveness:

| Strategy | Description | Best For |
|----------|-------------|----------|
| `fix_critical_only` | Only critical severity issues | Safest, production code |
| `fix_critical_high` | Critical + high severity | Balanced approach |
| `aggressive_refactor` | Critical, high, medium | High reward, risky |
| `security_focused` | Security category only | Security-sensitive code |
| `performance_focused` | Performance category only | Optimization focus |

---

## Data Flow

### Single Iteration

```
1. Audit current code → score_before
2. Load learned_wisdom.json → select best strategy
3. For each file with issues:
   - Filter issues by strategy
   - Gemini generates fix
   - Backup original → write fixed code
4. Audit again → score_after
5. Decision:
   - If score_after < score_before: ACCEPT, update stats
   - Else: REJECT, revert from backups
6. Save updated learned_wisdom.json
7. Check plateau → random strategy if stuck
8. Repeat (50 iterations total)
```

### Example Session Output

```
=============================================================
  Iteration 1/50
=============================================================

[Malanga]
  [step 1/4] Measuring current code quality...
    Score: 3.20
  [step 2/4] Selected strategy: fix_critical_only
  [step 3/4] Auditing and fixing...
    [api.py] 5 fixable issues → Fixed
    [utils.py] 2 fixable issues → Fixed
  [step 4/4] Measuring improvement...
    Score: 2.85 (improvement: +0.35)
  ✓ ACCEPTED (improved by 0.35)
```

---

## Configuration Schema

### `local_config.json`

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
  },
  "max_tokens": 4000
}
```

| Field | Default | Description |
|-------|---------|-------------|
| `folders` | `[]` | List of folder paths to audit |
| `iterations` | `50` | Number of autonomous cycles |
| `audit_budget` | `12000` | Max tokens per iteration |
| `groq_delay` | `3` | Delay between Groq calls (rate limit) |
| `mode` | `"autonomous"` | `"autonomous"` or `"audit-only"` |
| `backup_before_write` | `true` | Always backup before fixing |
| `env.GROQ_API_KEY` | `""` | Groq API key |
| `env.GEMINI_API_KEY` | `""` | Gemini API key |

---

## File Operations API

The server exposes these endpoints for file operations:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/status` | GET | Current agent status, folders, iteration progress |
| `/api/results` | GET | Audit results from TSV |
| `/api/wisdom` | GET | Learned wisdom (strategy stats) |
| `/api/agent/start` | POST | Start autonomous loop |
| `/api/agent/stop` | POST | Stop running agent |
| `/api/config` | GET/POST | Read/write configuration |
| `/api/files/read` | POST | Read file content |
| `/api/files/write` | POST | Write file content (with backup) |
| `/api/files/scan` | POST | Scan folder for editable files |

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `GROQ_API_KEY not set` | Add key in dashboard Settings or `local_config.json` |
| `Agent already running` | Click Stop button, wait 5 seconds, then Start |
| `No iterations yet` | Start agent, wait 30 seconds, refresh dashboard |
| `Constantly rejecting` | Code has many issues; try `fix_critical_only` strategy |
| `Not making progress` | Check `learned_wisdom.json` for best-performing strategies |

---

## Cost Estimates

| Scenario | Iterations | Estimated Cost |
|----------|------------|----------------|
| Small project | 50 | ~$0.50 |
| Medium project (weekly) | 150 | ~$1.50/week |
| Large project (module rotation) | 200 | ~$2.00/session |

---

## Related Documentation

- `README.md` — Comprehensive user guide
- `QUICKSTART.md` — 5-minute setup guide
- `ARCHITECTURE.md` — System diagrams and data flow
- `IMPLEMENTATION_SUMMARY.md` — Design decisions and comparisons

---

## Future Extensions (Planned)

The architecture supports multi-runner systems:

1. **Debugger Runner** — Fix crashes (metric: crash_count)
2. **Performance Runner** — Optimize speed (metric: execution_time)
3. **SEO Runner** — Web quality (metric: lighthouse_score)
4. **Generator Runner** — Build features (metric: tests_passing)

Each runner operates independently with its own learning system and strategies.
