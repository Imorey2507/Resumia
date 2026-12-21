# Resumia V2

一个自行部署的求职准备工具：保存个人资料和求职条件，联网搜索岗位，按岗位提问并生成独立的简历 PDF。

**求职意愿 → 岗位搜索与评估 → 简历编写与输出**

应用在生成、下载简历后结束流程。用户自行核实招聘信息并提交申请；应用不向招聘网站填写、上传或投递材料。

[GitHub 发布手册](docs/GITHUB_RELEASE_GUIDE.md) · [Windows 部署](docs/Windows_Deployment.md) · [隐私与数据说明](docs/PRIVACY.md) · [版本说明](docs/RELEASE_NOTES.md) · [验证记录](docs/RELEASE_CHECKS.md)

## 功能

- **个人资料**：手动编辑，或导入含文字的 PDF、DOCX、粘贴履历。导入结果供用户检查和修改，日期保留原有精度。
- **求职条件**：使用自然语言设置岗位、地区、时间等硬性要求或偏好，以及目标岗位数量。
- **岗位搜索**：每批一次联网模型请求，同时搜索和评估。结果分为 A/B/C，展示理由和来源引用；不足时自动补搜，技术失败单独提示恢复。
- **逐岗简历**：勾选岗位后按顺序处理，每岗提出 1–3 个问题，再根据资料和回答写作；本地生成 PDF，并推进到下一岗。
- **成品归档**：每份成功 PDF 可立即下载。新开工作或修改资料不改写已有成品。
- **账号与恢复**：首次创建管理员，支持其他账号、独立数据目录和任务恢复。已发出但结果未知的模型请求需要显式恢复，可能再次计费。

技术栈：**React + TypeScript + Vite / FastAPI + Python / SQLite / Playwright Chromium**。

## 选择下载内容

| 文件 | 用途 |
| --- | --- |
| `Resumia-2.0.0-github-source.zip` | GitHub 仓库源码、开发和自行构建；需要安装开发工具 |
| `Resumia-2.0.0-windows-x64.zip` | Windows x64 服务安装包；带已构建前端、uv、WinSW |
| `*.zip.sha256` | 对应压缩包的完整性校验值 |

Windows 安装包首次安装仍需联网下载 Python、依赖和 Chromium。具体安装、启动、停止、HTTPS 和备份方法见 [Windows 部署说明](docs/Windows_Deployment.md)。GitHub 自动附带的 “Source code” 下载不包含 Windows 运行工具，应按用途选择附件。

## 本地运行

需要 Python 3.11+、[uv](https://docs.astral.sh/uv/getting-started/installation/)、Node.js 20.19+ 和 npm。解压源码后，在项目根目录运行以下命令；下面使用 macOS / Linux shell：

```sh
uv sync --project backend --frozen --python 3.12
uv run --project backend playwright install chromium
cd frontend
npm ci
npm run build
cd ..
uv run --project backend uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

打开 **http://127.0.0.1:8000**，先创建管理员账号，再进入系统设置。Linux 若提示缺少浏览器系统依赖，按 Playwright 的[系统依赖安装说明](https://playwright.dev/python/docs/browsers#install-system-dependencies)处理。

保持单进程运行，后台任务与 Web 服务使用同一进程。公网部署先在本机创建管理员，再通过 HTTPS 反向代理开放访问，配置 `APP_ALLOWED_ORIGINS`。

## 模型配置与费用

在「系统设置」填写自己的 OpenAI API Key，以及支持 Responses 结构化输出和 `web_search` 的模型。保存后主动点击「测试大模型」「测试联网搜索」。测试也会调用供应商服务，可能产生费用。

可选：复制 `.env.example` 为本机 `.env`，设置共享默认值。发布包中的 API Key 和模型名均为空；账号内设置可覆盖默认值。真实 `.env` 不应上传 GitHub。

正常路径的模型请求数是：**导入次数 + 搜索批次数 + 2 × 勾选岗位数**。每岗分别提问一次、写作一次；PDF 渲染、保存、轮询和下载不调用模型。联网工具动作和显式重试可能另计费用。

模型配置保存在服务端，界面不回显密钥。**自行部署不表示所有处理都在本地完成**：导入识别、岗位搜索、简历提问和写作会把相应内容发送到配置的模型服务；PDF 渲染在本机完成。数据流、存储和备份见 [隐私说明](docs/PRIVACY.md)。

## 使用流程

1. 填写或导入资料，核对后保存。
2. 设置求职条件和目标数量，开始搜索。
3. 核对岗位、来源和匹配理由，勾选需要准备简历的岗位，确认建立本应用的简历队列。
4. 回答当前岗位的问题，等待 PDF 就绪；程序继续处理下一岗。
5. 下载并人工核对简历，之后自行到招聘网站申请。

## 开发与验证

后端测试使用临时数据和测试供应商：

```sh
uv run --project backend pytest backend/tests -q
```

前端开发：

```sh
cd frontend
npm ci
npm run dev
```

另开终端，在根目录运行上述 uvicorn 命令。前端为 http://127.0.0.1:5173，接口文档为 http://127.0.0.1:8000/docs。

macOS / Linux 上在 `frontend` 执行 `npm run types` 可重新生成 OpenAPI 和前端类型，随后 `npm run build`。`generated.ts` 由工具生成。`uv run --project backend python scripts/check_ui.py` 会运行隔离的模拟供应商 UI 验收，并生成本机截图；这些产物不进入发布包。不要将 `acceptance_server.py` 作为正式服务启动。

## 重新打包

在根目录运行：

```sh
python3 scripts/build_github_release.py
python3 scripts/build_windows_package.py --output release
```

源码包通过明确的文件清单和目录白名单制作，Windows 包另构建前端、加入固定版本工具及第三方许可。两种打包均执行路径与文本隐私检查，生成文件 SHA256 清单及压缩包校验值。输出目录不应整体提交为仓库源码；上传方法见 [发布手册](docs/GITHUB_RELEASE_GUIDE.md)。

## 数据与限制

- 新安装自动创建 `data/identity.sqlite3` 及 `data/accounts/<user_id>/`。发布包没有预置账号、默认登录密码或个人资料。
- 运行数据、API Key、导入文件、生成 PDF 和迁移备份均需由部署者私下保管；升级前停止服务并备份完整 `data`、`.env`。
- 扫描 PDF 的 OCR 当前依赖 macOS Vision / Swift。Windows 和 Linux 请使用含文字的 PDF、DOCX 或粘贴履历。
- 当前验证覆盖本机后端回归、前端构建和解压包冒烟检查；不代表所有供应商模型、岗位结果或 Windows 服务安装都已实测。
- 联网信息可能过期，生成内容需要人工核对。

## 许可证

Resumia 采用 **GNU Affero General Public License v3.0（AGPL-3.0-only）**，完整文本见 [LICENSE](LICENSE)，项目声明见 [NOTICE](NOTICE)。第三方依赖和随包工具仍适用各自许可证，Windows 包保留相应许可文本。

应用页面底部提供当前版本的源代码与许可证链接。部署修改版时，应保留许可声明，并将源代码链接更新为包含实际运行修改的完整对应源码。详细条款以 LICENSE 为准。
