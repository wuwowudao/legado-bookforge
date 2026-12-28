<h1 align="center">
  <img src="docs/banner.svg" width="100%" alt="书源工坊 · Legado Bookforge">
</h1>

<p align="center">从公开书目页生成<b>阅读（Legado）3.0</b> 书源，或导入 JSON，批量检验并导出通过项。</p>

<p align="center">
  <a href="https://github.com/wuwowudao/legado-bookforge/releases/tag/v0.5.9">正式版 v0.5.9</a> ·
  <a href="https://github.com/wuwowudao/legado-bookforge/releases/download/v0.5.9/legado-bookforge-0.5.9.apk"><b>安卓 APK</b></a> ·
  <a href="https://github.com/wuwowudao/legado-bookforge/releases/download/v0.5.9/legado-bookforge-0.5.9.zip"><b>电脑 ZIP</b></a>
</p>

<p align="center">
  <img src="docs/make.png" width="100%" alt="书源工坊 0.6.0 预览。电脑上左侧输入网址，右侧查看结果。手机上用底部导航切换任务。">
  <br>
  <sub><a href="https://github.com/wuwowudao/legado-bookforge/pull/25">0.6.1 预览版</a> · 新增公网 DNS 复查、脚本引擎自动切换和继续直检。上方下载仍为正式版。</sub>
</p>

## 安装与启动

- **安卓手机**　使用 Android 8.0 及以上的 64 位设备。下载并安装 APK 后直接打开。[安装与升级说明](docs/Android.md)
- **Windows**　安装 [Python 3.12](https://www.python.org/downloads/)，解压 ZIP，双击 `start.cmd`。
- **macOS / Linux**　安装 Python 3.10 或更高版本，解压 ZIP，在项目目录打开终端，运行 `python3 start.py`。

电脑首次启动会联网安装依赖。保持终端开启，在浏览器打开 <http://127.0.0.1:3000>。用完按 `Ctrl+C` 停止服务。

## 已有书源，想检查哪些还能用

1. 打开 **书源检验**，选择 JSON 文件或点 **粘贴 JSON**。第一次可以复制[示例书源](example.json)的内容。
2. 点 **工坊直检**，工坊会按勾选的项目联网检查，无需打开阅读。直检会替换当前筛选范围内所有页的旧结果。
3. 点 **导出书源**。打开阅读，进入 **书源管理 → 本地导入**，选择刚导出的 JSON。

**0.6.1 预览版**可点 **仅复测异常** 重查出错项，再点 **继续直检** 跑完待检项。大量网站解析异常时，可按需开启 [公网 DNS 复查](docs/Android.md)。

## 只有网址，想制作新书源

1. 打开 **制作书源**，每行填一个公开书目页网址，或点 **填入示例**。
2. 点 **开始制作**。看到 **已制作** 后，点 **加入检验**。
3. 在检验页点 **工坊直检**。通过后再导出书源。制作页直接导出的是待检草稿。

## 怎么看结果

| 看到的状态 | 下一步 |
| --- | --- |
| 已通过、已修复 | 可在检验页导出。想导出全部通过项，先清除筛选。 |
| 未通过 | 点开书源查看失败步骤。网页结构变了，可尝试 **修复并复检**。 |
| 超时待复测 | 稍后点 **仅复测异常**，保留已通过的结果。 |
| 未完成 | 工坊没能检查完，书源在阅读里仍可能可用。[查看原因和处理方法](docs/兼容性与客户端复检.md) |

- **仅预检规则** 不访问网站。要验证书源能否打开，请点 **工坊直检**。
- **导出报告** 用来查看失败原因。导入阅读请用 **导出书源** 生成的文件。

**安卓打开后白屏或闪退怎么办？** 在手机桌面长按工坊图标，选择 **原生直检**，导入 JSON 后点 **开始直检**。如需完整界面，更新系统 WebView 后点 **重新加载**。

> 只检验可信且有权访问的书源。检验通过只代表本次抽查成功。请勿公开上传个人书源库、密码、Cookie 或令牌。电脑端服务没有登录保护，请勿开放到公网。

[进阶指南](docs/进阶使用.md) · [检验标准](docs/阅读校验标准.md) · [更新记录](CHANGELOG.md) · [反馈问题](https://github.com/wuwowudao/legado-bookforge/issues/new/choose) · [参与贡献](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [MIT 许可](LICENSE)
