# Android 0.1.27 签名发布触发点

该目录存在时，推送到 `release/android-0.1.27` 分支会运行
`.github/workflows/publish-android-0.1.27.yml`，用仓库 Secrets 中的发布密钥签名
APK 并附加到 v0.1.27 发布。

## 需要的仓库 Secrets

| 名称 | 内容 |
| --- | --- |
| `CHATBOX_KEYSTORE_BASE64` | 发布 keystore 的 base64 |
| `CHATBOX_KEYSTORE_PASSWORD` | keystore 口令 |
| `CHATBOX_KEY_ALIAS` | 密钥别名 |
| `CHATBOX_KEY_PASSWORD` | 密钥口令 |

签名后工作流会核验证书 SHA-256 为
`924a2db4901fc9e0fc044bd768f274f99d4fe9a994ee177624a68aaedf0f64d0`，
并确认 versionCode 27 / versionName 0.1.27。
