"""Shared runtime helpers for AutoResearch Local.

This module keeps stack detection, validation, and command execution logic
out of the main agent loop so the core file stays readable.
"""

from __future__ import annotations

import dataclasses
import difflib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Iterable, Sequence


@dataclasses.dataclass
class CommandResult:
    command: str
    returncode: int | None
    timed_out: bool
    output: str
    success: bool


@dataclasses.dataclass
class ProjectProfile:
    folder: str
    stacks: list[str]
    primary_stack: str
    confidence: float
    signals: list[str]
    validation_commands: list[list[str]]
    smoke_commands: list[list[str]]
    file_checks: list[str]


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}


def _has_files(folder: Path, names: Sequence[str]) -> bool:
    return any((folder / name).exists() for name in names)


def _discover_scripts(package_json: Path) -> dict[str, str]:
    data = _read_json(package_json)
    scripts = data.get("scripts", {})
    return scripts if isinstance(scripts, dict) else {}


def detect_project_profile(folder_path: str, file_paths: Iterable[str] | None = None) -> ProjectProfile:
    folder = Path(folder_path)
    files = [Path(p) for p in (file_paths or [])]
    names = {p.name.lower() for p in files}
    suffixes = {p.suffix.lower() for p in files}

    stacks: list[str] = []
    signals: list[str] = []
    validation_commands: list[list[str]] = []
    smoke_commands: list[list[str]] = []
    file_checks: list[str] = []

    package_json = folder / "package.json"
    pubspec_yaml = folder / "pubspec.yaml"
    composer_json = folder / "composer.json"
    pyproject_toml = folder / "pyproject.toml"
    requirements_txt = folder / "requirements.txt"
    cargo_toml = folder / "Cargo.toml"
    go_mod = folder / "go.mod"

    if package_json.exists() or {"js", "jsx", "ts", "tsx", "html", "css"} & suffixes:
        stacks.append("node")
        signals.append("package.json or frontend files")
        scripts = _discover_scripts(package_json) if package_json.exists() else {}
        if scripts.get("test"):
            validation_commands.append(["npm", "test"])
        if scripts.get("lint"):
            validation_commands.append(["npm", "run", "lint"])
        if scripts.get("build"):
            validation_commands.append(["npm", "run", "build"])
        if scripts.get("dev"):
            smoke_commands.append(["npm", "run", "dev"])
        elif scripts.get("start"):
            smoke_commands.append(["npm", "start"])
        file_checks.extend([".js", ".jsx", ".ts", ".tsx"])

    if pubspec_yaml.exists() or {"dart", "yaml"} & suffixes:
        stacks.append("flutter")
        signals.append("pubspec.yaml or dart files")
        validation_commands.extend([["flutter", "analyze"], ["flutter", "test"]])
        smoke_commands.append(["flutter", "run"])
        file_checks.append(".dart")

    if composer_json.exists() or {"php"} & suffixes:
        stacks.append("php")
        signals.append("composer.json or php files")
        validation_commands.append(["php", "-l"])
        if composer_json.exists():
            composer = _read_json(composer_json)
            scripts = composer.get("scripts", {})
            if isinstance(scripts, dict):
                if scripts.get("test"):
                    validation_commands.append(["composer", "test"])
                elif scripts.get("lint"):
                    validation_commands.append(["composer", "lint"])
        file_checks.append(".php")

    if pyproject_toml.exists() or requirements_txt.exists() or {"py"} & suffixes:
        stacks.append("python")
        signals.append("pyproject/requirements or python files")
        if _has_files(folder, ["pytest.ini", "tox.ini"]) or (folder / "tests").exists():
            validation_commands.append(["python", "-m", "pytest"])
        file_checks.append(".py")

    if cargo_toml.exists() or {"rs"} & suffixes:
        stacks.append("rust")
        signals.append("Cargo.toml or rust files")
        validation_commands.extend([["cargo", "check"], ["cargo", "test"]])
        file_checks.append(".rs")

    if go_mod.exists() or {"go"} & suffixes:
        stacks.append("go")
        signals.append("go.mod or go files")
        validation_commands.extend([["go", "test", "./..."], ["go", "vet", "./..."]])
        file_checks.append(".go")

    if not stacks:
        stacks.append("generic")
        signals.append("no known stack markers")

    primary_stack = stacks[0]
    confidence = min(1.0, 0.35 + 0.18 * (len(stacks) - 1) + (0.15 if len(signals) > 1 else 0.0))
    if len(stacks) > 1:
        # Prefer the stack with the strongest marker.
        if "node" in stacks and package_json.exists():
            primary_stack = "node"
        elif "flutter" in stacks and pubspec_yaml.exists():
            primary_stack = "flutter"
        elif "php" in stacks and composer_json.exists():
            primary_stack = "php"
        elif "python" in stacks and (pyproject_toml.exists() or requirements_txt.exists()):
            primary_stack = "python"
        elif "rust" in stacks and cargo_toml.exists():
            primary_stack = "rust"
        elif "go" in stacks and go_mod.exists():
            primary_stack = "go"

    return ProjectProfile(
        folder=str(folder),
        stacks=stacks,
        primary_stack=primary_stack,
        confidence=confidence,
        signals=signals,
        validation_commands=validation_commands,
        smoke_commands=smoke_commands,
        file_checks=file_checks,
    )


def choose_flutter_device(cwd: str) -> str | None:
    flutter = shutil.which("flutter")
    if not flutter:
        return None
    try:
        proc = subprocess.run(
            ["flutter", "devices"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            errors="replace",
        )
    except Exception:
        return None

    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    for line in text.splitlines():
        if line.startswith(" ") or line.startswith("No devices"):
            continue
        if "(" in line and ")" in line:
            m = re.search(r"\(([^)]+)\)\s*$", line)
            if m:
                candidate = m.group(1).strip()
                if candidate and candidate != "available":
                    return candidate
    return None


def python_compile_commands(files: Iterable[str]) -> list[list[str]]:
    return [["python", "-m", "py_compile", f] for f in files if f.endswith(".py")]


def php_lint_commands(files: Iterable[str]) -> list[list[str]]:
    return [["php", "-l", f] for f in files if f.endswith(".php")]


def build_validation_plan(
    profile: ProjectProfile,
    modified_files: Iterable[str],
    extra_commands: Iterable[Sequence[str]] | None = None,
) -> list[list[str]]:
    files = list(modified_files)
    commands: list[list[str]] = []

    if profile.primary_stack == "python":
        commands.extend(python_compile_commands(files))
    if profile.primary_stack == "php":
        commands.extend(php_lint_commands(files))

    commands.extend([list(cmd) for cmd in profile.validation_commands])

    if profile.primary_stack == "flutter":
        device = choose_flutter_device(profile.folder)
        if device:
            commands.append(["flutter", "run", "-d", device, "--debug"])
        elif profile.smoke_commands:
            commands.extend(profile.smoke_commands[:1])
    else:
        commands.extend(profile.smoke_commands)

    if extra_commands:
        for cmd in extra_commands:
            if cmd:
                commands.append(list(cmd))

    seen = set()
    unique_commands: list[list[str]] = []
    for cmd in commands:
        key = tuple(cmd)
        if key in seen:
            continue
        seen.add(key)
        unique_commands.append(cmd)
    return unique_commands


def run_command(
    command: Sequence[str] | str,
    cwd: str,
    timeout: int = 120,
    env: dict[str, str] | None = None,
) -> CommandResult:
    shell = isinstance(command, str)
    if shell:
        printable = command
    else:
        printable = " ".join(command)

    proc_env = os.environ.copy()
    if env:
        proc_env.update(env)

    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            shell=shell,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=proc_env,
            encoding="utf-8",
            errors="replace",
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return CommandResult(printable, proc.returncode, False, output.strip(), proc.returncode == 0)
    except subprocess.TimeoutExpired as e:
        output = ((e.stdout or "") + ("\n" + e.stderr if e.stderr else "")).strip()
        return CommandResult(printable, None, True, output, _looks_like_success(printable, output))
    except FileNotFoundError as e:
        return CommandResult(printable, None, False, str(e), False)
    except Exception as e:
        return CommandResult(printable, None, False, str(e), False)


def _looks_like_success(command: str, output: str) -> bool:
    text = (output or "").lower()
    cmd = command.lower()
    if "flutter run" in cmd:
        return any(marker in text for marker in ("running", "syncing files", "application available", "installed build"))
    if "npm run dev" in cmd or "npm start" in cmd:
        return any(marker in text for marker in ("localhost", "ready in", "compiled successfully", "vite"))
    return any(marker in text for marker in ("success", "built", "listening", "ready"))


def run_validation_commands(
    commands: Iterable[Sequence[str] | str],
    cwd: str,
    timeout: int = 120,
    env: dict[str, str] | None = None,
) -> tuple[bool, list[CommandResult]]:
    results: list[CommandResult] = []
    ok = True
    for command in commands:
        result = run_command(command, cwd=cwd, timeout=timeout, env=env)
        results.append(result)
        if not result.success:
            ok = False
            break
    return ok, results


def build_unified_diff(original: str, modified: str, filename: str) -> str:
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            modified.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
        )
    )


def summarize_results(results: Iterable[CommandResult]) -> str:
    lines = []
    for result in results:
        status = "OK" if result.success else "FAIL"
        timeout = " timeout" if result.timed_out else ""
        lines.append(f"{status}{timeout}: {result.command}")
    return "\n".join(lines)
