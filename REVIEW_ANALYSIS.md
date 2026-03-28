# Comprehensive Review: AutoResearch Local

## Executive Summary

The system is **well-architected** with solid foundations from karpathy/autoresearch inspiration. However, there are significant issues in the **accept/reject logic**, **scoring mechanism**, and **AI model behavior** that undermine its effectiveness.

---

## 🔴 CRITICAL ISSUES (Must Fix)

### 1. Accept/Reject Logic is Fundamentally Flawed

**Current Behavior:**
```python
# Line ~565-575 in autoresearch_local.py
if score_after < score_before:
    status = "ACCEPT"
    wisdom["strategy_stats"][strategy]["accepts"] += 1
else:
    status = "REJECT"
    # Revert all changes
    score_after = score_before  # Reset score
```

**Problem:** The system audits AFTER writing changes to disk. But the audit prompt doesn't know what the original code was—it just sees the new code. This means:

1. **Gemini can game the metric** by removing code (less code = fewer issues = lower score)
2. **No validation** that fixes actually work (code might not even run)
3. **Audit bias**: Groq may find different "issues" in the same code on re-audit due to temperature/prompt variation

**Evidence from audit_results.tsv:**
```
iteration  strategy            score_before  score_after  status
1          fix_critical_only   42.00         35.00        ACCEPT   ✓
2          fix_critical_only   21.00         21.00        REJECT   ← No change but rejected?
3          fix_critical_only   27.00         26.00        ACCEPT   ✓
```

Iteration 2 shows `21.00 → 21.00` with REJECT status. This means **no improvement was detected**, but the threshold should allow for "no regression" not just "strict improvement".

**Fix:**
```python
# Accept if: improved OR unchanged (don't penalize neutral changes)
# But track "wasted iteration" if no improvement after N tries
if score_after <= score_before:
    status = "ACCEPT"
    if score_after == score_before:
        notes += " (no change)"
else:
    status = "REJECT"
```

---

### 2. Code Quality Score Formula is Too Simplistic

**Current:**
```python
score = (critical * 10) + (high * 5) + (medium * 2) + (low * 1)
```

**Problems:**
1. **No normalization by file size** — A 500-line file with 5 critical issues is penalized same as a 50-line file with 5 critical issues
2. **No category weighting** — A security vulnerability should weigh more than a performance suggestion
3. **Absolute counts** don't account for codebase growth

**Better Formula:**
```python
def compute_code_quality_score(findings, total_lines_of_code):
    """Score per 1000 lines of code (normalized)."""
    if not findings or total_lines_of_code == 0:
        return 0.0
    
    # Category multipliers (security > bugs > performance > dead code)
    category_weight = {
        "security": 1.5,
        "bug": 1.2,
        "performance": 1.0,
        "dead_code": 0.8,
        "style": 0.5,
    }
    
    weighted_sum = 0
    for f in findings:
        severity_mult = {"critical": 10, "high": 5, "medium": 2, "low": 1}.get(f.get("severity"), 1)
        cat_mult = category_weight.get(f.get("category", "bug"), 1.0)
        weighted_sum += severity_mult * cat_mult
    
    # Normalize per 1000 LOC
    score = (weighted_sum / total_lines_of_code) * 1000
    return round(score, 2)
```

---

### 3. No Code Execution Validation

**Current:** The system assumes fixed code is better because the AI says so.

**Problem:**
- Fixed code might have syntax errors
- Fixed code might break at runtime
- "Fixes" might introduce new bugs not caught by static audit

**Fix: Add syntax validation before accepting:**
```python
def validate_python_syntax(code):
    """Check if code is valid Python before writing."""
    try:
        compile(code, '<string>', 'exec')
        return True
    except SyntaxError:
        return False

# In fix_findings():
if not validate_python_syntax(fixed):
    print(f"    [reject] syntax error in fixed code")
    return original_code, tok, False
```

For JavaScript/TypeScript projects, use `eslint --fix-dry-run` or similar.

---

### 4. Audit Prompts Are Unstructured

**Current audit prompt (line ~265):**
```python
prompt = f"""Audit code for bugs, security, performance, dead code issues.

Rules:
- Return ONLY valid JSON array
- Each item: {{"severity": "critical|high|medium|low", "finding": "description", "line_hint": "line/function or empty"}}
- Return [] if no issues

File: {rel_path}

Code:
{code}"""
```

**Problems:**
1. **No examples** — LLM doesn't know what "critical" vs "high" looks like
2. **No category field** — Can't filter by security vs performance
3. **Vague "line_hint"** — Should be actual line numbers for actionable fixes
4. **No negative examples** — What NOT to flag

**Improved Prompt:**
```python
prompt = f"""You are a code auditor. Find REAL bugs and issues in the code below.

SEVERITY DEFINITIONS:
- critical: Security vulnerabilities, crash risks, data loss, null dereferences
- high: Unhandled exceptions, logic errors, resource leaks
- medium: Performance issues, deprecated APIs, code smells
- low: Style inconsistencies, naming issues, missing docstrings

CATEGORY DEFINITIONS:
- bug: Logic errors, crashes, incorrect behavior
- security: SQL injection, XSS, exposed secrets, missing auth
- performance: N+1 queries, unnecessary re-renders, memory leaks
- dead_code: Unused imports, unreachable code, duplicate logic

OUTPUT FORMAT (JSON array only):
[
  {{
    "severity": "critical",
    "category": "security",
    "line": 45,
    "finding": "SQL injection risk: user input concatenated directly into query",
    "suggestion": "Use parameterized queries"
  }}
]

RULES:
- Be SPECIFIC: include exact line numbers
- Don't flag: TODOs, console.log, print statements (unless sensitive data)
- Don't flag: subjective style preferences
- Return [] if no real issues

File: {rel_path}

Code:
{code}"""
```

---

### 5. Fix Prompts Don't Preserve Behavior

**Current fix prompt (line ~340):**
```python
prompt = f"""Fix the code issues listed below. ONLY fix these issues.

Issues to fix:
{findings_text}

Rules:
- Fix ONLY the listed issues
- Keep public APIs same
- No architecture changes
- No dependency additions

Return ONLY the complete fixed code. No markdown. No explanation.

Original code:
{original_code}"""
```

**Problems:**
1. **No test preservation** — Might break existing tests
2. **No behavior contract** — "Keep public APIs same" is vague
3. **All-or-nothing** — Returns entire file, risking unrelated changes
4. **No diff format** — Hard to review what changed

**Better Approach: Request diffs, not full files**
```python
prompt = f"""Fix ONLY the issues listed below.

Issues:
{findings_text}

RULES:
1. Change ONLY code related to these specific issues
2. Preserve all existing behavior and public APIs
3. Do NOT add new dependencies
4. Return a unified diff (git diff format)

ORIGINAL CODE:
{original_code}

Return ONLY the diff. No explanation."""
```

Then apply diff with error handling:
```python
import difflib

def apply_diff(original, diff_text):
    """Apply unified diff to original code."""
    try:
        result = difflib.unified_diff(
            original.splitlines(keepends=True),
            # ... parse diff and apply
        )
        return result
    except Exception:
        return None  # Revert
```

---

## 🟡 ARCHITECTURE ISSUES (Should Fix)

### 6. Token Budget Allocation is Inefficient

**Current:**
```python
AUDIT_BUDGET = 12000  # tokens per iteration
# ...
findings_before, _ = audit_folder(folder, token_budget=AUDIT_BUDGET // 2)
# ...
findings_after, _ = audit_folder(folder, token_budget=AUDIT_BUDGET // 2)
```

**Problem:** Splits budget 50/50 between before/after audit. But:
- First audit finds ALL issues (expensive)
- Second audit should only check FIXED issues (cheaper)

**Better:**
```python
# Audit all files once, then only re-audit modified files
findings_before, tokens_used = audit_folder(folder, token_budget=AUDIT_BUDGET * 0.7)

# ... fix files ...

# Only audit files that were changed
modified_files = [f for f in backups_for_revert.keys()]
findings_after, tokens_after = audit_files(modified_files, token_budget=AUDIT_BUDGET * 0.3)
```

---

### 7. Strategy Selection Has Cold-Start Problem

**Current (line ~405):**
```python
def select_best_strategy(wisdom, random_chance=0.1):
    if random.random() < random_chance:
        return random.choice(list(STRATEGIES.keys()))
    
    # Calculate win rates
    win_rates = {}
    for strategy, s in stats.items():
        if s["attempts"] == 0:
            win_rates[strategy] = 0.5  # neutral
        else:
            win_rates[strategy] = s["accepts"] / s["attempts"]
```

**Problem:** All strategies start at 0.5 (neutral). First successful strategy gets boosted, creating **path dependency**. The system might lock onto a suboptimal strategy early.

**Better: Upper Confidence Bound (UCB1)**
```python
import math

def select_best_strategy_ucb1(wisdom, total_iterations):
    """Use UCB1 for better exploration/exploitation balance."""
    stats = wisdom["strategy_stats"]
    ucb_values = {}
    
    for strategy, s in stats.items():
        if s["attempts"] == 0:
            ucb_values[strategy] = float('inf')  # Try untried strategies first
        else:
            exploitation = s["accepts"] / s["attempts"]
            exploration = math.sqrt(2 * math.log(total_iterations + 1) / s["attempts"])
            ucb_values[strategy] = exploitation + exploration
    
    return max(ucb_values.items(), key=lambda x: x[1])[0]
```

---

### 8. Plateau Detection is Too Aggressive

**Current (line ~425):**
```python
def is_plateaued(results_last_n, threshold=0.01):
    if len(results_last_n) < 2:
        return False
    
    improvements = []
    for i in range(1, len(results_last_n)):
        score_before = results_last_n[i-1]["score_before"]
        score_after = results_last_n[i]["score_after"]
        improvement = score_before - score_after
        improvements.append(improvement)
    
    return all(imp < threshold for imp in improvements)
```

**Problem:** Checks if ALL recent improvements are tiny. But this triggers on:
- 5 consecutive ACCEPTs with small improvements (GOOD, not plateau!)
- Doesn't distinguish between "no progress" and "slow progress"

**Better:**
```python
def is_plateaued(results_last_n, min_iterations=5):
    """True if no ACCEPT in last N iterations."""
    if len(results_last_n) < min_iterations:
        return False
    
    # Plateau = no accepted changes recently
    accepts = [r for r in results_last_n[-min_iterations:] if r["status"] == "ACCEPT"]
    return len(accepts) == 0
```

---

### 9. No Multi-Folder Prioritization

**Current:** Iterates through all folders every iteration.

**Problem:** If you have 5 folders, iteration 1 touches all 5. But maybe only 1 folder has critical issues.

**Better:**
```python
def select_folder_to_audit(folders, wisdom):
    """Pick folder with highest potential for improvement."""
    # Option 1: Highest current score (most issues)
    # Option 2: Least recently audited
    # Option 3: Best historical improvement rate
    
    folder_stats = wisdom.get("folder_stats", {})
    
    # Prioritize folders with high scores (more issues to fix)
    scores = {}
    for folder in folders:
        last_score = folder_stats.get(folder, {}).get("last_score", 0)
        last_audit = folder_stats.get(folder, {}).get("last_audit", 0)
        # Higher score + older audit = higher priority
        scores[folder] = last_score * (1 + time.time() - last_audit)
    
    return max(scores.items(), key=lambda x: x[1])[0]
```

---

## 🟢 BEHAVIORAL ISSUES (Nice to Fix)

### 10. No Progress Summary Per Session

**Current:** Shows iteration count and best score.

**Missing:**
- "You've fixed 47 critical issues this session"
- "Security issues reduced by 60%"
- "Most improved file: api.py (12 → 3 issues)"

**Add:**
```python
def generate_session_summary(wisdom, audit_results):
    """Generate human-readable summary."""
    total_accepts = sum(1 for r in audit_results if r["status"] == "ACCEPT")
    critical_fixed = sum(r["score_before"] - r["score_after"] 
                         for r in audit_results if r["status"] == "ACCEPT")
    
    return f"""
Session Summary:
  Iterations: {len(audit_results)}
  Accepted changes: {total_accepts}
  Rejected changes: {len(audit_results) - total_accepts}
  Critical issues fixed: ~{critical_fixed / 10:.0f}
  Best score: {wisdom['best_score']:.2f}
  Total improvement: {wisdom['total_improvement']:.2f}
"""
```

---

### 11. Backup Management is Naive

**Current:** Creates backups, never cleans up automatically.

**Problem:** `_backups/` grows unbounded.

**Better:**
```python
def cleanup_old_backups(max_backups_per_file=3, max_age_days=7):
    """Keep only recent backups."""
    if not BACKUP_DIR.exists():
        return
    
    # Group backups by original filename
    by_file = {}
    for bak in BACKUP_DIR.glob("*.bak"):
        # Parse: filename.timestamp.bak
        name_parts = bak.name.rsplit(".", 2)
        if len(name_parts) >= 2:
            original_name = name_parts[0]
            by_file.setdefault(original_name, []).append(bak)
    
    # Keep only 3 most recent per file
    for original_name, backups in by_file.items():
        backups.sort(key=lambda b: b.stat().st_mtime, reverse=True)
        for old_bak in backups[3:]:
            old_bak.unlink()
```

---

### 12. No Human Review Workflow

**Current:** Fully autonomous, no pause for review.

**Problem:** User might want to review major changes before committing.

**Better: Add "review mode"**
```python
# In local_config.json
{
  "review_mode": true,  # Pause after each ACCEPT for review
  "auto_commit": false,  # Don't commit automatically
}

# In mode_autonomous():
if status == "ACCEPT" and cfg.get("review_mode"):
    print(f"\n  Changes ready for review:")
    print(f"  Modified files: {list(backups_for_revert.keys())}")
    print(f"  Press 'y' to keep, 'n' to revert, 's' to skip review mode")
    
    choice = input("  Keep changes? [y/n/s]: ")
    if choice.lower() == 'n':
        # Revert
        for filepath, backup_path in backups_for_revert.items():
            revert_from_backup(filepath, backup_path)
        status = "REJECT (user)"
```

---

## 📊 MODEL-SPECIFIC RECOMMENDATIONS

### Groq (Llama-3.3-70b) for Auditing

**Strengths:**
- Fast inference
- Good at pattern recognition
- Free tier sufficient

**Weaknesses:**
- Can hallucinate issues
- Inconsistent severity classification

**Prompt Tuning:**
```python
# Add to audit prompt:
"""
BEFORE FLAGGING AN ISSUE, ASK:
1. Will this actually cause a bug or crash?
2. Is this a security risk in production?
3. Am I certain, or just guessing?

If unsure, DON'T flag it. Better to miss a minor issue than create noise.
"""
```

---

### Gemini (2.0-flash) for Fixing

**Strengths:**
- Good code generation
- Handles large contexts
- Cheap

**Weaknesses:**
- Can over-refactor
- Sometimes breaks existing behavior
- May truncate long files

**Prompt Tuning:**
```python
# Add to fix prompt:
"""
CRITICAL: 
- Preserve ALL existing behavior unless it's the specific bug being fixed
- Do NOT refactor unrelated code
- Do NOT change variable names unless they're part of the bug
- If the fix requires major changes, say "MANUAL_REVIEW_REQUIRED" instead of guessing
"""
```

---

## 🎯 PRIORITY RECOMMENDATIONS

### Immediate (This Week)
1. ✅ **Fix accept/reject threshold** — Accept on `<=` not just `<`
2. ✅ **Add syntax validation** — Don't write broken code
3. ✅ **Improve audit prompt** — Add examples, categories, line numbers
4. ✅ **Normalize score by LOC** — Fair comparison across files

### Short-term (This Month)
5. ✅ **Implement UCB1 strategy selection** — Better exploration
6. ✅ **Request diffs instead of full files** — Safer, reviewable changes
7. ✅ **Add backup cleanup** — Prevent disk bloat
8. ✅ **Add session summaries** — Show progress to user

### Medium-term (Next Quarter)
9. ⏳ **Multi-folder prioritization** — Smart folder selection
10. ⏳ **Human review mode** — Pause for major changes
11. ⏳ **Category-weighted scoring** — Security > style
12. ⏳ **Test integration** — Run tests after fixes

---

## 🗑️ WHAT TO DISCARD

### Remove These Features

1. **`audit-only` mode as separate command**
   - Just make it a flag: `--dry-run`
   - Simpler UX

2. **`total_improvement` metric**
   - Cumulative sum is misleading (can game by oscillating)
   - Keep only `best_score`

3. **Random strategy selection (10% chance)**
   - Replace with UCB1 (handles exploration automatically)

4. **`files_fixed` counter in notes**
   - Doesn't indicate quality
   - Track `issues_fixed` instead

---

## ✅ WHAT TO KEEP (Don't Change)

### Good Design Decisions

1. **Single metric focus** — CODE_QUALITY_SCORE is the right abstraction
2. **Accept/reject loop** — Core insight from autoresearch
3. **Persistent wisdom** — learned_wisdom.json is valuable
4. **5 fixed strategies** — Good variety without overwhelming
5. **Backup-before-write** — Essential safety net
6. **TSV logging** — Easy to analyze in Excel/Sheets
7. **HTTP API server** — Clean separation of concerns
8. **Dark theme dashboard** — Professional, readable

---

## 📈 METRICS TO TRACK (Add These)

### New Columns for audit_results.tsv

```python
headers = [
    "iteration", "folder", "strategy", 
    "score_before", "score_after", "improvement",
    "tokens", "status", 
    "files_modified", "issues_fixed",  # NEW
    "syntax_valid", "tests_passing",   # NEW (future)
    "notes"
]
```

### New Wisdom Fields

```json
{
  "strategy_stats": { ... },
  "iterations": 50,
  "best_score": 1.45,
  "folder_stats": {              # NEW
    "Malanga": {
      "last_score": 1.45,
      "last_audit": 1710523200,
      "total_accepts": 12,
      "total_rejects": 3
    }
  },
  "category_stats": {            # NEW
    "bug": {"fixed": 23, "introduced": 2},
    "security": {"fixed": 5, "introduced": 0}
  }
}
```

---

## 🔮 FUTURE ENHANCEMENTS

### Phase 2: Test Integration
```python
def validate_with_tests(filepath, test_command):
    """Run tests after fix, reject if tests fail."""
    result = subprocess.run(
        test_command, shell=True, 
        capture_output=True, text=True, timeout=60
    )
    return result.returncode == 0
```

### Phase 3: Git Integration
```python
def commit_changes(folder, message):
    """Git commit accepted changes."""
    subprocess.run(["git", "add", "-A"], cwd=folder)
    subprocess.run(["git", "commit", "-m", message], cwd=folder)
```

### Phase 4: Multi-Agent Orchestration
```
Runner 1: Debugger (fix crashes)
    ↓
Runner 2: Security (fix vulnerabilities)
    ↓
Runner 3: Performance (optimize bottlenecks)
    ↓
Runner 4: Quality (fix code smells)
```

---

## CONCLUSION

The AutoResearch Local system has **solid foundations** but needs refinement in:

1. **Core logic** — Accept/reject threshold, score normalization
2. **Validation** — Syntax checking before writing
3. **Prompts** — More structured, with examples
4. **Strategy selection** — UCB1 over random exploration
5. **User experience** — Progress summaries, review mode

**Estimated impact of fixes:**
- 30-50% reduction in rejected changes (better validation)
- 2x faster convergence (UCB1 strategy selection)
- 40% more actionable audits (better prompts)
- Higher user trust (syntax validation, review mode)

The system is **80% there** — these changes will get it to **95% production-ready**.
