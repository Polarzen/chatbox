# Chat Box 手机连接（ngrok）配置引导

> 适用版本：Windows 0.1.27 / Android 0.1.23+。本文由排查生成，对应仓库 `shared_service/device_tunnel.py` 的实际校验逻辑。

## 这一步在做什么

手机要连上电脑，需要一个手机能访问的 HTTPS 地址。Chat Box 的做法：
电脑上运行一个**只监听本机 (127.0.0.1)** 的受限网关（默认端口 18766），ngrok 负责把这个本机端口安全地暴露成一个 HTTPS 公网地址。手机全程只和这个 HTTPS 地址通信。

```
手机 ──HTTPS──> ngrok 云端 ──隧道──> 电脑 ngrok.exe ──HTTP──> 127.0.0.1:18766（受限网关）
```

## 准备一次，五分钟

1. **注册 ngrok 账号（免费）**：打开 https://dashboard.ngrok.com/ 注册。免费账号自带 1 个随机域名，够用。
2. **下载 ngrok**：https://ngrok.com/download/windows ，下载 zip 后解压出 `ngrok.exe`，放到一个好找的目录，例如 `C:\tools\ngrok\ngrok.exe`。
3. **拿 Authtoken**：登录后打开 https://dashboard.ngrok.com/get-started/your-authtoken ，复制那串 token。

## 在 Chat Box 配对向导里填什么

打开 Windows Chatbox →「连接设置 → 连接我的手机 · 设备共享设置」，验证 AstrBot 后，在「选手机连接方式」选择 **跨网络 · ngrok**：

| 向导字段 | 填什么 | 说明 |
| --- | --- | --- |
| 已有 ngrok HTTPS 域名（可选） | 留空，或填固定域名如 `https://xxx.ngrok-free.app` | 免费账号留空即可，程序会用账号分配的随机域名。**每次重启隧道域名可能变化**，变了之后手机要在「设备设置 → 更新连接地址」填新地址 |
| ngrok.exe 完整路径（可选） | `C:\tools\ngrok\ngrok.exe` | 若 ngrok 不在 PATH 里，必须填完整路径；找不到时会提示 ngrok_missing |
| ngrok authtoken（已授权可留空） | 粘贴 token，或粘贴整条 `ngrok config add-authtoken TOKEN` 命令 | 程序识别两种形式；已在 ngrok.yml 授权过可留空 |

再展开「部署配置与 ngrok 授权」：网关端口默认 18766，一般不用改。

点「开启共享并生成配对码」→ 手机「连接我的电脑」扫码即可。

## 常见报错对照表

| 向导提示 | 含义 | 怎么解决 |
| --- | --- | --- |
| 找不到 ngrok.exe（ngrok_missing） | 路径不对或没安装 | 确认解压出的 `ngrok.exe` 完整路径（含扩展名）填入「ngrok.exe 完整路径」 |
| ngrok 授权失败（ngrok_auth_required） | token 缺失/错误 | 从 dashboard 复制 Authtoken 填入 token 框；注意别带多余引号 |
| 无法读取 ngrok 的本机接口（ngrok_api_unavailable） | 复用已有隧道时读不到 127.0.0.1:4040 | 若你自己另开了 ngrok，让它保留默认管理端口 4040；否则清空让 Chat Box 自己启动 |
| 目标不匹配（ngrok_target_mismatch） | 已有隧道不是指向 18766 网关 | 在已有 ngrok 配置里把隧道指向 `http://127.0.0.1:18766`，或停掉已有隧道让 Chat Box 接管 |
| 请求检查开启（ngrok_inspection_enabled） | 已有隧道开了 Web 检查 | 已有隧道必须 `--inspect=false`，或在 ngrok.yml 的该隧道下设 `inspection: false` |
| ngrok_start_timeout | 18 秒内没起来 | 检查网络能否访问 ngrok 云端；公司代理环境需要 ngrok 走代理 |

## 免费账号的三个注意点

1. **域名每次会变**：免费随机域名在隧道重建后可能不同。建议绑定免费静态域名（dashboard 里 Domains → 绑定 1 个），从此填一次「已有 ngrok HTTPS 域名」就不用再改。
2. **浏览器警告页**：ngrok 免费版对浏览器访问会插一个警告页。Chat Box 的所有请求都带 `ngrok-skip-browser-warning` 头，不受影响；但你自己在手机浏览器打开该地址会看到警告页，属正常。
3. **别把 HTTPS 地址给别人**：拿到地址+配对码的人就能看到共享范围。配对码 10 分钟有效。

## 局域网替代方案（不用 ngrok）

同一 Wi-Fi 下可以在电脑用 Caddy/反向代理把 `https://你选的域名` 指到 `127.0.0.1:18766`，向导里选「局域网或已有可信 HTTPS 域名」填手机可解析的 HTTPS 地址。详见仓库 `docs/DEVICE_SYNC_GUIDE.md`。
