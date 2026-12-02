"""Read Chat Box's private WebChat deliveries including image and voice handles.

Drop-in upgrade for the chatbox-inbox patched module (astrbot/core/db/webchat_inbox.py).
Text output stays identical to the base patch; image and record parts additionally
expose their stable handle (attachment_id, falling back to filename) so Chat Box can
download the bytes through the existing, permission-checked /api/v1/file endpoint.
Handles are opaque identifiers: no filesystem paths, no component payloads.
"""

import json
import re
from pathlib import Path

PASSIVE = """
    platform_id = 'webchat' AND sender_id = 'bot'
    AND CASE WHEN json_valid(content)
             THEN json_extract(content, '$.chatbox_delivery') END = 'passive_v1'
"""
CREATE_INBOX_INDEX = f"""
    CREATE INDEX IF NOT EXISTS ix_chatbox_passive_room_id
    ON platform_message_history (user_id, id) WHERE {PASSIVE}
"""
READ_INBOX = f"""
    SELECT m.id, m.content FROM platform_sessions AS s
    LEFT JOIN (SELECT id, user_id, content FROM platform_message_history
               WHERE {PASSIVE} AND id > :after) AS m ON m.user_id = s.session_id
    WHERE s.session_id = :sid AND s.platform_id = 'webchat' AND s.is_group = 0
        AND s.creator = :creator
    ORDER BY m.id LIMIT :size
"""
MAX_GRANTS = 64 * 1024
MAX_TEXT = 256 * 1024
MAX_PAGE = 768 * 1024
TRUNCATED = "…〔内容过长，完整消息保存在 AstrBot〕"
ATTACHMENT_KINDS = {"image", "record"}
MEDIA = {"image": "〔图片〕", "record": "〔语音〕", "video": "〔视频〕",
         "file": "〔文件〕", "actionrow": "〔交互按钮〕"}
MAX_ATTACHMENTS = 16


def allows(grants_file: Path, key_id: str | None, username: str) -> bool:
    if not key_id or not re.fullmatch(r"chatbox_[0-9a-f]{32}", username):
        return False
    try:
        with grants_file.open("rb") as handle:
            raw = handle.read(MAX_GRANTS + 1)
        if len(raw) > MAX_GRANTS:
            return False
        grants = json.loads(raw.decode("utf-8-sig"))
        users = grants.get(key_id) if isinstance(grants, dict) else None
        return isinstance(users, list) and username in users
    except (OSError, UnicodeError, ValueError, RecursionError):
        return False


def _json_size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def _message_parts(content):
    """Return (text, attachments). Attachments carry {type,id} handles only."""
    try:
        parts = json.loads(content).get("message", [])
    except (ValueError, TypeError):
        return "〔消息〕", []
    text = ""
    attachments = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind == "plain" and isinstance(part.get("text"), str):
            text += part["text"]
        elif kind in ATTACHMENT_KINDS and len(attachments) < MAX_ATTACHMENTS:
            text += MEDIA.get(kind, "")
            handle = part.get("attachment_id")
            if not (isinstance(handle, str) and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", handle.lower())):
                # Older rows may only carry a generated filename; resolve_webchat_file
                # accepts exactly those names, so expose them rather than dropping media.
                handle = part.get("filename")
                if not (isinstance(handle, str) and re.fullmatch(r"[0-9]{14,20}_[0-9A-Za-z]{1,8}\.(png|jpg|jpeg|gif|webp|wav|mp3|ogg|amr)", handle.lower())):
                    handle = None
            if handle:
                attachments.append({"type": kind, "id": handle.strip() if isinstance(handle, str) else handle})
        elif kind is not None:
            text += MEDIA.get(kind, "")
    text = text.encode("utf-8", "replace").decode()
    if not text.strip():
        text = "〔消息〕"
    if _json_size(text[:MAX_TEXT + 1]) <= MAX_TEXT and len(text) <= MAX_TEXT:
        return text, attachments
    low, high = 0, min(len(text), MAX_TEXT)
    while low < high:
        middle = (low + high + 1) // 2
        if _json_size(text[:middle] + TRUNCATED) <= MAX_TEXT:
            low = middle
        else:
            high = middle - 1
    return text[:low] + TRUNCATED, attachments


def inbox_page(rows, limit: int):
    if not rows:
        return None  # Unknown, foreign or non-private room.
    messages = []
    size = 128  # Response envelope.
    more = False
    for row_id, content in rows:
        if row_id is None:
            break  # Owned room with no matching deliveries.
        if len(messages) == limit:
            more = True
            break
        text, attachments = _message_parts(content)
        message = {"id": row_id, "text": text}
        if attachments:
            message["attachments"] = attachments
        size += _json_size(message) + 1
        if size > MAX_PAGE:
            more = True
            break
        messages.append(message)
    return {"messages": messages, "more": more}
