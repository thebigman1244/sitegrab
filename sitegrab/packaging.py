"""Zip output and hash verification."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from .report import Log, human_size


def zip_dir(root: Path, dest: Path | None = None) -> Path:
    dest = dest or root.parent / f"{root.name}.zip"
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
    return dest


def unzip(archive_path: Path, dest: Path) -> Path:
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            target = (dest / member.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ValueError(f"zip slip: {member.filename}")
        archive.extractall(dest)
    return dest


def verify(root: Path, log: Log, strict: bool = False) -> int:
    """Compare every manifest hash with what is on disk. Returns problem count."""
    manifest = root / "_report" / "manifest.json"
    if not manifest.is_file():
        log.error(f"no _report/manifest.json in {root}")
        return 1
    data = json.loads(manifest.read_text("utf-8"))
    problems = 0
    missing = 0
    for entry in data.get("assets", []) + data.get("pages", []):
        path = root / entry["file"]
        if not path.is_file():
            missing += 1
            log.debug(f"missing: {entry['file']}")
            if strict:
                log.error(f"missing {entry['file']}")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            problems += 1
            log.error(f"changed {entry['file']} (expected {entry['sha256'][:12]}, got {digest[:12]})")

    total = len(data.get("assets", [])) + len(data.get("pages", []))
    if problems == 0 and (missing == 0 or not strict):
        log.ok(f"verified {total - problems - missing}/{total} files, {human_size(_size(root))}")
    else:
        log.warn(f"{problems} changed, {missing} missing (of {total})")
    return problems + (missing if strict else 0)


def _size(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
