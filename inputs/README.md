# 批处理输入

[上传文件](https://github.com/wuwowudao/legado-bookforge/upload/main/inputs) 后，打开 [书源工坊](https://github.com/wuwowudao/legado-bookforge/actions/workflows/bookforge.yml) 并点击 **Run workflow**。填写当前目录下的文件名即可。

- 制作书源时，可用 UTF-8 编码的 TXT 文件，每行一个公开书目地址。也可以跳过上传，直接在运行表单中填写用空格分隔的网址。
- 其他任务接受 UTF-8 编码的阅读 JSON，支持一个书源、书源数组和含 `sources` 数组的对象。
- 使用上一次任务时，只填任务摘要里的数字 ID，不需要把上次结果提交到仓库。
- 单个输入文件不超过 32 MB。GitHub 网页上传还有单独的大小限制。范围按输入顺序从 1 开始，例如 `101-200`，包括两个端点。

**上传前请检查内容。** 提交的文件会留在 Git 历史中。请勿上传带口令、令牌、登录 Cookie 或私密内容的书源。运行表单的输入和结果对有相应仓库权限的人可见。仅处理你信任且获准访问的书源。含隐私的数据请在自己的电脑上使用本地版。
