"""Environment checks and dependency installation."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import MissingDependency
from .platform import (
    LINUX,
    MACOS,
    WINDOWS,
    find_chrome,
    install_hint,
    platform_key,
)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    hint: str = ""
    required: bool = False


def chromium_installed() -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            path = pw.chromium.executable_path
            return (Path(path).exists(), path)
    except ImportError:
        return False, "playwright not installed"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def run_checks() -> list[Check]:
    checks: list[Check] = []
    checks.append(Check("python", sys.version_info >= (3, 9), sys.version.split()[0],
                        "install Python 3.9 or newer", required=True))

    try:
        import httpx  # noqa: F401
        checks.append(Check("httpx", True, "installed"))
    except ImportError:
        checks.append(Check("httpx", False, "missing", "pip install httpx", required=True))
    try:
        import bs4  # noqa: F401
        checks.append(Check("beautifulsoup4", True, "installed"))
    except ImportError:
        checks.append(Check("beautifulsoup4", False, "missing", "pip install beautifulsoup4", required=True))

    try:
        import playwright  # noqa: F401
        installed, detail = chromium_installed()
        checks.append(Check("playwright", installed, detail or "installed",
                            install_hint("playwright"), required=True))
    except ImportError:
        checks.append(Check("playwright", False, "missing, static mode only",
                            install_hint("playwright"), required=True))

    chrome = find_chrome()
    checks.append(Check("system chrome", bool(chrome), chrome or "not found",
                        "optional; playwright chromium is used instead"))

    ffmpeg = shutil.which("ffmpeg")
    checks.append(Check("ffmpeg", bool(ffmpeg), ffmpeg or "missing, streams stay as manifests",
                        install_hint("ffmpeg")))

    yt = shutil.which("yt-dlp")
    checks.append(Check("yt-dlp", bool(yt), yt or "missing, player sites use raw capture",
                        install_hint("yt-dlp")))

    try:
        with tempfile.NamedTemporaryFile(dir=os.getcwd(), prefix=".sg-") as fh:
            fh.write(b"x")
        checks.append(Check("disk write", True, os.getcwd()))
    except OSError as exc:
        checks.append(Check("disk write", False, str(exc), "pick a writable --out", required=True))

    checks.append(Check("platform", True, platform_key(), ""))
    return checks


def print_checks(checks: list[Check], verbose: bool = False) -> int:
    problems = 0
    for check in checks:
        mark = "ok  " if check.ok else ("fail" if check.required else "warn")
        print(f"{mark}  {check.name:<14} {check.detail if (verbose or not check.ok) else ''}".rstrip())
        if check.hint and not check.ok:
            print(f"      -> {check.hint}")
        if check.required and not check.ok:
            problems += 1
    print()
    if problems:
        print(f"{problems} required item(s) missing. Run: sitegrab install-deps")
    else:
        print("ready")
    return problems


def install(render: bool = True, media: bool = True, log=None) -> int:
    code = 0
    if render:
        code |= _pip(["playwright"])
        if not code:
            code |= _run([sys.executable, "-m", "playwright", "install", "chromium"])
    if media:
        if not shutil.which("yt-dlp"):
            code |= _pip(["yt-dlp"])
        if not shutil.which("ffmpeg"):
            code |= _system_ffmpeg()
    return code


def _pip(packages: list[str]) -> int:
    return _run([sys.executable, "-m", "pip", "install", "-U", *packages])


def _system_ffmpeg() -> int:
    if WINDOWS:
        if shutil.which("winget"):
            return _run(["winget", "install", "--accept-source-agreements", "Gyan.FFmpeg"])
        if shutil.which("choco"):
            return _run(["choco", "install", "ffmpeg", "-y"])
        return 0
    if MACOS and shutil.which("brew"):
        return _run(["brew", "install", "ffmpeg"])
    if LINUX:
        for manager, args in (
            ("apt-get", ["sudo", "apt-get", "install", "-y", "ffmpeg"]),
            ("dnf", ["sudo", "dnf", "install", "-y", "ffmpeg"]),
            ("pacman", ["sudo", "pacman", "-S", "--noconfirm", "ffmpeg"]),
        ):
            if shutil.which(manager):
                return _run(args)
    print(f"install ffmpeg manually: {install_hint('ffmpeg')}")
    return 0


def _run(cmd: list[str]) -> int:
    print("+", " ".join(cmd), flush=True)
    try:
        return subprocess.run(cmd).returncode
    except OSError as exc:
        print(f"failed: {exc}")
        return 1


__all__ = ["Check", "MissingDependency", "install", "print_checks", "run_checks"]
