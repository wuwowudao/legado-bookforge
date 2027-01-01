# 直检问题对照与复测

本次从 v0.7.9 复现，修复进入 v0.7.10。复测时使用公开接口和合成数据。本文不保存书源文件、请求参数值或用户报告。

## 参考项目

两个项目在核对时均未归档，最近一周都有实际代码提交。书源工坊使用 MIT 许可证。本次只参考行为和测试思路，自行实现，没有复制外部代码，也没有引入新依赖。

| 项目与许可证 | 实现和依赖 | 已有问题与本次取舍 |
| --- | --- | --- |
| [Legado NG](https://github.com/joestar817/legado_NG/commit/18f1160bb27a97de246f58b9737a54ac39a57f9e) · [GPL-3.0](https://github.com/joestar817/legado_NG/blob/18f1160bb27a97de246f58b9737a54ac39a57f9e/LICENSE) | [规则解析与请求构建分开](https://github.com/joestar817/legado_NG/tree/18f1160bb27a97de246f58b9737a54ac39a57f9e/app/src/main/java/io/legado/app/model/analyzeRule)，规则可以读写变量。[依赖](https://github.com/joestar817/legado_NG/blob/18f1160bb27a97de246f58b9737a54ac39a57f9e/gradle/libs.versions.toml)包括 OkHttp、Jsoup 和 JsonPath。 | 上游曾[修复书源 Cookie 和缓存隔离](https://github.com/joestar817/legado_NG/commit/2b5e982dc29224f8aa1ebe0e96ff1af9629358dc)。工坊沿用单次检验的变量作用域，保留必要的赋值规则，不共享登录状态。 |
| [Mihon](https://github.com/mihonapp/mihon/commit/762f71d4db313f3cf461ce14d59b2bf4d3f93252) · [Apache-2.0](https://github.com/mihonapp/mihon/blob/762f71d4db313f3cf461ce14d59b2bf4d3f93252/LICENSE) | [HttpSource](https://github.com/mihonapp/mihon/blob/762f71d4db313f3cf461ce14d59b2bf4d3f93252/source-api/src/main/kotlin/eu/kanade/tachiyomi/source/online/HttpSource.kt) 分别构造排行、搜索、详情、目录请求。[依赖](https://github.com/mihonapp/mihon/blob/762f71d4db313f3cf461ce14d59b2bf4d3f93252/gradle/libs.versions.toml)包括 OkHttp 和 Jsoup。 | [问题 3177](https://github.com/mihonapp/mihon/issues/3177) 讨论 WebView 与普通请求的请求头差异。工坊分别验证完整界面与原生直检交给引擎的字段，静态请求头由已有解析器筛选。 |

## 逐项结果

| v0.7.9 可复现的问题 | v0.7.10 的处理 | 验证方式 |
| --- | --- | --- |
| 已支持部分公开发现 POST，固定分类和排行表单仍被拒绝 | 核对同源地址、路径、字段和分页，清除分类编号后的单个空格。多余动作、跨站和带凭据的表单仍拒绝 | 合成正反例和实际公开发现入口 |
| 书源内置的设备标识会随查询传出 | 在已识别的表单和链接中过滤设备资料，相关 JSON 接口只取书目查询字段 | 对照四步请求体和网址，确认保留书籍与章节编号 |
| 详情解析器能执行赋值，界面传入的规则却缺少保存书籍编号的字段 | 原生直检和完整界面保留带 `@put` 的详情辅助规则和后续确实读取的 `kind` | 同一份规则从列表到首章复测，用合成样本核对字段选择 |
| 安卓原生直检能解析静态请求头，完整界面可能提前丢弃 | 安卓完整界面将静态包装交给本机解析器，不执行动态脚本 | 检查安卓直检、离线预检和网页传参的差异 |
| 旧版发布清单的路径导致备用更新检查匹配不到 APK | 已单独修正 v0.7.9 校验文件，原包和 ZIP 未变。发版时按文件名核对清单 | 重新下载并核验两个摘要。在 Android 15 验证正常检查和主接口模拟超时后的真实备用查询 |

离线入口回放只能说明能否构造请求。网站是否可用需要单独联网验证，超时、DNS 失败或网关错误不能证明书源规则失效。
