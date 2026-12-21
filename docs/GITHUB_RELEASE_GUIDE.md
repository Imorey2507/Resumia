# GitHub 发布手册

适用版本：Resumia 2.0.0。目标是把干净源码上传到 GitHub，并通过 Releases 提供下载包。发布仓库不会自动把 FastAPI 服务部署到公网。

## 1. 准备发布文件

本次生成文件位于项目的 `release/`：

| 文件 | 用途 |
| --- | --- |
| `Resumia-2.0.0-github-source.zip` | 解压后作为 GitHub 仓库内容；也可作为 Release 附件 |
| `Resumia-2.0.0-windows-x64.zip` | Windows 用户安装附件 |
| 上述文件各自的 `.zip.sha256` | 下载包完整性校验 |

**不要直接上传原工作目录。** 原目录可能含真实运行数据、旧安装包、截图及内部文档。本手册的 Git 命令只在源码 ZIP 新解压出的目录执行；这个目录在首次提交前不要运行应用或导入自己的简历。

在 macOS 终端切换到放有这四个文件的目录，先验证两个包：

```sh
shasum -a 256 -c Resumia-2.0.0-github-source.zip.sha256
shasum -a 256 -c Resumia-2.0.0-windows-x64.zip.sha256
```

应各显示 `OK`。Windows 可用 `Get-FileHash 文件名 -Algorithm SHA256`，与对应 `.sha256` 文件内容比较。

只解压源码 ZIP 到一个新的空目录，进入其中的 `Resumia-2.0.0-github-source` 文件夹。应直接看到 `README.md`、`.env.example`、`.gitignore`、`backend`、`frontend`、`scripts`、`docs` 和 `deploy`。

## 2. 设置公开身份与许可证

安装 Git；若使用下面的 GitHub CLI 流程，还需安装 [GitHub CLI](https://cli.github.com/)。在 GitHub 的 Settings → Emails 中开启邮箱隐私，复制 GitHub 提供的 noreply 邮箱。后续配置使用该地址，避免把私人邮箱写入提交记录。操作依据见 [GitHub 提交邮箱说明](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)。

项目采用 **AGPL-3.0-only**。`LICENSE` 为完整许可文本，`NOTICE` 为项目声明，两者应随源码和安装包保留。第三方依赖继续使用各自许可证。部署修改版时，将应用底部的源代码链接更新为实际运行版本的完整源码。参考 [GitHub 许可证说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。

## 3. 创建本地干净提交

以下命令在**新解压的源码目录**执行，适用于 macOS / Linux 终端；Windows 可用 Git Bash。把两个身份占位符替换为希望公开的显示名和刚复制的 noreply 邮箱；配置仅影响当前仓库。

```sh
git init -b main
git config user.name "YOUR_PUBLIC_NAME"
git config user.email "YOUR_GITHUB_NOREPLY_EMAIL"
git add .
git diff --cached --stat
git diff --cached
git status --short
```

提交前查看暂存内容：没有 `data/`、真实 `.env`、数据库、个人 PDF、日志、截图或本机用户路径。`.env.example` 可以提交，它的密钥和模型值为空。测试中的 `example.*` / `fixture.invalid` 邮箱、虚构人物与固定测试口令可以保留；这些不是正式数据。

确认上述内容后再提交：

```sh
git commit -m "Release Resumia 2.0.0"
git log -1 --format=fuller
```

最后一条命令检查作者和提交者的显示名称及邮箱。若误用了私人邮箱，先修正本地配置并修改这条尚未上传的初始提交，再继续：

```sh
git config user.email "YOUR_GITHUB_NOREPLY_EMAIL"
git commit --amend --reset-author --no-edit
```

## 4. 上传源码：选择一种方式

### 方式 A：GitHub CLI

登录自己的 GitHub 账号，按 CLI 提示通过浏览器认证；不要把 Token 写进源码或文档：

```sh
gh auth login
gh repo create Resumia --public --source=. --remote=origin --push
```

如希望先私下检查，将 `--public` 改成 `--private`。若该名称已经存在，用另一个新仓库名，或按方式 B 连接已有的空仓库。命令依据见 [GitHub CLI repo create](https://cli.github.com/manual/gh_repo_create)。

### 方式 B：网页建仓库 + Git

1. 打开 [GitHub 新建仓库](https://github.com/new)，填写名称 `Resumia` 和所需可见性。
2. 不勾选生成 README、`.gitignore` 或许可证，让远端保持空仓库。
3. 创建后复制页面提供的仓库 HTTPS 地址，把下面的 `YOUR_ACCOUNT` 换成账号或组织名：

```sh
git remote add origin https://github.com/YOUR_ACCOUNT/Resumia.git
git push -u origin main
```

使用自己已配置的 GitHub 认证方式。遇到认证失败，可用 GitHub CLI 登录或按 GitHub 的认证提示处理；不要将凭据写到 remote URL 中。参考 [GitHub 上传本地代码说明](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)。

## 5. 创建版本与 Release

在同一源码目录创建版本标签并推送：

```sh
git tag -a v2.0.0 -m "Resumia 2.0.0"
git push origin v2.0.0
```

在仓库网页：

1. 进入 **Releases → Draft a new release**。
2. 选择标签 `v2.0.0`，标题填 `Resumia 2.0.0`。
3. 将 `docs/RELEASE_NOTES.md` 的内容复制为说明。该文件中的相对链接需要改成此仓库 `blob/v2.0.0/docs/` 下的对应文件链接，再预览检查。
4. 上传两个 ZIP 以及各自的 `.zip.sha256`，共四个附件。附件选择原始文件；不要把 ZIP 解压后再压缩。
5. 可以先保存草稿核对附件和说明。若希望将未经真实 Windows 验证的发行版标为预览，勾选 pre-release；确认后点击 **Publish release**。

GitHub 自动生成的 Source code ZIP 只包含已提交源码，不包含 Windows 安装工具。应明确引导 Windows 用户下载 `windows-x64.zip`。流程依据见 [GitHub Release 官方说明](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)。

## 6. 发布后检查

- README 能正常显示，文档链接可以打开，仓库 About 填写一句介绍：`Self-hosted internship search and per-job resume PDF preparation.`
- 仓库没有账号数据、真实密钥、个人文件或历史截图；提交者邮箱符合自己的隐私设置。
- Release 标签指向刚上传的代码，四个附件都能下载。
- 从 GitHub 下载附件到新目录，再次验证 SHA256。
- 使用新目录按 README 启动，首次应要求创建管理员，且没有现成个人资料。
- Windows 安装、LocalService、重启自启和公网 HTTPS 仍按部署手册在实际服务器验证；本机打包成功不代表这些环节已经通过。

## 7. 以后更新版本

1. 修改代码与公开文档，更新后端/前端版本和锁文件、Windows 打包器中的包名及文档版本。源码打包器从前端版本自动取包名。
2. 运行后端测试和前端构建，更新 `docs/RELEASE_NOTES.md` 与 `docs/RELEASE_CHECKS.md` 的实际结果。
3. 运行两个打包命令，在新目录审查生成内容；不要复用已运行过的安装目录打包。

   ```sh
   python3 scripts/build_github_release.py
   python3 scripts/build_windows_package.py --output release
   ```

4. 审查并提交变更、推送，创建新版本标签和 Release。已公开的版本使用新标签，不覆盖旧版本。

`.gitignore` 只帮助防止误加入未跟踪文件。如果已经上传敏感数据，先撤销或轮换泄露凭据，再按 [GitHub 敏感信息处理说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)处理历史。不要仅删除工作目录中的文件就认为公开副本已经消失。
