<div align="center">

<img src="docs/images/logo.svg" width="88" alt="Retrace 图标">

# Retrace

**本地优先的 shell 脚本与 cron 任务运行记录器**

给脚本或定时任务套一层轻量“黑匣子”：每次运行自动记下命令、耗时、退出码、stdout/stderr、声明的输入输出与 SHA-256；出问题能看清现场，能跟上一次运行对比，能从失败步骤重跑，也能导出单文件 HTML 报告发给别人。

<p>
  <a href="https://github.com/Pomelo8023/retrace/releases/latest">
    <img src="https://img.shields.io/github/v/release/Pomelo8023/retrace?style=flat-square&color=22c55e&label=Latest%20Release" alt="Latest Release">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/releases">
    <img src="https://img.shields.io/github/downloads/Pomelo8023/retrace/total?style=flat-square&color=3b82f6&label=Downloads" alt="Total Downloads">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/stargazers">
    <img src="https://img.shields.io/github/stars/Pomelo8023/retrace?style=flat-square&color=f59e0b&label=Stars" alt="GitHub Stars">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml">
    <img src="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI">
  </a>
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20WSL-2d3748?style=flat-square" alt="Supported Platforms">
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/runtime%20dependencies-0-22c55e?style=flat-square" alt="Zero Runtime Dependencies">
  <img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="MIT License">
</p>

<p>
  <strong><a href="#下载安装">立即安装</a></strong>
  &nbsp;·&nbsp;
  <a href="#界面预览">界面预览</a>
  &nbsp;·&nbsp;
  <a href="#功能一览">功能一览</a>
  &nbsp;·&nbsp;
  <a href="#快速开始">快速开始</a>
  &nbsp;·&nbsp;
  <a href="#常见问题">常见问题</a>
  &nbsp;·&nbsp;
  <a href="README.en.md">English</a>
</p>

<br>

<img src="docs/images/showcase-hero.png" width="960" alt="Retrace 主视觉：桌面端 Trace Viewer 与移动端响应式界面">

</div>

---

## 功能一览

桌面端与移动端共用一套响应式只读界面，布局随屏幕宽度自适应调整。

| 场景 | 核心能力 |
| :--- | :--- |
| **记录与追溯** | `retrace run` 按顺序执行步骤，失败即停；记录命令、耗时、退出码、stdout/stderr、声明的输入输出与 SHA-256，状态保存在 `.retrace/runs/<run-id>/`。 |
| **对比与重跑** | `retrace diff` 语义比较两次运行；`retrace rerun --from` 从指定步骤继续重跑，并记录重跑来源；`retrace export` 把整次运行打包成 zip。 |
| **本地 Trace Viewer** | `retrace ui` 启动本地只读查看器：深色玻璃拟态、运行搜索/状态筛选、摘要卡、步骤时间线、日志/哈希/原始记录、ZIP 导出、5 秒静默刷新与键盘快捷键。 |
| **离线 HTML 报告** | `retrace report` 生成单文件 HTML，内嵌运行记录与 stdout/stderr 日志；无需服务端或网络，双击即可打开，适合贴 Issue 或发给同事。 |
| **本地优先与零依赖** | 运行时只用 Python 3.9+ 标准库，不引入第三方依赖；数据只写入项目里的 `.retrace/`，不会上传到任何服务。 |
| **只读与最小暴露面** | UI 只有 `GET` 接口，默认监听 `127.0.0.1`；日志路径限制在运行目录内，单次上限 2 MiB，并带 CSP、`nosniff`、`X-Frame-Options: DENY` 等安全头。 |

> [!NOTE]
> **适用范围**：v0.3 面向线性 shell 步骤和 cron 任务，任一步失败即停止。它不是 DAG 工作流平台，不做并行调度、容器隔离、账号体系或 SaaS；重跑是便捷重跑，不会恢复缺失输入，也不会撤销副作用。

---

## 界面预览

### 桌面端 · 失败现场、四步流水线与重跑徽章

<p align="center">
  <img src="docs/images/showcase-desktop.png" width="960" alt="桌面端 Trace Viewer 展示失败运行、四步流水线、重跑徽章，右下角叠加终端里的 rerun 与 report 命令">
</p>

### 移动端 · 实时查看与离线报告双屏

<p align="center">
  <img src="docs/images/showcase-mobile.png" width="960" alt="移动端双屏：左侧实时 Trace Viewer，右侧离线 HTML 报告">
</p>

<details>
<summary><strong>展开查看：终端一屏演示与离线 HTML 报告</strong>（run / diff / rerun / report）</summary>

<br>

<p align="center">
  <img src="docs/images/showcase-terminal.png" width="900" alt="终端演示：run、diff、rerun、report 的实际输出">
</p>

<p align="center">
  <img src="docs/images/showcase-report.png" width="900" alt="离线 HTML 报告：无需服务端，内嵌运行记录与日志">
</p>

</details>

<sub>*以上界面预览基于本地示例运行数据（`nightly-report`，共 3 次运行）在 Chromium 中渲染，不是原生真机实拍；实际界面以安装的版本为准。*</sub>

---

## 快速开始

环境要求：**Python 3.9+** 和 POSIX shell（Linux / macOS / WSL）。运行时零第三方依赖。

从仓库根目录直接跑示例：

```bash
python3 -m retrace --version
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace list --project examples/hello
python3 -m retrace ui --project examples/hello
```

默认会在 `http://127.0.0.1:8765/` 打开本地只读 Trace Viewer。

完整走一遍 `diff → rerun → report`：

```bash
RUN_A=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace run examples/hello/retrace.json
RUN_B=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
python3 -m retrace rerun "$RUN_A" --from summarize --project examples/hello
python3 -m retrace report "$RUN_A" --project examples/hello -o retrace-report.html
```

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

### 方式一：下载 Release 包（推荐）

前往 [GitHub Releases 最新版](https://github.com/Pomelo8023/retrace/releases/latest)，在 **Assets** 中下载：

- `retrace_local-0.3.0-py3-none-any.whl` —— 安装包（38.7 KB）
- `retrace_local-0.3.0.tar.gz` —— 源码包（56.7 KB）

然后安装并验证：

```bash
python3 -m pip install retrace_local-0.3.0-py3-none-any.whl
retrace --version
retrace init ./demo
retrace run ./demo/retrace.json
retrace ui --project ./demo
```

也可以直接安装 latest 链接：

```bash
python3 -m pip install "https://github.com/Pomelo8023/retrace/releases/latest/download/retrace_local-0.3.0-py3-none-any.whl"
```

### 方式二：从源码运行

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
| **Linux** | 官方 CI 覆盖 | Ubuntu 24.04 × Python 3.9 / 3.10 / 3.11 / 3.12 全矩阵通过。 |
| **macOS** | 可用，独立冒烟 | POSIX shell；`retrace ui` 正常；仓库带独立的 macOS Python 3.12 冒烟工作流（手动/每周）。 |
| **Windows** | 建议 WSL | 原生 Windows 尚未纳入 CI；请在 WSL 中按 Linux 方式使用。 |
| **Android / iOS** | 不支持 | Trace Viewer 是响应式网页，但记录运行需要本机 Python，不能在手机上直接采集。 |

> [!TIP]
> **下载后建议校验 SHA256**：只从本项目 [GitHub Releases](https://github.com/Pomelo8023/retrace/releases) 获取安装包；发布页每个资产都列出 SHA256。校验命令：`sha256sum retrace_local-0.3.0-py3-none-any.whl`（macOS 用 `shasum -a 256 retrace_local-0.3.0-py3-none-any.whl`）。`retrace-local` 目前还没有发布到 PyPI，请先从 Releases 或源码安装。

---

## 常见问题

<details>
<summary><strong>它和 Make / just / Task / cron 日志有什么区别？</strong></summary>

<br>

Make、just、Task 是任务运行器，擅长“把命令跑起来”；cron 只会留下零散日志或邮件。Retrace 不负责替代它们，而是给每次运行留下结构化现场：每一步的命令、耗时、退出码、stdout/stderr、声明的输入输出 SHA-256，以及一个可以浏览、对比、重跑和导出的运行历史。

</details>

<details>
<summary><strong>和 Snakemake / Nextflow / DVC / Dagster 有什么区别？</strong></summary>

<br>

这些是工作流平台，带 DAG、缓存、环境管理和调度器。Retrace 刻意更小：线性步骤、失败即停、零依赖、数据放在项目目录里，适合“不想上平台，只想给脚本套一个可读的本地黑匣子”的场景。

</details>

<details>
<summary><strong>会联网或上传我的数据吗？</strong></summary>

<br>

不会。Retrace 不发起任何网络请求：运行记录写在项目的 `.retrace/runs/<run-id>/` 里，Trace Viewer 默认只监听 `127.0.0.1`，离线报告是单个 HTML 文件。注意：被执行的命令本身可能访问网络，这是脚本自己的行为。

</details>

<details>
<summary><strong>能从失败步骤继续跑吗？</strong></summary>

<br>

可以：`retrace rerun <run-id> --from <step-id-or-1-based-number>` 会复用原运行保存的 `manifest.json`，跳过前面的步骤，从指定步骤继续，并记录 `rerun_of`、`rerun_from`、`rerun_from_index`。这是便捷重跑，**不是隔离环境下的完整重放**：前面步骤产生的文件、已安装工具和外部服务都假设仍然有效。

</details>

<details>
<summary><strong>日志里可能包含密钥，怎么办？</strong></summary>

<br>

Retrace 不会自动脱敏。日志、命令和离线报告都可能包含原始输出；`env_allowlist` 只记录变量是否存在及其值 SHA-256，但低熵值仍可能被猜出，**不要把密钥放进去**。分享运行目录或 `report.html` 之前请先人工检查；需要严格脱敏时，先在脚本里过滤输出。

</details>

<details>
<summary><strong>为什么 Trace Viewer 是只读的？</strong></summary>

<br>

查看器的职责是回看和排障，不负责启动、编辑或删除运行。只读设计让攻击面更小，也避免“点错按钮把现场改了”。启动、重跑和删除都留在命令行里，便于审计和脚本化。

</details>

<details>
<summary><strong>支持 Windows 吗？</strong></summary>

<br>

目前正式测试的是 Linux；macOS 有独立冒烟工作流；原生 Windows 尚未纳入 CI。Windows 用户建议使用 WSL，按 Linux 方式安装和运行。由于运行时只依赖 Python 标准库，理论上任何带 POSIX shell 的环境都可以尝试运行。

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
- **贡献代码**：欢迎 Issue、文档修正、测试和 PR；CI 会跑 31 个单元测试与 Ruff 检查。
- **关注更新**：查看 [Releases](https://github.com/Pomelo8023/retrace/releases) 与 [CHANGELOG.md](CHANGELOG.md)。如果这个工具对你有帮助，欢迎点一个 **Star** 支持项目。

---

## 免责声明

- Retrace **不是沙箱**：命令以当前用户权限执行，请只在可信脚本上使用。
- 日志、命令和离线报告可能包含原始输出与敏感信息，分享前请自行检查并脱敏。
- `rerun` 是便捷重跑，不会恢复缺失输入、回滚文件或撤销外部副作用。
- 本项目以 MIT 许可按“现状”提供，不承诺 100% 跨机器复现，也不对因使用本工具造成的损失承担责任。

## License

[MIT](LICENSE)