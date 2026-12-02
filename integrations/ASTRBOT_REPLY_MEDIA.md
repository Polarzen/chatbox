# 让 Chat Box 收到回复里的图片与语音

## 问题

AstrBot 4.29.4 的 OpenAPI 聊天流（`POST /api/v1/chat`，SSE）只把图片发成
`{"type":"image","data":"[IMAGE]文件名"}` 提示，同时把附件静默登记进数据库，
**但从不告诉客户端附件编号**。

Chat Box 是靠附件编号取图的：它监听 `attachment_saved` 事件，拿到 `id` 后用
`GET /api/v1/file?attachment_id=...` 下载字节并缓存。收不到这个事件时，客户端
只能把这条消息显示成「〔图片〕」文字——这就是在 WebUI 里能看到表情包、在
Chat Box 里却看不到的原因。

## 修复

`apply_chatbox_media.py` 在附件登记之后补一条事件：

```python
if part and part.get("attachment_id"):
    await send_json({
        "type": "attachment_saved",
        "data": {"id": part["attachment_id"], "type": msg_type},
        "session_id": session_id,
    })
```

顺序在 `[IMAGE]` 提示之后，保持客户端待处理媒体的计数一致。客户端无需改动。

## 使用

先停止 AstrBot 实例，然后：

```powershell
# 只看会不会匹配，不写文件
py -3 apply_chatbox_media.py "<AstrBot 源码目录>" --dry-run

# 应用（自动备份为 open_api_service.py.chatbox-media.bak）
py -3 apply_chatbox_media.py "<AstrBot 源码目录>"

# 还原
py -3 apply_chatbox_media.py "<AstrBot 源码目录>" --revert
```

`<AstrBot 源码目录>` 是包含 `astrbot/` 的那一层，例如 Launcher 实例的
`...\.astrbot_launcher\instances\<实例ID>\core`。改完重启实例生效。

脚本幂等：已打过会提示跳过；版本不符时不会猜，直接报错退出。

## 注意

- 只有**新产生**的回复会带附件编号。历史里已经显示为「〔图片〕」的消息不会补全。
- 客户端所用的 API Key 需要 `file` 权限，否则下载返回 403，仍只显示占位。
- Launcher 升级或重建实例时可能覆盖 `core`，升级后请重新执行一次（或核对 `--dry-run` 的输出）。
- 这条与 `ASTRBOT_INBOX_4.29.4.md`（主动消息收件）是两件不同的事：此处修复的是**正常回复**里的媒体投递。
