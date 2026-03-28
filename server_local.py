"""
server_local.py â€” AutoResearch Local File Edition
Works with ANY folder on your computer. No git required.

Run:
    python server_local.py

Then open: http://localhost:7843
"""

import os, sys, json, subprocess, threading, time, datetime, csv, shutil, math, shlex
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from agent_runtime import run_command
from mcp_client import MCPRegistry
from control_layer import (
    enforce_agent_branch,
    infer_workspace_mode,
    load_control_state,
    save_control_state,
    should_use_jules,
)
from deploy_adapters import (
    deploy_flutter_firebase,
    deploy_php_railway,
    deploy_saas_fly,
    deploy_web_vercel,
)

BASE_DIR   = Path(__file__).parent.resolve()
SCRIPT     = BASE_DIR / "autoresearch_local.py"
CONFIG     = BASE_DIR / "local_config.json"
AUDIT_RESULTS = BASE_DIR / "audit_results.tsv"
LEARNED_WISDOM = BASE_DIR / "learned_wisdom.json"
CHAT_LOG   = BASE_DIR / "local_chat.json"
LOG_FILE   = BASE_DIR / "local_console.log"
BACKUP_DIR = BASE_DIR / "_backups"

PORT = 7843

EDITABLE_EXT = {
    ".py", ".js", ".ts", ".jsx", ".tsx",
    ".css", ".scss", ".sass", ".html",
    ".php", ".dart", ".sql", ".md",
    ".json", ".yaml", ".yml", ".env",
    ".txt", ".sh", ".bash",
}

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv",
    "dist", "build", "coverage", ".next", ".dart_tool",
    "android", "ios", ".gradle", ".expo", "vendor",
    "_backups",
}

MAX_FILE_SIZE = 200_000  # 200KB â€” skip larger files

# â”€â”€ PROCESS STATE â”€â”€
agent_process  = None
agent_lock     = threading.Lock()
live_log       = []
MAX_LOG        = 600
MCP = MCPRegistry()
SAFE_CMD_ALLOWLIST = {"python", "npm", "npx", "node", "flutter", "php", "composer", "go", "cargo", "uv", "pytest"}


# â”€â”€ CONFIG â”€â”€

def load_config():
    defaults = {
        "folders": [],
        "iterations": 50,
        "audit_budget": 12000,
        "groq_delay": 3,
        "mode": "autonomous",
        "backup_before_write": True,
        "objective": "",
        "enable_critic": True,
        "enable_validation": True,
        "validation_timeout": 120,
        "max_file_fix_attempts": 2,
        "max_folder_repair_attempts": 2,
        "extra_validate_commands": [],
        "stack_hints": [],
        "tool_commands": [],
        "tool_allowlist": ["python", "npm", "npx", "node", "flutter", "php", "composer", "go", "cargo", "uv", "pytest", "playwright"],
        "browser_observe": True,
        "browser_url": "http://127.0.0.1:3000",
        "mcp_servers": [],
        "chat_model": "llama-3.3-70b-versatile",
        "control": load_control_state(str(BASE_DIR)),
        "env": {
            "GROQ_API_KEY":   "",
            "GEMINI_API_KEY": "",
        }
    }
    if CONFIG.exists():
        try:
            saved = json.loads(CONFIG.read_text())
            defaults.update(saved)
            defaults["env"].update(saved.get("env", {}))
        except Exception:
            pass
    if defaults.get("mode") not in {"autonomous", "audit-only"}:
        defaults["mode"] = "autonomous"
    return defaults


def save_config(cfg):
    for k in list((cfg.get("env") or {}).keys()):
        cfg["env"][k] = ""
    tmp = str(CONFIG) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, str(CONFIG))
    MCP.configure(cfg.get("mcp_servers", []))
    if isinstance(cfg.get("control"), dict):
        save_control_state(str(BASE_DIR), cfg["control"])


# â”€â”€ FILE TREE â”€â”€

def scan_folder(folder_path):
    """Return all editable files in a folder, recursively."""
    folder = Path(folder_path)
    if not folder.is_dir():
        return []
    results = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
        for name in sorted(files):
            full = Path(root) / name
            if full.suffix.lower() not in EDITABLE_EXT:
                continue
            try:
                size = full.stat().st_size
                if size > MAX_FILE_SIZE:
                    continue
            except Exception:
                continue
            rel = str(full.relative_to(folder))
            results.append({
                "path":    str(full),
                "rel":     rel,
                "name":    name,
                "ext":     full.suffix.lower(),
                "size":    size,
                "folder":  folder_path,
                "modified": full.stat().st_mtime,
            })
    return results


def read_file_content(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        return None


def write_file_content(path, content, backup=True):
    """Write content to file, optionally backing up the original first."""
    path = Path(path)
    if backup:
        BACKUP_DIR.mkdir(exist_ok=True)
        ts  = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        bak = BACKUP_DIR / f"{path.name}.{ts}.bak"
        try:
            shutil.copy2(path, bak)
        except Exception:
            pass
    try:
        path.write_text(content, encoding="utf-8")
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# â”€â”€ LOG â”€â”€

def log(line):
    ts  = datetime.datetime.now().strftime("%H:%M:%S")
    msg = f"[{ts}] {line.rstrip()}"
    live_log.append(msg)
    if len(live_log) > MAX_LOG:
        live_log[:] = live_log[-MAX_LOG:]
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def _is_command_allowed(tokens):
    if not tokens:
        return False
    cfg = load_config()
    dynamic = set(str(x).lower() for x in cfg.get("tool_allowlist", []))
    return str(tokens[0]).lower() in (SAFE_CMD_ALLOWLIST | dynamic)


def _exec_console_command(raw_command, cwd=None, timeout=90):
    tokens = shlex.split(raw_command, posix=False)
    if not _is_command_allowed(tokens):
        return {"ok": False, "error": "Command blocked by allowlist"}
    workdir = cwd or str(BASE_DIR)
    result = run_command(tokens, cwd=workdir, timeout=timeout)
    return {
        "ok": result.success,
        "command": result.command,
        "returncode": result.returncode,
        "timed_out": result.timed_out,
        "output": result.output[-12000:],
    }


def _handle_chat_command(content):
    text = (content or "").strip()
    if not text.startswith("/"):
        return None
    cfg = load_config()
    parts = text.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "/status":
        return {"ok": True, "content": json.dumps({"agent": agent_status(), "folders": cfg.get("folders", [])}, indent=2)}
    if cmd == "/help":
        return {
            "ok": True,
            "content": (
                "Commands:\n"
                "/status\n"
                "/start [autonomous|audit-only]\n"
                "/stop\n"
                "/run <allowlisted command>\n"
                "/mcp <server> <method> [json params]\n"
            ),
        }
    if cmd == "/start":
        mode = arg if arg in {"autonomous", "audit-only"} else cfg.get("mode", "autonomous")
        return start_agent(mode, cfg) | {"content": f"start {mode}"}
    if cmd == "/stop":
        return stop_agent() | {"content": "stop"}
    if cmd == "/run":
        if not arg:
            return {"ok": False, "error": "Usage: /run <command>"}
        out = _exec_console_command(arg, cwd=(cfg.get("folders") or [str(BASE_DIR)])[0], timeout=cfg.get("validation_timeout", 120))
        return {"ok": out["ok"], "content": out.get("output", ""), "meta": out}
    if cmd == "/mcp":
        sub = arg.split(maxsplit=2)
        if len(sub) < 2:
            return {"ok": False, "error": "Usage: /mcp <server> <method> [json_params]"}
        server_name, method = sub[0], sub[1]
        params = {}
        if len(sub) > 2:
            try:
                params = json.loads(sub[2])
            except Exception:
                return {"ok": False, "error": "Invalid JSON params"}
        result = MCP.call(server_name, method, params=params, timeout=25)
        return {"ok": result.get("ok", False), "content": json.dumps(result, indent=2)}
    return {"ok": False, "error": f"Unknown command: {cmd}"}


def _mcp_presets():
    return {
        "servers": [
            {
                "name": "github",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-github"],
                "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}"},
            },
            {
                "name": "supabase",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@supabase/mcp-server-supabase"],
                "env": {"SUPABASE_ACCESS_TOKEN": "${SUPABASE_ACCESS_TOKEN}"},
            },
            {
                "name": "vercel",
                "transport": "http",
                "endpoint": "https://mcp.vercel.com",
                "headers": {"Authorization": "Bearer ${VERCEL_TOKEN}"},
            },
        ]
    }


# â”€â”€ AGENT â”€â”€

def start_agent(mode, cfg):
    global agent_process
    with agent_lock:
        if agent_process and agent_process.poll() is None:
            return {"ok": False, "error": "Agent already running"}

        if mode not in {"autonomous", "audit-only"}:
            mode = cfg.get("mode", "autonomous")
        if mode not in {"autonomous", "audit-only"}:
            mode = "autonomous"

        env = os.environ.copy()
        env["GROQ_API_KEY"]   = cfg["env"].get("GROQ_API_KEY", "") or os.environ.get("GROQ_API_KEY", "")
        env["GEMINI_API_KEY"] = cfg["env"].get("GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", "")
        env["AR_FOLDERS"]     = json.dumps(cfg.get("folders", []))
        env["AR_ITERATIONS"]  = str(cfg.get("iterations", 50))
        env["AR_AUDIT_BUDGET"] = str(cfg.get("audit_budget", 12000))
        env["AR_GROQ_DELAY"]  = str(cfg.get("groq_delay", 3))
        env["AR_BACKUP"]      = "1" if cfg.get("backup_before_write", True) else "0"
        env["AR_OBJECTIVE"]   = cfg.get("objective", "")
        env["AR_ENABLE_CRITIC"] = "1" if cfg.get("enable_critic", True) else "0"
        env["AR_ENABLE_VALIDATION"] = "1" if cfg.get("enable_validation", True) else "0"
        env["AR_VALIDATION_TIMEOUT"] = str(cfg.get("validation_timeout", 120))
        env["AR_MAX_FILE_FIX_ATTEMPTS"] = str(cfg.get("max_file_fix_attempts", 2))
        env["AR_MAX_FOLDER_REPAIR_ATTEMPTS"] = str(cfg.get("max_folder_repair_attempts", 2))
        env["AR_EXTRA_VALIDATE_COMMANDS"] = json.dumps(cfg.get("extra_validate_commands", []))
        env["AR_STACK_HINTS"] = json.dumps(cfg.get("stack_hints", []))
        env["AR_TOOL_COMMANDS"] = json.dumps(cfg.get("tool_commands", []))
        env["AR_TOOL_ALLOWLIST"] = json.dumps(cfg.get("tool_allowlist", []))
        env["AR_BROWSER_OBSERVE"] = "1" if cfg.get("browser_observe", True) else "0"
        env["AR_BROWSER_URL"] = cfg.get("browser_url", "http://127.0.0.1:3000")
        control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
        env["AR_REQUIRE_AGENT_BRANCH"] = "1" if control.get("require_agent_branch", True) else "0"
        env["AR_AGENT_BRANCH_PREFIX"] = str(control.get("agent_branch_prefix", "agent/"))
        if control.get("require_agent_branch", True):
            for folder in cfg.get("folders", [])[:1]:
                ok, reason = enforce_agent_branch(folder, str(control.get("agent_branch_prefix", "agent/")))
                if not ok:
                    return {"ok": False, "error": f"Branch policy failed for {folder}: {reason}"}

        if not SCRIPT.exists():
            return {"ok": False, "error": f"autoresearch_local.py not found at {SCRIPT}"}

        cmd = [sys.executable, str(SCRIPT), mode]
        log(f">>> Starting agent: {' '.join(cmd)}")

        try:
            proc = subprocess.Popen(
                cmd, cwd=str(BASE_DIR), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
            agent_process = proc
            threading.Thread(target=_stream, args=(proc,), daemon=True).start()
            return {"ok": True, "pid": proc.pid}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def stop_agent():
    global agent_process
    with agent_lock:
        if not agent_process or agent_process.poll() is not None:
            return {"ok": False, "error": "No agent running"}
        try:
            agent_process.terminate()
            try: agent_process.wait(timeout=5)
            except subprocess.TimeoutExpired: agent_process.kill()
            log(">>> Agent stopped by user")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def agent_status():
    if not agent_process: return "idle"
    if agent_process.poll() is None: return "running"
    return "done" if agent_process.returncode == 0 else f"error({agent_process.returncode})"


def _stream(proc):
    for line in iter(proc.stdout.readline, ""):
        if line: log(line)
    proc.stdout.close()


# â”€â”€ TSV â”€â”€

def read_tsv(path):
    if not Path(path).exists(): return []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return list(csv.DictReader(f, delimiter="\t"))
    except Exception:
        return []


def write_result(row):
    path    = AUDIT_RESULTS
    headers = ["timestamp","folder","file","category","outcome","tokens","notes"]
    exists  = path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        if not exists: w.writerow(headers)
        w.writerow([row.get(h, "") for h in headers])


# â”€â”€ CHAT LOG â”€â”€

def load_chat():
    if CHAT_LOG.exists():
        try: return json.loads(CHAT_LOG.read_text())
        except: pass
    return []


def save_chat(messages):
    CHAT_LOG.write_text(json.dumps(messages, indent=2))


# â”€â”€ HTTP â”€â”€

class Handler(BaseHTTPRequestHandler):

    def log_message(self, *a): pass

    def _json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        try: return json.loads(raw) if raw else {}
        except: return {}

    def do_GET(self):
        p  = urlparse(self.path)
        qs = parse_qs(p.query)
        path = p.path

        if path in ("/", "/index.html"):
            f = BASE_DIR / "localconsole.html"
            self._html(f.read_bytes() if f.exists() else b"<h1>localconsole.html not found</h1>")
            return

        if path == "/api/status":
            cfg = load_config()
            primary = (cfg.get("folders") or [str(BASE_DIR)])[0]
            workspace_mode = infer_workspace_mode(primary)
            control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
            task_type = str(control.get("task_type", "feature"))
            budget_remaining = int(control.get("jules_daily_budget", 15)) - int(control.get("jules_budget_used", 0))
            self._json({
                "agent": agent_status(),
                "pid":   agent_process.pid if agent_process and agent_process.poll() is None else None,
                "folders": cfg.get("folders", []),
                "config": {k: v for k, v in cfg.items() if k != "env"},
                "env_set": {
                    "GROQ_API_KEY":   bool(cfg["env"].get("GROQ_API_KEY") or os.environ.get("GROQ_API_KEY")),
                    "GEMINI_API_KEY": bool(cfg["env"].get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY")),
                },
                "control_status": {
                    "workspace_mode": workspace_mode,
                    "recommend_jules": should_use_jules(task_type, workspace_mode, budget_remaining),
                    "budget_remaining": budget_remaining,
                },
            })
        elif path == "/api/logs":
            n = int(qs.get("n", [200])[0])
            self._json({"lines": live_log[-n:]})
        elif path == "/api/results":
            self._json({"rows": read_tsv(AUDIT_RESULTS)})
        elif path == "/api/audit":
            # For backwards compatibility
            self._json({"rows": read_tsv(AUDIT_RESULTS)})
        elif path == "/api/wisdom":
            if LEARNED_WISDOM.exists():
                try:
                    wisdom = json.loads(LEARNED_WISDOM.read_text())
                    best = wisdom.get("best_score")
                    if not isinstance(best, (int, float)) or not math.isfinite(best):
                        wisdom["best_score"] = None
                    total_imp = wisdom.get("total_improvement")
                    if isinstance(total_imp, (int, float)) and not math.isfinite(total_imp):
                        wisdom["total_improvement"] = 0.0
                    self._json(wisdom)
                except Exception:
                    self._json({"error": "Could not read learned wisdom"}, 400)
            else:
                self._json({
                    "strategy_stats": {},
                    "iterations": 0,
                    "best_score": None,
                    "total_improvement": 0.0,
                })
        elif path == "/api/config":
            cfg  = load_config()
            safe = dict(cfg)
            safe["env"]     = {k: ("set" if v else "") for k, v in cfg["env"].items()}
            safe["env_set"] = {"GROQ_API_KEY": bool(cfg["env"].get("GROQ_API_KEY") or os.environ.get("GROQ_API_KEY")),
                               "GEMINI_API_KEY": bool(cfg["env"].get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY"))}
            self._json(safe)
        elif path == "/api/control/status":
            cfg = load_config()
            control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
            folder = (cfg.get("folders") or [str(BASE_DIR)])[0]
            mode = infer_workspace_mode(folder)
            budget_remaining = int(control.get("jules_daily_budget", 15)) - int(control.get("jules_budget_used", 0))
            task_type = str(control.get("task_type", "feature"))
            branch_ok, branch_reason = enforce_agent_branch(folder, str(control.get("agent_branch_prefix", "agent/")))
            self._json(
                {
                    "workspace_mode": mode,
                    "branch_ok": branch_ok,
                    "branch_reason": branch_reason,
                    "recommend_jules": should_use_jules(task_type, mode, budget_remaining),
                    "budget_remaining": budget_remaining,
                    "control": control,
                }
            )
        elif path == "/api/chat":
            self._json({"messages": load_chat()})
        elif path == "/api/backups":
            BACKUP_DIR.mkdir(exist_ok=True)
            files = sorted(BACKUP_DIR.glob("*.bak"), key=lambda f: f.stat().st_mtime, reverse=True)
            self._json({"backups": [{"name": f.name, "size": f.stat().st_size, "path": str(f)} for f in files[:50]]})
        elif path == "/api/mcp/status":
            cfg = load_config()
            MCP.configure(cfg.get("mcp_servers", []))
            self._json({"servers": MCP.status()})
        elif path == "/api/presets/mcp":
            self._json(_mcp_presets())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        data = self._body()
        path = urlparse(self.path).path

        if path == "/api/agent/start":
            cfg  = load_config()
            mode = data.get("mode", cfg.get("mode", "autonomous"))
            self._json(start_agent(mode, cfg))

        elif path == "/api/agent/stop":
            self._json(stop_agent())

        elif path == "/api/config/save":
            cfg = load_config()
            numeric_fields = {
                "iterations",
                "audit_budget",
                "groq_delay",
                "validation_timeout",
                "max_file_fix_attempts",
                "max_folder_repair_attempts",
            }
            for f in (
                "iterations",
                "audit_budget",
                "groq_delay",
                "mode",
                "backup_before_write",
                "objective",
                "enable_critic",
                "enable_validation",
                "validation_timeout",
                "max_file_fix_attempts",
                "max_folder_repair_attempts",
                "extra_validate_commands",
                "stack_hints",
                "tool_commands",
                "tool_allowlist",
                "browser_observe",
                "browser_url",
                "mcp_servers",
                "chat_model",
                "control",
            ):
                if f in data: cfg[f] = data[f]
            for f in numeric_fields:
                if f in cfg:
                    try:
                        cfg[f] = int(cfg[f])
                    except Exception:
                        pass
            if cfg.get("mode") not in {"autonomous", "audit-only"}:
                cfg["mode"] = "autonomous"
            if "env" in data:
                for k, v in data["env"].items():
                    if v and v != "set":
                        cfg["env"][k] = v
                        os.environ[k] = v
            save_config(cfg)
            self._json({"ok": True})
        elif path == "/api/control/save":
            cfg = load_config()
            control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
            for key in (
                "execution_mode",
                "jules_daily_budget",
                "jules_budget_used",
                "require_agent_branch",
                "agent_branch_prefix",
                "deploy_target",
                "platform",
                "task_type",
            ):
                if key in data:
                    control[key] = data[key]
            cfg["control"] = control
            save_config(cfg)
            self._json({"ok": True, "control": control})
        elif path == "/api/control/route":
            cfg = load_config()
            control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
            folder = str(data.get("cwd", (cfg.get("folders") or [str(BASE_DIR)])[0]))
            workspace_mode = infer_workspace_mode(folder)
            task_type = str(data.get("task_type", control.get("task_type", "feature")))
            budget_remaining = int(control.get("jules_daily_budget", 15)) - int(control.get("jules_budget_used", 0))
            execution_mode = str(control.get("execution_mode", "auto"))
            if execution_mode == "jules":
                route = "jules"
            elif execution_mode == "local":
                route = "local"
            else:
                route = "jules" if should_use_jules(task_type, workspace_mode, budget_remaining) else "local"
            self._json(
                {
                    "ok": True,
                    "route": route,
                    "workspace_mode": workspace_mode,
                    "task_type": task_type,
                    "budget_remaining": budget_remaining,
                }
            )
        elif path == "/api/delegate/jules":
            # Placeholder delegation endpoint: returns command user can run or wire to MCP.
            cfg = load_config()
            control = cfg.get("control", {}) if isinstance(cfg.get("control"), dict) else {}
            objective = str(data.get("objective", "")).strip()
            if not objective:
                self._json({"ok": False, "error": "objective is required"}, 400)
            else:
                control["jules_budget_used"] = int(control.get("jules_budget_used", 0)) + 1
                cfg["control"] = control
                save_config(cfg)
                self._json(
                    {
                        "ok": True,
                        "delegated": True,
                        "provider": "jules",
                        "command_hint": f'gemini delegate "{objective}" --to=jules --async',
                        "budget_used": control["jules_budget_used"],
                    }
                )

        elif path == "/api/folders/add":
            cfg    = load_config()
            folder = data.get("path", "").strip()
            if not folder:
                self._json({"ok": False, "error": "Path required"})
            elif not Path(folder).is_dir():
                self._json({"ok": False, "error": f"Directory not found: {folder}"})
            elif folder in cfg["folders"]:
                self._json({"ok": False, "error": "Already added"})
            else:
                cfg["folders"].append(folder)
                save_config(cfg)
                self._json({"ok": True, "folders": cfg["folders"]})

        elif path == "/api/folders/remove":
            cfg    = load_config()
            folder = data.get("path", "")
            if folder in cfg["folders"]:
                cfg["folders"].remove(folder)
                save_config(cfg)
                self._json({"ok": True, "folders": cfg["folders"]})
            else:
                self._json({"ok": False, "error": "Folder not in list"})

        elif path == "/api/folders/scan":
            folder = data.get("path", "")
            if not folder or not Path(folder).is_dir():
                self._json({"ok": False, "error": "Invalid folder"})
            else:
                files = scan_folder(folder)
                self._json({"ok": True, "files": files, "count": len(files)})

        elif path == "/api/file/read":
            fpath   = data.get("path", "")
            content = read_file_content(fpath)
            if content is None:
                self._json({"ok": False, "error": "Could not read file"})
            else:
                self._json({"ok": True, "content": content, "path": fpath})

        elif path == "/api/file/write":
            fpath   = data.get("path", "")
            content = data.get("content", "")
            backup  = data.get("backup", True)
            if not fpath or not content:
                self._json({"ok": False, "error": "path and content required"})
            else:
                result = write_file_content(fpath, content, backup=backup)
                if result["ok"]:
                    log(f">>> Wrote file: {fpath}")
                self._json(result)

        elif path == "/api/file/restore":
            bak  = data.get("backup_path", "")
            orig = data.get("original_path", "")
            if not bak or not orig:
                self._json({"ok": False, "error": "backup_path and original_path required"})
            else:
                try:
                    shutil.copy2(bak, orig)
                    log(f">>> Restored {orig} from {bak}")
                    self._json({"ok": True})
                except Exception as e:
                    self._json({"ok": False, "error": str(e)})

        elif path == "/api/console/run":
            cfg = load_config()
            command = str(data.get("command", "")).strip()
            cwd = str(data.get("cwd", (cfg.get("folders") or [str(BASE_DIR)])[0])).strip()
            timeout = int(data.get("timeout", cfg.get("validation_timeout", 120)))
            if not command:
                self._json({"ok": False, "error": "command is required"}, 400)
            else:
                self._json(_exec_console_command(command, cwd=cwd, timeout=timeout))
        elif path == "/api/deploy/run":
            cfg = load_config()
            folder = str(data.get("cwd", (cfg.get("folders") or [str(BASE_DIR)])[0]))
            platform = str(data.get("platform", cfg.get("control", {}).get("platform", "auto")))
            target = str(data.get("target", cfg.get("control", {}).get("deploy_target", "preview")))
            production = target in {"prod", "production"}
            if platform == "web":
                result = deploy_web_vercel(folder, production=production)
            elif platform == "flutter":
                result = deploy_flutter_firebase(folder)
            elif platform == "php":
                result = deploy_php_railway(folder)
            elif platform == "saas":
                result = deploy_saas_fly(folder)
            else:
                result = deploy_web_vercel(folder, production=production)
            self._json(
                {
                    "ok": result.ok,
                    "provider": result.provider,
                    "command": result.command,
                    "output": result.output,
                }
            )

        elif path == "/api/chat/save":
            msgs = data.get("messages", [])
            save_chat(msgs)
            self._json({"ok": True})

        elif path == "/api/chat/clear":
            save_chat([])
            self._json({"ok": True})

        elif path == "/api/chat/send":
            messages = data.get("messages", [])
            last_user = ""
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    last_user = str(msg.get("content", ""))
                    break
            cmd_result = _handle_chat_command(last_user)
            if cmd_result is not None:
                self._json(cmd_result)
                return
            cfg = load_config()
            groq_key = cfg["env"].get("GROQ_API_KEY", "") or os.environ.get("GROQ_API_KEY", "")
            if not groq_key:
                self._json({"ok": False, "error": "GROQ_API_KEY not set"})
                return
            try:
                import groq as groq_lib
                client = groq_lib.Groq(api_key=groq_key)
                system = {
                    "role": "system",
                    "content": (
                        "You are the Local Dev Console assistant. Discuss code, audits, and improvements. "
                        "Available command shortcuts are /status, /start, /stop, /run <command>, /mcp <server> <method> [json]."
                    ),
                }
                resp = client.chat.completions.create(
                    model=cfg.get("chat_model", "llama-3.3-70b-versatile"),
                    messages=[system] + messages,
                    timeout=60,
                )
                content = resp.choices[0].message.content
                self._json({"ok": True, "content": content})
            except Exception as e:
                self._json({"ok": False, "error": str(e)})

        elif path == "/api/mcp/call":
            cfg = load_config()
            MCP.configure(cfg.get("mcp_servers", []))
            server_name = str(data.get("server", "")).strip()
            method = str(data.get("method", "")).strip()
            params = data.get("params", {})
            timeout = int(data.get("timeout", 20))
            if not server_name or not method:
                self._json({"ok": False, "error": "server and method are required"}, 400)
            else:
                self._json(MCP.call(server_name, method, params=params, timeout=timeout))

        elif path == "/api/mcp/stream":
            cfg = load_config()
            MCP.configure(cfg.get("mcp_servers", []))
            server_name = str(data.get("server", "")).strip()
            method = str(data.get("method", "")).strip()
            params = data.get("params", {})
            timeout = int(data.get("timeout", 20))
            max_events = int(data.get("max_events", 100))
            if not server_name or not method:
                self._json({"ok": False, "error": "server and method are required"}, 400)
            else:
                self._json(MCP.call_stream(server_name, method, params=params, timeout=timeout, max_events=max_events))

        elif path == "/api/presets/mcp/apply":
            cfg = load_config()
            presets = _mcp_presets()["servers"]
            cfg["mcp_servers"] = presets
            save_config(cfg)
            self._json({"ok": True, "mcp_servers": presets})

        else:
            self._json({"error": "not found"}, 404)


def main():
    MCP.configure(load_config().get("mcp_servers", []))
    print(f"""
â•”â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•—
â•‘  AutoResearch Â· Local File Edition        â•‘
â•‘  http://localhost:{PORT}                    â•‘
â•‘  Works with any folder â€” no git needed    â•‘
â•‘  Ctrl+C to stop                           â•‘
â•šâ•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
""")
    log("Server started")
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] stopping...")
        stop_agent()
        server.server_close()


if __name__ == "__main__":
    main()

