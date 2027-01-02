<div align="center">

<img src="docs/images/banner.svg" width="100%" alt="Retrace — 本地优先的 shell 脚本与 cron 任务运行记录器">

<h2>跑完脚本，不用再翻终端记录</h2>

**Retrace 会记下脚本或定时任务每次运行的结果：成没成功、卡在哪一步、输出了什么、改了哪些文件。出问题时能定位，改完能从失败步骤重跑。**

**Windows 用户下载 `Retrace.exe` 双击就能用：中文界面，不用装 Python，也不用敲命令。数据只存在本机，默认脱敏常见密钥，还能一键导出离线报告。**

<p>
  <a href="https://github.com/Pomelo8023/retrace/releases/latest/download/Retrace.exe">
    <img src="https://img.shields.io/badge/Windows%20%E5%85%8D%E5%AE%89%E8%A3%85%E7%89%88-%E4%B8%8B%E8%BD%BD%20Retrace.exe-22c55e?style=for-the-badge&logo=windows&logoColor=white" alt="下载 Windows 版 Retrace.exe">
  </a>
  <a href="#start">
    <img src="https://img.shields.io/badge/%E6%96%B0%E6%89%8B-4%20%E6%AD%A5%E4%B8%8A%E6%89%8B-3b82f6?style=for-the-badge" alt="新手四步上手">
  </a>
</p>

<p>
  <a href="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml">
    <img src="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI">
  </a>
  <img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="MIT License">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-2d3748?style=flat-square" alt="Supported Platforms">
  <img src="https://img.shields.io/badge/%E7%95%8C%E9%9D%A2-%E4%B8%AD%E6%96%87-34d399?style=flat-square" alt="中文界面">
</p>

**适合：** 已经在用脚本、cron、计划任务或定时备份，希望快速知道“这次为什么失败、和上次有什么不同”的人。

<p>
  <strong><a href="#start">新手四步上手</a></strong>
  &nbsp;·&nbsp;
  <a href="#mobile">手机怎么用</a>
  &nbsp;·&nbsp;
  <a href="#界面预览">界面预览</a>
  &nbsp;·&nbsp;
  <a href="#功能一览">功能一览</a>
  &nbsp;·&nbsp;
  <a href="#命令行与高级用法">命令行</a>
  &nbsp;·&nbsp;
  <a href="#下载安装">下载安装</a>
  &nbsp;·&nbsp;
  <a href="#常见问题">常见问题</a>
  &nbsp;·&nbsp;
  <a href="README.en.md">English</a>
</p>

记录命令、耗时、退出码、日志与 SHA-256；支持运行对比、从失败步骤重跑、运行包导入导出、疑似密钥扫描脱敏和单文件离线报告，适用于 Windows / macOS / Linux。

<br>

<img src="docs/images/showcase-hero.png" width="100%" alt="Retrace 中文桌面控制台与手机只读查看器">

</div>

---

<a id="start"></a>

## 🪟 新手四步上手（Windows 桌面版）

> 适用系统：Windows 10 / 11（64 位）。运行环境已经打进 exe，电脑上不需要安装 Python、Node.js 或任何依赖。

1. **下载 exe**：打开 [GitHub Releases 最新版](https://github.com/Pomelo8023/retrace/releases/latest)，在 **Assets** 里点击 `Retrace.exe` 下载。
   也可以直接打开这个固定链接：<https://github.com/Pomelo8023/retrace/releases/latest/download/Retrace.exe>
2. **双击运行**：浏览器会自动打开中文桌面控制台（地址形如 `http://127.0.0.1:xxxxx/`）。首次打开首页顶部会有「第一次用？三步就够」的引导，照做即可，点「知道了」后不再出现。如果 Windows 弹出“已保护你的电脑”，点 **更多信息 → 仍要运行** 即可——这是未购买代码签名证书的开源 exe 的常见提示。桌面版已经打开时再次双击，会直接打开正在运行的页面，不会重复启动多个后台服务。
3. **先看示例**：点击 **打开示例运行记录**。里面内置了 3 次运行：一次通过、一次失败、一次重跑修复，左侧是运行列表，右侧能看步骤、日志、退出码、输入输出哈希和重跑来源。
4. **跑自己的任务**：回到首页，在 **写两行命令，立即运行** 里每一行填一条命令（例如 `echo 你好 > hello.txt`），需要时勾选 **隐私模式**（不保存输出日志），点 **开始运行并查看**；也可以在第 3 张卡片点 **选择文件夹并打开**（Windows 会弹出系统文件夹选择器），或直接粘贴已有项目文件夹路径。跑完后第 6 张卡片 **最近的运行** 会列出这次运行，点一下直接打开详情；任务结束会自动定位到本次运行，如果失败会直接打开失败步骤并标出失败信息，改好命令再点一次即可重试。下次双击 `Retrace.exe` 会自动回到上次打开的项目。用完后点首页右上角的 **退出桌面版**。

- **数据存在哪？** 只保存在你电脑的 `%LOCALAPPDATA%\Retrace\workspace`，不会上传到任何服务器。
- **为什么没有黑框框？** 桌面版使用 Windows 图形程序模式启动；运行记录、日志和查看器都在浏览器里用中文呈现。
- **不用时怎么退出？** 点控制台右上角“退出桌面版”。直接关闭浏览器标签页不会结束程序，下次双击 `Retrace.exe` 会重新打开控制台，并回到上次打开的项目；如果桌面版仍在运行，再次双击会直接打开已有页面。

<a id="self-use"></a>
### 🎯 想先给自己找个用途：每天备份一次“文档”

不用自己写脚本，仓库里带了一个现成示例 [`examples/daily-backup`](examples/daily-backup/README.md)：把“文档”文件夹里最近 24 小时改动过的文件复制到 `%USERPROFILE%\RetraceBackups`，并在本次运行记录里留下备份报告。

最快试法（Windows 桌面版）：

1. 在首页「写两行命令，立即运行」的任务名称里填 `每日文档备份`。
2. 命令框里粘贴：
   ```bat
   powershell -NoProfile -ExecutionPolicy Bypass -File "<你的 Retrace 项目目录>\examples\daily-backup\scripts\daily-backup.ps1"
   ```
3. 点「开始运行并查看」。运行成功后，打开本次运行记录就能看到复制了多少文件、跳过了哪些大文件、备份到了哪个时间目录；失败时会标出出错步骤。
4. 以后每天手动点一次即可；想每天自动跑，按 [`examples/daily-backup/README.md`](examples/daily-backup/README.md) 里的“计划任务”命令设置一次。

<a id="mobile"></a>

### 📱 手机怎么用

手机不需要安装 App，也不用注册账号，用系统浏览器就能只读查看运行记录：

1. 确保 **手机和电脑连接同一个 Wi-Fi**。
2. 在电脑的桌面控制台找到第 4 张卡片 **手机上也看一眼**，点击 **开启手机访问**，带临时访问令牌的链接会自动复制（形如 `http://192.168.x.x:xxxxx/?token=...`）。
3. 把链接发到手机（微信“文件传输助手”、备忘录等），用手机浏览器打开即可；首次打开会自动记住本次访问，之后可以正常查看运行列表、每一步日志和步骤详情。

> [!NOTE]
> 手机链接只在电脑的 Retrace 桌面版开着、且“手机访问”开启时有效，不是公网地址；**链接等同于临时密码，请只发给可信设备，不要转发到群里或公开分享**。关闭“手机访问”或退出桌面版后链接和已登录的访问都会失效，再次开启会生成新链接。请只在可信网络开启。手机端只能查看，不能新建或执行任务。若手机打不开，先确认电脑防火墙允许 Retrace 在“专用网络”通信，并确认使用的是刚复制的最新带令牌链接。

---

## 界面预览

### 桌面控制台 · 中文首页，六张卡片完成所有操作

<p align="center">
  <img src="docs/images/desktop-hub.png" width="960" alt="Retrace 中文桌面控制台：打开示例、写命令运行任务、打开已有项目、手机访问开关">
</p>

### 运行记录查看器 · 步骤时间线、标准输出与中文详情

<p align="center">
  <img src="docs/images/desktop-viewer.png" width="960" alt="Retrace 中文运行记录查看器：运行列表、步骤、执行命令、退出码、标准输出">
</p>

### 手机端 · 同一 Wi-Fi 下只读查看

<p align="center">
  <img src="docs/images/showcase-mobile.png" width="960" alt="手机适配预览：左侧桌面控制台，右侧中文只读运行记录查看器">
</p>

<details>
<summary><strong>展开查看：命令行演示与离线 HTML 报告</strong>（run / diff / rerun / report）</summary>

<br>

<p align="center">
  <img src="docs/images/showcase-terminal.png" width="900" alt="终端演示：run、diff、rerun、report 的实际输出">
</p>

<p align="center">
  <img src="docs/images/showcase-report.png" width="900" alt="中文离线 HTML 报告：无需服务端，内嵌运行记录与日志">
</p>

</details>

<sub>*以上界面预览使用仓库内置示例运行数据（`nightly-report`，共 3 次运行）在 Chromium 中渲染，不是原生真机实拍；实际界面以安装的版本为准。*</sub>

---

## 功能一览

桌面控制台、运行记录查看器与手机端共用同一套中文界面，布局随屏幕宽度自适应调整。

| 场景 | 核心能力 |
| :--- | :--- |
| **小白桌面版** | 双击 `Retrace.exe` 打开中文控制台；内置 3 次示例运行；不用命令行就能填写多步骤任务并运行；Windows 可直接用文件夹选择器打开已有项目，并自动记住上次项目；可一键开启手机只读访问；新增「定时运行与失败提醒」卡片，选好每天运行时间和通知地址就能生成 Linux cron / Windows 计划任务命令；首页 **最近的运行** 最多列出最近 50 条，支持按任务名 / 运行 ID / 失败步骤搜索、按通过 / 失败 / 运行中筛选、手动刷新、一键校验完整性、点一下直接打开，并汇总运行数、通过率、失败次数与最常失败步骤；失败步骤会明确标出，改命令即可重试；重复双击不会启动多个实例。 |
| **记录与追溯** | `retrace run` 按顺序执行步骤，失败即停；记录命令、耗时、退出码、stdout/stderr、声明的输入输出与 SHA-256，状态保存在 `.retrace/runs/<run-id>/`。不想写 manifest 时可直接用 `retrace record -- <命令>`（支持 `--name` / `--label` / `--redact` / `--no-logs` / `--dry-run`）记录一条命令。 |
| **对比与重跑** | 查看器内点击 **对比** 直接打开双运行对比页（标签变化、步骤增减、命令与日志摘要差异）；`retrace diff` 语义比较两次运行；`retrace rerun --from` 从指定步骤继续重跑，并记录重跑来源；`retrace export` 把整次运行打包成 zip，`retrace import` 安全导入运行包（桌面首页“最近的运行”卡片也支持“导入运行包…”直接选择 zip）。 |
| **运行完整性校验** | `retrace verify [run-id] [--json]` 重新计算运行记录中声明的输入/输出文件 SHA-256 与大小，校验 manifest、stdout/stderr 日志哈希以及 `.seal.json` 内容封条；全部一致返回 0，文件被改动、缺失、多余或路径异常时列出问题并返回 1，旧版本没有封条但内容一致的记录仍可校验。 |
| **分享与安全复核** | `retrace import` 校验运行包结构并拒绝路径穿越、绝对路径、符号链接、加密条目、重复路径和超大包；同名运行默认不覆盖，需显式 `--replace`。`retrace scan` 扫描已有运行记录里的疑似密钥（只显示文件、命中数量和规则名称，不打印密钥原文），`--fix` 可就地脱敏；终端 `retrace export` 发现疑似密钥时会在导出前提醒；`retrace report` 生成单文件离线报告。 |
| **标签与分支** | `retrace run --label KEY=VALUE`（或 `--tag`）给运行打标签；`retrace branch <run-id> --reason "..."` 从任意运行派生一次新运行并继承标签，记录 `parent_run_id` 与 `branch_reason`；`retrace list/search --label` 按标签过滤；`diff` 单独列出标签变化。 |
| **日志脱敏与隐私模式** | 默认对 GitHub / AWS / Slack / OpenAI 风格令牌、`Bearer`、URL 账号密码与 `password=/token=/secret=` 等赋值自动替换为 `[REDACTED]`；普通模式下命令运行期间按完整行/块流式脱敏后再写盘，步骤结束后再做一次完整扫描兜底；可用 `--redact <正则>` 或 manifest 的 `"redact"` 增加规则。更严格时使用 `retrace run --no-logs`、manifest `"record_logs": false` 或桌面版“隐私模式”复选框：不保存 stdout/stderr，仍保留命令、退出码、耗时、输入输出哈希与对比能力；查看器、离线报告和 MCP 会明确提示日志未保存。 |
| **自动重跑与补全** | `retrace watch retrace.json` 轮询监听 manifest、步骤 `inputs` 与 `--path` 文件，变化后自动重跑；`retrace completion bash\|zsh\|fish\|powershell` 输出对应 shell 的补全脚本。 |
| **搜索与整理** | `retrace search` 在运行 ID、命令、stdout、stderr 里全文搜索（分块流式读取完整日志，日志尾部和大文件不再有 256 KiB 盲区；可按状态 / 时间过滤、输出 JSON）；`retrace list --status/--limit/--json` 快速筛选；`retrace stats` 汇总成功率、失败步骤、耗时和磁盘占用（`--json` 供脚本读取）；`retrace prune --keep N --max-size 500MB` 按数量或总大小清理旧运行（默认先确认，脚本可加 `--yes`，`--dry-run` 只预览）；`retrace run --dry-run` 只打印执行计划，不运行任何命令。 |
| **失败分诊、通知与定时守护** | 失败时自动找同一任务上一次成功运行作为基线：`retrace last-good <run-id>` 直接查看差异，查看器失败运行详情新增「对比上次成功」按钮；`retrace report <run-id> --last-good --format md` 导出可贴 Issue 的 Markdown 故障报告（含失败步骤、命令、错误、日志尾部、基线对比与修复建议）。`retrace run/record/rerun/branch --notify URL` 或 manifest 顶层 `"notify"` 支持失败/恢复通知（HTTP/HTTPS webhook、Slack、Discord、ntfy）；`retrace guard retrace.json --max-age 26h --notify URL` 检查定时任务是否按时成功，配合 `retrace schedule retrace.json --at 03:00 --notify URL` 生成 Linux cron 与 Windows 计划任务命令，定时任务不再静默失败。 |
| **AI Agent 只读接口** | `retrace mcp --project .` 通过标准输入输出提供八个 MCP 工具：列出运行、读取详情、读取步骤日志（分页 / 末尾模式）、对比两次运行、搜索日志、失败上下文、校验运行完整性、运行统计；只读、不会执行命令，可直接配置到 Claude Code / Cursor / Codex 等支持 MCP 的客户端。`retrace mcp --project . --install` 会写入/合并项目级 `.mcp.json`（已有文件需 `--force`），一键接入支持项目级配置的客户端；仓库根目录还提供 `action.yml`，可在 GitHub Actions 中运行任务并自动上传离线报告与运行包。 |
| **本地中文查看器** | 深色玻璃拟态、中文界面：运行关键词搜索、状态与标签筛选、摘要卡、步骤时间线、日志/哈希/原始记录；日志支持搜索高亮、复制、自动换行切换，超过 2 MiB 时可在 **开头 / 末尾** 两个 2 MiB 窗口间切换；ZIP 导出、5 秒静默刷新与键盘快捷键。 |
| **离线 HTML 报告与对比** | `retrace report <run-id>` 生成单文件中文 HTML，内嵌运行记录与 stdout/stderr 日志（超长日志同样内嵌开头/末尾窗口并支持切换）；`retrace report <run-a> --compare <run-b>` 生成离线双运行对比报告，打开即自动显示对比弹窗，也可关闭弹窗后在左侧切换查看两次运行的完整记录；在线查看器的对比弹窗新增「导出对比报告」按钮，一键下载同样格式的 HTML。桌面版「最近的运行」也支持每条记录一键「导出报告」「校验完整性」，或点两次「加入对比」后导出离线对比报告，全程不用命令行。无需服务端或网络，双击即可打开，适合贴 Issue 或发给同事。 |
| **本地优先与零依赖** | 运行时只用 Python 标准库，不引入第三方依赖；数据只写入项目里的 `.retrace/`，不会上传到任何服务；`init` / `run` 会自动写入 `.retrace/.gitignore`，避免把可能含敏感日志的运行记录误提交进 Git。 |
| **新手体检** | `retrace doctor` 只读检查 Python、项目目录是否可写、`retrace.json` 是否有效、`.retrace` 与 `.gitignore` 状态、POSIX 下 `.retrace` 目录权限是否对其他用户开放、以及本地查看器端口是否被占用；全部通过返回 0，有失败返回 1，支持 `--json`。加 `--fix` 时只自动创建安全的 `.retrace/.gitignore` 并把过宽的 `.retrace` / `.retrace/runs` 权限收紧为 0700，不会改 manifest、命令或端口。 |
| **只读与最小暴露面** | 运行记录查看器只有 `GET` 接口，默认监听 `127.0.0.1`；桌面控制 API 只监听本机并用随机令牌校验；日志路径限制在运行目录内，单次上限 2 MiB，并带 CSP、`nosniff`、`X-Frame-Options: DENY` 等安全头；查看器与桌面控制台只接受 `localhost` 或 IP 字面量 Host，拒绝陌生域名以防 DNS rebinding。 |

> [!NOTE]
> **适用范围**：v0.12 面向线性 shell 步骤和 cron 任务，任一步失败即停止。它不是 DAG 工作流平台，不做并行调度、容器隔离、账号体系或 SaaS；重跑/分支是便捷重跑，不会恢复缺失输入，也不会撤销副作用。普通脱敏会在命令运行期间流式写入已脱敏日志，并在步骤结束后完整扫描兜底；跨行自定义规则或超长无换行分块仍可能在结束扫描前短暂出现原文，因此它不是隔离沙箱，高敏感任务请直接使用 `--no-logs` / `"record_logs": false`。

---

## 命令行与高级用法

Windows 桌面版不要求命令行；如果你是 Linux / macOS / WSL 用户，或想写进脚本，可以使用同一套能力的命令行。

环境要求：**Python 3.9+** 和 POSIX shell（Linux / macOS / WSL）。运行时零第三方依赖。

从仓库根目录直接跑示例：

```bash
python3 -m retrace --version
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace list --project examples/hello --status passed --limit 5
python3 -m retrace run examples/hello/retrace.json --dry-run
python3 -m retrace search "hello" --project examples/hello --since 7d
python3 -m retrace doctor --project examples/hello
python3 -m retrace stats --project examples/hello
python3 -m retrace prune --project examples/hello --keep 20 --max-size 500MB --dry-run
python3 -m retrace run examples/hello/retrace.json --label stage=first --tag team=core
python3 -m retrace list --project examples/hello --label stage=first
source <(python3 -m retrace completion bash)   # 可选：当前 bash 会话临时启用补全
python3 -m retrace ui --project examples/hello
```

默认会在 `http://127.0.0.1:8765/` 打开本地只读中文查看器。也可以启动与 Windows 桌面版相同的控制台：

```bash
python3 -m retrace desktop
```

完整走一遍 `diff → rerun → report`：

```bash
python3 -m retrace run examples/hello/retrace.json
RUN_A=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace run examples/hello/retrace.json
RUN_B=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
python3 -m retrace rerun "$RUN_A" --from summarize --project examples/hello --reason "只重跑汇总"
python3 -m retrace branch "$RUN_A" --project examples/hello --reason "尝试新的汇总逻辑" --label stage=experiment
python3 -m retrace report "$RUN_A" --project examples/hello -o retrace-report.html
python3 -m retrace report "$RUN_A" --compare "$RUN_B" --project examples/hello -o retrace-compare.html
python3 -m retrace export "$RUN_A" --project examples/hello -o run.zip
mkdir -p /tmp/hello-imported && python3 -m retrace import run.zip --project /tmp/hello-imported
python3 -m retrace scan --project examples/hello
```

### 标签、分支与双运行对比

```bash
# 给运行打标签（也可写在 retrace.json 顶层 "labels": {"env": "dev"}）
retrace run retrace.json --label stage=first --tag team=core

# 从某次运行派生新分支，默认继承父运行标签，可覆盖
retrace branch <run-id> --reason "调整参数后再试" --label stage=second

# 按标签筛选运行、搜索日志
retrace list --label stage=second
retrace search "error" --label env=dev

# 查看器内点“对比”（弹窗可一键导出离线对比报告），或命令行语义对比
retrace diff <left-run-id> <right-run-id>
```

- 分支运行记录 `parent_run_id`、`branch_reason` 与完整 `labels`；`rerun` 也支持 `--reason`、`--label/--tag`。
- 对比时标签变化单独列在 `label_changes`，不影响“步骤/命令/输出是否一致”的语义判定。

### 日志脱敏

内置规则在保存运行记录时自动处理常见密钥（GitHub token、AWS key、`sk-...`、`xox?-...`、`Bearer ...`、URL 中的 `user:pass@`、`password` / `token` / `secret` / `api_key` 等赋值）；日志里的 GBK 等非 UTF-8 字节会原样保留，不会在脱敏时被改写。需要额外规则时：

```bash
retrace run retrace.json --redact "CUSTOM_[A-Z0-9]{16}"
```

或在 `retrace.json` 顶层写 `"redact": ["CUSTOM_[A-Z0-9]{16}"]`。脱敏覆盖：命令、stdout/stderr 日志、错误信息、`cwd`、输入输出路径、项目名、标签、分支原因、`run.json` 与保存的 `manifest.json`。**边界**：普通模式会在命令执行期间按完整行/块流式脱敏后再写盘，并在步骤结束后再完整扫描一次兜底；跨行自定义规则或超长无换行分块仍可能在结束扫描前短暂出现原文。重跑/分支使用已脱敏的保存版 manifest，因此命令本身含密钥时重跑得到的命令会是 `[REDACTED]`；它是防误提交/误分享的保险，不是密钥保险箱。已有历史记录可用 `retrace scan` 复核，`retrace scan --fix` 可就地脱敏。

### 监听文件自动重跑与 shell 补全

```bash
# 监听 manifest、步骤声明的 inputs 以及额外路径；有变化就自动跑一遍
retrace watch retrace.json --interval 2 --run-immediately
retrace watch retrace.json --path src --path config.toml

# 生成补全脚本
retrace completion bash >> ~/.bashrc
retrace completion zsh >> ~/.zshrc
retrace completion fish > ~/.config/fish/completions/retrace.fish
retrace completion powershell | Out-File -Append $PROFILE
```

`watch` 默认忽略 `.git/`、`.retrace/`、`.venv/`、`node_modules/`、`build/`、`dist/` 等目录；尚不存在的已声明 `inputs` 也会被跟踪，文件创建后自动触发重跑；保存到一半的无效 manifest 等临时错误会打印提示并继续监听，不会让监听进程退出。`--max-runs N` 适合脚本测试，按 Ctrl+C 退出。

### 失败分诊、通知与定时守护

```bash
# 失败后直接看“上次成功是什么样”，并生成可贴 Issue 的 Markdown 报告
retrace last-good <run-id>
retrace report <run-id> --last-good --format md -o incident.md

# 失败/恢复时推送通知（可写进 manifest 顶层 "notify": "https://..." 或数组）
retrace run retrace.json --notify https://hooks.slack.com/services/...
echo "daily backup" | retrace record --project . --notify https://ntfy.sh/my-topic -- bash backup.sh

# 检查任务最近 26h 内是否成功；不成功返回 1 并可推送告警
retrace guard retrace.json --max-age 26h --notify https://ntfy.sh/my-topic

# 生成 Linux cron 和 Windows 计划任务命令（每天 03:00 运行，05:00 自动 guard）
retrace schedule retrace.json --at 03:00 --notify https://ntfy.sh/my-topic
```

通知只发送项目名、运行 ID、状态、失败步骤和错误摘要，不发送日志内容；网络失败不会影响运行记录本身。通知目标支持 `http://`、`https://` 和 `ntfy://host/topic`；Slack、Discord webhook 会自动使用对应消息格式。POSIX 系统上 `.retrace/` 目录会收紧为 0700，run JSON、日志和 manifest 副本为 0600。

### 给 AI 编程助手用：只读 MCP 服务

`retrace mcp --project <项目目录>` 通过 stdio 提供八个只读工具：`retrace_list_runs`、`retrace_get_run`、`retrace_read_log`、`retrace_diff_runs`、`retrace_search_runs`、`retrace_failure_context`、`retrace_verify_run`、`retrace_stats`。`retrace_read_log` 可按步骤 ID 或序号读取 stdout/stderr，支持 `offset` / `max_chars` 分页和 `tail` 末尾模式；`retrace_failure_context` 直接返回失败步骤、日志尾部、上次成功基线与差异摘要。它不会启动命令，也不会修改运行记录。

在支持 MCP 的客户端（Claude Code、Cursor、Codex 等）里添加：

```json
{
  "mcpServers": {
    "retrace": {
      "command": "retrace",
      "args": ["mcp", "--project", "/path/to/your/project"]
    }
  }
}
```

Windows 桌面版用户请使用控制台版 `retrace-cli.exe` 作为 `command`（例如 `C:\\path\\retrace-cli.exe`），不要用无控制台的 `Retrace.exe`，因为 MCP 需要标准输入输出。若使用源码运行，也可以填 `python3 -m retrace` 并把 `mcp`、`--project`、路径依次放进 `args`。

不想写 manifest，直接记录一条命令：

```bash
retrace record --project . -- echo "hello retrace"
retrace verify --project .
```

`retrace mcp --project . --install` 会写入项目级 `.mcp.json`（已存在时加 `--force` 合并更新 `retrace` 条目，不会删除其他 MCP 服务器）。

在 GitHub Actions 中自动留证，可参考仓库根目录的 `action.yml`：

```yaml
- uses: actions/checkout@v4
- uses: Pomelo8023/retrace@main
  with:
    manifest: retrace.json
```

任务失败时仍会保留并上传 `retrace-report.html`、`retrace-run.zip` 与运行日志，便于定位现场。

最小 `retrace.json`：

```json
{
  "name": "nightly-report",
  "env_allowlist": ["LANG"],
  "steps": [
    {
      "id": "collect",
      "run": "mkdir -p build && cp input.txt build/raw.txt",
      "inputs": ["input.txt"],
      "outputs": ["build/raw.txt"]
    },
    {
      "id": "summarize",
      "run": "wc -l < build/raw.txt > build/summary.txt",
      "inputs": ["build/raw.txt"],
      "outputs": ["build/summary.txt"]
    }
  ]
}
```

---

## 下载安装

### 方式一：Windows 一键版（新手推荐）

前往 [GitHub Releases 最新版](https://github.com/Pomelo8023/retrace/releases/latest)，下载 **`Retrace.exe`**（v0.4.0 起提供），双击即可，无需安装 Python。v0.5.0 起同一 Release 还提供 **`retrace-cli.exe`**（命令行 / 脚本 / MCP 控制台版），适合批处理、PowerShell、计划任务和 AI 助手接入。

- 免安装、免配置，单文件约 9 MB（内含 Python 运行环境与界面资源）；
- 桌面版首次启动会在 `%LOCALAPPDATA%\Retrace\workspace` 准备示例项目；
- 想彻底移除：退出桌面版后删除 `Retrace.exe` / `retrace-cli.exe` 和 `%LOCALAPPDATA%\Retrace` 文件夹即可。
- 每个 Release 同时附带 `SHA256SUMS.txt`，可用 `Get-FileHash <文件> -Algorithm SHA256` 对照核验下载完整性。
- 第一次打开如果见到“Windows 已保护你的电脑 / 未知发布者”，这是没有购买代码签名证书的开源 exe 的常见提示；请只从上面的官方 Releases 下载，核对文件来源后点 **更多信息 → 仍要运行**，不要为此关闭系统安全防护。

### 方式二：Python 安装包（Linux / macOS / WSL，或需要命令行的用户）

前往 [GitHub Releases 最新版](https://github.com/Pomelo8023/retrace/releases/latest)，在 **Assets** 中下载：

- `retrace_local-0.12.0-py3-none-any.whl` —— 安装包
- `retrace_local-0.12.0.tar.gz` —— 源码包

安装并验证：

```bash
python3 -m pip install retrace_local-0.12.0-py3-none-any.whl
retrace --version
retrace init ./demo
retrace run ./demo/retrace.json
retrace ui --project ./demo
```

### 方式三：从源码运行

```bash
git clone https://github.com/Pomelo8023/retrace.git
cd retrace
python3 -m retrace --version
```

或安装成可编辑的命令行工具：

```bash
python3 -m pip install -e .
retrace --version
```

| 平台 | 支持情况 | 说明 |
| :--- | :--- | :--- |
| **Windows 10/11** | 官方 CI 构建并冒烟测试 | 下载 `Retrace.exe` 双击即用，`retrace-cli.exe` 用于命令行 / 计划任务 / MCP；CI 使用 `windows-latest` 运行桌面测试、构建两个 exe 并分别冒烟测试。也可以继续使用 WSL + Python 包。 |
| **Linux** | 官方 CI 覆盖 | Ubuntu 24.04 × Python 3.9 / 3.10 / 3.11 / 3.12 全矩阵通过。 |
| **macOS** | 可用，独立冒烟 | POSIX shell；`retrace ui` 正常；仓库带独立的 macOS Python 3.12 冒烟工作流（手动/每周）。 |
| **Android / iOS** | 只读查看 | 不安装 App：同一 Wi-Fi 下用手机浏览器打开桌面版给出的链接即可查看；手机本身不能采集运行记录。 |

> [!TIP]
> **下载后建议校验 SHA256**：只从本项目 [GitHub Releases](https://github.com/Pomelo8023/retrace/releases) 获取可执行文件和安装包。每个 Release 附带 `SHA256SUMS.txt`，Windows PowerShell 可用 `Get-FileHash .\Retrace.exe -Algorithm SHA256` 对照核验。`retrace-local` 目前还没有发布到 PyPI，请先从 Releases 或源码安装。

---

## 常见问题

<details>
<summary><strong>我是新手，完全不会命令行，能用吗？</strong></summary>

<br>

能。Windows 用户下载 `Retrace.exe` 双击，浏览器打开中文控制台后：点一下按钮就能看内置示例；想运行自己的任务，只要在文本框里一行写一条命令（例如 `echo 你好 > hello.txt`、`dir`、`python --version`），点“开始运行并查看”即可。全程不需要打开终端或安装 Python。

</details>

<details>
<summary><strong>为什么 Windows 提示“已保护你的电脑”？</strong></summary>

<br>

因为 `Retrace.exe` 是开源项目免费构建的，没有购买昂贵的代码签名证书，Windows SmartScreen 会对新发布、下载量还不多的程序给出默认提醒。确认你是从本项目官方 Releases 下载后，点“更多信息 → 仍要运行”即可。如果你不放心，也可以按“方式三”从源码运行，或自行查看 `.github/workflows/release.yml` 中的构建脚本。

</details>

<details>
<summary><strong>Windows 双击后没反应，或浏览器没有自动打开怎么办？</strong></summary>

<br>

先确认下载的是 `Retrace.exe`（桌面版）且文件完整：PowerShell 运行 `Get-FileHash .\Retrace.exe -Algorithm SHA256` 对照 `SHA256SUMS.txt`。如果之前已经开着桌面版，先关闭旧窗口或任务栏里的旧进程再双击。仍无法打开时，用同一 Release 里的 `retrace-cli.exe` 在终端运行 `retrace-cli.exe desktop --no-open --port 8765`，终端会打印本地地址（例如 `http://127.0.0.1:8765/`），手动复制到浏览器打开；报错信息也会直接显示在终端里，便于排查。若浏览器打不开任何本地地址，检查安全软件是否拦截了回环地址或 8765 端口。

</details>

<details>
<summary><strong>日志超过 2 MiB 为什么只显示一段？怎么看完整日志？</strong></summary>

<br>

为避免浏览器一次加载超大日志，查看器每次最多读取 2 MiB，并在日志上方提供 **开头 / 末尾** 切换；离线报告也会内嵌这两段窗口。完整日志始终保存在运行目录的 `.retrace/runs/<run-id>/steps/.../stdout.log` 与 `stderr.log` 中，可用文本编辑器或 `tail` / `Get-Content -Tail` 打开。也可以在查看器里用“在日志里查找”定位关键词（只高亮当前显示的这一段），或开启自动刷新关闭时点刷新重新读取。

</details>

<details>
<summary><strong>某个 run.json 损坏了，会导致其他运行记录看不见吗？</strong></summary>

<br>

不会。列表、桌面首页与离线报告在读取运行记录时会跳过无法解析或校验失败的单个 `run.json`，其他运行照常显示；损坏运行的详情接口会返回错误，但不会拖垮整个查看器或桌面控制台。要修复时，打开对应 `.retrace/runs/<run-id>/run.json` 检查 JSON 是否完整；如果不需要这条记录，可在退出桌面版后手动删除该运行文件夹（删除前建议先备份）。

</details>

<details>
<summary><strong>怎么清理旧运行记录？会误删吗？</strong></summary>

<br>

用 `retrace prune`：先运行 `retrace prune --keep 20 --dry-run` 预览会删哪些记录；确认后运行 `retrace prune --keep 20`，终端会再次列出数量并要求输入 `yes` 确认。脚本 / 计划任务里可加 `--yes` 跳过交互确认。非交互环境没有 `--yes` 时会拒绝删除并提示，避免误清空。桌面版目前不提供删除按钮，需要清理时请用命令行；也可以手动备份或删除 `%LOCALAPPDATA%\Retrace\workspace\projects\<项目名>\.retrace\runs\` 下的运行目录。

</details>

<details>
<summary><strong>手机打不开链接怎么办？</strong></summary>

<br>

按顺序检查：① 手机和电脑是否连接同一个 Wi-Fi（不是手机流量）；② 电脑控制台第 4 张卡片是否显示“已开启”并且能看到最新的 `http://192.168.../?token=...` 链接；③ 是否把完整链接（包括 `?token=...`）发到了手机，旧链接在重新开启后可能失效；④ Windows 防火墙第一次弹窗时是否允许了“专用网络”；⑤ 部分公共 Wi-Fi 开启了“AP 隔离”，设备之间不能互访，可改用手机热点让电脑连接。手机端只读，链接不是公网地址、等同于临时密码，不要转发；关闭“手机访问”或退出桌面版后即失效。

</details>

<details>
<summary><strong>它和 Make / just / Task / cron 日志有什么区别？</strong></summary>

<br>

Make、just、Task 是任务运行器，擅长“把命令跑起来”；cron 只会留下零散日志或邮件。Retrace 不负责替代它们，而是给每次运行留下结构化现场：每一步的命令、耗时、退出码、stdout/stderr、声明的输入输出 SHA-256，以及一个可以浏览、对比、重跑和导出的运行历史。

</details>

<details>
<summary><strong>和 ocura-oss / backscroll / mise / RunWisp 这些同类项目比怎么样？</strong></summary>

<br>

- **ocura-oss**：同样是本地优先、零依赖的执行账本，偏重单条命令、分支/标签和观察值；Retrace 更偏“多步骤任务 + 可复现证据”，强在 Windows 双击桌面版、中文界面、离线报告、文件哈希 diff 和从失败步骤重跑。v0.5.0 起补齐只读 MCP 和运行搜索，v0.6.0 起也支持标签、分支谱系、日志脱敏、查看器内双运行对比和文件监听重跑；v0.7.0 补齐了类似 backscroll 的 Host 校验（防 DNS rebinding）和更完整的新手引导。
- **backscroll / broll / hx**：常驻 shell 记录器，自动记录你在终端敲的每条命令及输出并支持 SQLite 全文检索；backscroll 还提供默认脱敏、多格式导出、统计和 Host 头校验。Retrace 不接管 shell，只记录你显式声明的任务清单，换来更清晰的结构、输入输出哈希和可重跑步骤；查看器也采用 Host 白名单防止 DNS rebinding。
- **DevTape / Flightreel / Mindwalk**：偏 AI coding agent 会话录制与回放（网络/MCP 流量、token 成本、3D 代码地图等）；Retrace 不解析特定 Agent 的私有日志，更通用地记录任意本地任务。
- **mise / just / Task**：任务运行器，强在依赖图、缓存和并行；Retrace 是它们旁边的“黑匣子”，不替代任务定义，而是给每次运行留下可读、可比对、可分享的现场。
- **RunWisp / cron 管理器**：常驻守护进程和调度器，强在定时、重试、进程守护和 Web 面板；Retrace 不常驻后台、不做调度，适合已经在用 cron / systemd / 手动运行的脚本。

如果你只需要“给已有脚本或 cron 任务加一层可追溯记录，并且希望新手双击就能看”，Retrace 是最省事的选择；需要常驻调度或复杂依赖图时，可以把它和上面的工具组合使用。

</details>

<details>
<summary><strong>和 Snakemake / Nextflow / DVC / Dagster 有什么区别？</strong></summary>

<br>

这些是工作流平台，带 DAG、缓存、环境管理和调度器。Retrace 刻意更小：线性步骤、失败即停、零依赖、数据放在项目目录里，适合“不想上平台，只想给脚本套一个可读的本地黑匣子”的场景。

</details>

<details>
<summary><strong>会联网或上传我的数据吗？</strong></summary>

<br>

默认不会。运行记录写在项目的 `.retrace/runs/<run-id>/` 里，运行记录查看器默认只监听 `127.0.0.1`，离线报告是单个 HTML 文件。只有你显式配置 `--notify URL`、manifest `"notify"` 或 `guard --notify` 时，Retrace 才会向指定地址发送运行元数据摘要（项目名、运行 ID、状态、失败步骤、错误摘要，不含日志）；通知 URL 会保存在本次运行的 manifest 副本中，分享前请先检查并移除 webhook 密钥。手机访问只在你手动开启后，在当前局域网内临时提供只读页面，需要用带临时访问令牌的链接进入。注意：被执行的命令本身可能访问网络，这是脚本自己的行为；Retrace 自带的脱敏规则见上文，敏感项目仍建议在脚本里过滤输出并审查再分享。

</details>

<details>
<summary><strong>能从失败步骤继续跑吗？</strong></summary>

<br>

可以：`retrace rerun <run-id> --from <step-id-or-1-based-number>` 会复用原运行保存的 `manifest.json`，跳过前面的步骤，从指定步骤继续，并记录 `rerun_of`、`rerun_from`、`rerun_from_index`。这是便捷重跑，**不是隔离环境下的完整重放**：前面步骤产生的文件、已安装工具和外部服务都假设仍然有效。

</details>

<details>
<summary><strong>日志里可能包含密钥，怎么办？</strong></summary>

<br>

v0.6.0 起默认开启基础脱敏，会处理命令、stdout/stderr 日志、错误、`cwd`、输入输出路径、项目名、标签、分支原因、`run.json` 与保存的 `manifest.json` 中常见的 token / 密码模式；也可以用 `--redact` 或 manifest 的 `"redact"` 增加自定义规则。v0.7.0 起普通模式在命令运行期间按完整行/块流式脱敏后再写入日志文件，步骤结束后再完整扫描一次兜底；跨行自定义规则或超长无换行分块仍可能在结束扫描前短暂出现原文。需要更强保护时直接使用隐私模式：`retrace run --no-logs`、manifest `"record_logs": false`、`rerun` / `branch --no-logs` 或桌面版“隐私模式”复选框会直接丢弃子进程 stdout/stderr，不把原始日志写到磁盘，只保留命令、退出码、耗时、输入输出哈希与步骤状态。它不是沙箱也不是密钥保险箱：非常见格式的密钥需要自己写正则，`env_allowlist` 只记录变量是否存在及其值 SHA-256（低熵值可能被猜出，**不要把密钥放进去**）。分享运行目录、手机链接或 `report.html` 前建议先跑 `retrace scan --fix` 复核已有记录；需要严格保护输出内容时直接开启隐私模式，并在脚本里过滤敏感信息。

</details>

<details>
<summary><strong>为什么运行记录查看器是只读的？</strong></summary>

<br>

查看器的职责是回看和排障，不负责启动、编辑或删除运行。只读设计让攻击面更小，也避免“点错按钮把现场改了”。在桌面版里，启动任务、切换项目和开启手机访问都由只监听本机、带随机令牌的桌面控制台负责；命令行用户仍可用 `run` / `rerun` 等子命令。

</details>

<details>
<summary><strong>为什么不做拖拽编排、DAG、并行或容器隔离？</strong></summary>

<br>

这是有意的边界：Retrace 只做“记录、回看、对比、重跑、报告”，把工作流平台的复杂度留给 Snakemake、Nextflow、Dagster 等专业工具。完整边界见 [docs/non-goals.md](docs/non-goals.md)。

</details>

<details>
<summary><strong>进阶：Manifest 字段和运行目录长什么样？</strong></summary>

<br>

```json
{
  "name": "hello-retrace",
  "env_allowlist": ["LANG"],
  "steps": [
    {
      "id": "prepare",
      "run": "mkdir -p build && cp input.txt build/input.txt",
      "inputs": ["input.txt"],
      "outputs": ["build/input.txt"],
      "cwd": ".",
      "timeout_seconds": 60
    }
  ]
}
```

| 字段 | 必填 | 说明 |
| :--- | :--- | :--- |
| `name` | 是 | 项目/任务名，写入运行记录。 |
| `steps` | 是 | 线性步骤列表；按顺序执行，任一步失败即停止。 |
| `steps[].id` | 是 | 唯一步骤 ID，只允许字母、数字、`.`、`_`、`-`。 |
| `steps[].run` | 是 | 交给系统 shell 执行的命令。 |
| `steps[].inputs` | 否 | 运行前计算哈希的输入文件，相对于项目根目录。 |
| `steps[].outputs` | 否 | 运行后匹配并计算哈希的输出 glob。 |
| `steps[].cwd` | 否 | 工作目录，默认 `.`，不能跳出项目根目录。 |
| `steps[].timeout_seconds` | 否 | 正数单步超时；POSIX 上会结束整个进程组。 |
| `env_allowlist` | 否 | 只记录这些环境变量是否存在及其值 SHA-256。 |
| `record_logs` | 否 | 默认 `true`；设为 `false` 时不保存 stdout/stderr，只记录命令、退出码、耗时和输入输出哈希。也可用 `retrace run --no-logs` 临时覆盖。 |

运行目录结构：

```text
<project>/.retrace/runs/<run-id>/
├── run.json              # 状态、环境摘要、步骤、重跑元数据
├── manifest.json         # 本次运行使用的 manifest 副本
└── steps/
    └── 00-prepare/
        ├── meta.json     # 该步骤的完整记录
        ├── stdout.log
        └── stderr.log
```

`inputs`、`outputs`、`cwd` 都不能跳出项目根目录；声明输出匹配不到文件只记 warning，写入 `missing_outputs`，不让整次运行失败；输出匹配自动跳过 `.retrace/` 自身。

</details>

---

## 反馈与安全

- **使用问题或功能建议**：前往 [Issues](https://github.com/Pomelo8023/retrace/issues/new/choose) 选择模板提交；提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [docs/non-goals.md](docs/non-goals.md)。
- **错误反馈请附现场**：优先附上 `retrace report <run-id>` 生成的 `report.html`（先移除敏感信息）或相关 `run.json` / `meta.json`，并写明版本号、操作系统、复现步骤。没有上下文的问题很难定位。
- **安全漏洞**：请通过 [GitHub 私密安全报告](https://github.com/Pomelo8023/retrace/security/advisories/new) 提交，切勿在公开 Issue 中披露漏洞细节；也请先看 [SECURITY.md](SECURITY.md)。
- **贡献代码**：欢迎 Issue、文档修正、测试和 PR；CI 会跑单元测试、Windows exe 构建冒烟与 Ruff 检查。
- **关注更新**：查看 [Releases](https://github.com/Pomelo8023/retrace/releases) 与 [CHANGELOG.md](CHANGELOG.md)。如果这个工具对你有帮助，欢迎点一个 **Star** 支持项目。

---

## 免责声明

- Retrace **不是沙箱**：命令以当前用户权限执行，请只在可信脚本上使用。桌面版会在你确认后执行你填写的命令。
- 默认基础脱敏是尽力而为的保护；命令执行期间、未被规则覆盖的格式以及原始日志仍可能包含敏感信息，分享运行目录、手机只读链接或离线报告前请自行检查并脱敏。
- `rerun` 是便捷重跑，不会恢复缺失输入、回滚文件或撤销外部副作用。
- 手机访问仅面向同一可信局域网，用完请关闭。
- 本项目以 MIT 许可按“现状”提供，不承诺 100% 跨机器复现，也不对因使用本工具造成的损失承担责任。

## License

[MIT](LICENSE)