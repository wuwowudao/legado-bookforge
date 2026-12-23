# 书源工坊 · Legado Bookforge

把公开书目页批量转换成**阅读（Legado）3.0** 书源，按内容自动分类。已有书源可以直接导入检验。遇到失效的 HTML 选择器，工具会尝试修复，复检通过后才写入结果。

**[安卓 APK 下载](https://github.com/wuwowudao/legado-bookforge/releases/download/v0.2.0/legado-bookforge-0.2.0.apk)** · [安卓使用说明](docs/Android.md) · **[下载最新版本](https://github.com/wuwowudao/legado-bookforge/releases/latest)** · [打开已有 Codespace](https://github.com/codespaces) · [运行批处理](https://github.com/wuwowudao/legado-bookforge/actions/workflows/bookforge.yml) · [反馈问题](https://github.com/wuwowudao/legado-bookforge/issues/new/choose)

![书源工坊制作界面。左侧可导入网站列表，右侧可按分组查看结果、送检和导出。](docs/make.png)

## 如何开始

| 使用方式 | 适合的场景 | 入口 |
| --- | --- | --- |
| 安卓应用 | 在手机上独立制作、检验和导出，无需服务器 | [下载 APK](https://github.com/wuwowudao/legado-bookforge/releases/latest) · [安卓使用说明](docs/Android.md) |
| 本地运行 | 在自己的电脑上处理文件，使用完整网页 | [下载项目包](https://github.com/wuwowudao/legado-bookforge/releases/latest) · [启动说明](#本地运行) |
| GitHub Codespaces | 在浏览器里制作、修改、检验和导出书源 | [创建环境](https://codespaces.new/wuwowudao/legado-bookforge?ref=main) · [已有环境](https://github.com/codespaces) |
| GitHub Actions | 按批次运行，完成后下载 JSON 和报告 | [选择任务](https://github.com/wuwowudao/legado-bookforge/actions/workflows/bookforge.yml) · [输入格式](inputs/README.md) |

**第一次试用**　打开应用或网页，点击「填入示例」和「开始制作」，再点「加入检验」。示例使用古诗文网的发现入口，请选择「仅检验发现」，再点「开始检验」。通过后可以导出 JSON，在阅读的书源管理中本地导入。

**已有 JSON**　直接打开「书源检验」，选择文件或粘贴 JSON。点击「仅预检规则」可先查看哪些规则能执行。预检不访问目标网站，只有联网检验通过或修复后复检成功的书源才会进入通过列表。

> [!IMPORTANT]
> 服务没有账号登录功能。请让本地服务仅监听本机，在 Codespaces 中将 3000 端口保持为 **Private**。请勿将含 Cookie、密码或令牌的文件上传到仓库、任务表单或问题区。

## 本地运行

下载最新版本中的 `legado-bookforge-版本号.zip`，完整解压。建议安装 [Python 3.12](https://www.python.org/downloads/)。

- **Windows**　双击解压目录中的 `start.cmd`，或在该目录运行 `py -3 start.py`。
- **macOS / Linux**　在解压目录打开终端，运行 `python3 start.py`。

首次运行会创建 `.venv` 并联网安装依赖。启动后访问 [http://127.0.0.1:3000](http://127.0.0.1:3000)，保持终端开启，按 Ctrl+C 停止。如果 3000 端口已占用，可运行 `python3 start.py --port 8080`，按提示打开新地址。依赖安装中断时，可先执行 `python3 start.py --setup` 再启动。Windows 请将 `python3` 替换为 `py -3`。

<details>
<summary>手动安装与离线测试</summary>

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -v
.venv/bin/python app.py
```

Windows 将第一行的 `python3` 换成 `py -3`，其余命令中的 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。

</details>

## 在 GitHub 直接批处理

[打开书源工坊任务](https://github.com/wuwowudao/legado-bookforge/actions/workflows/bookforge.yml) · [上传自己的输入文件](https://github.com/wuwowudao/legado-bookforge/upload/main/inputs)

这个入口只需要 GitHub Actions，无需创建 Codespace。点击 **Run workflow**，选择 `main`。第一次可保持默认值，试用「仅预检规则」。要测试完整流程，选择「制作书源」并将网址留空，系统会使用古诗文网示例。

| 任务 | 输入 | 下载包中的主要文件 |
| --- | --- | --- |
| 制作书源 | 空格分隔的网址，或 `inputs` 中的 TXT 文件名 | `drafts.json` 已分类的待检草稿 |
| 仅预检规则 | 书源 JSON 文件名，或制作任务 ID | `pending.json` 可进入联网检验的记录 |
| 联网检验 | 书源 JSON 文件名、制作或预检任务 ID | `passed.json` 通过项和 `failed.json` 失败项 |
| 修复并复检 | 书源 JSON 文件名或联网检验任务 ID | `passed.json` 通过及修复成功项和 `failed.json` 仍失败项 |

在运行详情的 **Summary** 查看数量和任务 ID。在 **Artifacts** 下载 `bookforge-result`，其中 `report.json` 记录每条的检查过程，`summary.json` 记录汇总结果。没有对应条目时省略该分类文件。运行成功表示批处理完成，实际通过数见汇总。需阅读客户端复核的书源另存为 `device.json`，可包含只有部分入口受支持的待检项。

要接着检验生成的草稿，重新点击 **Run workflow**，选择「联网检验」，填入刚才的数字任务 ID，网址和文件名一栏留空。下一轮选择「修复并复检」并填入检验任务 ID，即可只处理失败项。多个批次的通过文件分别保存。上次结果保留 7 天，到期前请下载。

批处理默认「按已有入口」，仅有发现入口的书源会跳过搜索。若要严格按阅读默认设置执行，请选择「阅读默认」。预检不访问目标网站。制作、联网检验和修复会从 GitHub 运行环境访问网站，最多同时处理三条。单次任务上限 45 分钟，建议大文件先预检，再按范围分批，例如 `1-100`。运行占用 GitHub Actions 额度，超出免费额度可能产生费用。

提交的输入文件会留在 Git 历史中。详见[输入文件说明](inputs/README.md)。

## 在 GitHub Codespaces 使用完整网页

1. 点击[创建环境](https://codespaces.new/wuwowudao/legado-bookforge?ref=main)，选择 `main` 和最小可用机型，点击 **Create codespace**。已经创建过的环境可以从[已有环境](https://github.com/codespaces)恢复。
2. 首次运行会自动安装 Python 依赖，之后每次恢复环境都会启动服务。看到端口通知时点击 **Open in Browser**。也可在底部 **Ports（端口）** 面板找到 `3000`，保持 **Private（私有）**，点击地球图标打开。
3. 在「制作书源」填入网址，或打开「书源检验」导入 JSON。可用仓库中的 [示例文件](example-compat.json) 试用，导入后点「仅检验发现」再点「开始检验」。
4. 用完后在 [Codespaces 管理页](https://github.com/codespaces) 选择 **Stop codespace** 停止计算。Codespaces 消耗账号的计算与存储额度，超出免费额度可能产生费用。删除环境前请导出结果。数据保存在当前浏览器对应的站点内，换环境、换浏览器后不会自动同步。

这个项目需要 Python 后端，GitHub Pages 无法单独运行完整功能。Codespaces 停止后，网页服务也会停止。工坊没有额外的账号登录层，请始终将端口设为私有。只对可信且有权使用的书源进行检验。

### 启动排查

端口没有出现时，请在 Codespaces 终端运行以下命令。

```sh
python .devcontainer/start.py
python .devcontainer/smoke.py
```

启动脚本会检测现有服务，不会重复启动。启动日志位于 `.venv/bookforge.log`。如果安装依赖或容器配置发生变化，可以在命令面板执行 **Codespaces: Rebuild Container**。每次推送到 `main` 时，GitHub Actions 会运行离线测试，并检查网页、启动脚本和预检接口。测试不会批量访问书源网站。

## 制作书源

1. 在「制作书源」中每行填入一个有权访问的公开书目页，或导入 UTF-8 TXT。每批最多 50 个网址。关键词留空生成发现书源。填写书名时识别 GET 搜索表单，也可输入形如 `https://example.org/search?q={{key}}` 的模板。
2. 点击「开始制作」。工具从书目中抽取一本书，读取详情、同页目录和首章样本，生成 CSS 规则并自动分类。点结果可查看提取依据、调整分组或编辑选择器后重新制作。
3. 「已制作」代表已生成待检草稿。可直接导出草稿 JSON，或点击「加入检验」把当前筛选范围内的结果复制到待检列表。单条详情也能送检。两个页面的结果分别保留。

## 独立检验

建议先点「仅预检规则」查看支持情况，再点「开始检验」。需要安卓接口的书源可转到手机。详见[兼容性与客户端复检](兼容性与客户端复检.md)。

1. 在「书源检验」中选择或拖入一个或多个阅读 3.0 JSON 文件，也可粘贴单个对象或数组。列表内完全相同的对象只添加一次。导入本身不触发站点访问。随附 example.json 可直接试用。example-compat.json 是同一站点的 XPath、变量和隔离脚本示例，请单独导入，避免同一地址覆盖。
2. 默认勾选搜索、发现、详情、目录、正文，单源超时 180 秒。搜索先用书源有效的 `ruleSearch.checkKeyWord`，其次用输入词，缺省用“我的”。勾选搜索时，缺少搜索地址但有发现入口的书源会自动跳过搜索（与批处理的「按已有入口」一致）；两个入口都没有才提示「搜索链接规则为空」。随附示例只有发现入口，导入后直接点「开始检验」即可，也可先点「仅检验发现」。
3. 点击「开始检验」处理当前筛选范围所有分页里的待检项。没有待检项时可重新检验当前范围。也可打开单条详情独立检验。批量任务最多并行三条，超过 8 条时先检查规则结构。停止后保留已完成结果，未完成的记录回到先前状态。请保持浏览器页面打开。
4. 同时启用搜索和发现时，有两个入口的书源分别取首本书，按选项依次检查详情、目录和首个可读章节。发现使用首个非空分类网址。未匹配、缺失或超时会标为「未通过」，暂时无法执行的规则标为「不支持」。两种情况都不能导出为通过书源。切换检验选项不会自动重检既有结果，详情记录了实际采用的项目。详见 [阅读校验标准](阅读校验标准.md)。
5. 可勾选「自动修复」，或失败后点击「修复并复检」。对可解析页面，尝试补全缺少的选择器或替换失效选择器。新规则必须在本次抓取页面上完整复检通过才会写入检验列表。原始文件与制作列表不受影响。还可直接在详情中修改 JSON 并重新检验。
6. 「导出书源」只导出筛选范围内已通过、已修复的记录，保留原有名称、分组和其他字段，移除已过期的待验证及超时标签。「导出报告」下载当前范围的状态、各入口结果、抽查书名与章节、项目、耗时、步骤和原因。在阅读 3.0 书源管理中选择本地导入书源 JSON。发现类书源从「发现」进入。
7. 最近 20 次制作和检验结果保存在浏览器本地的任务记录里。完整输入对象会随检验任务保存在此设备，不要导入含密钥、凭据或隐私信息的文件。服务端接收网址、关键词及检验所需规则，仅采用允许的常见请求头，不加载登录信息。请避免在请求参数或脚本内嵌入敏感内容。

## 分类参考

已附带从 2,394 条参考记录提取的 reference.json，无需再次提供文件。详见 [分类规则](分类规则.md)。如果要替换为采用相同标签体系的另一份参考文件，可运行 `.venv/bin/python build_index.py 参考文件.json` 并重启应用。该操作覆盖本地索引，不会修改输入文件，也不运行书源脚本。

## 范围

制作页通过公开 GET 网页推断静态规则。独立检验支持公开 GET、同站搜索 POST、CSS、XPath、JSONPath、常见正则、组合、变量和隔离 JavaScript 计算。脚本支持书源的 `jsLib`，可通过宿主回环调用 `java.ajax`/`get`/`post`（仍走本工具的限制：只访问公开地址、限制大小和次数）、`java.t2s`/`s2t`、`java.getElements`、`java.md5Encode`、`java.base64*`、`java.timeFormat` 等；`org.jsoup.Jsoup.parse(...).select(...)` 由宿主用 BeautifulSoup 求值，`cookie.*` 是无状态空实现；JSONPath 支持过滤表达式，`ruleToc.formatJs` 可以改写章节顺序，脚本拼出的同站搜索 POST 只要请求体里带关键词就放行；目录分页（`nextTocUrl`）和正文多页（`nextContentUrl`）各会续取最多 4 页，分页规则可以返回多个地址并单独带 `{"webView": true}` 选项。单次检验或批量预检的 HTTP 请求体上限为 1 MB。JSON 文件在浏览器解析后按需提交。自动修复适用于部分 HTML 选择器。需要 WebView 动态渲染的 `ruleContent.webJs` 和带 `{"webView": true}` 选项的页面在安卓版里可用（系统 WebView 渲染后再取 DOM/正文），桌面版遇到这类规则会提示改在安卓 App 内检验；`Packages` 里的任意 Java 类、鉴权和客户端专用接口仍需在兼容的阅读客户端复核。检验通过只能说明本次取样成功，不能保证脚本安全或全书可读。

服务默认只监听本机，无用户认证。请勿直接部署到公网。仅允许 HTTP(S) 常用端口，限制重定向、单页大小、请求数与耗时。使用代理时请确保代理执行内网隔离。遵守目标站点的使用条款和访问限制。

## 项目维护

[版本记录](CHANGELOG.md) · [自动测试](https://github.com/wuwowudao/legado-bookforge/actions/workflows/check.yml) · [提交问题](https://github.com/wuwowudao/legado-bookforge/issues/new?template=problem.yml) · [功能建议](https://github.com/wuwowudao/legado-bookforge/issues/new?template=feature.yml)

报告兼容问题时，请提供使用版本、所选入口、出错步骤和去掉敏感内容的最小规则片段。如需对照客户端，请附上阅读版本及其校验设置。
