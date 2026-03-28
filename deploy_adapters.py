"""Simple deployment adapters for local control-plane use."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from agent_runtime import run_command


@dataclass
class DeployResult:
    ok: bool
    provider: str
    command: str
    output: str


def _run(cmd: Sequence[str], cwd: str, timeout: int = 600) -> DeployResult:
    r = run_command(list(cmd), cwd=cwd, timeout=timeout)
    return DeployResult(r.success, cmd[0], r.command, r.output[-12000:])


def deploy_web_vercel(cwd: str, production: bool = False) -> DeployResult:
    cmd = ["vercel", "--prod"] if production else ["vercel"]
    return _run(cmd, cwd=cwd)


def deploy_flutter_firebase(cwd: str) -> DeployResult:
    return _run(["firebase", "appdistribution:distribute", "build/app/outputs/flutter-apk/app-release.apk"], cwd=cwd)


def deploy_php_railway(cwd: str) -> DeployResult:
    return _run(["railway", "up"], cwd=cwd)


def deploy_saas_fly(cwd: str) -> DeployResult:
    return _run(["flyctl", "deploy"], cwd=cwd)

