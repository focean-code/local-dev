"""
autoresearch_local.py — Autonomous Code Improvement System
Implements single-metric (CODE_QUALITY_SCORE), accept/reject loop, and learning.
Greatly simplified: no verification step, focused strategies, persistent wisdom.

Usage:
  python autoresearch_local.py autonomous  # main mode: 50 intelligent iterations
  python autoresearch_local.py audit-only  # read-only audit
"""

import os, json, csv, time, datetime, subprocess, urllib.request, urllib.error, shutil, argparse, random, math, sys, re
from pathlib import Path

from agent_runtime import (
    detect_project_profile,
    build_validation_plan,
    run_validation_commands,
    summarize_results,
    build_unified_diff,
)
from browser_observer import observe_with_playwright
from control_layer import enforce_agent_branch

# ── CONSOLE ENCODING (Windows-safe) ──
# Prevent UnicodeEncodeError when printing symbols like ✓/✗ to cp1252 consoles.
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ── CONFIG ──
BASE_DIR    = Path(__file__).parent.resolve()
FOLDERS     = json.loads(os.environ.get("AR_FOLDERS", "[]"))
ITERATIONS  = int(os.environ.get("AR_ITERATIONS", 50))
AUDIT_BUDGET = int(os.environ.get("AR_AUDIT_BUDGET", 12000))  # tokens
GROQ_DELAY  = int(os.environ.get("AR_GROQ_DELAY", 3))
DO_BACKUP   = os.environ.get("AR_BACKUP", "1") == "1"
OBJECTIVE   = os.environ.get("AR_OBJECTIVE", "").strip()
ENABLE_CRITIC = os.environ.get("AR_ENABLE_CRITIC", "1") == "1"
ENABLE_VALIDATION = os.environ.get("AR_ENABLE_VALIDATION", "1") == "1"
VALIDATION_TIMEOUT = int(os.environ.get("AR_VALIDATION_TIMEOUT", 120))
MAX_FILE_FIX_ATTEMPTS = int(os.environ.get("AR_MAX_FILE_FIX_ATTEMPTS", 2))
MAX_FOLDER_REPAIR_ATTEMPTS = int(os.environ.get("AR_MAX_FOLDER_REPAIR_ATTEMPTS", 2))
EXTRA_VALIDATE_COMMANDS = json.loads(os.environ.get("AR_EXTRA_VALIDATE_COMMANDS", "[]"))
STACK_HINTS = json.loads(os.environ.get("AR_STACK_HINTS", "[]"))
TOOL_COMMANDS = json.loads(os.environ.get("AR_TOOL_COMMANDS", "[]"))
TOOL_ALLOWLIST = json.loads(
    os.environ.get(
        "AR_TOOL_ALLOWLIST",
        '["python","npm","npx","node","flutter","php","composer","go","cargo","uv","pytest","playwright"]',
    )
)
BROWSER_OBSERVE = os.environ.get("AR_BROWSER_OBSERVE", "1") == "1"
BROWSER_URL = os.environ.get("AR_BROWSER_URL", "http://127.0.0.1:3000")
UI_MATCH_THRESHOLD = float(os.environ.get("AR_UI_MATCH_THRESHOLD", "0.95"))
REQUIRE_AGENT_BRANCH = os.environ.get("AR_REQUIRE_AGENT_BRANCH", "1") == "1"
AGENT_BRANCH_PREFIX = os.environ.get("AR_AGENT_BRANCH_PREFIX", "agent/")

GROQ_API_KEY   = os.environ.get("GROQ_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

GROQ_MODEL    = "llama-3.3-70b-versatile"
GEMINI_MODEL  = "gemini-2.0-flash"

AUDIT_RESULTS_FILE = BASE_DIR / "audit_results.tsv"
LEARNED_WISDOM_FILE = BASE_DIR / "learned_wisdom.json"
BACKUP_DIR   = BASE_DIR / "_backups"

EDITABLE_EXT = {
    ".py", ".js", ".ts", ".jsx", ".tsx",
    ".css", ".scss", ".sass", ".html",
    ".php", ".dart", ".sql", ".md",
}

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv",
    "dist", "build", "coverage", ".next", ".dart_tool",
    "android", "ios", ".gradle", ".expo", "vendor",
    "_backups",
}

# ── STRATEGIES ──
STRATEGIES = {
    "fix_critical_only": {
        "desc": "Only fix critical severity issues",
        "severities": ["critical"],
    },
    "fix_critical_high": {
        "desc": "Fix critical and high severity",
        "severities": ["critical", "high"],
    },
    "aggressive_refactor": {
        "desc": "Fix everything: critical, high, medium",
        "severities": ["critical", "high", "medium"],
    },
    "security_focused": {
        "desc": "Security issues only (critical + high)",
        "categories": ["security"],
        "severities": ["critical", "high"],
    },
    "performance_focused": {
        "desc": "Performance issues only",
        "categories": ["performance"],
        "severities": ["high", "medium"],
    },
}

# ── GROQ CLIENT ──
try:
    from groq import Groq
    groq_client = Groq(api_key=GROQ_API_KEY)
except ImportError:
    raise SystemExit("[error] groq not installed — run: pip install groq")


def _validate_keys():
    """Validate API keys before starting."""
    if not GROQ_API_KEY or len(GROQ_API_KEY) < 10:
        raise SystemExit(
            "[error] GROQ_API_KEY not set.\n"
            "  → Get a free key at: https://console.groq.com"
        )
    if not GEMINI_API_KEY or len(GEMINI_API_KEY) < 10:
        raise SystemExit(
            "[error] GEMINI_API_KEY not set.\n"
            "  → Get a free key at: https://aistudio.google.com/app/apikeys"
        )
    try:
        groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=1,
            timeout=15,
        )
    except Exception as e:
        err = str(e)
        if "401" in err or "invalid_api_key" in err:
            raise SystemExit(
                "[error] Invalid Groq API key (401).\n"
                "  → Create a new key at: https://console.groq.com"
            )
        print(f"  [warn] Groq key check returned: {e}")


def _call_groq(prompt, retries=3):
    """Call Groq API with retry logic."""
    for attempt in range(retries):
        try:
            r = groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                timeout=90,
            )
            return r.choices[0].message.content, r.usage.total_tokens if r.usage else 0
        except Exception as e:
            err = str(e)
            if "401" in err or "invalid_api_key" in err:
                raise SystemExit(f"[error] Groq auth failed: {e}")
            if ("429" in err or "rate" in err.lower()) and attempt < retries - 1:
                wait = 60 * (2 ** attempt)
                print(f"  [groq] rate limited — waiting {wait}s")
                time.sleep(wait)
            elif attempt == retries - 1:
                raise
            else:
                time.sleep(5)
    return None, 0


def _call_gemini(prompt, retries=2):
    """Call Gemini API via HTTP."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
    }).encode()
    
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp:
                d = json.loads(resp.read())
                text = d["candidates"][0]["content"]["parts"][0]["text"]
                tokens = d.get("usageMetadata", {}).get("totalTokenCount", 0)
                return text, tokens
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                wait = 60 * (2 ** attempt)
                print(f"  [gemini] rate limited — waiting {wait}s")
                time.sleep(wait)
            else:
                raise
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(10)
            else:
                raise
    return None, 0


# ── FILE HELPERS ──

def find_files(folder):
    """Find all editable files in folder."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
        for name in files:
            full = Path(root) / name
            if full.suffix.lower() in EDITABLE_EXT:
                try:
                    if full.stat().st_size < 200_000:
                        found.append(str(full))
                except Exception:
                    pass
    return found


def read_file(path):
    """Read file content."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        print(f"  [read error] {e}")
        return None


def backup_and_write(path, content, make_backup=True):
    """Backup original, then write new content."""
    path = Path(path)
    if DO_BACKUP and make_backup:
        BACKUP_DIR.mkdir(exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        bak = BACKUP_DIR / f"{path.name}.{ts}.bak"
        try:
            shutil.copy2(path, bak)
            print(f"    [backup] {bak.name}")
        except Exception as e:
            print(f"    [backup error] {e}")
    try:
        path.write_text(content, encoding="utf-8")
        return True
    except Exception as e:
        print(f"    [write error] {e}")
        return False


def revert_from_backup(original_path, backup_path):
    """Restore file from backup."""
    try:
        shutil.copy2(backup_path, original_path)
        return True
    except Exception as e:
        print(f"    [revert error] {e}")
        return False


# ── METRIC: CODE_QUALITY_SCORE ──

def compute_code_quality_score(findings):
    """
    Compute CODE_QUALITY_SCORE from findings.
    Lower = better (like val_bpb in autoresearch).
    """
    if not findings:
        return 0.0
    
    critical = len([f for f in findings if f.get("severity") == "critical"])
    high = len([f for f in findings if f.get("severity") == "high"])
    medium = len([f for f in findings if f.get("severity") == "medium"])
    low = len([f for f in findings if f.get("severity") == "low"])
    
    # Weighted score: critical is 10x worse than low
    score = (critical * 10 + high * 5 + medium * 2 + low * 1)
    return float(score)


def _extract_json_payload(text):
    """Extract JSON from model output, preferring fenced code blocks."""
    if not text:
        raise ValueError("empty model response")
    cleaned = text.strip()
    if "```" in cleaned:
        parts = cleaned.split("```")
        for part in parts:
            candidate = part.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            if candidate.startswith("[") or candidate.startswith("{"):
                cleaned = candidate
                break
    if cleaned.startswith("json"):
        cleaned = cleaned[4:].strip()
    return json.loads(cleaned)


def _extract_code_payload(text):
    """Extract code from a model response."""
    if not text:
        raise ValueError("empty model response")
    cleaned = text.strip()
    if "```" in cleaned:
        parts = cleaned.split("```")
        for part in parts:
            candidate = part.strip()
            if candidate.startswith(("python", "py", "ts", "tsx", "js", "jsx", "dart", "php", "html", "css")):
                candidate = candidate.split("\n", 1)[1] if "\n" in candidate else ""
            if candidate and not candidate.startswith("```"):
                cleaned = candidate
                break
    return cleaned.strip()


def _compact_findings(findings, limit=12):
    items = []
    for f in findings[:limit]:
        items.append({
            "severity": f.get("severity", ""),
            "category": f.get("category", ""),
            "line": f.get("line", f.get("line_hint", "")),
            "finding": f.get("finding", ""),
        })
    return items


def _stringify_plan(plan):
    try:
        return json.dumps(plan, indent=2, ensure_ascii=False)
    except Exception:
        return str(plan)


def _is_allowed_command(cmd):
    if not isinstance(cmd, (list, tuple)) or not cmd:
        return False
    exe = str(cmd[0]).strip().lower()
    if not exe:
        return False
    return exe in {x.lower() for x in TOOL_ALLOWLIST}


def _filter_allowed_commands(commands):
    allowed = []
    for cmd in commands or []:
        if _is_allowed_command(cmd):
            allowed.append([str(part) for part in cmd])
    return allowed


def _validate_plan_schema(plan):
    required_keys = {
        "goal": str,
        "focus_files": list,
        "stack_priorities": list,
        "validation_commands": list,
        "acceptance_criteria": str,
        "retry_policy": str,
        "risk_notes": list,
    }
    if not isinstance(plan, dict):
        return False, "plan is not an object"
    for key, typ in required_keys.items():
        if key not in plan:
            return False, f"missing key: {key}"
        if not isinstance(plan[key], typ):
            return False, f"invalid type for {key}"
    for key in list(plan.keys()):
        if key not in required_keys:
            del plan[key]
    plan["validation_commands"] = _filter_allowed_commands(plan.get("validation_commands", []))
    plan["focus_files"] = [str(x) for x in plan.get("focus_files", [])[:30]]
    plan["stack_priorities"] = [str(x) for x in plan.get("stack_priorities", [])[:10]]
    plan["risk_notes"] = [str(x) for x in plan.get("risk_notes", [])[:20]]
    return True, ""


def create_action_plan(folder, profile, wisdom, findings_before):
    """Turn the objective into a bounded execution plan."""
    objective = OBJECTIVE
    if not objective:
        return {
            "goal": "Improve code quality safely",
            "focus": "critical issues first",
            "validation_commands": [],
            "acceptance": "score improves and validation passes",
            "retry_policy": "retry once on validation failure",
        }

    summary = {
        "folder": Path(folder).name,
        "objective": objective,
        "stack_hints": STACK_HINTS,
        "profile": {
            "stacks": profile.stacks,
            "primary_stack": profile.primary_stack,
            "confidence": round(profile.confidence, 2),
            "signals": profile.signals,
        },
        "known_issues": {Path(k).name: len(v) for k, v in findings_before.items()},
        "best_score": wisdom.get("best_score"),
        "strategy_stats": wisdom.get("strategy_stats", {}),
        "tool_commands": TOOL_COMMANDS,
    }

    prompt = f"""You are a planner for an autonomous code repair agent.
Convert the objective into a concise JSON plan.

Return JSON with keys:
- goal
- focus_files
- stack_priorities
- validation_commands
- acceptance_criteria
- retry_policy
- risk_notes

Rules:
- Keep it practical and bounded.
- Prefer commands that verify real behavior.
- Do not invent tools that are not present.
- Keep validation_commands as a JSON array of command arrays.
- validation_commands must start with an allowlisted executable from: {TOOL_ALLOWLIST}

Context:
{json.dumps(summary, indent=2)}
"""
    try:
        result, _ = _call_groq(prompt)
        plan = _extract_json_payload(result)
        ok, reason = _validate_plan_schema(plan)
        if ok:
            return plan
        print(f"  [planner] schema fallback: {reason}")
    except Exception as e:
        print(f"  [planner] fallback: {e}")

    return {
        "goal": objective,
        "focus_files": [],
        "stack_priorities": profile.stacks,
        "validation_commands": [],
        "acceptance_criteria": "score improves and validation passes",
        "retry_policy": "retry once on validation failure",
        "risk_notes": [],
    }


def review_fix_with_critic(filepath, original_code, fixed_code, findings, validation_text="", plan=None):
    """Critic review for a candidate fix."""
    if not ENABLE_CRITIC:
        return True, "critic disabled"

    diff = build_unified_diff(original_code, fixed_code, Path(filepath).name)
    prompt = f"""You are a strict code-change critic.
Review the diff for correctness, regressions, behavior changes, and style-only churn.

Return JSON only:
{{"approve": true|false, "reason": "short reason", "risks": ["..."]}}

Context:
- File: {Path(filepath).name}
- Findings: {json.dumps(_compact_findings(findings), ensure_ascii=False)}
- Validation output: {validation_text[:3000]}
- Plan: {json.dumps(plan or {}, ensure_ascii=False)[:3000]}

Diff:
{diff[:12000]}
"""
    try:
        result, _ = _call_groq(prompt)
        data = _extract_json_payload(result)
        if isinstance(data, dict):
            approve = bool(data.get("approve"))
            reason = data.get("reason", "critic response")
            return approve, reason
    except Exception as e:
        return False, f"critic parse error: {e}"
    return False, "critic rejected"


# ── AUDIT ──

def audit_folder(folder_path, token_budget=AUDIT_BUDGET):
    """
    Audit all files in folder. Returns (findings_by_file, tokens_used).
    Stops when token budget exceeded.
    """
    files = find_files(folder_path)
    if not files:
        return {}, 0
    
    findings_by_file = {}
    total_tokens = 0
    
    for filepath in files:
        if total_tokens >= token_budget:
            print(f"    [budget] token limit reached ({total_tokens}/{token_budget})")
            break
        
        rel_path = str(Path(filepath).relative_to(Path(folder_path)))
        code = read_file(filepath)
        if not code:
            continue
        
        if len(code) // 4 > token_budget:
            print(f"    [skip] {rel_path} too large")
            continue
        
        prompt = f"""Audit code for bugs, security, performance, dead code issues.

Rules:
- Return ONLY valid JSON array
- Each item: {{"severity": "critical|high|medium|low", "category": "bug|security|performance|dead_code|style", "finding": "description", "line": 42}}
- Return [] if no issues
- Be conservative: only flag issues you can defend from the code itself.

File: {rel_path}

Code:
{code}"""
        
        try:
            result, tok = _call_groq(prompt)
            total_tokens += tok
            time.sleep(GROQ_DELAY)
            
            found = _extract_json_payload(result)
            if isinstance(found, list) and found:
                findings_by_file[filepath] = found
                print(f"    [{rel_path}] {len(found)} findings")
        except Exception as e:
            print(f"    [error] {rel_path}: {e}")
            continue
    
    return findings_by_file, total_tokens


def filter_findings_by_strategy(findings, strategy_name):
    """Filter findings by strategy (severities + categories)."""
    strategy = STRATEGIES.get(strategy_name, {})
    severities = strategy.get("severities", ["critical"])
    categories = strategy.get("categories")  # None = all categories
    
    filtered = []
    for f in findings:
        if f.get("severity") not in severities:
            continue
        if categories and f.get("category") not in categories:
            continue
        filtered.append(f)
    
    return filtered


# ── FIX ──

def fix_findings(filepath, original_code, findings, strategy_name, plan=None, feedback=""):
    """
    Use Gemini to fix findings.
    Returns (fixed_code, tokens_used, success).
    """
    filtered = filter_findings_by_strategy(findings, strategy_name)
    if not filtered:
        return original_code, 0, False  # Nothing to fix
    
    findings_text = "\n".join(
        f"- [{f.get('severity', '?').upper()}] {f.get('finding', '')}"
        for f in filtered[:10]  # limit to 10 to avoid huge prompts
    )

    plan_text = _stringify_plan(plan) if plan else "{}"
    
    prompt = f"""Fix the code issues listed below. ONLY fix these issues.

Issues to fix:
{findings_text}

Goal:
{OBJECTIVE or "Improve the code safely"}

Plan:
{plan_text}

Previous failure context:
{feedback or "none"}

Rules:
- Fix ONLY the listed issues
- Keep public APIs same
- No architecture changes
- No dependency additions
- Preserve behavior unless the issue requires a minimal change
- If the fix is risky, make the smallest safe change

Return ONLY the complete fixed code. No markdown. No explanation.

Original code:
{original_code}"""
    
    try:
        result, tok = _call_gemini(prompt)
        
        fixed = _extract_code_payload(result)
        
        # Validate it's not truncated
        if len(fixed) < len(original_code) * 0.2:
            return original_code, tok, False  # Suspicious truncation
        
        return fixed, tok, True
    except Exception as e:
        print(f"    [fix error] {e}")
        return original_code, 0, False


# ── LEARNING ──

def load_learned_wisdom():
    """Load learned_wisdom.json if exists."""
    if LEARNED_WISDOM_FILE.exists():
        try:
            data = json.loads(LEARNED_WISDOM_FILE.read_text())
            best = data.get("best_score")
            if not isinstance(best, (int, float)) or not math.isfinite(best):
                data["best_score"] = 1e9
            total_imp = data.get("total_improvement")
            if isinstance(total_imp, (int, float)) and not math.isfinite(total_imp):
                data["total_improvement"] = 0.0
            return data
        except Exception:
            pass
    
    # Initialize empty wisdom
    return {
        "strategy_stats": {s: {"attempts": 0, "accepts": 0} for s in STRATEGIES.keys()},
        "iterations": 0,
        "best_score": 1e9,
        "total_improvement": 0.0,
    }


def save_learned_wisdom(wisdom):
    """Save learned_wisdom.json."""
    wisdom["timestamp"] = datetime.datetime.now().isoformat()
    LEARNED_WISDOM_FILE.write_text(json.dumps(wisdom, indent=2))


def select_best_strategy(wisdom, random_chance=0.1):
    """
    Select strategy by win rate. Occasionally random for exploration.
    """
    if random.random() < random_chance:
        return random.choice(list(STRATEGIES.keys()))
    
    stats = wisdom["strategy_stats"]
    untried = [strategy for strategy, s in stats.items() if s["attempts"] == 0]
    if untried:
        return random.choice(untried)

    total_attempts = sum(max(1, s["attempts"]) for s in stats.values())
    scores = {}
    for strategy, s in stats.items():
        attempts = max(1, s["attempts"])
        exploitation = s["accepts"] / attempts
        exploration = math.sqrt(2 * math.log(total_attempts + 1) / attempts)
        scores[strategy] = exploitation + exploration

    return max(scores.items(), key=lambda x: x[1])[0]


def is_plateaued(results_last_n, threshold=0.01):
    """
    True if recent iterations have no accepted improvement.
    """
    if len(results_last_n) < 5:
        return False

    recent = results_last_n[-5:]
    accepts = [r for r in recent if str(r.get("status", "")).upper() == "ACCEPT"]
    if accepts:
        best_delta = max(
            float(r.get("score_before", 0)) - float(r.get("score_after", 0))
            for r in accepts
        )
        return best_delta < threshold
    return True


# ── LOGGING ──

def log_iteration(iteration, folder, strategy, score_before, score_after, tokens, status, notes=""):
    """Log iteration to audit_results.tsv."""
    path = AUDIT_RESULTS_FILE
    headers = [
        "iteration", "folder", "strategy", "score_before", "score_after",
        "tokens", "status", "notes"
    ]
    exists = path.exists()
    
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        if not exists:
            w.writerow(headers)
        w.writerow([
            iteration, Path(folder).name, strategy,
            f"{score_before:.2f}", f"{score_after:.2f}",
            tokens, status, notes
        ])


def _file_extension(path):
    return Path(path).suffix.lower()


def _single_file_syntax_command(filepath):
    ext = _file_extension(filepath)
    if ext == ".py":
        return ["python", "-m", "py_compile", filepath]
    if ext == ".php":
        return ["php", "-l", filepath]
    return None


def _metric_level_for_command(cmd):
    text = " ".join(cmd).lower() if isinstance(cmd, (list, tuple)) else str(cmd).lower()
    if any(x in text for x in (" test", "pytest", "php -l", " build", "flutter analyze", "cargo check", "go test")):
        return "critical"
    if any(x in text for x in ("lint", "analyze", "vet", "typecheck", "e2e", "playwright")):
        return "high"
    if any(x in text for x in ("lighthouse", "bundle", "size")):
        return "low"
    return "high"


def run_validation_pipeline(folder, profile, modified_files, validation_feedback="", extra_commands=None):
    """
    Run stack-aware validation commands and optional extra commands.
    Returns (ok, report, results).
    """
    commands = build_validation_plan(
        profile,
        modified_files,
        extra_commands=EXTRA_VALIDATE_COMMANDS,
    )
    commands = _filter_allowed_commands(commands)
    if extra_commands:
        commands.extend(_filter_allowed_commands(extra_commands))
    if TOOL_COMMANDS:
        commands.extend(_filter_allowed_commands(TOOL_COMMANDS))

    # If the folder is not clearly stack-specific, still run lightweight checks.
    if not commands:
        commands = []
        for filepath in modified_files:
            cmd = _single_file_syntax_command(filepath)
            if cmd:
                commands.append(cmd)

    if validation_feedback:
        print("    [validation context]")
        print(validation_feedback[:1200])

    if not ENABLE_VALIDATION or not commands:
        return True, "validation disabled or no commands discovered", [], {"critical_fail": False, "high_fail": False, "low_fail": False}

    ok, results = run_validation_commands(commands, cwd=folder, timeout=VALIDATION_TIMEOUT)
    report = summarize_results(results)
    critical_fail = False
    high_fail = False
    low_fail = False

    for idx, result in enumerate(results):
        if result.success:
            continue
        cmd = commands[idx] if idx < len(commands) else []
        lvl = _metric_level_for_command(cmd)
        if lvl == "critical":
            critical_fail = True
        elif lvl == "high":
            high_fail = True
        else:
            low_fail = True

    if ok and BROWSER_OBSERVE and profile.primary_stack == "node":
        dev_cmd = None
        for cmd in commands:
            if len(cmd) >= 3 and cmd[0] == "npm" and cmd[1] == "run" and cmd[2] == "dev":
                dev_cmd = cmd
                break
            if len(cmd) >= 2 and cmd[0] == "npm" and cmd[1] == "start":
                dev_cmd = cmd
                break
        if dev_cmd:
            obs = observe_with_playwright(
                cwd=folder,
                dev_command=dev_cmd,
                target_url=BROWSER_URL,
                timeout=VALIDATION_TIMEOUT,
                breakpoints=[375, 768, 1440],
            )
            report += (
                f"\nBROWSER ok={obs.ok} url={obs.url} screenshot={obs.screenshot}"
                f"\nconsole_errors={len(obs.console_errors)} request_failures={len(obs.request_failures)}"
                f"\nui_match_score={obs.ui_match_score:.3f} breakpoints={obs.breakpoints_checked}"
            )
            if obs.ui_match_score < UI_MATCH_THRESHOLD or not obs.ok:
                high_fail = True

    overall_ok = not critical_fail and not high_fail
    if low_fail and overall_ok:
        report += "\nLOW metrics failed (warning only)."
    return overall_ok, report, results, {"critical_fail": critical_fail, "high_fail": high_fail, "low_fail": low_fail}


# ── MAIN AUTONOMOUS LOOP ──

def mode_autonomous():
    """Main autonomous improvement loop."""
    _validate_keys()
    
    if not FOLDERS:
        print("[error] No folders configured.")
        return
    
    wisdom = load_learned_wisdom()
    print(f"\n[autonomous] Starting with learned wisdom from {wisdom['iterations']} previous iterations")
    print(f"  Best score on record: {wisdom['best_score']:.2f}")
    print(f"  Iterations: {ITERATIONS} × {len(FOLDERS)} folder(s)\n")
    if OBJECTIVE:
        print(f"  Goal: {OBJECTIVE}\n")
    
    iteration = wisdom["iterations"]
    
    for it in range(iteration + 1, iteration + ITERATIONS + 1):
        print(f"\n{'='*60}")
        print(f"  Iteration {it}/{iteration + ITERATIONS}")
        print(f"{'='*60}\n")
        
        for folder in FOLDERS:
            folder_name = Path(folder).name
            
            if not Path(folder).is_dir():
                print(f"[{folder_name}] SKIP: not found")
                continue
            if REQUIRE_AGENT_BRANCH:
                branch_ok, branch_reason = enforce_agent_branch(folder, AGENT_BRANCH_PREFIX)
                if not branch_ok:
                    print(f"[{folder_name}] SKIP: branch policy violation ({branch_reason})")
                    continue
             
            print(f"[{folder_name}]")
            profile = detect_project_profile(folder, find_files(folder))
            print(f"  [profile] primary stack: {profile.primary_stack} (confidence {profile.confidence:.2f})")
            if profile.signals:
                print(f"  [profile] signals: {', '.join(profile.signals)}")
            
            # ── STEP 1: Measure current state ──
            print("  [step 1/4] Measuring current code quality...")
            findings_before, _ = audit_folder(folder, token_budget=AUDIT_BUDGET // 2)
            score_before = sum(compute_code_quality_score(f) for f in findings_before.values())
            print(f"    Score: {score_before:.2f}")

            # Build a bounded plan for this folder and objective.
            plan = create_action_plan(folder, profile, wisdom, findings_before)
            planned_validation = plan.get("validation_commands") if isinstance(plan, dict) else []
            planned_validation = _filter_allowed_commands(planned_validation)
            if planned_validation:
                print("  [plan] extra validation commands requested by planner:")
                for cmd in planned_validation[:5]:
                    print(f"    - {' '.join(cmd)}")
            
            # ── STEP 2: Select strategy ──
            strategy = select_best_strategy(wisdom)
            print(f"  [step 2/4] Selected strategy: {strategy}")
            print(f"    {STRATEGIES[strategy]['desc']}")
            
            # ── STEP 3: Audit + Fix ──
            print("  [step 3/4] Auditing and fixing...")
            accepted = False
            status = "REJECT"
            files_fixed = 0
            total_fix_tokens = 0
            score_after = score_before
            improvement = 0.0
            final_validation_ok = False
            final_validation_report = ""
            backups_for_revert = {}

            original_snapshots = {}
            for filepath in findings_before.keys():
                original_snapshots[filepath] = read_file(filepath)

            for repair_round in range(MAX_FOLDER_REPAIR_ATTEMPTS):
                if repair_round > 0:
                    print(f"    [retry] repair round {repair_round + 1}/{MAX_FOLDER_REPAIR_ATTEMPTS}")
                    for filepath, backup_path in list(backups_for_revert.items()):
                        revert_from_backup(filepath, backup_path)
                        print(f"      [reverted] {Path(filepath).name}")

                backups_for_revert = {}
                files_fixed = 0
                total_fix_tokens = 0
                validation_feedback = final_validation_report if repair_round > 0 else ""
                changed_files = []

                for filepath, findings in findings_before.items():
                    filtered = filter_findings_by_strategy(findings, strategy)
                    if not filtered:
                        continue

                    rel_path = str(Path(filepath).relative_to(Path(folder)))
                    print(f"    [{rel_path}] {len(filtered)} fixable issues")

                    original = original_snapshots.get(filepath)
                    if not original:
                        continue

                    file_feedback = validation_feedback
                    fixed = original
                    file_success = False
                    file_tokens = 0

                    for file_attempt in range(MAX_FILE_FIX_ATTEMPTS):
                        fixed_candidate, tok, success = fix_findings(
                            filepath,
                            original,
                            findings,
                            strategy,
                            plan=plan,
                            feedback=file_feedback,
                        )
                        file_tokens += tok

                        if not success or fixed_candidate == original:
                            file_feedback = "Fixer returned no usable change."
                            continue

                        syntax_command = _single_file_syntax_command(filepath)
                        if syntax_command and ENABLE_VALIDATION:
                            syntax_ok, syntax_results = run_validation_commands(
                                [syntax_command],
                                cwd=folder,
                                timeout=VALIDATION_TIMEOUT,
                            )
                            syntax_report = summarize_results(syntax_results)
                            if not syntax_ok:
                                file_feedback = f"Syntax validation failed:\n{syntax_report}"
                                print("      → Syntax validation failed")
                                continue

                        critic_ok, critic_reason = review_fix_with_critic(
                            filepath,
                            original,
                            fixed_candidate,
                            findings,
                            validation_text=file_feedback,
                            plan=plan,
                        )
                        if not critic_ok:
                            file_feedback = f"Critic rejected change: {critic_reason}"
                            print(f"      → Critic rejected: {critic_reason}")
                            continue

                        fixed = fixed_candidate
                        file_success = True
                        break

                    if not file_success:
                        total_fix_tokens += file_tokens
                        print("      → No safe fix produced")
                        continue

                    total_fix_tokens += file_tokens
                    BACKUP_DIR.mkdir(exist_ok=True)
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    backup_path = BACKUP_DIR / f"{Path(filepath).name}.{ts}.bak"
                    shutil.copy2(filepath, backup_path)
                    backups_for_revert[filepath] = str(backup_path)

                    if backup_and_write(filepath, fixed, make_backup=False):
                        files_fixed += 1
                        changed_files.append(filepath)
                        print("      → Fixed")
                    else:
                        file_feedback = "Write failed"
                        print("      → Write failed")

                validation_commands = []
                if isinstance(plan, dict):
                    validation_commands = plan.get("validation_commands", []) or []

                print("  [step 4/4] Validating changes...")
                validation_ok, validation_report, _, gates = run_validation_pipeline(
                    folder,
                    profile,
                    changed_files,
                    validation_feedback=validation_feedback,
                    extra_commands=validation_commands,
                )
                final_validation_report = validation_report
                if validation_ok:
                    final_validation_ok = True
                    if validation_report:
                        print(validation_report)
                    break

                print("    [validation failed]")
                if validation_report:
                    print(validation_report)
                if gates.get("critical_fail"):
                    print("    [gate] critical metrics failed -> immediate reject")
                    break
                for filepath, backup_path in backups_for_revert.items():
                    revert_from_backup(filepath, backup_path)
                    print(f"    [reverted] {Path(filepath).name}")
                final_validation_report = validation_report

            if final_validation_ok:
                print("  [step 4/4] Measuring improvement...")
                findings_after, _ = audit_folder(folder, token_budget=AUDIT_BUDGET // 2)
                score_after = sum(compute_code_quality_score(f) for f in findings_after.values())
                improvement = score_before - score_after
                print(f"    Score: {score_after:.2f} (improvement: {improvement:+.2f})")

                if score_after < score_before:
                    status = "ACCEPT"
                    accepted = True
                    print(f"  ✓ ACCEPTED (improved by {improvement:.2f})")
                    wisdom["strategy_stats"][strategy]["accepts"] += 1
                else:
                    status = "REJECT"
                    print(f"  ✗ REJECTED (regressed by {-improvement:.2f})")
                    for filepath, backup_path in backups_for_revert.items():
                        revert_from_backup(filepath, backup_path)
                        print(f"    [reverted] {Path(filepath).name}")
                    score_after = score_before
            else:
                print("  ✗ REJECTED (validation did not converge)")
                status = "REJECT"
                for filepath, backup_path in backups_for_revert.items():
                    revert_from_backup(filepath, backup_path)
                    print(f"    [reverted] {Path(filepath).name}")

            wisdom["strategy_stats"][strategy]["attempts"] += 1

            if score_after < wisdom["best_score"]:
                wisdom["best_score"] = score_after
                print(f"  🎯 New personal best: {score_after:.2f}")

            wisdom["total_improvement"] += improvement

            notes = f"files_fixed:{files_fixed}"
            if accepted:
                notes += ",accepted_after_validation"
            if final_validation_report:
                notes += ",validated"

            log_iteration(
                it,
                folder,
                strategy,
                score_before,
                score_after,
                total_fix_tokens,
                status,
                notes,
            )

            recent_results = []
            try:
                with open(AUDIT_RESULTS_FILE, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f, delimiter="\t")
                    recent_results = list(reader)
            except Exception:
                pass

            if is_plateaued(recent_results, threshold=0.01):
                print("  ⚠ Plateau detected in last 5 iterations")
    
    # Save learned wisdom before exit
    wisdom["iterations"] = iteration + ITERATIONS
    save_learned_wisdom(wisdom)
    
    print(f"\n{'='*60}")
    print(f"  Completed {ITERATIONS} iterations")
    print(f"  Best score: {wisdom['best_score']:.2f}")
    print(f"  Total improvement: {wisdom['total_improvement']:+.2f}")
    print(f"  Learned wisdom saved to {LEARNED_WISDOM_FILE.name}")
    print(f"{'='*60}\n")


def mode_audit_only():
    """Read-only audit mode."""
    _validate_keys()
    
    if not FOLDERS:
        print("[error] No folders configured.")
        return
    
    print(f"\n[audit-only] Scanning {len(FOLDERS)} folder(s)...\n")
    
    for folder in FOLDERS:
        folder_name = Path(folder).name
        print(f"[{folder_name}]")
        
        if not Path(folder).is_dir():
            print("  SKIP: not found")
            continue
        
        findings_by_file, _ = audit_folder(folder)
        
        total_issues = sum(len(f) for f in findings_by_file.values())
        total_critical = sum(len([x for x in f if x.get("severity") == "critical"]) 
                            for f in findings_by_file.values())
        
        print(f"  {len(findings_by_file)} files with issues")
        print(f"  {total_issues} total issues ({total_critical} critical)")
    
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["autonomous", "audit-only"], nargs="?", default="autonomous")
    args = parser.parse_args()
    
    if args.mode == "autonomous":
        mode_autonomous()
    elif args.mode == "audit-only":
        mode_audit_only()
