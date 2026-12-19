"""Per-OS behaviour: shell commands, browser discovery, filesystem rules, signals."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import unicodedata
from pathlib import Path

WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")

IS_TTY = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"

# Windows refuses these as file stems, with or without an extension.
WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

CHROME_CANDIDATES = {
    "darwin": [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    ],
    "win32": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "linux": [
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/snap/bin/chromium",
        "/usr/bin/microsoft-edge",
    ],
}

INSTALL_HINTS = {
    "playwright": {
        "darwin": "python3 -m pip install 'sitegrab[render]' && python3 -m playwright install chromium",
        "win32": "py -m pip install \"sitegrab[render]\" && py -m playwright install chromium",
        "linux": "python3 -m pip install 'sitegrab[render]' && python3 -m playwright install --with-deps chromium",
    },
    "ffmpeg": {
        "darwin": "brew install ffmpeg",
        "win32": "winget install Gyan.FFmpeg   (or: choco install ffmpeg)",
        "linux": "sudo apt install ffmpeg   (or: sudo dnf install ffmpeg)",
    },
    "yt-dlp": {
        "darwin": "python3 -m pip install -U yt-dlp",
        "win32": "py -m pip install -U yt-dlp",
        "linux": "python3 -m pip install -U yt-dlp",
    },
}


CHROME_VERSION = "131.0.0.0"

# A real desktop Chrome string by default: WAFs allowlist it, while custom bot
# UAs get 403 on a lot of CDN-hosted fonts and images.
CHROME_UA = {
    "darwin": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{CHROME_VERSION} Safari/537.36"
    ),
    "win32": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{CHROME_VERSION} Safari/537.36"
    ),
    "linux": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{CHROME_VERSION} Safari/537.36"
    ),
}


def default_user_agent() -> str:
    return CHROME_UA.get(platform_key(), CHROME_UA["linux"])


def platform_key() -> str:
    return "win32" if WINDOWS else "darwin" if MACOS else "linux"


def install_hint(tool: str) -> str:
    return INSTALL_HINTS.get(tool, {}).get(platform_key(), "")


def find_chrome() -> str | None:
    for env in ("SITEGRAB_CHROME", "CHROME_PATH"):
        if os.environ.get(env) and Path(os.environ[env]).exists():
            return os.environ[env]
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in CHROME_CANDIDATES.get(platform_key(), []):
        if Path(candidate).exists():
            return candidate
    return None


def open_path(path: Path) -> bool:
    """Reveal a file or folder in the desktop file manager. Returns success."""
    try:
        if WINDOWS:
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif MACOS:
            subprocess.run(["open", str(path)], check=True, timeout=15)
        else:
            opener = shutil.which("xdg-open") or shutil.which("gio")
            if opener and Path(opener).name == "gio":
                subprocess.run([opener, "open", str(path)], check=True, timeout=15)
            elif opener:
                subprocess.run([opener, str(path)], check=True, timeout=15)
            else:
                return False
        return True
    except (subprocess.SubprocessError, OSError):
        return False


def open_url(url: str) -> bool:
    try:
        if WINDOWS:
            os.startfile(url)  # type: ignore[attr-defined]
        elif MACOS:
            subprocess.run(["open", url], check=True, timeout=15)
        else:
            subprocess.run([shutil.which("xdg-open") or "xdg-open", url], check=True, timeout=15)
        return True
    except (subprocess.SubprocessError, OSError, TypeError):
        return False


def _ascii_fold(text: str) -> str:
    """Keep filenames portable: decompose accents, drop the rest, keep safe punctuation."""
    decomposed = unicodedata.normalize("NFKD", text)
    out = []
    for char in decomposed:
        if unicodedata.combining(char):
            continue
        if char.isascii() and (char.isalnum() or char in "-_~.+=@,"):
            out.append(char)
        elif char.isascii():
            out.append("_")
        else:
            out.append(char)
    return "".join(out)


def sanitize_segment(segment: str, max_len: int = 90) -> str:
    """One path component that is legal on all three platforms."""
    segment = _ascii_fold(segment.strip())
    # Illegal on Windows, awkward everywhere else.
    for char in '<>:"|?*\\\x00':
        segment = segment.replace(char, "_")
    segment = "".join(ch for ch in segment if ch == " " or ch.isprintable())
    segment = "_".join(segment.split()) or "_"
    segment = segment.strip(".")

    stem, dot, ext = segment.rpartition(".")
    if not dot:
        stem, ext = segment, ""
    stem = stem.rstrip(" .") or "_"
    if stem.lower() in WINDOWS_RESERVED:
        stem = f"_{stem}"

    budget = max_len - (len(ext) + 1 if ext else 0)
    if len(stem) > budget:
        stem = stem[: max(budget - 9, 1)] + "~" + _short_hash(stem)
    return f"{stem}.{ext}" if ext else stem


def _short_hash(text: str) -> str:
    import hashlib

    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def shorten_path(path: Path, limit: int = 230) -> Path:
    """Windows path limit guard: shorten the longest components until it fits."""
    if not WINDOWS and len(str(path)) <= limit:
        return path
    parts = list(path.parts)
    while len(str(Path(*parts))) > limit and any(len(p) > 20 for p in parts[1:-1]):
        longest = max(range(1, max(len(parts) - 1, 2)), key=lambda i: len(parts[i]))
        parts[longest] = sanitize_segment(parts[longest], max_len=max(len(parts[longest]) // 2, 20))
    return Path(*parts)


def shell_quote(text: str) -> str:
    if WINDOWS:
        return f'"{text}"'
    return "'" + text.replace("'", "'\\''") + "'"


def install_signal_handlers(callback) -> None:
    for name in ("SIGINT", "SIGTERM", "SIGBREAK" if WINDOWS else "SIGINT"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, lambda *_: callback())
        except (ValueError, OSError):
            pass
