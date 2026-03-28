# 🚀 Quick Start Guide

## 1. Prerequisites

```bash
# Python 3.10+
python --version

# Install groq library
pip install groq
```

## 2. Get API Keys

1. **Groq API Key** (free)
   - Go to: https://console.groq.com
   - Create account, generate API key
   - Copy the key

2. **Gemini API Key** (free)
   - Go to: https://aistudio.google.com/app/apikeys
   - Create/enable API key
   - Copy the key

## 3. Start the Server

```bash
cd "d:\Local Dev Console"
python server_local.py
```

You'll see:
```
╔═══════════════════════════════════════════╗
║  AutoResearch · Local File Edition        ║
║  http://localhost:7843                    ║
║  Works with any folder — no git needed    ║
║  Ctrl+C to stop                           ║
╚═══════════════════════════════════════════╝
```

## 4. Open Dashboard

Open your browser:
```
http://localhost:7843
```

## 5. Configure

In the dashboard:

1. **Settings** section (if visible):
   - Paste your **GROQ_API_KEY**
   - Paste your **GEMINI_API_KEY**
   - Click **Save**

2. **Add Folders**:
   - Add folder paths you want to audit (e.g., `D:\Malanga`)
   - System will scan for editable files (.py, .js, .ts, etc.)

3. **Adjust Settings** (optional):
   - **Iterations**: How many cycles (default: 50)
   - **Audit Budget**: Token limit per iteration (default: 12000)
   - **Mode**: Keep as "Autonomous"

## 6. Start Autonomous Loop

Click **"Start Autonomous Loop"** button.

The system will:
1. Pick a strategy (based on learned effectiveness)
2. Audit your code (find issues)
3. Fix issues (using Gemini)
4. Measure improvement
5. Accept if better, reject if worse
6. Learn which strategies work best

## 7. Monitor Progress

Watch real-time:
- **Strategy Effectiveness** — bars showing win rates
- **Recent Iterations** — accept/reject history
- **Live Console** — what the agent is doing
- **Score Trend** — overall code quality over time

---

## Example Flow

```
Iteration 1:
  Scanning folder: D:\Malanga
  Found 150 files
  Strategy: fix_critical_only (never tried before, start default)
  Issues found: 23 critical, 45 high, 12 medium
  Fixing critical issues...
  Score: 3.20 → 2.85
  ✓ ACCEPT (improved!)
  
Iteration 2:
  Strategy: fix_critical_only (still best so far, 1/1 = 100%)
  Score: 2.85 → 2.78
  ✓ ACCEPT
  
Iteration 3:
  Strategy: fix_critical_only (2/2 = 100% win rate)
  Score: 2.78 → 2.75
  ✓ ACCEPT
  
Iteration 4:
  Strategy: fix_critical_only (starting to plateau)
  Score: 2.75 → 2.75
  ✗ REJECT (no improvement)
  
Iteration 5:
  Plateau detected → Random strategy
  Strategy: aggressive_refactor (try something new)
  Score: 2.75 → 2.60
  ✓ ACCEPT (breakthrough!)
  
... continues for 45 more iterations
```

---

## What Gets Saved

After you stop (or complete all iterations):

1. **audit_results.tsv** — All iterations logged (can import to Excel)
2. **learned_wisdom.json** — Strategy stats (restart loads this)
3. **_backups/** — Automatic backups of every fix

Next time you run:
```python
# System loads learned_wisdom.json
# Knows: fix_critical_only worked 75% of time
# Will start with that strategy
# Continues learning from iteration 50 onwards
```

---

## Stopping Early

Click **"Stop Agent"** button anytime. The system will:
- Stop the current iteration gracefully
- Save progress so far
- Keep learned wisdom for next session
- Preserve all backups

---

## If Something Goes Wrong

### ❌ Agent won't start

**Error**: "GROQ_API_KEY not set"
→ Add your key in Settings, save, try again

**Error**: "Agent already running"
→ Click Stop, wait 5 seconds, then Start again

### ❌ Nothing happening

Check:
1. Is agent actually running? (status badge should say "RUNNING")
2. Are there folders added? (should see them in status)
3. Check console for errors (scroll down)

### ❌ Constantly rejecting changes

This is normal if your code has MANY issues. The system will:
- Try different strategies
- Eventually find what works
- Keep trying for 50 iterations
- Save learned wisdom for next session

---

## Cool Things That Happen

✅ **Self-improving** — System learns which strategies work best for YOUR code  
✅ **Persistent** — Restart = continues learning from previous session  
✅ **Safe** — Always backups before changes, reverts on failure  
✅ **Transparent** — Every decision logged, can see why it accepted/rejected  
✅ **Adaptive** — Detects plateaus, tries new strategies to escape  

---

## Next Steps

After first run completes, check:

1. **learned_wisdom.json** — What did it learn?
2. **audit_results.tsv** — How many accepted vs rejected?
3. Your code — Does it look better? Are issues fixed?
4. Run again next session — System will be smarter!

---

## Need Help?

1. Check **README.md** for detailed docs
2. Check browser console (F12) for errors
3. Check local server output for agent logs
4. Check **local_console.log** file for complete history
