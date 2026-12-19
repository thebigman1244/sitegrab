"""Video and stream capture helpers built on ffmpeg / yt-dlp."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .errors import MissingDependency
from .platform import install_hint
from .report import Log

STREAM_TYPES = {
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
    "audio/mpegurl",
    "audio/x-mpegurl",
    "application/dash+xml",
    "video/mp2t",
}

STREAM_SUFFIXES = (".m3u8", ".mpd", ".ts")


def ffmpeg() -> str | None:
    return shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")


def ytdlp() -> str | None:
    return shutil.which("yt-dlp") or shutil.which("yt-dlp.exe")


SEGMENT_SUFFIXES = (".ts", ".m4s", ".aac", ".m4v", ".cmfv", ".cmfa")


def is_segment(url: str) -> bool:
    path = url.split("?", 1)[0].lower()
    return path.endswith(SEGMENT_SUFFIXES)


def is_stream(url: str, content_type: str = "") -> bool:
    if content_type.split(";")[0].strip().lower() in STREAM_TYPES:
        return True
    path = url.split("?", 1)[0].lower()
    return path.endswith(STREAM_SUFFIXES)


def _header_blob(headers: dict[str, str]) -> str:
    return "".join(f"{k}: {v}\r\n" for k, v in headers.items())


def save_stream(
    url: str,
    out_path: Path,
    log: Log,
    headers: dict[str, str] | None = None,
    timeout: float = 1800.0,
    transcode_fallback: bool = True,
) -> bool:
    """Remux an HLS/DASH stream into a single mp4. Returns success."""
    binary = ffmpeg()
    if not binary:
        log.warn(f"stream needs ffmpeg. install with: {install_hint('ffmpeg')}")
        return False

    out_path.parent.mkdir(parents=True, exist_ok=True)
    base = [binary, "-hide_banner", "-loglevel", "error", "-y"]
    if headers:
        base += ["-headers", _header_blob(headers)]
    user_agent = ["-user_agent", (headers or {}).get("User-Agent", "sitegrab")]

    attempts = [
        base + ["-protocol_whitelist", "file,http,https,tcp,tls,crypto,data", "-i", url,
                "-c", "copy", "-bsf:a", "aac_adtstoasc", str(out_path)],
    ]
    if transcode_fallback:
        attempts.append(
            base + user_agent + ["-i", url, "-c:v", "libx264", "-preset", "veryfast",
                                 "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(out_path)]
        )

    for cmd in attempts:
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=timeout)
        except (subprocess.SubprocessError, OSError) as exc:
            log.debug(f"ffmpeg failed: {exc}")
            continue
        if result.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1024:
            return True
        log.debug(f"ffmpeg: {result.stderr.decode('utf-8', 'replace')[-400:]}")
        out_path.unlink(missing_ok=True)
    return False


def page_video(page_url: str, target_dir: Path, log: Log, fmt: str = "bv*+ba/b") -> list[Path]:
    """Ask yt-dlp for the best progressive file on a page. Needs yt-dlp."""
    binary = ytdlp()
    if not binary:
        raise MissingDependency("yt-dlp", "video extraction", f"install with: {install_hint('yt-dlp')}")
    target_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        binary, "--no-playlist", "--no-warnings", "--restrict-filenames",
        "-f", fmt, "--merge-output-format", "mp4",
        "-o", str(target_dir / "%(title).80s-%(id)s.%(ext)s"),
        page_url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=3600)
    except (subprocess.SubprocessError, OSError) as exc:
        log.warn(f"yt-dlp failed: {exc}")
        return []
    if result.returncode != 0:
        log.debug(result.stderr.decode("utf-8", "replace")[-500:])
        return []
    return sorted(p for p in target_dir.iterdir() if p.is_file() and p.stat().st_size > 1024)
