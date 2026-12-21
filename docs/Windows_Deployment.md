# Resumia V2：Windows 云服务器安装部署

适用安装包：`Resumia-2.0.0-windows-x64.zip`。

这是 ZIP 形式的在线安装包：前端已经构建，Windows 服务包装器和 uv 已随包提供；第一次安装仍需联网下载 Python 3.12、锁定的 Python 依赖和 Chromium。服务器无需另装 Node.js、Python、Git 或数据库。它不是完全离线安装包，也不是 MSI。

## 1. 服务器准备

- 使用 Windows Server 2022 / 2025，x64，带桌面体验；安装系统更新。安装器需要 64 位 Windows PowerShell 5.1 和 .NET Framework 4.8。其他 Windows 版本、ARM64 和 Server Core 未纳入本方案验证。
- 建议至少 2 核、4 GB 内存、10 GB 可用磁盘，数据和备份另留空间。这是起步配置建议，实际容量取决于并发和文件数量。
- 使用本机 NTFS 磁盘上的独立安装目录，例如 `C:\Apps\Resumia`。目录可含空格。不要放在临时目录、共享盘、OneDrive 或其他应用目录中。
- 首次安装需访问 GitHub/Python 下载源、`pypi.org`、`files.pythonhosted.org` 和 Playwright 浏览器下载源。运行时需能访问所配置的模型供应商；云服务器所在网络必须能够正常使用该供应商。
- 应用保持单进程，后台任务在同一进程中执行。不要添加 `--workers`、`--reload`，不要让第二个实例使用同一个 `data`。

Playwright 的当前系统要求见[官方安装文档](https://playwright.dev/python/docs/intro#system-requirements)。服务使用 [WinSW 2.15.0](https://github.com/winsw/winsw/releases/tag/v2.15.0) 的 .NET Framework 包装器；Python 由 [uv 管理](https://docs.astral.sh/uv/concepts/python-versions/)。

## 2. 解压与安装

1. 将 ZIP 和旁边的 `.zip.sha256` 文件上传到服务器。使用 PowerShell 计算 ZIP 的 SHA256，与校验文件中的值比较：

   ```powershell
   Get-FileHash "C:\Downloads\Resumia-2.0.0-windows-x64.zip" -Algorithm SHA256
   ```

2. 在 ZIP 文件属性中，如有“解除锁定”，勾选后应用；然后完整解压。将 ZIP 内顶层文件夹的内容放到 `C:\Apps\Resumia`。最终应直接看到 `start_service.bat`、`stop_service.bat`、`backend` 和 `deploy`，不要多套一层目录。

3. 右键 **Windows PowerShell → 以管理员身份运行**。后续安装、启停、卸载命令均在管理员 PowerShell 中执行：

   ```powershell
   Set-Location "C:\Apps\Resumia"
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\service.ps1 -Action Install
   if ($LASTEXITCODE -ne 0) { throw "安装失败，请检查上方错误" }
   ```

安装器会核对包内文件校验值，创建 `.env`（已有文件保留），下载 Python 和依赖，安装 Chromium，并实际生成、读取一份临时 PDF。全部通过后才注册 `Resumia` Windows 服务。依赖沿用 `backend/uv.lock`，不自动升级；生产环境不安装 pytest 等开发依赖。该方式使用 uv 的[锁定同步机制](https://docs.astral.sh/uv/concepts/projects/sync/)。

服务以 Windows 内置 **LocalService** 账号运行，设置为延迟自动启动，异常退出后 10 秒重启。安装器向管理员和 SYSTEM 授予安装目录完全控制，向 LocalService 授予读取执行权限，仅对 `data`、`logs`、`runtime\temp` 授予修改权限。它会调整该独立目录内的 NTFS 权限，不能在包含其他工作文件的目录中执行。当前安装完成后先保持停止，等待下一步启动；以后系统重启会自动启动。

安装失败可按提示修正后重新执行；失败不会主动删除已有资料。若已经注册服务，需先停止、卸载，再重装。

## 3. 启动、停止与首次设置

启动：右键 `start_service.bat`，选择“以管理员身份运行”；也可在管理员 PowerShell 中执行：

```powershell
.\start_service.bat
```

出现 `Service and web application are ready` 后，在**服务器本机浏览器**打开：

```text
http://127.0.0.1:8000
```

首次打开先创建管理员账号，密码至少 12 个字符，然后进入系统设置填写模型名称和 API Key，显式执行“大模型”和“联网搜索”测试。已有账号数据会沿用。**先在本机完成管理员创建，再开放公网代理**，避免首次初始化入口被其他人使用。模型测试会发出真实请求，可能产生供应商费用；安装器和启停脚本不发模型请求。

停止：右键 `stop_service.bat`，选择“以管理员身份运行”，或执行：

```powershell
.\stop_service.bat
```

脚本只控制名为 `Resumia` 的服务，会验证它属于当前安装目录。重复启动、重复停止可以直接执行。启动检查端口是否占用，并等待应用和身份库就绪，最多 90 秒；停止会等待服务退出。WinSW 首先发送 Ctrl+C，最长等待 60 秒，仍不退出时终止该服务的进程树。正在执行的模型请求可能成为“结果未知”，之后需在界面按提示恢复，可能重新计费。停止前尽量等当前任务完成。

关闭命令窗口或断开远程桌面不会停止服务。手动停止仅影响本次运行；如需禁止下次开机启动，在 `services.msc` 中调整服务启动类型。

查看状态：

```powershell
Get-Service Resumia
Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/status
```

`/api/v1/health` 需要登录，启停脚本使用无需登录的 `/api/v1/auth/status` 检查就绪状态。

## 4. 配置与文件位置

| 路径 | 用途 |
| --- | --- |
| `start_service.bat` | 启动并检查应用就绪 |
| `stop_service.bat` | 停止本项目服务 |
| `deploy\windows\service.ps1` | 安装、启停、卸载的实际实现 |
| `deploy\windows\ResumiaService.xml` | 服务账号、监听地址、端口、日志、重启设置 |
| `.env` | 默认模型、默认 API Key、公网 Origin |
| `data\identity.sqlite3` | 用户身份和账号设置 |
| `data\accounts\` | 各账号业务库、资料、导入文件、PDF、迁移备份 |
| `runtime\` | Python、虚拟环境、Chromium 和下载缓存 |
| `logs\` | 服务输出和包装器日志 |
| `SHA256SUMS.txt` | 包内文件完整性清单 |
| `THIRD_PARTY_TOOLS.json`、`licenses\` | 工具来源、固定版本和许可证 |

`.env` 示例：

```dotenv
OPENAI_API_KEY=
LLM_MODEL=
DATA_DIR=./data
APP_ALLOWED_ORIGINS=https://intern.example.com
```

API Key 和模型可留空，之后在应用内按账号设置。修改 `.env` 后停止再启动服务。使用 UTF-8 保存；逗号分隔多个 Origin 时不要加空格，Origin 不含路径和末尾 `/`。例如 `https://intern.example.com,https://other.example.com`。不要填 `*`。账号内配置优先于共享默认配置。

本安装方案固定使用安装目录下的 `data`，XML 中也显式设置该路径。保持 `DATA_DIR=./data`，不要改到其他盘符；外置存储需要另行配置服务权限和备份。安装包不含开发机的 `.env`、账号数据库、密钥或个人文件。

默认监听 `127.0.0.1:8000`，外部直接访问服务器 IP 的 8000 端口不会通。修改端口时，停止服务后编辑 XML 中 `AFI_PORT`，同时调整反向代理的目标端口，再启动。XML 可编辑，安装器不会校验该文件的哈希；其他发布文件若被修改，重装时需使用干净安装包。

## 5. 公网 HTTPS 访问（Caddy 示例）

需要一个解析到服务器公网 IP 的域名。此处用 `intern.example.com` 举例，**所有出现的位置都要换成自己的域名**。云平台安全组与 Windows 防火墙均需允许入站 TCP 80、443；8000 保持不对公网开放。远程桌面规则保持仅允许自己的管理地址。

本包提供代理配置模板；Caddy 二进制需另行从[官方安装页面](https://caddyserver.com/docs/install#static-binaries)下载 **Windows amd64** 版，解压得到 `caddy.exe`。其自动证书申请要求域名解析正确、服务器可访问证书机构、80/443 未被其他站点占用；原理见 [Caddy 自动 HTTPS](https://caddyserver.com/docs/automatic-https)。如果已经有 IIS 或云负载均衡器，也可用其 HTTPS 代理到 `127.0.0.1:8000`，不必再安装 Caddy。

完成第 3 节的管理员创建后，在管理员 PowerShell 中：

```powershell
Set-Location "C:\Apps\Resumia"
New-Item -ItemType Directory -Force .\proxy | Out-Null
New-Item -ItemType Directory -Force .\runtime\caddy | Out-Null
Copy-Item .\deploy\windows\ResumiaService.exe .\proxy\ResumiaProxy.exe
Copy-Item .\deploy\windows\ResumiaProxy.xml.example .\proxy\ResumiaProxy.xml
Copy-Item .\deploy\windows\Caddyfile.example .\proxy\Caddyfile
icacls.exe .\runtime\caddy /grant:r '*S-1-5-19:(OI)(CI)M' /T
```

将下载的 `caddy.exe` 放进 `proxy`，编辑 `proxy\Caddyfile`：

```caddyfile
intern.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

在 `.env` 中设置 `APP_ALLOWED_ORIGINS=https://intern.example.com`，随后重启应用：

```powershell
.\stop_service.bat
.\start_service.bat
.\proxy\caddy.exe validate --config .\proxy\Caddyfile --adapter caddyfile
if ($LASTEXITCODE -ne 0) { throw "代理配置检查失败" }
.\proxy\ResumiaProxy.exe install
if ($LASTEXITCODE -ne 0) { throw "代理服务安装失败" }
.\proxy\ResumiaProxy.exe start
```

若 Windows 防火墙尚未开放，可执行一次：

```powershell
New-NetFirewallRule -DisplayName "Resumia HTTP HTTPS" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80,443
```

云平台安全组需在其控制台另外设置。然后在自己的电脑打开 `https://intern.example.com`，检查登录、保存资料和 PDF 下载。首次证书申请可能需要等待；失败查看 `logs\ResumiaProxy*`。如果 DNS 有 AAAA 记录，也必须指向这台服务器的可用 IPv6 地址，否则删除错误记录。

应用信任来自本机 `127.0.0.1` 代理的转发头；Caddy 默认传递 `X-Forwarded-Proto`，HTTPS 登录会设置 Secure Cookie，参见[反向代理文档](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#headers)。其他代理也必须保留原始 Host，并正确设置 `X-Forwarded-Proto: https` 和客户端地址。若代理不在本机，需按实际代理 IP 调整 XML 的 `--forwarded-allow-ips` 和网络访问规则，不要设为 `*`。

代理是独立的 `ResumiaProxy` 服务，模板同样设置开机启动和异常重启。主应用的两个 BAT 只控制应用服务；应用停止时，代理可能返回 502。代理单独管理：

```powershell
.\proxy\ResumiaProxy.exe stop
.\proxy\ResumiaProxy.exe start
# 不再使用代理时，先 stop，再 uninstall
.\proxy\ResumiaProxy.exe uninstall
```

## 6. 数据迁移、备份与升级

### 从开发机迁移

先停止开发机和服务器两端应用，备份原目录。将开发机**完整的 `data` 目录**复制到服务器安装目录下；不要复制 macOS 的 `.venv`、`node_modules`、Chromium 缓存。账号内模型设置随身份库迁移；开发机 `.env` 中的共享配置需手动填写到服务器 `.env`，不要公开发送密钥。

复制应在服务器首次安装之前完成，使安装器一并处理文件权限。若已经安装，停止并卸载应用服务、复制完整 `data`、重新执行 Install，再启动。已有账号直接登录；启动会按当前代码自动应用数据库迁移。此过程会保留旧 PDF，但不会把 macOS 专用 OCR 带到 Windows。

### 完整备份

等待当前任务完成后停止服务，再复制完整 `data` 和 `.env`。不要在写入期间直接复制 SQLite 数据库；本节通过停止服务保证一致性。以下目标目录应放在与安装目录不同的位置：

```powershell
.\stop_service.bat
$BackupPath = "D:\Backups\Resumia-" + (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Path $BackupPath | Out-Null
Copy-Item .\data (Join-Path $BackupPath 'data') -Recurse
Copy-Item .\.env (Join-Path $BackupPath '.env')
Copy-Item .\deploy\windows\ResumiaService.xml $BackupPath
.\start_service.bat
```

如果没有 D 盘，改成实际的备份位置。备份含个人资料与服务端 API Key，应保持仅管理员可读并另存可靠介质。公网代理的 `proxy\Caddyfile`、XML 以及 `runtime\caddy` 证书数据也应单独备份。

完整恢复：停止应用，将当前 `data` 另存副本，以备份的完整 `data` 和 `.env` 替换，再卸载、重新安装服务以确认权限。配合生成该备份时的应用版本恢复；新代码再次启动可能执行迁移。不要只恢复 `app.sqlite3` 而漏掉 `identity.sqlite3` 和 PDF/资料文件，也不要仅调低 SQLite 的版本号。

### 升级

1. 完整备份，停止应用；如使用代理，也停止代理。
2. 从旧目录执行下面的 Uninstall；使用代理时也在旧目录卸载代理。保留旧目录作为回退副本。
3. 将新安装包解压到新的独立目录，复制旧 `.env` 和完整 `data`，按需迁移服务 XML 的端口设置。
4. 在新目录执行 Install 和 `start_service.bat`。重新创建代理或调整代理路径后再启动代理。不要跨目录复用旧虚拟环境。
5. 验证旧账号登录、资料、历史 PDF、新 PDF。确认成功后再安排清理旧目录。

同一台服务器只注册一个 `Resumia` 服务，安装目录在注册后不能直接移动。升级失败时停止、卸载新服务，恢复完整备份和匹配的旧代码，再重新安装。

## 7. 卸载

管理员 PowerShell 执行：

```powershell
Set-Location "C:\Apps\Resumia"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\service.ps1 -Action Uninstall
```

这会停止并移除应用服务，保留 `data`、`.env`、日志和运行环境。代理需按第 5 节单独卸载。确认已备份并不再使用后，才手动删除安装目录和不需要的防火墙规则。

## 8. 常见问题与功能限制

| 现象 | 处理 |
| --- | --- |
| 提示管理员权限不足 | 右键 BAT 以管理员身份运行，或使用管理员 PowerShell |
| 提示服务属于另一个目录 | 回到原安装目录卸载服务，再在新目录安装 |
| 提示文件校验失败 | 重新解压干净的 ZIP，不要把开发机改动直接覆盖进发布包 |
| 安装下载失败 | 检查出站网络、代理和证书，再重新 Install；不要跳过 TLS 校验 |
| Chromium 无法启动 / PDF 生成失败 | 查看安装时的真实浏览器自检错误；确认系统版本、内存、运行库和浏览器文件权限 |
| 提示端口占用 | 用 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 找到占用进程；调整端口或停止冲突应用 |
| 服务启动后立即停止 | 查看 `logs`，检查 `.env`、数据权限、SQLite 迁移及 `runtime` 是否完整 |
| 服务显示 Running，但应用仍未就绪 | 可能正在升级数据库；查看日志，等待后重新运行启动 BAT；90 秒超时不等于服务已停止 |
| 本机能访问，外部不能访问 | 默认仅监听本机；检查 HTTPS 代理、域名、安全组、防火墙和证书 |
| 登录或保存返回 403 | `APP_ALLOWED_ORIGINS` 必须与浏览器实际 Origin 完全一致；修改后重启 |
| HTTPS 登录的 Cookie 没有 Secure | 检查代理传来的 `X-Forwarded-Proto` 及受信任代理 IP，清除旧会话后重新登录 |
| 公网返回 502 | 检查应用服务是否运行、代理目标端口是否与应用一致 |
| 停止后重启提示结果未知 | 在页面按提示显式恢复；不要删除数据库或盲目重复发模型请求 |

扫描 PDF 的 OCR 当前使用 macOS Vision / Swift，**Windows 不支持此功能**。请使用可选中文字的 PDF、DOCX 或粘贴履历。普通文本导入、搜索、每岗提问和简历 PDF 渲染仍走原有应用逻辑。不同系统的字体可能改变 PDF 排版；安装器验证基础 PDF 生成，正式使用前仍应下载一份自己的简历检查字体和分页。

## 9. 重新制作安装包与验证范围

在开发机准备 Node.js 20.19+、npm 和 Python 3.11+，从项目根目录执行：

```sh
python3 scripts/build_windows_package.py
```

Windows 开发机使用 `python scripts\build_windows_package.py`。脚本执行 `npm ci`、构建前端，下载固定版本的 WinSW 和 uv 并核对固定 SHA256，将应用源码、迁移文件、静态前端和部署脚本打入 `dist`，同时产生 ZIP 校验文件。包内不复制真实数据、`.env`、测试演示服务、测试截图、现有虚拟环境或 `node_modules`。npm 许可证单独保留。

若刚完成前端构建且未修改前端，可用 `--skip-frontend-build` 复用当前构建。下载工具缓存在 `.build\windows-tools`；其版本、下载地址与 SHA256 固定在构建脚本中。

本次 GitHub 发布准备在 macOS 上完成后端 194 项回归与前端构建，并从解压包验证首次账号设置、授权、静态资源及真实 Chromium PDF。两种发布包均核对了 ZIP 完整性、全部文件 SHA256、隐私排除和文档链接。详细结果及使用的本机依赖范围见包内 `docs/RELEASE_CHECKS.md`。

**尚未在真实 Windows 云服务器上执行 SCM 服务安装、LocalService 浏览器启动、重启自启或公网证书申请**。安装脚本会在服务器执行本机运行环境检查，首次部署后应再确认服务日志、Windows 重启后的状态和公网登录下载。安装包的制作不代表已部署到你的云服务器。
