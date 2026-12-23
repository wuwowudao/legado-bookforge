# 项目结构

书源工坊由一套 Python 规则引擎、一个本地 Flask 网页界面和一个安卓封装组成。桌面端与安卓端共用同一套 Python 规则引擎。

## 目录

```text
legado-bookforge/
├── app.py                  # Flask 接口与本地网页服务
├── engine.py               # 从公开书目页推断书源规则、自动分类
├── expressions.py          # CSS / XPath / JSONPath / 正则 / 模板表达式解析与求值
├── verification.py         # 预检与联网检验主流程、自动修复、分页与 WebView 调用
├── fetch.py                # 受限 HTTP 读取、地址校验、WebView 桥
├── requests_legacy.py      # 解析 Legado 请求选项（方法、编码、表单、WebView 等）
├── rule_context.py         # 脚本宿主回环、变量作用域、java.* 子集
├── js_worker.py            # QuickJS 隔离进程与运行时
├── media.py                # 媒体规则识别
├── categories.py           # 分类标签索引
├── reference.json          # 2,394 条参考分类记录
├── batch.py                # GitHub Actions 批处理任务
├── static/                 # 网页界面（HTML / CSS / JS）
├── android/                # 安卓 APK（Java + Chaquopy，复用同一套 Python 引擎）
├── docs/                   # 使用说明、校验标准、分类规则、实测记录、架构
├── inputs/                 # Actions 批处理输入说明
├── .github/                # Actions 工作流、issue / PR 模板、Dependabot
├── test_*.py               # 回归测试
└── example.json / example-compat.json
```

## 检验流程

1. **入口**：按勾选项从搜索或发现入口取第一个可访问页面；缺少入口时按规则跳过或报错。
2. **详情 → 目录 → 正文**：逐级提取书名、首章标题与正文。
3. **规则求值**：静态选择器交给 `expressions.py`；脚本类规则在 `rule_context.py` 的宿主回环中执行。
4. **分页与 WebView**：`nextTocUrl` / `nextContentUrl` 最多续取 4 页；带 `webView` 选项的页面只在安卓端真实渲染，桌面端明确提示。
5. **自动修复**：仅在替换后的规则于本次抓取页面上完整复检通过时才写入结果。
6. **结果**：通过 / 未通过 / 不支持三类；导出前只保留经过复检的记录。

## 安全模型

- HTTP 读取只访问公开地址，校验本机与内网 IP，限制重定向、响应大小、请求数与超时。
- 脚本运行在独立进程中，无法访问文件系统或任意 Java 类；对外调用只能走受限宿主接口。
- 服务没有用户认证，默认只监听本机。

## 测试

- Python：`python3 -m unittest discover -v`（当前 80 个测试）。
- 网页：`node --check static/main.js` 与 `.devcontainer/smoke.py`。
- 安卓：CI 在 Android 15 模拟器运行仪器测试（`MobileTest`）。
