"""Device pairing and explicitly shared native profiles on a local Chatbox instance."""

import base64
import hashlib
import hmac
import http.client
import secrets
import sqlite3
import time
import uuid
from urllib.parse import urlsplit

if __package__:
    from . import service as core
    from . import chat_preferences, device_theme, device_inbox
else:
    import service as core
    import chat_preferences, device_theme, device_inbox


def migrate_device(db):
    # Every statement participates in the caller's migration transaction.
    for statement in (
        """CREATE TABLE IF NOT EXISTS device_members(
           id TEXT PRIMARY KEY, digest BLOB NOT NULL UNIQUE, owner INTEGER NOT NULL, username TEXT NOT NULL,
           revoked INTEGER NOT NULL DEFAULT 0)""",
        "CREATE UNIQUE INDEX IF NOT EXISTS device_single_owner ON device_members(owner) WHERE owner=1",
        """CREATE TABLE IF NOT EXISTS device_endpoint(
           singleton INTEGER PRIMARY KEY CHECK(singleton=1), address TEXT NOT NULL)""",
        "INSERT OR IGNORE INTO device_endpoint VALUES(1,'')",
        """CREATE TABLE IF NOT EXISTS device_invite(
           singleton INTEGER PRIMARY KEY CHECK(singleton=1), digest BLOB NOT NULL,
           expires INTEGER NOT NULL, pc_profiles INTEGER NOT NULL, pc_sessions INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS device_catalog(
           profile TEXT PRIMARY KEY REFERENCES profiles, origin TEXT NOT NULL REFERENCES device_members,
           source_id TEXT NOT NULL, base TEXT NOT NULL, username TEXT NOT NULL,
           upstream TEXT REFERENCES route_upstreams, UNIQUE(origin,source_id,base,username))""",
        """CREATE TABLE IF NOT EXISTS device_session_state(
           profile TEXT NOT NULL REFERENCES device_catalog, sid TEXT NOT NULL, origin TEXT NOT NULL REFERENCES device_members,
           removed INTEGER NOT NULL DEFAULT 0, unverified INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(profile,sid))""",
        """CREATE TABLE IF NOT EXISTS device_operations(
           id TEXT PRIMARY KEY, device TEXT NOT NULL REFERENCES device_members, action TEXT NOT NULL,
           profile TEXT NOT NULL REFERENCES device_catalog, sid TEXT NOT NULL, room TEXT NOT NULL REFERENCES rooms,
           FOREIGN KEY(room,id) REFERENCES turns(room,id))""",
        """CREATE TABLE IF NOT EXISTS device_context_admissions(
           id TEXT PRIMARY KEY, device TEXT NOT NULL REFERENCES device_members, profile TEXT NOT NULL REFERENCES device_catalog,
           sid TEXT NOT NULL, room TEXT NOT NULL REFERENCES rooms, question TEXT NOT NULL,
           state TEXT NOT NULL CHECK(state IN ('pending','rejected')))""",
        """CREATE UNIQUE INDEX IF NOT EXISTS device_pending_context ON device_context_admissions(room)
           WHERE state='pending'""",
        """CREATE TRIGGER IF NOT EXISTS device_turn_added AFTER INSERT ON turns BEGIN
           UPDATE profiles SET revision=revision+1 WHERE id IN
           (SELECT s.profile FROM profile_sessions s JOIN device_catalog c ON c.profile=s.profile
            WHERE s.room=NEW.room AND s.ready=1 AND s.removed=0); END""",
    ):
        db.execute(statement)
    if "unverified" not in {r[1] for r in db.execute("PRAGMA table_info(device_session_state)")}:
        db.execute("ALTER TABLE device_session_state ADD COLUMN unverified INTEGER NOT NULL DEFAULT 0")
    device_inbox.migrate(db)
    device_theme.migrate(db)
    chat_preferences.migrate(db)


def text_id(body, key):
    value = core.string(body, key, max_bytes=4096)
    if value != value.strip():
        raise core.ApiError(400, "身份标识含首尾空白。")
    return value


def credentials(body):
    device = core.request_id(body.get("device"))
    token = core.string(body, "token", max_bytes=128)
    if len(token) < 32 or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise core.ApiError(400, "设备凭据格式无效。")
    return device, core.digest(token)


def separate_credential(db, digest):
    if db.execute("SELECT 1 FROM devices WHERE digest=? UNION ALL SELECT 1 FROM profile_devices WHERE digest=?",
                  (digest, digest)).fetchone():
        raise core.ApiError(409, "须为设备登记独立的新凭据。")


def me(db, device):
    instance = db.execute("SELECT instance FROM config").fetchone()[0]
    address = db.execute("SELECT address FROM device_endpoint").fetchone()[0]
    return dict(instance=instance, address=address, device=device["id"], owner=bool(device["owner"]))


def provision_owner(path, body):
    core.fields(body, ("device", "token"))
    device, digest = credentials(body)
    with core.database(path, write=True) as db:
        migrate_device(db)
        separate_credential(db, digest)
        existing = db.execute("SELECT * FROM device_members WHERE owner=1").fetchone()
        if existing and existing["id"] != device:
            raise core.ApiError(409, "此数据库已登记另一电脑主人。请使用保存的本机身份。")
        try:
            if existing:
                db.execute("UPDATE device_members SET digest=? WHERE id=?", (digest, device))
            else:
                db.execute("INSERT INTO device_members(id,digest,owner,username) VALUES(?,?,1,'')", (device, digest))
        except sqlite3.IntegrityError as exc:
            raise core.ApiError(409, "设备身份已登记。") from exc
        return me(db, {"id": device, "owner": True})


def authorize(db, token, owner=False):
    row = db.execute("SELECT * FROM device_members WHERE digest=? AND revoked=0", (core.digest(token),)).fetchone()
    if not row:
        raise core.ApiError(401, "设备凭据无效或已撤销。")
    if owner and not row["owner"]:
        raise core.ApiError(403, "此操作需要电脑主人权限。")
    return row


def invitation(db, body):
    code = core.string(body, "code", max_bytes=128)
    row = db.execute("SELECT * FROM device_invite WHERE digest=? AND expires>?",
                     (core.digest(code), int(time.time()))).fetchone()
    if not row:
        raise core.ApiError(403, "设备授权码无效、已过期或已使用。")
    return row


PROFILE_SELECT = """SELECT c.*,p.name,m.owner AS pc FROM device_catalog c
                    JOIN profiles p ON p.id=c.profile JOIN device_members m ON m.id=c.origin"""
SCOPE = "(? OR c.origin=? OR m.owner=1)"


def scope(device):
    return device["owner"], device["id"]


def profile_row(db, device, profile, publish=False):
    row = db.execute(PROFILE_SELECT + " WHERE c.profile=? AND " + SCOPE,
                     (profile, *scope(device))).fetchone()
    if not row:
        raise core.ApiError(404, "找不到已授权的设备档案。")
    if publish and row["origin"] != device["id"]:
        raise core.ApiError(403, "仅来源设备可登记和上传本机记录。")
    return row


def profile_json(row, route):
    return dict(profile=row["profile"], sourceId=row["source_id"], base=row["base"],
                username=row["username"], name=row["name"], originDevice=row["origin"],
                upstream=row["upstream"] or "", available=route is not None)


def tombstone(db, profile, sid):
    row = db.execute("SELECT removed FROM device_session_state WHERE profile=? AND sid=?", (profile, sid)).fetchone()
    if row and row[0]:
        raise core.ApiError(409, "会话已移除。")


SESSION_SELECT = """SELECT s.*,COALESCE(d.origin,c.origin) AS origin, COALESCE(i.status,'') AS inbox_status,
                    CASE WHEN s.ready=1 THEN COALESCE((SELECT MAX(seq) FROM turns t WHERE t.room=s.room),0)
                         ELSE s.imported END AS visible_count
                    FROM profile_sessions s JOIN device_catalog c ON c.profile=s.profile
                    JOIN device_members m ON m.id=c.origin
                    LEFT JOIN device_session_state d ON d.profile=s.profile AND d.sid=s.sid
                    LEFT JOIN device_inbox_state i ON i.room=s.room
                    WHERE s.removed=0 AND COALESCE(d.removed,0)=0 AND """


def session_row(db, device, profile, sid):
    row = db.execute(SESSION_SELECT + SCOPE + " AND s.profile=? AND s.sid=? AND (visible_count>0 OR s.total>0)",
                     (*scope(device), profile, sid)).fetchone()
    if not row:
        raise core.ApiError(404, "找不到已授权的设备会话。")
    return row


def session_json(row):
    return dict(profile=row["profile"], sid=row["sid"], title=row["title"], activity=row["activity"],
                total=max(row["total"], row["visible_count"]), imported=row["visible_count"],
                reason=row["reason"], originDevice=row["origin"], inboxStatus=row["inbox_status"])


CONTEXT_REJECTED = "上游已确认本次上下文未派发，请重新预览。"


def admission_receipt(row):
    if row["state"] == "rejected":
        raise core.ApiError(409, CONTEXT_REJECTED, code="context_not_dispatched")
    return dict(contextState="pending", profile=row["profile"], sid=row["sid"],
                id=row["id"], question=row["question"])


def materialize_admission(db, identifier):
    row = db.execute("SELECT * FROM device_context_admissions WHERE id=? AND state='pending'", (identifier,)).fetchone()
    if not row:
        return
    db.execute("DELETE FROM device_context_admissions WHERE id=?", (identifier,))
    core.Service.enqueue(db, row["room"], identifier, row["question"], context_verified=True)
    db.execute("INSERT INTO device_operations VALUES(?,?,?,?,?,?)",
               (identifier, row["device"], "send", row["profile"], row["sid"], row["room"]))


def operation(db, device, identifier):
    admission = db.execute("SELECT * FROM device_context_admissions WHERE device=? AND id=?",
                           (device["id"], identifier)).fetchone()
    if admission:
        session_row(db, device, admission["profile"], admission["sid"])
        return admission, admission_receipt(admission)
    row = db.execute("SELECT * FROM device_operations WHERE device=? AND id=?", (device["id"], identifier)).fetchone()
    if row:
        session_row(db, device, row["profile"], row["sid"])
        return row, dict(profile=row["profile"], sid=row["sid"], turn=core.find_turn(db, row["room"], identifier))
    return None, None


def context_selection(db, entry):
    prefs = chat_preferences.read_preferences(db, entry)
    if prefs["recentTurns"] is None:
        return None
    pins = []
    size = 0
    for pin in prefs["pins"]:
        row = db.execute("SELECT question,answer FROM turns WHERE room=? AND seq=? AND status='complete'",
                         (entry["room"], pin["seq"])).fetchone()
        if not row or not row["question" if pin["role"] == "user" else "answer"]:
            raise core.ApiError(409, "固定消息已变化，请重新选择。")
        hint = dict(pin, question=row["question"], answer=row["answer"])
        size += len(core.encoded(hint))
        if size > core.MAX_BODY:
            raise core.ApiError(413, "固定消息超过预览大小限制。")
        pins.append(hint)
    recent = prefs["recentTurns"]
    context = dict(recent=recent, pins=pins)
    hints = []
    remaining = min(512 * 1024, core.MAX_BODY - size - 1024)
    if recent:
        rows = db.execute("""SELECT seq,question,answer FROM turns WHERE room=? AND status='complete'
                             ORDER BY seq DESC LIMIT ?""", (entry["room"], recent))
        for row in rows:
            if not row["question"] or not row["answer"] or len(row["question"]) + len(row["answer"]) > remaining:
                continue
            hint = dict(row)
            cost = len(core.encoded(hint)) + 1
            if cost <= remaining:
                remaining -= cost
                hints.append(hint)
    if hints:
        context["hints"] = hints
    return context


def preview_revision(upstream, profile, username, sid, question, context, revision):
    return hashlib.sha256(core.encoded([upstream, profile, username, sid, question, context, revision])).hexdigest()


class DeviceApi:
    def __init__(self, service):
        self.service = service
        self.path = service.path
        self.routes = service.routes
        self.inbox = None

    def read(self, action, token, params):
        with core.database(self.path) as db:
            if action == "health":
                core.fields(params, ())
                return {"instance": db.execute("SELECT instance FROM config").fetchone()[0], "version": 1}
            device = authorize(db, token, owner=action == "devices")
            if action == "theme":
                return device_theme.read(db, params)
            if action == "chat-preferences":
                core.fields(params, ("profile", "sid"))
                target = {key: values[0] for key, values in params.items()}
                entry = session_row(db, device, text_id(target, "profile"), text_id(target, "sid"))
                return chat_preferences.read_preferences(db, entry)
            if action in ("me", "profiles", "devices"):
                core.fields(params, ())
                if action == "me":
                    return me(db, device)
                if action == "devices":
                    rows = db.execute("SELECT id FROM device_members WHERE owner=0 AND revoked=0 ORDER BY rowid")
                    return {"devices": [dict(device=r[0], name="手机 " + r[0][:8]) for r in rows]}
                rows = db.execute(PROFILE_SELECT + " WHERE " + SCOPE + " ORDER BY c.rowid", scope(device))
                return {"profiles": [profile_json(r, self.route(db, r)) for r in rows]}
            if action == "operation":
                core.fields(params, ("id",))
                _, result = operation(db, device, core.request_id(params["id"][0]))
                if result is None:
                    raise core.ApiError(404, "此设备没有该操作。")
                return result
            if action == "sessions":
                core.fields(params, params.keys() & {"offset", "limit", "revision"})
                offset = core.number(params, "offset", 0, 0, 2**63-1)
                limit = core.number(params, "limit", 50, 1, 100)
                revision = db.execute("SELECT COALESCE(SUM(p.revision+1),0) FROM device_catalog c "
                                      "JOIN profiles p ON p.id=c.profile JOIN device_members m ON m.id=c.origin "
                                      "WHERE " + SCOPE, scope(device)).fetchone()[0]
                if (offset or "revision" in params) and params.get("revision") != [str(revision)]:
                    raise core.ApiError(409, "目录已变动，请从第一页重新读取。")
                rows = db.execute(SESSION_SELECT + SCOPE + " AND (s.total>0 OR visible_count>0) "
                                  "ORDER BY s.activity DESC,s.profile,s.sid LIMIT ? OFFSET ?",
                                  (*scope(device), limit+1, offset)).fetchall()
                if not offset and rows and self.inbox:
                    self.inbox.wake(token)
                return dict(revision=revision, more=len(rows)>limit, sessions=[session_json(r) for r in rows[:limit]])
            if action == "media":
                core.fields(params, ("id",))
                handle = core.string({"id": params["id"][0]}, "id", max_bytes=core.MAX_MEDIA_ID)
                return {"media": self.media_body(db, device, handle)}
            if action not in ("turn", "turns"):
                raise core.ApiError(404, "接口不存在。")
            keys = {"profile", "sid"}
            core.fields(params, keys | ({"id"} if action == "turn" else params.keys() & {"after", "limit"}))
            profile, sid = params["profile"][0], params["sid"][0]
            entry = session_row(db, device, profile, sid)
            if entry["ready"]:
                query = f"SELECT {core.TURN_FIELDS} FROM turns WHERE room=?"
                args = (entry["room"],)
            else:
                query = ("SELECT seq, id, question, answer, status, '[]' AS media "
                         "FROM profile_imports WHERE profile=? AND sid=?")
                args = (profile, sid)
            if action == "turns":
                after = core.number(params, "after", 0, 0, 2**63-1)
                limit = core.number(params, "limit", 50, 1, 100)
                rows = db.execute(query + " AND seq>? ORDER BY seq LIMIT ?", (*args, after, limit+1))
                result = core.turn_page(rows, limit)
                if entry["ready"] and self.inbox:
                    self.inbox.wake(token, (profile, sid))
                return result
            identifier = core.request_id(params["id"][0])
            row = db.execute(query + " AND id=?", (*args, identifier)).fetchone()
            if not row and entry["ready"]:
                row = db.execute("""SELECT t.seq,p.id,t.question,t.answer,t.status,t.media FROM profile_imports p
                                    JOIN turns t ON t.room=? AND t.seq=p.seq
                                    WHERE p.profile=? AND p.sid=? AND p.id=?""",
                                 (entry["room"], profile, sid, identifier)).fetchone()
            if not row:
                raise core.ApiError(404, "找不到此轮对话。")
            return core.turn_dict(row)

    def media_body(self, db, device, attachment_id):
        """Fetch one attachment through AstrBot and return it for the paired device.

        Single-user deployments keep one upstream and one administrator key, so the
        device token alone authorises the read; the bytes never leave the PC except
        to a paired device holding a valid token.
        """
        try:
            base, key, verify = self.routes.target(self.service.default_upstream)
        except core.astrbot.NotDispatched as exc:
            raise core.ApiError(409, "此实例尚无可用的 AstrBot 上游。") from exc
        try:
            raw, content_type = core.astrbot.fetch_media(base, key, attachment_id, verify)
        except core.astrbot.MediaNotFound as exc:
            raise core.ApiError(404, "找不到该附件。") from exc
        except core.astrbot.MediaTooLarge as exc:
            raise core.ApiError(413, "附件超过传输上限。") from exc
        except (core.astrbot.NotDispatched, OSError, http.client.HTTPException) as exc:
            raise core.ApiError(409, "暂时无法从 AstrBot 读取该附件。") from exc
        return {
            "type": "image" if content_type.startswith("image/") else "record",
            "contentType": content_type,
            "data": base64.b64encode(raw).decode("ascii"),
        }

    def write(self, action, token, body):
        if action == "context-preview":
            return 200, self.context_preview(token, body)
        if action == "session":
            return 200, self.publish_session(token, body)
        if action in ("start", "send", "media-begin"):
            return self.submit(action, token, body)
        with core.database(self.path, write=action not in ("prove", "preview")) as db:
            if action == "prove":
                core.fields(body, ("device", "nonce"))
                identifier = core.request_id(body["device"])
                core.request_id(body["nonce"])
                row = db.execute("SELECT * FROM device_members WHERE id=?", (identifier,)).fetchone()
                if not row:
                    raise core.ApiError(404, "找不到此设备。")
                identity = me(db, row)
                del identity["owner"]
                message = "\n".join(("chatbox-device-address-v1", identity["instance"], identifier,
                                     identity["address"], body["nonce"])).encode("utf-8")
                return 200, dict(identity, proof=hmac.digest(row["digest"], message, "sha256").hex())
            if action in ("preview", "join"):
                if action == "preview":
                    core.fields(body, ("code",))
                    row = invitation(db, body)
                    return 200, dict(instance=db.execute("SELECT instance FROM config").fetchone()[0],
                                     expiresIn=row["expires"]-int(time.time()), pcProfiles=row["pc_profiles"],
                                     pcSessions=row["pc_sessions"])
                core.fields(body, ("code", "device", "token", "username", "phoneProfiles", "phoneSessions"))
                invitation(db, body)
                identifier, digest = credentials(body)
                separate_credential(db, digest)
                username = text_id(body, "username")
                core.nonnegative(body, "phoneProfiles")
                core.nonnegative(body, "phoneSessions")
                try:
                    db.execute("INSERT INTO device_members(id,digest,owner,username) VALUES(?,?,0,?)",
                               (identifier, digest, username))
                except sqlite3.IntegrityError as exc:
                    raise core.ApiError(409, "设备身份已登记。") from exc
                db.execute("DELETE FROM device_invite")
                return 200, me(db, {"id": identifier, "owner": False})
            device = authorize(db, token, owner=action in ("invite", "endpoint", "revoke", "remove"))
            if action == "theme":
                return 200, device_theme.update(db, body)
            preference_fields = {"chat-preferences": ("expected", "changes"), "claim-context-reminder": ("threshold",),
                                 "context-notice": ("kind", "through", "active")}
            if action in preference_fields:
                core.fields(body, ("profile", "sid", *preference_fields[action]))
                entry = session_row(db, device, text_id(body, "profile"), text_id(body, "sid"))
                if action == "chat-preferences":
                    return 200, chat_preferences.update_preferences(db, entry, body["expected"], body["changes"])
                if action == "context-notice":
                    return 200, chat_preferences.context_notice(db, entry, body["kind"], body["through"], body["active"])
                return 200, chat_preferences.claim_reminder(db, entry, body["threshold"])
            if action == "invite":
                core.fields(body, ("pcProfiles", "pcSessions"))
                code = secrets.token_urlsafe(20)
                db.execute("INSERT OR REPLACE INTO device_invite VALUES(1,?,?,?,?)",
                           (core.digest(code), int(time.time())+core.CODE_LIFETIME,
                            core.nonnegative(body, "pcProfiles"), core.nonnegative(body, "pcSessions")))
                return 200, {"code": code, "expiresIn": core.CODE_LIFETIME}
            if action == "endpoint":
                core.fields(body, ("address",))
                address = core.normalized_base(text_id(body, "address"))
                if not address.startswith("https://") or urlsplit(address).path:
                    raise core.ApiError(400, "设备访问地址须为 HTTPS 站点。")
                db.execute("UPDATE device_endpoint SET address=?", (address,))
                return 200, {"address": address}
            if action == "revoke":
                core.fields(body, ("device",))
                identifier = core.request_id(body["device"])
                if not db.execute("UPDATE device_members SET revoked=1 WHERE id=? AND owner=0 AND revoked=0",
                                  (identifier,)).rowcount:
                    raise core.ApiError(404, "找不到来宾设备。")
                reservations = db.execute("""SELECT t.room,t.id FROM device_operations op JOIN turns t
                                             ON t.room=op.room AND t.id=op.id WHERE op.device=?
                                             AND op.action='media-begin' AND t.status='running'""",
                                          (identifier,)).fetchall()
                for room, turn_id in reservations:
                    db.execute("UPDATE turns SET status='unknown',needs_review=1 WHERE room=? AND id=?", (room, turn_id))
                    core.profile_activity(db, room)
                return 200, {}
            if action == "profile":
                return 200, self.publish_profile(db, device, body)
            if action == "import":
                core.fields(body, ("profile", "sid", "start", "turns"))
                profile = text_id(body, "profile")
                profile_row(db, device, profile, publish=True)
                entry = session_row(db, device, profile, text_id(body, "sid"))
                if entry["origin"] != device["id"]:
                    raise core.ApiError(403, "仅来源设备可上传本机会话。")
                result = core.ProfileApi.import_batch(db, profile, {k:v for k,v in body.items() if k != "profile"})
                return 200, result
            if action == "remove":
                core.fields(body, ("profile", "sid"))
                profile, sid = text_id(body, "profile"), text_id(body, "sid")
                row = profile_row(db, device, profile)
                db.execute("""INSERT INTO device_session_state(profile,sid,origin,removed) VALUES(?,?,?,1)
                              ON CONFLICT(profile,sid) DO UPDATE SET removed=1""", (profile, sid, row["origin"]))
                db.execute("DELETE FROM chat_preferences WHERE profile=? AND sid=?", (profile, sid))
                db.execute("UPDATE profiles SET revision=revision+1 WHERE id=?", (profile,))
                return 200, {}
            if action == "media-end":
                return 200, self.media_end(db, device, body)
            if action == "resolve":
                return 200, self.resolve_turn(db, device, body)
            raise core.ApiError(404, "接口不存在。")

    def publish_profile(self, db, device, body):
        required = {"sourceId", "base", "username", "name"}
        core.fields(body, required | (body.keys() & {"upstream", "legacyToken"}))
        source, username = text_id(body, "sourceId"), text_id(body, "username")
        native_base = text_id(body, "base")
        normalized = core.normalized_base(native_base)
        # Android's native profile key can retain an explicit default port. Preserve that
        # source identity while the route resolver compares normalized network destinations.
        base = normalized if device["owner"] else native_base
        name = core.string(body, "name", max_bytes=4096)
        requested = text_id(body, "upstream") if "upstream" in body else None
        proof = core.string(body, "legacyToken", max_bytes=128) if "legacyToken" in body else None
        if not device["owner"] and (username != device["username"] or source != "android:" + base or requested or proof):
            raise core.ApiError(403, "手机只能登记本机用户和来源。")
        upstream = self.routes.resolve(db, source, base, requested)
        if requested and not upstream:
            raise core.ApiError(409, "来源和已登记的上游不匹配。")
        proven = None
        if proof:
            proven = self.routes.prove_profile(db, upstream or self.service.default_upstream, username, source, base, proof)
        if proof and not proven:
            raise core.ApiError(403, "无法确认原档案的主人及来源身份。")
        key = (device["id"], source, base, username)
        existing = db.execute("SELECT profile,upstream FROM device_catalog WHERE "
                              "(origin,source_id,base,username)=(?,?,?,?)", key).fetchone()
        if not existing and upstream and source.startswith("launcher:"):
            existing = db.execute("SELECT profile,upstream FROM device_catalog WHERE origin=? AND source_id=? "
                                  "AND username=? AND upstream=?", (device["id"], source, username, upstream)).fetchone()
        if existing:
            profile = existing["profile"]
            if (proven and profile != proven) or (existing["upstream"] and upstream and upstream != existing["upstream"]):
                raise core.ApiError(409, "此来源的档案或上游已变动，不能合并。")
            db.execute("UPDATE device_catalog SET base=?,upstream=COALESCE(upstream,?) WHERE profile=?", (base, upstream, profile))
        else:
            profile = proven or str(uuid.uuid4())
            if proven:
                previous = db.execute("SELECT 1 FROM device_catalog WHERE profile=?", (profile,)).fetchone()
                if previous:
                    raise core.ApiError(409, "原档案已登记为其他来源。")
            else:
                # Native profiles use the existing transcript/reconciliation storage. Their private
                # source namespace cannot collide with an independently enrolled legacy profile.
                db.execute("INSERT INTO profiles(id,name,source_id,base,username) VALUES(?,?,?,?,?)",
                           (profile, name, "device:" + profile, base, username))
            db.execute("INSERT INTO device_catalog(profile,origin,source_id,base,username,upstream) VALUES(?,?,?,?,?,?)",
                       (profile, *key, upstream))
        db.execute("UPDATE profiles SET name=? WHERE id=? AND name<>?", (name, profile, name))
        row = profile_row(db, device, profile)
        return profile_json(row, self.route(db, row))

    def route(self, db, profile):
        registered = profile["upstream"]
        if registered and registered == self.routes.resolve(db, profile["source_id"], profile["base"], registered):
            return registered
        return None

    def publish_session(self, token, body):
        required = {"profile", "sid", "title", "activity", "total"}
        core.fields(body, required | (body.keys() & {"legacyToken"}))
        profile, sid = text_id(body, "profile"), text_id(body, "sid")
        title = core.string(body, "title", empty=True, max_bytes=4096)
        total, activity = core.nonnegative(body, "total"), core.nonnegative(body, "activity")
        proof = core.string(body, "legacyToken", max_bytes=128) if "legacyToken" in body else None
        with core.database(self.path) as db:
            device = authorize(db, token)
            catalog = profile_row(db, device, profile, publish=True)
            tombstone(db, profile, sid)
            upstream, username = self.route(db, catalog), catalog["username"]
        checked = self.routes.check_origin(upstream, username, sid) if upstream and proof != "unverified" else (False, "")
        exists, failure = checked
        with core.database(self.path, write=True) as db:
            device = authorize(db, token)
            catalog = profile_row(db, device, profile, publish=True)
            if self.route(db, catalog) != upstream:
                raise core.ApiError(409, "上游登记已变动，请刷新。")
            tombstone(db, profile, sid)
            state = db.execute("SELECT origin,unverified FROM device_session_state WHERE profile=? AND sid=?",
                               (profile, sid)).fetchone()
            previous = db.execute("SELECT * FROM profile_sessions WHERE profile=? AND sid=?", (profile, sid)).fetchone()
            if state and state[0] != device["id"]:
                raise core.ApiError(403, "仅来源设备可登记本机会话。")
            if previous and previous["removed"]:
                raise core.ApiError(409, "原会话已移除。")
            if previous and total < previous["total"]:
                raise core.ApiError(409, "本机历史范围缩短，无法覆盖原记录。")
            room = previous["room"] if previous else None
            bound = self.routes.find_room(db, upstream, username, sid) if upstream else None
            valid_proof = bool(bound and proof and self.routes.prove_room(db, bound, proof))
            reason = ""
            if room and upstream and bound != room:
                raise core.ApiError(409, "原房间的来源与当前档案不匹配。")
            if not total:
                # A native client may have no local transcript for an already-authorized legacy room.
                owned = room or (bound if valid_proof else None)
                if not owned or not db.execute("SELECT 1 FROM turns WHERE room=? LIMIT 1", (owned,)).fetchone():
                    raise core.ApiError(409, "没有已提交的原生对话。")
            denied = bool(proof or (state and state["unverified"])) and not valid_proof
            if not upstream:
                reason = "来源尚未在电脑上登记。已上传的历史可读。"
            elif denied:
                reason = "无法核实原共享房间的主人权限。已上传的历史可读。"
            elif bound and not room:
                if not valid_proof:
                    reason = "缺少原共享房间的主人授权。已上传的历史可读。"
                else:
                    claimed = db.execute("SELECT profile,sid FROM profile_sessions WHERE room=?", (bound,)).fetchone()
                    if claimed:
                        # A proven room already shared in this device's scope has one authoritative key.
                        # It remains private if only the legacy profile has been enrolled.
                        tombstone(db, *claimed)
                        try:
                            canonical = session_row(db, device, *claimed)
                        except core.ApiError:
                            reason = "原共享房间已关联其他档案。已上传的历史可读。"
                        else:
                            return session_json(canonical)
                    else:
                        room = bound
            unavailable = "" if exists else failure or "AstrBot 未找到属于该用户的原会话。已上传的历史可读。"
            if not room and not reason and not unavailable:
                room = self.routes.ensure_room(db, upstream, username, sid)
            if not reason and not room:
                reason = unavailable
            # An existing authority keeps its transcript readable if the upstream index is offline.
            # A new or growing prefix must be reconciled before it becomes authoritative.
            db.execute("""INSERT INTO profile_sessions(profile,sid,title,activity,total,room,reason)
                          VALUES(?,?,?,?,?,?,?) ON CONFLICT(profile,sid) DO UPDATE SET
                          title=excluded.title,activity=MAX(activity,excluded.activity),
                          ready=(ready AND total=excluded.total),total=excluded.total,room=excluded.room,
                          reason=excluded.reason""", (profile, sid, title, activity, total, room, reason))
            db.execute("""INSERT INTO device_session_state(profile,sid,origin,unverified) VALUES(?,?,?,?)
                          ON CONFLICT(profile,sid) DO UPDATE SET unverified=excluded.unverified""",
                       (profile, sid, device["id"], int(bool(denied))))
            core.reconcile(db, core.get_member(db, profile, sid))
            if room and not reason and unavailable:
                # A failed upstream presence check blocks dispatch. A proven room's already
                # committed transcript stays readable, including its authoritative suffix.
                db.execute("UPDATE profile_sessions SET reason=? WHERE profile=? AND sid=? AND ready=1",
                           (unavailable, profile, sid))
            return session_json(session_row(db, device, profile, sid))

    def prepare(self, db, action, token, profile, sid, identifier, question):
        device = authorize(db, token)
        catalog = profile_row(db, device, profile)
        tombstone(db, profile, sid)
        admission = db.execute("SELECT * FROM device_context_admissions WHERE id=?", (identifier,)).fetchone()
        if admission:
            if (admission["device"], admission["profile"], admission["sid"], admission["question"], action) != (
                    device["id"], profile, sid, question, "send"):
                raise core.ApiError(409, "操作编号已用于其他目标或内容。")
            session_row(db, device, profile, sid)
            return device, None, None, admission_receipt(admission)
        previous, op = operation(db, device, identifier)
        if previous:
            if (previous["action"], previous["profile"], previous["sid"], op["turn"]["question"]) != (
                    action, profile, sid, question):
                raise core.ApiError(409, "操作编号已用于其他目标或内容。")
            if action == "media-begin":
                op["dispatch"] = False
            return device, None, None, op
        if db.execute("SELECT 1 FROM device_operations WHERE id=?", (identifier,)).fetchone():
            raise core.ApiError(409, "操作编号已使用。")
        if action == "media-begin" and device["id"] != catalog["origin"]:
            raise core.ApiError(403, "仅档案来源设备可发送本机媒体。")
        if db.execute("SELECT 1 FROM device_session_state WHERE profile=? AND sid=? AND unverified=1",
                      (profile, sid)).fetchone():
            raise core.ApiError(409, "无法核实原共享房间的主人权限。")
        upstream = self.route(db, catalog)
        if not upstream:
            raise core.ApiError(409, "此来源尚无可用的已登记上游。")
        return device, upstream, catalog["username"], None

    def preview_target(self, db, token, profile, sid):
        device = authorize(db, token)
        catalog = profile_row(db, device, profile)
        entry = session_row(db, device, profile, sid)
        upstream, username = self.route(db, catalog), catalog["username"]
        if (not upstream or not entry["ready"] or entry["total"] != entry["imported"]
                or not entry["room"] or entry["room"] != self.routes.find_room(db, upstream, username, sid)
                or db.execute("SELECT 1 FROM device_session_state WHERE profile=? AND sid=? AND unverified=1",
                              (profile, sid)).fetchone()):
            raise core.ApiError(409, entry["reason"] or "此会话尚无可核实的上游上下文。")
        return upstream, username, entry["room"], context_selection(db, entry)

    def upstream_preview(self, upstream, username, sid, question, context):
        try:
            base, key, verify = self.routes.target(upstream)
        except core.astrbot.NotDispatched:
            return core.astrbot.unavailable("无法核实已登记的 AstrBot 服务。")
        return core.astrbot.preview_context(base, key, username, sid, question, context, verify)

    def context_preview(self, token, body):
        core.fields(body, ("profile", "sid", "question"))
        profile, sid = text_id(body, "profile"), text_id(body, "sid")
        question = core.string(body, "question", empty=True, max_bytes=core.MAX_QUESTION)
        with core.database(self.path) as db:
            target = self.preview_target(db, token, profile, sid)
        upstream, username, _, context = target
        result = self.upstream_preview(upstream, username, sid, question,
                                       context if context is not None else dict(recent=0, pins=[]))
        # A revoked grant, removed session or edited preference cannot disclose an old preview.
        with core.database(self.path) as db:
            if self.preview_target(db, token, profile, sid) != target:
                raise core.ApiError(409, "上下文已变动，请重新预览。")
        if context is None and result["supported"]:
            return dict(supported=True, canSend=False, revision="", reason="服务支持自选上下文。当前采用服务默认历史。",
                        selected=[])
        if result["canSend"]:
            result["revision"] = preview_revision(upstream, profile, username, sid, question, context, result["revision"])
        return result

    def submit(self, action, token, body):
        core.fields(body, {"profile", "sid", "id", "question"} | (body.keys() & {"revision"}))
        profile, sid = text_id(body, "profile"), text_id(body, "sid")
        identifier = core.request_id(body["id"])
        question = core.string(body, "question", max_bytes=core.MAX_QUESTION)
        context = None
        revision = core.string(body, "revision", max_bytes=256) if "revision" in body else None
        upstream_revision = None
        with core.database(self.path) as db:
            device, upstream, username, op = self.prepare(db, action, token, profile, sid, identifier, question)
            if op:
                return 200, op
            entry = db.execute("SELECT * FROM profile_sessions WHERE profile=? AND sid=?", (profile, sid)).fetchone()
            creating = action == "start" or (action == "media-begin" and entry is None)
            if creating:
                core.request_id(sid)
                if entry:
                    raise core.ApiError(409, "会话编号已存在。")
            else:
                entry = session_row(db, device, profile, sid)
                if (not entry["ready"] or entry["total"] != entry["imported"] or not entry["room"]
                        or entry["room"] != self.routes.find_room(db, upstream, username, sid)):
                    raise core.ApiError(409, entry["reason"] or "历史尚未同步完整。")
                context = context_selection(db, entry)
        if context is not None and action == "media-begin":
            raise core.ApiError(409, "自定义上下文目前仅支持文本。")
        if (context is None) != (revision is None):
            raise core.ApiError(409, "上下文已变动，请重新预览。")
        exists, failure = self.routes.check_origin(upstream, username, sid)
        if context is not None and not failure and (exists or entry["fresh"]):
            preview = self.upstream_preview(upstream, username, sid, question, context)
            if preview["canSend"]:
                upstream_revision = preview["revision"]
            if not upstream_revision or revision != preview_revision(
                    upstream, profile, username, sid, question, context, upstream_revision):
                # Another worker might already have accepted this id while the preview ran.
                with core.database(self.path) as db:
                    _, _, _, op = self.prepare(db, action, token, profile, sid, identifier, question)
                    if op:
                        return 200, op
                reason = preview["reason"] if not preview["canSend"] else ""
                raise core.ApiError(409, reason or "上下文已变动，请重新预览。")
        with core.database(self.path, write=True) as db:
            device, current, user, op = self.prepare(db, action, token, profile, sid, identifier, question)
            if op:
                return 200, op
            if current != upstream or user != username:
                raise core.ApiError(409, "会话来源已变动。")
            if failure:
                raise core.ApiError(409, failure)
            room = self.routes.find_room(db, upstream, username, sid)
            if creating:
                if exists or room or db.execute("SELECT 1 FROM profile_sessions WHERE profile=? AND sid=?",
                                                (profile, sid)).fetchone():
                    raise core.ApiError(409, "会话编号已存在。")
                room = self.routes.ensure_room(db, upstream, username, sid)
                db.execute("""INSERT INTO profile_sessions(profile,sid,title,activity,total,room,ready,fresh)
                              VALUES(?,?,?,?,0,?,1,1)""", (profile, sid, question[:80], int(time.time()*1000), room))
                db.execute("INSERT INTO device_session_state(profile,sid,origin) VALUES(?,?,?)", (profile, sid, device["id"]))
            else:
                entry = session_row(db, device, profile, sid)
                if not (entry["ready"] and entry["total"] == entry["imported"] and room and entry["room"] == room):
                    raise core.ApiError(409, entry["reason"] or "历史尚未同步完整。")
                if not exists and not entry["fresh"]:
                    raise core.ApiError(409, "AstrBot 未找到属于该用户的原会话。")
                if context_selection(db, entry) != context:
                    raise core.ApiError(409, "上下文设置已变动，请重新预览。")
            if (core.find_turn(db, room, identifier) or
                    db.execute("SELECT 1 FROM profile_imports WHERE profile=? AND sid=? AND id=?",
                               (profile, sid, identifier)).fetchone()):
                raise core.ApiError(409, "操作编号已用于原有历史。")
            if context is None:
                result = self.service.enqueue(db, room, identifier, question)
                db.execute("INSERT INTO device_operations VALUES(?,?,?,?,?,?)",
                           (identifier, device["id"], action, profile, sid, room))
            else:
                self.service.require_idle(db, room)
                db.execute("INSERT INTO device_context_admissions VALUES(?,?,?,?,?,?,'pending')",
                           (identifier, device["id"], profile, sid, room, question))
            if exists:
                db.execute("UPDATE profile_sessions SET fresh=0,reason='' WHERE profile=? AND sid=?", (profile, sid))
        if context is not None:
            try:
                self.service.workers.submit(self.service.generate, room, identifier, username, sid, question,
                                            context=context, revision=upstream_revision)
            except RuntimeError:
                with core.database(self.path, write=True) as db:
                    db.execute("UPDATE device_context_admissions SET state='rejected' WHERE id=?", (identifier,))
                raise core.ApiError(409, CONTEXT_REJECTED, code="context_not_dispatched")
            return 202, dict(contextState="pending", profile=profile, sid=sid, id=identifier, question=question)
        op = dict(profile=profile, sid=sid, turn=result)
        if action == "media-begin":
            return 202, dict(op, dispatch=True)
        status, op["turn"] = self.service.dispatch_turn(room, result, username, sid)
        return status, op

    @staticmethod
    def resolve_turn(db, device, body):
        """Mark one stuck turn as resolved so its room can accept new messages.

        Only the owner device may resolve. Media reservations stay behind the CLI
        because only the source device knows whether its upload truly stopped.
        """
        core.fields(body, ("profile", "sid", "id"))
        identifier = core.request_id(body["id"])
        profile, sid = text_id(body, "profile"), text_id(body, "sid")
        row = profile_row(db, device, profile)
        if not device["owner"]:
            raise core.ApiError(403, "仅档案主人设备可确认轮次结果。")
        entry = session_row(db, device, profile, sid)
        room = entry["room"] if "room" in entry.keys() else None
        if not room:
            raise core.ApiError(409, entry["reason"] or "此会话尚未同步完整。")
        turn = db.execute("SELECT status,needs_review FROM turns WHERE room=? AND id=?",
                          (room, identifier)).fetchone()
        if not turn:
            raise core.ApiError(404, "找不到此会话中的该轮记录。")
        media = db.execute("""SELECT 1 FROM device_operations op WHERE op.id=? AND op.room=?
                              AND op.action='media-begin'""", (identifier, room)).fetchone()
        if media:
            raise core.ApiError(409, core.MEDIA_RESOLVE_NOTICE)
        if not turn["needs_review"] and turn["status"] != "running":
            return {"resolved": False}
        db.execute("UPDATE turns SET status='unknown',needs_review=0 WHERE room=? AND id=?",
                   (room, identifier))
        core.profile_activity(db, room)
        db.execute("UPDATE profiles SET revision=revision+1 WHERE id=?", (profile,))
        return {"resolved": True}

    @staticmethod
    def media_end(db, device, body):
        core.fields(body, ("profile", "sid", "id", "answer", "status"))
        identifier = core.request_id(body["id"])
        profile, sid = text_id(body, "profile"), text_id(body, "sid")
        answer = core.string(body, "answer", empty=True, max_bytes=core.MAX_REPLY)
        status = body["status"]
        if status not in ("complete", "unknown"):
            raise core.ApiError(400, "媒体结果状态无效。")
        row, op = operation(db, device, identifier)
        if not row or "action" not in row.keys() or (row["action"], row["profile"], row["sid"]) != ("media-begin", profile, sid):
            raise core.ApiError(404, "找不到此设备的媒体操作。")
        if op["turn"]["status"] == "running":
            db.execute("UPDATE turns SET answer=?,status=?,needs_review=? WHERE room=? AND id=?",
                       (answer, status, status=="unknown", row["room"], identifier))
            if status == "complete":
                db.execute("UPDATE profile_sessions SET fresh=0 WHERE room=?", (row["room"],))
            core.profile_activity(db, row["room"])
            op["turn"] = core.find_turn(db, row["room"], identifier)
        elif (op["turn"]["status"], op["turn"]["answer"]) != (status, answer):
            raise core.ApiError(409, "此媒体操作已有不同的最终结果。")
        return op
