"""Minimal stdio MCP client layer (JSON-RPC style)."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import threading
import time
import urllib.request
from typing import Any
from urllib.parse import urlparse


@dataclasses.dataclass
class MCPServerConfig:
    name: str
    transport: str
    command: str
    args: list[str]
    endpoint: str
    headers: dict[str, str]
    env: dict[str, str]


class MCPClient:
    def __init__(self, cfg: MCPServerConfig):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._next_id = 1

    def start(self) -> None:
        if self.cfg.transport != "stdio":
            return
        if self.proc and self.proc.poll() is None:
            return
        env = os.environ.copy()
        env.update(self.cfg.env or {})
        self.proc = subprocess.Popen(
            [self.cfg.command] + list(self.cfg.args or []),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass

    def is_running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: int = 20) -> dict[str, Any]:
        if self.cfg.transport == "http":
            rid = int(time.time() * 1000) % 100000000
            payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
            req = urllib.request.Request(
                self.cfg.endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", **(self.cfg.headers or {})},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if "error" in data:
                    return {"ok": False, "error": data["error"]}
                return {"ok": True, "result": data.get("result")}
            except Exception as e:
                return {"ok": False, "error": str(e)}

        self.start()
        if not self.proc or not self.proc.stdin or not self.proc.stdout:
            return {"ok": False, "error": "MCP process unavailable"}
        with self._lock:
            rid = self._next_id
            self._next_id += 1
            payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
            self.proc.stdin.write(json.dumps(payload) + "\n")
            self.proc.stdin.flush()
            start = time.time()
            while time.time() - start < timeout:
                line = self.proc.stdout.readline()
                if not line:
                    if self.proc.poll() is not None:
                        return {"ok": False, "error": "MCP process exited"}
                    time.sleep(0.05)
                    continue
                try:
                    data = json.loads(line.strip())
                except Exception:
                    continue
                if data.get("id") != rid:
                    continue
                if "error" in data:
                    return {"ok": False, "error": data["error"]}
                return {"ok": True, "result": data.get("result")}
            return {"ok": False, "error": f"Timeout waiting for {method}"}

    def call_stream(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: int = 20,
        max_events: int = 100,
    ) -> dict[str, Any]:
        if self.cfg.transport not in {"http", "http_stream"}:
            # stdio fallback: single-response as one event.
            single = self.call(method, params=params, timeout=timeout)
            if not single.get("ok"):
                return {"ok": False, "error": single.get("error", "stream call failed"), "events": []}
            return {"ok": True, "events": [{"type": "result", "data": single.get("result")}]}

        rid = int(time.time() * 1000) % 100000000
        payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        req = urllib.request.Request(
            self.cfg.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "text/event-stream", **(self.cfg.headers or {})},
            method="POST",
        )
        events: list[dict[str, Any]] = []
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                content_type = resp.headers.get("Content-Type", "")
                if "text/event-stream" in content_type:
                    for raw in resp:
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            payload_text = line[5:].strip()
                            try:
                                obj = json.loads(payload_text)
                            except Exception:
                                obj = {"raw": payload_text}
                            events.append({"type": "data", "data": obj})
                            if len(events) >= max_events:
                                break
                else:
                    body = resp.read().decode("utf-8", errors="replace")
                    try:
                        obj = json.loads(body)
                    except Exception:
                        obj = {"raw": body}
                    events.append({"type": "result", "data": obj})
            return {"ok": True, "events": events}
        except Exception as e:
            return {"ok": False, "error": str(e), "events": events}


class MCPRegistry:
    def __init__(self):
        self._clients: dict[str, MCPClient] = {}

    def configure(self, servers: list[dict[str, Any]]) -> None:
        names = set()
        for spec in servers:
            name = str(spec.get("name", "")).strip()
            transport = str(spec.get("transport", "stdio")).strip().lower() or "stdio"
            cmd = str(spec.get("command", "")).strip()
            endpoint = str(spec.get("endpoint", "")).strip()
            if not name:
                continue
            if transport == "stdio" and not cmd:
                continue
            if transport == "http" and not endpoint:
                continue
            names.add(name)
            args = spec.get("args", [])
            env = spec.get("env", {})
            headers = spec.get("headers", {})
            cfg = MCPServerConfig(
                name=name,
                transport=transport,
                command=cmd,
                args=list(args or []),
                endpoint=endpoint,
                headers=dict(headers or {}),
                env=dict(env or {}),
            )
            if name not in self._clients:
                self._clients[name] = MCPClient(cfg)
            else:
                self._clients[name].cfg = cfg
        for name in list(self._clients.keys()):
            if name not in names:
                self._clients[name].stop()
                del self._clients[name]

    def status(self) -> list[dict[str, Any]]:
        rows = []
        for name, client in self._clients.items():
            rows.append(
                {
                    "name": name,
                    "transport": client.cfg.transport,
                    "command": client.cfg.command,
                    "args": client.cfg.args,
                    "endpoint": client.cfg.endpoint,
                    "running": client.is_running(),
                }
            )
        return rows

    def call(self, server_name: str, method: str, params: dict[str, Any] | None = None, timeout: int = 20) -> dict[str, Any]:
        client = self._clients.get(server_name)
        if not client:
            return {"ok": False, "error": f"MCP server not configured: {server_name}"}
        return client.call(method, params=params, timeout=timeout)

    def call_stream(
        self,
        server_name: str,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: int = 20,
        max_events: int = 100,
    ) -> dict[str, Any]:
        client = self._clients.get(server_name)
        if not client:
            return {"ok": False, "error": f"MCP server not configured: {server_name}", "events": []}
        return client.call_stream(method, params=params, timeout=timeout, max_events=max_events)

    def stop_all(self) -> None:
        for client in self._clients.values():
            client.stop()
