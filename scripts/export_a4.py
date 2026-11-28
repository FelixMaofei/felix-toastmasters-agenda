#!/usr/bin/env python3
"""Export generated agenda HTML to one verified A4 portrait PDF page and PNG."""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
]

WINDOWS_ENV_BROWSER_RELATIVES = (
    ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
    ("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
    ("LOCALAPPDATA", "Chromium/Application/chrome.exe"),
    ("LOCALAPPDATA", "BraveSoftware/Brave-Browser/Application/brave.exe"),
    ("PROGRAMFILES", "Google/Chrome/Application/chrome.exe"),
    ("PROGRAMFILES", "Microsoft/Edge/Application/msedge.exe"),
    ("PROGRAMFILES(X86)", "Google/Chrome/Application/chrome.exe"),
    ("PROGRAMFILES(X86)", "Microsoft/Edge/Application/msedge.exe"),
)

CHROME_POLL_INTERVAL_SECONDS = 0.05
CHROME_FILE_STABLE_SECONDS = 0.5
CHROME_SHUTDOWN_TIMEOUT_SECONDS = 3.0
AUDIT_TIMEOUT_SECONDS = 30
CDP_STARTUP_TIMEOUT_SECONDS = 15.0
CDP_EVAL_TIMEOUT_SECONDS = 25.0
PDF_SIGNATURE = b"%PDF-"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_IEND = b"IEND\xaeB`\x82"
CAPACITY_AUDIT_CODES = frozenset(
    {"page_height", "page_overflow", "outside_page", "vertical_clip"}
)


class CdpUnavailableError(RuntimeError):
    """Raised when single-process CDP cannot connect so legacy CLI export can run."""


def _find_playwright_chromium() -> str | None:
    cache_roots: list[Path] = []
    for env_key in ("PLAYWRIGHT_BROWSERS_PATH",):
        raw = os.environ.get(env_key)
        if raw and raw != "0":
            cache_roots.append(Path(raw).expanduser())
    home = Path.home()
    cache_roots.extend(
        [
            home / "Library" / "Caches" / "ms-playwright",
            home / ".cache" / "ms-playwright",
        ]
    )
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        cache_roots.append(Path(local_app_data) / "ms-playwright")

    patterns = (
        "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium-*/chrome-linux*/chrome",
        "chromium_headless_shell-*/chrome-headless-shell-mac*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-win*/chrome-headless-shell.exe",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
    )
    for root in cache_roots:
        if not root.is_dir():
            continue
        for pattern in patterns:
            matches = sorted(root.glob(pattern), reverse=True)
            for candidate in matches:
                if candidate.is_file():
                    return str(candidate)
    return None


def find_chrome() -> str | None:
    configured = os.environ.get("AGENDA_CHROME")
    if configured:
        return configured if Path(configured).is_file() else None
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    for env_var, relative in WINDOWS_ENV_BROWSER_RELATIVES:
        base = os.environ.get(env_var)
        if not base:
            continue
        candidate = Path(base) / relative
        if candidate.is_file():
            return str(candidate)
    for name in (
        "google-chrome",
        "chromium",
        "chromium-browser",
        "chrome",
        "msedge",
        "brave-browser",
    ):
        found = shutil.which(name)
        if found:
            return found
    return _find_playwright_chromium()


def expected_page_count(html_path: Path) -> int:
    text = html_path.read_text(encoding="utf-8")
    match = re.search(r'<meta\s+name="agenda-page-count"\s+content="(\d+)">', text)
    if not match:
        raise ValueError("agenda HTML is missing agenda-page-count metadata")
    count = int(match.group(1))
    if count != 1:
        raise ValueError(
            f"final agenda must declare exactly 1 A4 page; HTML declares {count}"
        )
    return count


def chrome_output_is_complete(path: Path) -> bool:
    """Return true only after Chrome has written a structurally complete file."""

    try:
        if not path.is_file() or path.stat().st_size <= 1000:
            return False
        with path.open("rb") as handle:
            signature = handle.read(len(PNG_SIGNATURE))
            handle.seek(max(0, path.stat().st_size - 2048))
            tail = handle.read()
    except OSError:
        return False

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return signature.startswith(PDF_SIGNATURE) and b"%%EOF" in tail
    if suffix == ".png":
        return signature == PNG_SIGNATURE and PNG_IEND in tail
    return True


def stop_chrome_process(process: subprocess.Popen[bytes]) -> None:
    """Stop only the Chrome process started for this export."""

    if process.poll() is not None:
        return
    try:
        process.terminate()
    except OSError:
        return
    try:
        process.wait(timeout=CHROME_SHUTDOWN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            return
        try:
            process.wait(timeout=CHROME_SHUTDOWN_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            pass


def run_chrome(command: list[str], expected_file: Path, timeout: int = 25) -> int:
    """Run Chrome until it exits or its complete output has remained stable."""

    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    started_at = time.monotonic()
    stable_signature: tuple[int, int] | None = None
    stable_since: float | None = None

    while True:
        now = time.monotonic()
        return_code = process.poll()
        complete = chrome_output_is_complete(expected_file)

        if complete:
            try:
                stat = expected_file.stat()
                signature = (stat.st_size, stat.st_mtime_ns)
            except OSError:
                signature = None
                complete = False
            if complete and signature != stable_signature:
                stable_signature = signature
                stable_since = now
            elif (
                complete
                and stable_since is not None
                and now - stable_since >= CHROME_FILE_STABLE_SECONDS
            ):
                stop_chrome_process(process)
                return 0
        else:
            stable_signature = None
            stable_since = None

        if return_code is not None:
            if complete:
                return 0
            return return_code

        if now - started_at >= timeout:
            stop_chrome_process(process)
            return 0 if chrome_output_is_complete(expected_file) else 124

        remaining = timeout - (now - started_at)
        time.sleep(min(CHROME_POLL_INTERVAL_SECONDS, max(0.0, remaining)))


def page_count(pdf_path: Path) -> int | None:
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        result = subprocess.run(
            [pdfinfo, str(pdf_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        for line in result.stdout.splitlines():
            if line.startswith("Pages:"):
                try:
                    return int(line.split(":", 1)[1].strip())
                except ValueError:
                    break
    try:
        data = pdf_path.read_bytes()
    except OSError:
        return None
    fallback = len(re.findall(rb"/Type\s*/Page\b", data))
    return fallback or None


def page_size_points(pdf_path: Path) -> tuple[float, float] | None:
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        result = subprocess.run(
            [pdfinfo, str(pdf_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        for line in result.stdout.splitlines():
            match = re.match(
                r"Page size:\s*([0-9.]+)\s*x\s*([0-9.]+)\s+pts",
                line,
            )
            if match:
                return float(match.group(1)), float(match.group(2))
    try:
        data = pdf_path.read_bytes()
    except OSError:
        return None
    match = re.search(
        rb"/MediaBox\s*\[\s*[-0-9.]+\s+[-0-9.]+\s+([-0-9.]+)\s+([-0-9.]+)\s*\]",
        data,
    )
    if not match:
        return None
    return float(match.group(1)), float(match.group(2))


def is_a4_portrait(size: tuple[float, float]) -> bool:
    width, height = size
    return abs(width - 595.28) <= 3 and abs(height - 841.89) <= 3


def chrome_compatibility_flags() -> list[str]:
    if os.environ.get("AGENDA_CHROME_NO_SANDBOX") == "1":
        return ["--no-sandbox", "--disable-software-rasterizer"]
    return []


def _chrome_flags(*, force_no_sandbox: bool = False) -> list[str]:
    flags = list(chrome_compatibility_flags())
    if force_no_sandbox:
        for flag in ("--no-sandbox", "--disable-software-rasterizer"):
            if flag not in flags:
                flags.append(flag)
    return flags


def parse_visual_audit_dump(dump: str) -> dict[str, object] | None:
    match = re.search(
        r'<script id="agenda-audit-result" type="application/json">(.*?)</script>',
        dump,
        flags=re.DOTALL,
    )
    if not match:
        return None
    payload = html_lib.unescape(match.group(1)).strip()
    if not payload:
        return None
    parsed = json.loads(payload)
    if not isinstance(parsed, dict):
        raise ValueError("agenda visual audit result must be an object")
    return parsed


def visual_audit_required(source: str) -> bool:
    return bool(
        re.search(
            r'<meta\s+name="agenda-visual-audit"\s+content="required">',
            source,
        )
    )


def _is_only_capacity_audit_failure(report: dict[str, Any]) -> bool:
    failures = report.get("failures")
    if not isinstance(failures, list) or not failures:
        return False
    return all(
        isinstance(item, dict) and item.get("code") in CAPACITY_AUDIT_CODES
        for item in failures
    )


def _tail_text(path: Path, max_chars: int = 400) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    snippet = " | ".join(lines[-4:])
    return snippet[-max_chars:]


def _allocate_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _CdpClient:
    """Minimal RFC 6455 WebSocket client for single-process Chrome DevTools export."""

    def __init__(self, ws_url: str, timeout: float = CDP_EVAL_TIMEOUT_SECONDS) -> None:
        if not ws_url.startswith("ws://"):
            raise CdpUnavailableError(f"unsupported CDP WebSocket URL: {ws_url}")
        rest = ws_url[5:]
        host_port, _, path = rest.partition("/")
        host, _, port_text = host_port.partition(":")
        self._sock = socket.create_connection((host, int(port_text)), timeout=timeout)
        self._sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(request.encode("ascii"))
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise CdpUnavailableError("CDP WebSocket handshake closed unexpectedly")
            buffer += chunk
        header, _, self._extra = buffer.partition(b"\r\n\r\n")
        if b"101" not in header.splitlines()[0]:
            raise CdpUnavailableError("CDP WebSocket handshake was rejected")
        self._next_id = 1

    def _recv_exact(self, size: int) -> bytes:
        chunks = []
        remaining = size
        if self._extra:
            take = min(len(self._extra), remaining)
            chunks.append(self._extra[:take])
            self._extra = self._extra[take:]
            remaining -= take
        while remaining > 0:
            chunk = self._sock.recv(min(65536, remaining))
            if not chunk:
                raise CdpUnavailableError("CDP WebSocket connection closed")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(byte ^ mask[index & 3] for index, byte in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_message(self) -> str:
        fragments: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask_key = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(
                    byte ^ mask_key[index & 3] for index, byte in enumerate(payload)
                )
            if opcode == 0x8:
                raise CdpUnavailableError("CDP WebSocket closed by browser")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            fragments.append(payload)
            if fin:
                return b"".join(fragments).decode("utf-8", errors="replace")

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        call_id = self._next_id
        self._next_id += 1
        body = json.dumps({"id": call_id, "method": method, "params": params or {}})
        self._send_frame(0x1, body.encode("utf-8"))
        while True:
            raw = self._recv_message()
            message = json.loads(raw)
            if message.get("id") != call_id:
                continue
            if "error" in message:
                detail = message["error"].get("message", str(message["error"]))
                raise CdpUnavailableError(f"CDP {method} failed: {detail}")
            result = message.get("result")
            return result if isinstance(result, dict) else {}

    def evaluate_json(self, expression: str, *, await_promise: bool = False) -> Any:
        wrapped = (
            f"Promise.resolve({expression}).then((v) => JSON.stringify(v))"
            if await_promise
            else f"JSON.stringify({expression})"
        )
        response = self.call(
            "Runtime.evaluate",
            {
                "expression": wrapped,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in response:
            raise ValueError(
                f"page script error during visual audit: {response['exceptionDetails']}"
            )
        value = response.get("result", {}).get("value")
        return json.loads(value) if isinstance(value, str) else None

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def _wait_for_cdp_page_ws(
    port: int,
    process: subprocess.Popen[bytes],
    stderr_log: Path,
    timeout: float = CDP_STARTUP_TIMEOUT_SECONDS,
) -> str:
    deadline = time.monotonic() + timeout
    url_candidates = (
        f"http://127.0.0.1:{port}/json/list",
        f"http://127.0.0.1:{port}/json",
    )
    while time.monotonic() < deadline:
        code = process.poll()
        if code is not None:
            detail = _tail_text(stderr_log)
            suffix = f" ({detail})" if detail else ""
            raise CdpUnavailableError(
                f"Chrome exited early with code {code}{suffix}"
            )
        for endpoint in url_candidates:
            try:
                with urllib.request.urlopen(endpoint, timeout=1.0) as response:
                    targets = json.loads(response.read().decode("utf-8"))
                if isinstance(targets, list):
                    for target in targets:
                        if (
                            isinstance(target, dict)
                            and target.get("type") == "page"
                            and target.get("webSocketDebuggerUrl")
                        ):
                            return str(target["webSocketDebuggerUrl"])
            except (OSError, urllib.error.URLError, ValueError):
                pass
        time.sleep(0.05)
    detail = _tail_text(stderr_log)
    suffix = f" ({detail})" if detail else ""
    raise CdpUnavailableError(
        f"Chrome CDP did not become ready within {timeout:g}s{suffix}"
    )


def _export_via_cdp_once(
    chrome: str,
    html_path: Path,
    pdf_path: Path,
    png_path: Path,
    *,
    expected_pages: int,
    has_audit_marker: bool,
    audit_required: bool,
    auto_compact: bool,
    force_no_sandbox: bool,
) -> dict[str, Any]:
    port = _allocate_local_port()
    with tempfile.TemporaryDirectory(prefix="felix-agenda-cdp-") as profile:
        stderr_log = Path(profile) / "chrome.stderr.log"
        command = [
            chrome,
            "--headless=new",
            *_chrome_flags(force_no_sandbox=force_no_sandbox),
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "about:blank",
        ]
        with stderr_log.open("wb") as err_handle:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=err_handle,
            )
        client: _CdpClient | None = None
        try:
            ws_url = _wait_for_cdp_page_ws(port, process, stderr_log)
            client = _CdpClient(ws_url, timeout=CDP_EVAL_TIMEOUT_SECONDS)
            client.call("Page.enable")
            client.call("Runtime.enable")
            client.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": 794,
                    "height": 1123 * expected_pages,
                    "deviceScaleFactor": 2,
                    "mobile": False,
                },
            )
            client.call("Page.navigate", {"url": html_path.as_uri()})

            deadline = time.monotonic() + AUDIT_TIMEOUT_SECONDS
            visual_audit: dict[str, Any] | None = None
            while time.monotonic() < deadline:
                state = client.evaluate_json(
                    '({ready: document.readyState, audit: (document.getElementById("agenda-audit-result") || {}).textContent || ""})'
                )
                if isinstance(state, dict) and state.get("ready") == "complete":
                    raw_audit = str(state.get("audit", "")).strip()
                    if has_audit_marker:
                        if raw_audit:
                            visual_audit = json.loads(raw_audit)
                            break
                    else:
                        break
                time.sleep(0.05)

            if has_audit_marker and visual_audit is None:
                raise ValueError("agenda visual audit did not produce a result")
            if audit_required and visual_audit is None:
                raise ValueError(
                    "agenda requires visual audit but the audit result marker is missing"
                )

            density_applied: str | None = None
            autofit_css: str | None = None
            if (
                visual_audit is not None
                and visual_audit.get("ok") is not True
                and auto_compact
                and _is_only_capacity_audit_failure(visual_audit)
            ):
                retried = client.evaluate_json(
                    """(async () => {
                        const page = document.querySelector(".agenda-page");
                        if (!page || page.dataset.density === "compact") return null;
                        page.dataset.density = "compact";
                        if (typeof window.__agendaRunAudit === "function") {
                            return await window.__agendaRunAudit();
                        }
                        return null;
                    })()""",
                    await_promise=True,
                )
                if isinstance(retried, dict):
                    visual_audit = retried
                    if visual_audit.get("ok") is True:
                        density_applied = "compact"

            # Gentle second-stage micro-fit if compact still overflows slightly (<= 8%)
            if (
                visual_audit is not None
                and visual_audit.get("ok") is not True
                and auto_compact
                and _is_only_capacity_audit_failure(visual_audit)
            ):
                fit_css = (
                    ".agenda-page{--page-top:3.6mm;--page-bottom:2.8mm;--row-y:0.22mm;"
                    "--body-size:8.1pt;--sub-size:6.45pt;--support-size:6.95pt;}"
                    ".agenda-page .agenda-row{min-height:4.25mm;}"
                    ".agenda-page .stage-row{min-height:4.2mm;}"
                    ".agenda-page .support-card{padding-top:0.55mm;padding-bottom:0.5mm;line-height:1.22;}"
                    ".agenda-page .brand-header{padding:1.5mm 0 1.1mm;}"
                    ".agenda-page .brand-logo{height:17.5mm;}"
                )
                micro_retried = client.evaluate_json(
                    f"""(async () => {{
                        const page = document.querySelector(".agenda-page");
                        if (!page) return null;
                        const rect = page.getBoundingClientRect();
                        const expected = rect.width * 297 / 210;
                        const ratio = Math.max(page.scrollHeight, rect.height) / Math.max(1, expected);
                        if (ratio > 1.09) return null;
                        page.dataset.density = "compact";
                        const style = document.createElement("style");
                        style.id = "agenda-autofit";
                        style.textContent = {json.dumps(fit_css)};
                        document.head.appendChild(style);
                        if (typeof window.__agendaRunAudit === "function") {{
                            return await window.__agendaRunAudit();
                        }}
                        return null;
                    }})()""",
                    await_promise=True,
                )
                if isinstance(micro_retried, dict) and micro_retried.get("ok") is True:
                    visual_audit = micro_retried
                    density_applied = "compact"
                    autofit_css = fit_css

            if visual_audit is not None and visual_audit.get("ok") is not True:
                failures = visual_audit.get("failures")
                detail = json.dumps(failures, ensure_ascii=False)
                hint = (
                    "（单页 A4 内容略多，建议精简 1-2 个底部固定信息卡片或缩短部分标题）"
                    if _is_only_capacity_audit_failure(visual_audit)
                    else ""
                )
                raise ValueError(f"agenda visual audit failed: {detail}{hint}")

            pdf_result = client.call(
                "Page.printToPDF",
                {
                    "landscape": False,
                    "displayHeaderFooter": False,
                    "printBackground": True,
                    "preferCSSPageSize": True,
                    "paperWidth": 210 / 25.4,
                    "paperHeight": 297 / 25.4,
                    "marginTop": 0,
                    "marginBottom": 0,
                    "marginLeft": 0,
                    "marginRight": 0,
                },
            )
            pdf_bytes = base64.b64decode(pdf_result.get("data", ""))
            pdf_path.write_bytes(pdf_bytes)

            if not chrome_output_is_complete(pdf_path):
                raise CdpUnavailableError("CDP printToPDF produced an incomplete PDF")

            pages = page_count(pdf_path)
            if pages != expected_pages:
                if pdf_path.is_file():
                    pdf_path.unlink()
                raise ValueError(
                    "final agenda content does not fit on one A4 page: "
                    f"PDF contains {pages} pages. Reduce agenda rows or fixed-information "
                    "components before exporting"
                )

            page_size = page_size_points(pdf_path)
            if page_size is None or not is_a4_portrait(page_size):
                if pdf_path.is_file():
                    pdf_path.unlink()
                actual = (
                    "unknown"
                    if page_size is None
                    else f"{page_size[0]:.2f} x {page_size[1]:.2f} pt"
                )
                raise ValueError(
                    f"agenda PDF must be A4 portrait (595.28 x 841.89 pt); got {actual}"
                )

            clip = client.evaluate_json(
                """(() => {
                    const page = document.querySelector(".agenda-page");
                    if (!page) return {x: 0, y: 0, width: 794, height: 1123};
                    const r = page.getBoundingClientRect();
                    return {x: r.left, y: r.top, width: r.width, height: r.height};
                })()"""
            )
            if not isinstance(clip, dict) or clip.get("width", 0) <= 0:
                clip = {"x": 0, "y": 0, "width": 794, "height": 1123 * expected_pages}
            shot = client.call(
                "Page.captureScreenshot",
                {
                    "format": "png",
                    "fromSurface": True,
                    "clip": {
                        "x": float(clip["x"]),
                        "y": float(clip["y"]),
                        "width": float(clip["width"]),
                        "height": float(clip["height"]),
                        "scale": 1,
                    },
                },
            )
            png_bytes = base64.b64decode(shot.get("data", ""))
            png_path.write_bytes(png_bytes)
            if not chrome_output_is_complete(png_path):
                raise CdpUnavailableError("CDP captureScreenshot produced an incomplete PNG")

            payload: dict[str, Any] = {
                "ok": True,
                "pdf": str(pdf_path),
                "pages": pages if pages is not None else expected_pages,
                "png": str(png_path),
                "pngs": [str(png_path)],
                "visual_audit": "passed" if visual_audit is not None else "not_provided",
                "export_engine": "cdp",
            }
            if density_applied:
                payload["density_applied"] = density_applied
            if autofit_css:
                payload["autofit_css"] = autofit_css
            return payload
        finally:
            if client is not None:
                client.close()
            stop_chrome_process(process)


def export_via_cdp(
    chrome: str,
    html_path: Path,
    pdf_path: Path,
    png_path: Path,
    *,
    expected_pages: int,
    has_audit_marker: bool,
    audit_required: bool,
    auto_compact: bool = False,
) -> dict[str, Any]:
    """Export using one Chrome process, retrying once with --no-sandbox if needed."""

    initial_no_sandbox = os.environ.get("AGENDA_CHROME_NO_SANDBOX") == "1"
    try:
        return _export_via_cdp_once(
            chrome,
            html_path,
            pdf_path,
            png_path,
            expected_pages=expected_pages,
            has_audit_marker=has_audit_marker,
            audit_required=audit_required,
            auto_compact=auto_compact,
            force_no_sandbox=initial_no_sandbox,
        )
    except CdpUnavailableError:
        if initial_no_sandbox:
            raise
        return _export_via_cdp_once(
            chrome,
            html_path,
            pdf_path,
            png_path,
            expected_pages=expected_pages,
            has_audit_marker=has_audit_marker,
            audit_required=audit_required,
            auto_compact=auto_compact,
            force_no_sandbox=True,
        )


def run_visual_audit(chrome: str, html_path: Path) -> dict[str, object] | None:
    source = html_path.read_text(encoding="utf-8")
    audit_required = visual_audit_required(source)
    if 'id="agenda-audit-result"' not in source:
        if audit_required:
            raise ValueError(
                "agenda requires visual audit but the audit result marker is missing"
            )
        return None
    attempts = [False] if os.environ.get("AGENDA_CHROME_NO_SANDBOX") == "1" else [False, True]
    last_result: subprocess.CompletedProcess[str] | None = None
    for retry_no_sandbox in attempts:
        command = [
            chrome,
            "--headless=new",
            *_chrome_flags(force_no_sandbox=retry_no_sandbox),
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--no-first-run",
            "--incognito",
            "--virtual-time-budget=1800",
            "--dump-dom",
            html_path.as_uri(),
        ]
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=AUDIT_TIMEOUT_SECONDS,
        )
        last_result = result
        if result.returncode == 0:
            break
    assert last_result is not None
    if last_result.returncode != 0:
        err_tail = " ".join(last_result.stderr.strip().splitlines()[-3:])[:300]
        suffix = f": {err_tail}" if err_tail else ""
        raise ValueError(
            f"agenda visual audit failed to run with code {last_result.returncode}{suffix}"
        )
    report = parse_visual_audit_dump(last_result.stdout)
    if report is None:
        raise ValueError("agenda visual audit did not produce a result")
    if report.get("ok") is not True:
        failures = report.get("failures")
        detail = json.dumps(failures, ensure_ascii=False)
        raise ValueError(f"agenda visual audit failed: {detail}")
    return report


def _export_via_legacy_cli(
    chrome: str,
    html_path: Path,
    output_dir: Path,
    pdf_path: Path,
    png_path: Path,
    expected_pages: int,
) -> dict[str, Any]:
    visual_audit = run_visual_audit(chrome, html_path)

    with tempfile.TemporaryDirectory(prefix="felix-agenda-chrome-") as profile:
        command = [
            chrome,
            "--headless=new",
            *_chrome_flags(),
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--no-first-run",
            "--no-pdf-header-footer",
            "--virtual-time-budget=1800",
            "--run-all-compositor-stages-before-draw",
            f"--user-data-dir={profile}",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        return_code = run_chrome(command, pdf_path, timeout=35)
        if return_code != 0 and os.environ.get("AGENDA_CHROME_NO_SANDBOX") != "1":
            command = [
                chrome,
                "--headless=new",
                *_chrome_flags(force_no_sandbox=True),
                "--disable-gpu",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-default-apps",
                "--disable-extensions",
                "--disable-sync",
                "--no-first-run",
                "--no-pdf-header-footer",
                "--virtual-time-budget=1800",
                "--run-all-compositor-stages-before-draw",
                f"--user-data-dir={profile}",
                f"--print-to-pdf={pdf_path}",
                html_path.as_uri(),
            ]
            return_code = run_chrome(command, pdf_path, timeout=35)

    if return_code != 0 or not pdf_path.is_file() or pdf_path.stat().st_size <= 1000:
        raise ValueError(f"PDF export failed with code {return_code}")

    pages = page_count(pdf_path)
    if pages != expected_pages:
        if pdf_path.is_file():
            pdf_path.unlink()
        raise ValueError(
            "final agenda content does not fit on one A4 page: "
            f"PDF contains {pages} pages. Reduce agenda rows or fixed-information "
            "components before exporting"
        )

    page_size = page_size_points(pdf_path)
    if page_size is None or not is_a4_portrait(page_size):
        if pdf_path.is_file():
            pdf_path.unlink()
        actual = (
            "unknown"
            if page_size is None
            else f"{page_size[0]:.2f} x {page_size[1]:.2f} pt"
        )
        raise ValueError(
            f"agenda PDF must be A4 portrait (595.28 x 841.89 pt); got {actual}"
        )

    pdftoppm = (
        None
        if os.environ.get("AGENDA_DISABLE_PDFTOPPM") == "1"
        else shutil.which("pdftoppm")
    )
    png_paths: list[Path] = []
    if pdftoppm:
        if expected_pages == 1:
            command = [
                pdftoppm,
                "-png",
                "-r",
                "200",
                "-singlefile",
                str(pdf_path),
                str(output_dir / "agenda"),
            ]
        else:
            command = [
                pdftoppm,
                "-png",
                "-r",
                "200",
                str(pdf_path),
                str(output_dir / "agenda-page"),
            ]
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            if expected_pages == 1 and png_path.is_file():
                png_paths = [png_path]
            else:
                png_paths = sorted(output_dir.glob("agenda-page-*.png"))

    if not png_paths:
        screenshot_height = 1123 * expected_pages + 32 * max(0, expected_pages - 1)
        with tempfile.TemporaryDirectory(prefix="felix-agenda-screenshot-") as profile:
            screenshot_command = [
                chrome,
                "--headless=new",
                *_chrome_flags(),
                "--disable-gpu",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-default-apps",
                "--disable-extensions",
                "--disable-sync",
                "--hide-scrollbars",
                "--no-first-run",
                "--virtual-time-budget=1800",
                "--run-all-compositor-stages-before-draw",
                "--force-device-scale-factor=2",
                f"--window-size=794,{screenshot_height}",
                f"--user-data-dir={profile}",
                f"--screenshot={png_path}",
                html_path.as_uri(),
            ]
            screenshot_code = run_chrome(screenshot_command, png_path, timeout=35)
        if screenshot_code == 0 and png_path.is_file() and png_path.stat().st_size > 1000:
            png_paths = [png_path]

    if not png_paths:
        raise ValueError(
            "PDF was created, but PNG export failed; install Poppler/pdftoppm "
            "or use a Chrome/Chromium build with screenshot support"
        )

    return {
        "ok": True,
        "pdf": str(pdf_path),
        "pages": pages if pages is not None else expected_pages,
        "png": str(png_paths[0]),
        "pngs": [str(path) for path in png_paths],
        "visual_audit": "passed" if visual_audit is not None else "not_provided",
        "export_engine": "cli",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_html", type=Path)
    parser.add_argument("--auto-compact", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    args = parser.parse_args()

    html_path = args.input_html.expanduser().resolve()
    if not html_path.is_file():
        parser.error(f"HTML does not exist: {html_path}")
    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = output_dir / "agenda.pdf"
    png_path = output_dir / "agenda.png"
    for stale in [pdf_path, png_path, *output_dir.glob("agenda-page-*.png")]:
        if stale.is_file():
            stale.unlink()
    try:
        expected_pages = expected_page_count(html_path)
    except (OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        raise SystemExit(2)

    chrome = find_chrome()
    if not chrome:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error_code": "chrome_not_found",
                    "errors": [
                        "Chrome/Edge/Chromium is required to export the A4 PDF and PNG "
                        "(install Google Chrome or Microsoft Edge, or set AGENDA_CHROME)"
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        raise SystemExit(2)

    source = html_path.read_text(encoding="utf-8")
    has_audit_marker = 'id="agenda-audit-result"' in source
    audit_required = visual_audit_required(source)
    if audit_required and not has_audit_marker:
        print(
            json.dumps(
                {
                    "ok": False,
                    "errors": [
                        "agenda requires visual audit but the audit result marker is missing"
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        raise SystemExit(2)

    payload: dict[str, Any] | None = None
    try:
        if os.environ.get("AGENDA_FORCE_LEGACY_EXPORT") != "1":
            try:
                payload = export_via_cdp(
                    chrome,
                    html_path,
                    pdf_path,
                    png_path,
                    expected_pages=expected_pages,
                    has_audit_marker=has_audit_marker,
                    audit_required=audit_required,
                    auto_compact=bool(args.auto_compact),
                )
            except CdpUnavailableError:
                for stale in [pdf_path, png_path]:
                    if stale.is_file():
                        stale.unlink()
                payload = None
        if payload is None:
            payload = _export_via_legacy_cli(
                chrome,
                html_path,
                output_dir,
                pdf_path,
                png_path,
                expected_pages,
            )
    except (OSError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        print(
            json.dumps(
                {"ok": False, "errors": [str(exc)]},
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        raise SystemExit(2)

    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
