"""Make AstrBot's OpenAPI chat stream deliver reply image/voice handles.

Chat Box resolves reply media by attachment id: it listens for an
attachment_saved event and then downloads the bytes from /api/v1/file.
AstrBot 4.29.4 only sends the [IMAGE]<name> hint to OpenAPI clients and
registers the attachment silently, so clients can only render a placeholder.

This script inserts one event emission next to the existing registration. It is
idempotent, keeps a backup, and can revert itself.

Usage (stop the AstrBot instance first):
    py -3 apply_chatbox_media.py <astrbot-core-dir> [--revert] [--dry-run]
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

TARGET = Path("astrbot/dashboard/services/open_api_service.py")

ANCHOR = '''                elif msg_type in {"image", "record", "file", "video"}:
                    filename = str(result_text).replace(f"[{msg_type.upper()}]", "")
                    part = await chat_bridge.create_attachment_from_file(
                        filename,
                        msg_type,
                    )
                    message_accumulator.add_part(part)
'''

MARKER = "# Chat Box downloads reply media by attachment id."

EXTRA = '''                    # Chat Box downloads reply media by attachment id. Publish the
                    # handle so the client can fetch the bytes instead of showing a
                    # type placeholder. Ordering after the hint keeps the client's
                    # pending-media bookkeeping intact.
                    if part and part.get("attachment_id"):
                        await send_json(
                            {
                                "type": "attachment_saved",
                                "data": {
                                    "id": part["attachment_id"],
                                    "type": msg_type,
                                },
                                "session_id": session_id,
                            }
                        )
'''

PATCHED = ANCHOR + EXTRA


def main(argv):
    parser = argparse.ArgumentParser(description="Add attachment_saved to the OpenAPI chat stream")
    parser.add_argument("core", type=Path, help="AstrBot source root (contains astrbot/)")
    parser.add_argument("--revert", action="store_true", help="remove the emission")
    parser.add_argument("--dry-run", action="store_true", help="report without writing")
    args = parser.parse_args(argv)

    target = args.core / TARGET
    if not target.is_file():
        raise SystemExit("Not found: " + str(target))
    text = target.read_bytes().decode("utf-8")
    applied = MARKER in text

    if args.revert:
        if not applied:
            print("Nothing to revert: the emission is not present.")
            return 0
        if PATCHED not in text:
            raise SystemExit("The patched block does not match this file; restore the .bak instead.")
        if args.dry_run:
            print("Would remove the attachment_saved emission.")
            return 0
        target.write_bytes(text.replace(PATCHED, ANCHOR, 1).encode("utf-8"))
        print("Reverted: " + str(target))
        return 0

    if applied:
        print("Already applied; nothing changed.")
        return 0
    if ANCHOR not in text:
        raise SystemExit(
            "Anchor text not found. This AstrBot build differs from 4.29.4; "
            "insert the emission by hand next to message_accumulator.add_part(part)."
        )
    if args.dry_run:
        print("Anchor found; would insert the attachment_saved emission.")
        return 0

    backup = target.with_suffix(target.suffix + ".chatbox-media.bak")
    if not backup.exists():
        shutil.copyfile(target, backup)
    target.write_bytes(text.replace(ANCHOR, PATCHED, 1).encode("utf-8"))
    print("Patched: " + str(target))
    print("Backup:  " + str(backup))
    print("Restart the AstrBot instance to load the change.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
