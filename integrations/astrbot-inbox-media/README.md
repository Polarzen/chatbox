# Chat Box 收件通道表情包/语音扩展（AstrBot 4.29.4）

## 背景

基础收件补丁（`patches/astrbot-v4.29.4-chatbox-inbox.patch`）解决了「插件已发送但 Chat Box 收不到主动消息」的问题，但它只回传**纯文本**：图片、语音在收件响应里只剩「〔图片〕〔语音〕」占位符，这是 AstrBot WebUI 能看到表情包而 Chat Box（PC/安卓）看不到的直接原因之一。

另一个前置条件：**本机 AstrBot 实例当前尚未安装任何 chatbox 补丁**（`webchat_adapter.py` 无 `chatbox_delivery` 标记，无 `/api/v1/chatbox/inbox` 路由，数据目录无 `chatbox-inbox-grants.json`）。要让 Chat Box 收到主动消息（无论文本还是图片），必须先按 `ASTRBOT_INBOX_4.29.4.md` 安装基础补丁并授权。

## 本扩展做什么

`webchat_inbox_media.py` 是对基础补丁生成的 `astrbot/core/db/webchat_inbox.py` 的**就地升级**：

- 纯文本行为与基础补丁完全一致（截断、占位、授权、分页、索引全部不变）。
- `image` / `record` 组件额外输出结构化句柄：

  ```json
  {"id": 465, "text": "你好〔图片〕", "attachments": [{"type": "image", "id": "a28add85-…"}]}
  ```

- `id` 是 AstrBot `attachments` 表的 `attachment_id`（或旧版文件名），客户端用**自己的密钥**经既有 `GET /api/v1/file?attachment_id=…`（`file` 权限）取回字节。服务端既有权限校验（chatbox-inbox 授权 + file scope）全部保留。
- 每条消息最多 16 个附件句柄；绝不外泄文件系统路径或组件原始数据。

## 安装（在已打基础补丁的 AstrBot 4.29.4 源码目录）

1. 停止 AstrBot 实例。
2. 备份并替换一个文件：

   ```powershell
   Copy-Item astrbot\core\db\webchat_inbox.py astrbot\core\db\webchat_inbox.py.bak
   Copy-Item <交付目录>\integrations\astrbot-inbox-media\webchat_inbox_media.py astrbot\core\db\webchat_inbox.py -Force
   ```

3. 启动 AstrBot。无需改数据库或授权文件；openapi 端点 `/api/v1/chatbox/inbox` 的响应从本轮起自然多出 `attachments` 字段。

## 客户端兼容性

- 未升级的客户端忽略未知字段，行为不变。
- 已升级的客户端把 `attachments` 交给既有的回复附件管线（`attachment_saved` 同款下载/缓存/重试路径），在收到的主动消息里直接显示表情包与播放语音。
- 共享服务（`shared_service/device_inbox.py`）沿用 `text` 字段入库；附件句柄透传属后续增强，不影响现有同步。

## 验证

1. 在已授权的 Chat Box 会话让插件发送一条带图片的回复。
2. `curl -H "Authorization: Bearer <key>" "https://<astrbot>/api/v1/chatbox/inbox?username=<user>&session_id=<sid>&after=0"` 应出现 `"attachments": [{"type":"image","id":"…"}]`。
3. 用同一 key 请求 `/api/v1/file?attachment_id=<id>` 应返回图片字节（需 key 带 `file` 权限）。
4. Chat Box 重开原会话应看到真实表情包而非「〔图片〕」。

## 模块自测

在任意目录运行（无需 AstrBot 环境）：

```powershell
py -3 test_media_compat.py -v
```

5 项测试复用基础补丁的原有断言，并额外验证附件句柄的暴露与过滤。
