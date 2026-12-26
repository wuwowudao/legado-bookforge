# 书源工坊安卓版

**[下载已签名的 APK](https://github.com/wuwowudao/legado-bookforge/releases/latest)** · [构建记录](https://github.com/wuwowudao/legado-bookforge/actions/workflows/android.yml) · [反馈问题](https://github.com/wuwowudao/legado-bookforge/issues/new?template=problem.yml)

### 在工坊内直接检验

进入「书源检验」并导入原始书源 JSON。选择检验项目和筛选范围后，点「工坊直检」。按钮里的数字包括所有分页。原有结果会被本次检验替换，无需开启其他应用或配置端口。若要保留旧报告，请先导出。

直检按选定入口依次检查，后续步骤的规则错误不会阻止前面的步骤。点单条详情可查看已完成的步骤、请求尝试次数与停止原因。网站拒绝访问、当前网络超时和规则不匹配会分别记录。需要登录、设备注册、人机验证或任意网页代码的步骤会停止，未完成项不会进入通过书源。链接类、文件类及只勾选部分项目时，以报告列出的实际检查范围为准。

### 安装要求

支持 Android 8.0 及以上、64 位 ARM 或 x86_64 系统。请使用更新的 Android System WebView。安装包内含界面、Python 规则引擎和分类索引，不需要电脑、云端服务器或 GitHub 账号。

## 使用

1. 在发布页的 **Assets** 中下载后缀为 `.apk` 的文件。在安卓设备上点开安装，按系统提示允许本次安装，安装后可以关闭该权限。请从本项目的发布页下载。
2. 制作书源时，粘贴公开书目页地址或选择 TXT 文件。可用「填入示例」试用。生成草稿后点「加入检验」，也可以直接在「书源检验」页选择已有 JSON。
3. 选择「仅预检规则」只检查规则结构。示例只有发现入口，联网检验时会自动跳过搜索，也可先点「仅检验发现」。自动修复仅对部分 HTML 选择器有效。
4. 需要 WebView 渲染的正文规则（`ruleContent.webJs`）在安卓端会真实渲染后取正文，桌面版只提示改在此处检验。
5. 在检验结果中点「导出书源」，通过系统保存窗口选择位置。在阅读 3.0 的书源管理中本地导入导出的 JSON。需要排查问题时另存检验报告。

### 同机直连阅读

在支持校验接口的阅读里开启 Web 服务并配置令牌。在新版工坊中选择「阅读客户端复检」→「直连阅读」，填写 `http://127.0.0.1:1122`，将端口换成阅读显示的端口。输入令牌，核对已保存的同版本书源，再开始复检。可选择同时检验待联网项。请保持界面打开，结果会自动写回。[直连步骤及限制](兼容性与客户端复检.md#直连阅读)

### 阅读 NG 同机核对

1. 在这台手机的阅读 NG 中开启 Web 服务。打开工坊「书源检验 → 阅读客户端复检」，勾选本批范围，点「阅读 NG 同机核对」。这是 NG 专用入口。仅在可信网络中使用，用完关闭服务。
2. 按手机设置填写 Web 端口和单源超时，默认是 1122 和 180 秒。首次核对会从同机 `127.0.0.1` 读取书源列表。工坊不修改 NG 数据，也不会自动启动 NG 的校验。
3. 查看匹配列表，保持工坊打开。切到 NG 书源管理，只对匹配的书源执行一次校验。建议并发 2，勾选搜索、发现、详情、目录、正文。不要同时换源、同步或编辑规则。
4. 全部完成后切回工坊，按完成页输入通过、失败和阻止数量（没有请填 0），点「核对并写回通过项」。它会再次读取并核对数据。计数不符会拒绝回写，未更新、超时和未通过的记录不记为通过。
5. 同机模式依赖 NG Web 服务提供 `GET /getBookSources`。所选输入上限为 12 MiB，手机全库响应上限为 16 MiB。超限时可缩小输入范围，或使用[电脑端核对](兼容性与客户端复检.md#阅读-ng-本地核对)。关闭弹窗、工坊被系统回收或超过四小时后请重新开始。

## XPath 兼容性

安卓包使用 html5lib 和 elementpath 处理 HTML 和 XPath 1.0，避免加载只能在 4 KiB 页设备上运行的 XML 原生库。桌面端继续使用 lxml。对于缺失标签或表格结构不完整的网页，HTML5 解析可能补全节点，导致绝对路径有所不同。遇到差异时可优先检查选择器中的 `tbody` 或尝试相对路径。CI 在 Android 15 普通镜像和 Android 16 的 16 KiB 镜像上运行同一组测试。

## 数据与权限

- APK 只申请联网权限。文件通过安卓系统选择器读写。卸载或清除应用数据会删除本机的任务历史，请先导出需要保留的结果。
- 制作和联网检验从手机直接请求目标网站，站点可以接收到手机的网络地址和相关搜索词。无需登录，避免在规则中填写密码、Cookie 或令牌。
- 书源脚本在 AndroidX JavaScriptEngine 的独立沙箱中计算。手机不支持沙箱、规则依赖阅读专用接口或需要登录时，功能会受限。可导出并交给阅读客户端复核。请只导入可信书源。
- 请在前台保持应用运行。长任务若被系统终止，尚未保存的结果可能丢失。

## 从源码构建

准备 JDK 17、Python 3.13、Android SDK 35 和 Build Tools 35.0.0。将 `ANDROID_HOME` 指向 Android SDK。若 Python 不在默认路径中，用 `BOOKFORGE_PYTHON` 指定可执行文件。

在仓库根目录执行以下命令。Windows 使用 `gradlew.bat`。

```sh
cd android
./gradlew :app:assembleDebug
./gradlew :app:connectedDebugAndroidTest
./gradlew :app:assembleRelease
```

第二条命令需要已连接的安卓设备或模拟器。调试 APK 位于 `app/build/outputs/apk/debug/`。正式构建在 `app/build/outputs/apk/release/` 生成未签名 APK。CI 只构建和验证，不保存签名私钥。

`app/build.gradle` 按白名单同步共享的 Python 引擎和静态文件。加载的应用资源限定为本地 HTTPS 虚拟域名。前端通过仅对本应用主页面启用的消息通道提交任务，无需在手机上开启 HTTP 端口。

## 并行安装测试版

需要与正式版共存时，在 `android` 目录运行以下命令。测试使用同一个 preview 构建类型。

```sh
./gradlew -PtestPreview :app:assemblePreview :app:connectedPreviewAndroidTest
```

输出文件为 `app/build/outputs/apk/preview/app-preview.apk`，应用名为「书源工坊测试版」，包名为 `io.github.wuwowudao.bookforge.preview`。测试版关闭调试开关，用构建环境的测试密钥签名。测试数据和历史与正式版完全分开。不同 CI 运行的测试密钥可能不同，安装下一份测试包前请先导出测试数据。该包不能作为正式版更新发布。

## 维护发布版本

包名为 `io.github.wuwowudao.bookforge`。每次发布都要递增 `versionCode`，并用原签名密钥签署新版。签名证书 SHA-256 指纹如下。

> v0.3.0 起更换了签名证书，与 v0.2.0 的签名不兼容；已安装 v0.2.0 的设备请先卸载旧版，再安装新版。

```text
78163e5193190aa6b0b5b59865d102c3704b342de5b7e819dab0f197d03b549e
```

在自己的电脑上运行 Android SDK 的 `apksigner`，通过提示输入口令。不要把密钥、密码或未加密的签名材料提交到仓库。

```sh
apksigner sign --ks /path/to/bookforge.p12 --ks-key-alias bookforge --out bookforge.apk app/build/outputs/apk/release/app-release-unsigned.apk
apksigner verify --verbose --print-certs bookforge.apk
```

发布页提供对应版本的 SHA-256 校验文件。APK 文件摘要每个版本会变化，签名证书指纹保持不变。
