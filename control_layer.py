"""Control-layer routing and safety guards for autonomous runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from agent_runtime import run_command


@dataclass
class RepoState:
    is_git_repo: bool
    branch: str
    clean: bool
    remote_url: str


def get_repo_state(folder: str) -> RepoState:
    cwd = str(Path(folder))
    inside = run_command(["git", "rev-parse", "--is-inside-work-tree"], cwd=cwd, timeout=20)
    if not inside.success:
        return RepoState(False, "", True, "")
    branch = run_command(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, timeout=20)
    status = run_command(["git", "status", "--porcelain"], cwd=cwd, timeout=20)
    remote = run_command(["git", "remote", "get-url", "origin"], cwd=cwd, timeout=20)
    return RepoState(
        is_git_repo=True,
        branch=(branch.output or "").strip(),
        clean=not bool((status.output or "").strip()),
        remote_url=(remote.output or "").strip() if remote.success else "",
    )


def infer_workspace_mode(folder: str) -> str:
    state = get_repo_state(folder)
    if not state.is_git_repo:
        return "local"
    if "github.com" in state.remote_url.lower():
        return "github"
    return "git"


def should_use_jules(task_type: str, workspace_mode: str, budget_remaining: int) -> bool:
    heavy = {"bulk_refactor", "dependency_upgrade", "large_test_fix"}
    return task_type in heavy and workspace_mode == "github" and budget_remaining > 0


def enforce_agent_branch(folder: str, required_prefix: str = "agent/") -> tuple[bool, str]:
    state = get_repo_state(folder)
    if not state.is_git_repo:
        return True, "no git repo"
    if state.branch.startswith(required_prefix):
        return True, state.branch
    return False, f"branch '{state.branch}' does not match required prefix '{required_prefix}'"


def load_control_state(base_dir: str) -> dict:
    p = Path(base_dir) / ".gemini" / "control.json"
    if not p.exists():
        return {
            "execution_mode": "auto",
            "jules_daily_budget": 15,
            "jules_budget_used": 0,
            "require_agent_branch": True,
            "agent_branch_prefix": "agent/",
            "deploy_target": "preview",
            "platform": "auto",
        }
    try:
        return json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}


def save_control_state(base_dir: str, state: dict) -> None:
    p = Path(base_dir) / ".gemini" / "control.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2), encoding="utf-8")

