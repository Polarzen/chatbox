# Chat Box

Chat Box 是一个连接 [AstrBot](https://docs.astrbot.app/dev/openapi.html) 的 **Windows 与 Android 个人聊天客户端**。它把 AstrBot 从一个只能在本机网页里对话的服务，变成两台设备上都能随时接着聊、而且互相记得对方说过什么的助手。

## 项目目的

- **让 AstrBot 用起来像聊天软件**：桌面有独立窗口、托盘、快捷键和通知，手机上有原生应用，不必每次都开浏览器打开 WebUI。
- **让两端共享同一段对话**：电脑和手机配对一次即可互通历史与后续问答，在哪儿打开都能继续。
- **不牺牲隐私与掌控**：AstrBot 仍运行在自己的电脑上，密钥保存在本机加密存储里，跨网访问只暴露一个受限入口。

## 功能

### 聊天

- 文字、图片、语音收发，支持粘贴截图、拖入文件与录音。
- 流式回复逐段显示；上翻阅读时视图不跳动，可一键回到最新。
- 每个服务档案独立保存会话、草稿和附件；同一档案下可切换多个命名密钥。
- 会话重命名、删除、跨会话搜索（标题、提问、回复），结果可跳转到对应轮次并高亮。
- 回复中的图片与语音会缓存到本机，可离线回看。

### 双端同步

- 电脑端验证 AstrBot 后生成配对码，手机扫码即加入，无需 QQ 或第三方账号。
- 已配对的两端共享会话列表与问答记录，任一端发起、另一端续聊。
- 主题色、深色模式、聊天背景会同步到两台设备。
- 手机通过个人共享服务访问，不直接暴露 AstrBot 管理接口。

### 连接方式

- **本机直连**：适用于只在一台电脑上使用。
- **局域网 / 自建 HTTPS 域名**：同一 Wi-Fi 下反向代理转发即可。
- **ngrok 隧道**：无需公网 IP 与证书，配置步骤见[手机连接配置引导](docs/NGROK_SETUP_GUIDE.zh-CN.md)。

### 桌面端

- 全局快捷键唤起/收起窗口，托盘菜单可显示或退出。
- 窗口置顶、浅色/深色、不透明度调节。
- 后台回复完成时可选系统通知，点击通知跳到对应轮次。
- 单独提供完整卸载入口，可连同本机数据一并清理。

### 移动端

- Android 8.0 及以上；应用私有空间保存历史、草稿与附件，密钥由系统密钥库保护。
- 可从系统分享菜单把图片发到聊天。
- 可连接标准 BLE 心率手环，发送消息时附带最近读数。

## 运行条件

- 一台运行 AstrBot 的电脑（本机或可访问的服务器）。
- 开启双端同步时，电脑需有 Python 3.10 或更高版本；可复用 AstrBot Launcher 的环境。
- 通过 ngrok 连接时需要一个 ngrok 账号。

## 文档

- [安装、首次连接与恢复](docs/DEVICE_SYNC_GUIDE.md)
- [中文安装指南](docs/Chatbox-Install-Guide.zh-CN.md)
- [手机连接配置引导（ngrok）](docs/NGROK_SETUP_GUIDE.zh-CN.md)
- [完整卸载说明](docs/WINDOWS_FULL_UNINSTALL.md)
- [Windows 与 Android 功能对照](docs/ANDROID_PC_PARITY.md)

## 构建

需要 JDK 17、Android SDK Platform 35 及对应 Build Tools，在仓库根目录执行：

```powershell
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug
```

Android 调试安装包生成在 `app/build/outputs/apk/debug/app-debug.apk`。桌面端使用 `-p desktop` 构建。
