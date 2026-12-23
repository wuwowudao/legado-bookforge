# 参与贡献

感谢你愿意改进书源工坊。提交前请先读完本文件，它们能让改动更快被理解和合并。

## 开始之前

- 提交问题或建议前，先看 [README](README.md) 和 [阅读校验标准](docs/阅读校验标准.md)，确认不是已知限制。
- 不要在 issue、PR、测试数据或提交里放入 Cookie、令牌、密码、账号、私有网址或完整个人书源库。
- 只提交你有权访问和检验的公开页面规则。

## 本地开发

```sh
python3 start.py --setup
.venv/bin/python -m unittest discover -v
node --check static/main.js
```

启动服务：

```sh
.venv/bin/python app.py
```

安卓端需要 JDK 17、Python 3.13、Android SDK 35 与 Build Tools 35.0.0，详见 [安卓说明](docs/Android.md)。

## 改动约定

- 遵循 `.editorconfig`：UTF-8、LF、4 空格缩进（Python）。
- 修 bug 时先补一个能复现问题的测试；改行为时同步更新 `CHANGELOG.md` 的相关条目。
- 文档入口在 `README.md` 与 `docs/`；详细规则放在 `docs/`，不要往根目录继续堆放说明文档。
- 保持修改聚焦：不要顺手重构无关代码或改动无关格式。
- 涉及校验逻辑的改动，请说明会减少哪类误判，并在说明里给出最小复现步骤。

## 提交 Pull Request

1. 从 `main` 建分支，标题说明问题与改动（例如「修复发现入口误判为详情页」）。
2. 填写 PR 模板，勾选已做的验证与隐私检查。
3. 推送后等待 `Bookforge checks` 通过；涉及安卓端的改动还会运行 `安卓构建与检验`。

## 安全与隐私

- 工具默认只监听本机，没有账号系统；请不要把它直接暴露到公网。
- 书源脚本通过宿主回环执行，只允许访问公开地址并限制请求次数、大小与耗时；不要放宽这些限制来换取通过率。
- 发现安全问题请看 [SECURITY.md](SECURITY.md)，不要在公开 issue 里贴敏感信息。
