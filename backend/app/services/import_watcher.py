"""Background drop-in folder watcher for unattended stock document ingestion."""

import asyncio
import json
import logging
import shutil
import time
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import User
from app.services.import_resolver import execute_auto_import

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".csv", ".xlsx"}


def _move_unique(src: Path, dest_dir: Path, stem_suffix: str = "") -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = dest_dir / f"{stamp}_{src.stem}{stem_suffix}{src.suffix}"
    idx = 1
    while target.exists():
        target = dest_dir / f"{stamp}_{idx}_{src.stem}{stem_suffix}{src.suffix}"
        idx += 1
    shutil.move(str(src), str(target))
    return target


def process_watch_directory_once(watch_dir: Path) -> int:
    """Scan inbox/ once synchronously and process any stable supported documents."""
    inbox = watch_dir / "inbox"
    processed_dir = watch_dir / "processed"
    failed_dir = watch_dir / "failed"
    inbox.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    failed_dir.mkdir(parents=True, exist_ok=True)

    now = time.time()
    handled = 0
    for entry in sorted(inbox.iterdir()):
        if not entry.is_file():
            continue
        if entry.name.startswith(".") or entry.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        stat = entry.stat()
        if stat.st_size < 10 or (now - stat.st_mtime) < 1.5:
            continue
        raw = entry.read_bytes()
        with SessionLocal() as db:
            owner = db.scalar(select(User).where(User.is_active.is_(True), User.role.in_(("admin", "manager"))).order_by(User.id))
            try:
                result = execute_auto_import(
                    raw,
                    entry.name,
                    None,
                    db,
                    user=owner,
                    duplicate_mode="add_qty",
                    force_reimport=False,
                    source_channel="watch_folder",
                )
                dest = _move_unique(entry, processed_dir)
                dest.with_suffix(dest.suffix + ".result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                handled += 1
            except HTTPException as exc:
                dest = _move_unique(entry, failed_dir)
                dest.with_suffix(dest.suffix + ".error.txt").write_text(f"{exc.status_code}: {exc.detail}\n", encoding="utf-8")
                handled += 1
            except Exception as exc:
                logger.exception("Hot-folder import error for %s", entry.name)
                dest = _move_unique(entry, failed_dir)
                dest.with_suffix(dest.suffix + ".error.txt").write_text(f"{exc}\n", encoding="utf-8")
                handled += 1
    return handled


async def run_import_watcher_loop() -> None:
    watch_path = settings.import_watch_dir.strip()
    if not watch_path:
        return
    watch_dir = Path(watch_path)
    poll = max(3, int(settings.import_watch_poll_seconds or 10))
    logger.info("Document hot-folder watcher active on %s/inbox (poll %ss)", watch_dir, poll)
    while True:
        try:
            await asyncio.to_thread(process_watch_directory_once, watch_dir)
        except Exception:
            logger.exception("Hot-folder watcher iteration failed")
        await asyncio.sleep(poll)
