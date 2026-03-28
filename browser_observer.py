"""Playwright browser observation helpers for local web apps."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Sequence


@dataclasses.dataclass
class BrowserObservation:
    ok: bool
    url: str
    screenshot: str
    screenshots: list[str]
    ui_match_score: float
    breakpoints_checked: list[int]
    console_errors: list[str]
    request_failures: list[str]
    notes: str


def _wait_for_server(proc: subprocess.Popen, timeout: int = 45) -> bool:
    start = time.time()
    markers = ("localhost", "127.0.0.1", "ready", "vite", "compiled", "listening")
    while time.time() - start < timeout:
        line = proc.stdout.readline() if proc.stdout else ""
        if not line:
            if proc.poll() is not None:
                return False
            time.sleep(0.2)
            continue
        low = line.lower()
        if any(m in low for m in markers):
            return True
    return False


def observe_with_playwright(
    cwd: str,
    dev_command: Sequence[str],
    target_url: str = "http://127.0.0.1:3000",
    timeout: int = 90,
    screenshot_dir: str | None = None,
    breakpoints: Sequence[int] | None = None,
) -> BrowserObservation:
    """Run local dev server and inspect the page with Playwright."""
    screenshot_path = ""
    screenshots: list[str] = []
    console_errors: list[str] = []
    request_failures: list[str] = []
    breakpoints = list(breakpoints or [375, 768, 1440])
    server_proc = None
    notes = ""
    try:
        server_proc = subprocess.Popen(
            list(dev_command),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if not _wait_for_server(server_proc, timeout=min(45, timeout)):
            return BrowserObservation(
                ok=False,
                url=target_url,
                screenshot="",
                screenshots=[],
                ui_match_score=0.0,
                breakpoints_checked=[],
                console_errors=[],
                request_failures=[],
                notes="Dev server did not become ready",
            )

        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except Exception as e:
            return BrowserObservation(
                ok=False,
                url=target_url,
                screenshot="",
                screenshots=[],
                ui_match_score=0.0,
                breakpoints_checked=[],
                console_errors=[],
                request_failures=[],
                notes=f"Playwright not available: {e}",
            )

        out_dir = Path(screenshot_dir or cwd) / ".autoresearch_observe"
        out_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = str(out_dir / f"browser_{int(time.time())}.png")
        passed = 0

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(ignore_https_errors=True)
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("requestfailed", lambda req: request_failures.append(f"{req.method} {req.url}"))
            for i, width in enumerate(breakpoints):
                height = 812 if width <= 430 else 900
                page.set_viewport_size({"width": int(width), "height": int(height)})
                page.goto(target_url, wait_until="domcontentloaded", timeout=timeout * 1000)
                page.wait_for_timeout(1000)
                shot = str(out_dir / f"browser_{int(time.time())}_{width}.png")
                page.screenshot(path=shot, full_page=True)
                screenshots.append(shot)
                if i == 0:
                    screenshot_path = shot
                body_len = page.evaluate("() => (document.body && document.body.innerText || '').trim().length")
                if isinstance(body_len, (int, float)) and body_len > 0:
                    passed += 1
            browser.close()

        ui_match_score = passed / max(1, len(breakpoints))
        ok = len(console_errors) == 0 and len(request_failures) == 0 and ui_match_score >= 0.95
        notes = json.dumps(
            {
                "ui_match_score": round(ui_match_score, 3),
                "breakpoints": breakpoints,
                "errors": len(console_errors),
                "request_failures": len(request_failures),
            }
        )
        return BrowserObservation(
            ok=ok,
            url=target_url,
            screenshot=screenshot_path,
            screenshots=screenshots[:10],
            ui_match_score=ui_match_score,
            breakpoints_checked=[int(x) for x in breakpoints],
            console_errors=console_errors[:30],
            request_failures=request_failures[:30],
            notes=notes,
        )
    finally:
        if server_proc and server_proc.poll() is None:
            try:
                server_proc.terminate()
                server_proc.wait(timeout=5)
            except Exception:
                try:
                    server_proc.kill()
                except Exception:
                    pass
