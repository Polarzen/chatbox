# Chat Box 0.1.27 — 会话解锁与连接引导

Windows 版修复了两端共享会话在等待回复时被整体锁死的问题，并补充了手机连接的配置引导。

## 会话不再被上一轮锁死

- 上一轮的 AstrBot 结果无法确认时，该会话原先会拒绝两端后续的所有发送，只能由电脑上的命令行手动解除。
- 本版在设备协议中新增主人设备的解锁操作。电脑端在遇到这种状态时，会先确认并解除该轮占用，再用原来的发送编号重试一次；仍然失败才提示用户核对上游。
- 带有原设备媒体预留的轮次不在此范围，仍需按原流程由主人核实来源设备已停止发送。

## 手机连接配置引导

新增 [docs/NGROK_SETUP_GUIDE.zh-CN.md](https://github.com/Polarzen/chatbox/blob/v0.1.27/docs/NGROK_SETUP_GUIDE.zh-CN.md)：说明跨网络配对所需的 ngrok 账号、authtoken 与路径填写方式，并对照程序实际校验逻辑列出常见报错的成因和处理办法。配对向导的字段含义没有改动。

## AstrBot 主动收件支持图片与语音

新增独立的 `integrations/astrbot-inbox-media` 扩展，作为既有主动收件补丁的就地升级。收件响应除文本外会给出图片和语音的附件句柄，客户端可凭自己的密钥通过 `/api/v1/file` 取回原始内容；文本截断、分页、授权和索引行为与基础补丁一致。

该扩展需配合 `integrations/ASTRBOT_INBOX_4.29.4.md` 中说明的基础补丁与授权使用，属于 AstrBot 侧改动，不随本次 Windows 安装包分发。

## 本次下载

- `Chatbox-0.1.27.msi`：Windows 安装包。
- `Chatbox-Uninstall-0.1.27.zip`：独立完整卸载工具与使用说明。
- `Chatbox-Install-Guide.zh-CN.md`：安装与卸载说明。
- `SHA256SUMS.txt`：上述下载文件的 SHA-256 校验值。

**本次仅发布 Windows 0.1.27，没有新的 Android APK。** 会话解锁的重试逻辑也包含在安卓客户端中，但需要与本次签名一致的构建才能随包发布；安卓仍使用 [v0.1.23 的 Chatbox-0.1.23.apk](https://github.com/Polarzen/chatbox/releases/download/v0.1.23/Chatbox-0.1.23.apk)。电脑端共享服务已随本版更新，安卓端在更新前遇到结果未知的轮次时，仍会按原提示保留待发内容。

发布流水线要求 Windows 构建、启动与升级验证、隔离安装及完整卸载检查，以及 Android 回归构建全部成功后才创建本 Release。
