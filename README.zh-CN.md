# Retrace

**给 shell 脚本和 cron 任务用的本地优先运行记录器与 Trace 查看器。**

[English](README.md) | 简体中文

[![CI](https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml)
[![GitHub release](https://img.shields.io/github/v/release/Pomelo8023/retrace?include_prereleases&sort=semver)](https://github.com/Pomelo8023/retrace/releases)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://github.com/Pomelo8023/retrace)
[![Runtime dependencies: 0](https://img.shields.io/badge/runtime%20dependencies-0-22c55e)](https://github.com/Pomelo8023/retrace)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Retrace 给脚本或定时任务套一层轻量“黑匣子”：每次运行都记下命令、耗时、退出码、stdout/stderr、声明的输入输出及 SHA-256。出问题时能看清现场，能跟上一次运行对比，能从失败步骤重跑，也能导出单文件 HTML 报告发给别人。

当前版本：**v0.3.0**（早期 alpha）。运行时零第三方依赖，只用 Python 3.9+ 标准库。

[仓库](https://github.com/Pomelo8023/retrace) · [问题反馈](https://github.com/Pomelo8023/retrace/issues) · [版本发布](https://github.com/Pomelo8023/retrace/releases)

![Retrace Trace Viewer 界面预览](docs/preview.svg)

## 能做什么

- `retrace init`：生成最小 `retrace.json` 模板。
- `retrace run <manifest>`：按顺序执行步骤，失败即停，写入 `.retrace/runs/<run-id>/`。
- `retrace list`：列出历史运行。
- `retrace show <run-id>`：查看步骤、耗时、退出码、日志、输入输出哈希。
- `retrace diff <left> <right>`：语义对比两次运行（命令、状态、日志、产物、环境）；耗时差异单独列出。
- `retrace rerun <run-id> --from <step>`：用保存的 manifest 从指定步骤重跑。
- `retrace export <run-id>`：把运行目录打包成 zip。
- `retrace report <run-id>`：生成单文件离线 HTML 报告，浏览器直接打开。
- `retrace ui`：启动本地只读 Trace Viewer，支持玻璃拟态界面、搜索筛选、步骤时间线、日志、哈希和 zip 导出。

查看器刻意保持只读：不会启动、编辑或删除任何运行。

## 快速开始

环境要求：Python 3.9+ 和 POSIX shell；运行时零第三方依赖。

```bash
git clone https://github.com/Pomelo8023/retrace.git
cd retrace
python3 -m retrace --version
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace list --project examples/hello
python3 -m retrace ui --project examples/hello
```

或者安装 `retrace` 命令：

```bash
pip install -e .
retrace init /tmp/retrace-demo
retrace run /tmp/retrace-demo/retrace.json
retrace list --project /tmp/retrace-demo
```

`retrace-local` 目前还没发到 PyPI，请先从本仓库安装。

完整走一遍演示流程：

```bash
RUN_A=$(retrace list --project examples/hello | awk 'NR==2 {print $1}')
retrace run examples/hello/retrace.json
RUN_B=$(retrace list --project examples/hello | awk 'NR==2 {print $1}')
retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
retrace report "$RUN_A" --project examples/hello -o retrace-report.html
retrace rerun "$RUN_A" --from summarize --project examples/hello
```

## Manifest 格式

`retrace.json` 放在项目根目录：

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
| --- | --- | --- |
| `name` | 是 | 项目/任务名，写入运行记录。 |
| `steps` | 是 | 线性步骤列表；v0.3 按顺序执行，任一步失败即停止。 |
| `steps[].id` | 是 | 唯一步骤 ID，只允许字母、数字、`.`、`_`、`-`。 |
| `steps[].run` | 是 | 交给系统 shell 执行的命令。 |
| `steps[].inputs` | 否 | 运行前计算哈希的输入文件，相对于项目根目录。 |
| `steps[].outputs` | 否 | 运行后匹配并计算哈希的输出 glob。 |
| `steps[].cwd` | 否 | 工作目录，默认 `.`，不能跳出项目根目录。 |
| `steps[].timeout_seconds` | 否 | 正数单步超时；POSIX 上会结束整个进程组。 |
| `env_allowlist` | 否 | 只记录这些环境变量是否存在及其值 SHA-256；**不要把密钥放进去**。 |

约定：

- 项目根目录 = `retrace.json` 所在目录；状态保存在 `.retrace/`。
- `inputs`、`outputs`、`cwd` 都不能跳出项目根目录。
- 输出匹配不到文件只记 warning，写入 `missing_outputs`，不让整次运行失败。
- 输出匹配自动跳过 `.retrace/` 自身。
- 命令通过 shell 执行，所以管道、重定向、`&&` 都能用。

## 运行目录结构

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

每个步骤记录时间戳、耗时、状态、退出码、错误、stdout/stderr 路径、输入输出文件记录（路径、字节数、SHA-256）和 `missing_outputs`。

## Diff

```bash
retrace diff <left-run-id> <right-run-id> [--project DIR] [--json]
```

`retrace diff` 会比较：

- 运行状态、项目名、Retrace 版本；
- 环境摘要（`platform`、`system`、`python_version`、`shell`、allowlist 环境变量哈希）；
- 新增/删除的步骤；
- 同名步骤的状态、命令、cwd、退出码、错误、stdout/stderr 摘要、声明的输入输出、缺失输出模式。

耗时差异放在 `timing` 里，**不**让两次运行判定为“不一致”；其他语义差异都会。

退出码：`0` 一致，`1` 有差异，`2` 出错。

## 从指定步骤重跑

```bash
retrace rerun <run-id> --from <step-id-or-1-based-number> [--project DIR]
```

Retrace 会复制原运行保存的 `manifest.json`，跳过之前的步骤，把指定步骤及其后续步骤作为一次新运行执行。新 `run.json` 会记录：

- `rerun_of`：原 run ID；
- `rerun_from`：起始步骤 ID；
- `rerun_from_index`：manifest 中的零基索引。

这是便捷重跑，**不是隔离环境下的完整重放**：前面步骤产生的文件、已安装工具和外部服务都假设仍然有效；它不会恢复缺失输入，也不会撤销副作用。

## 离线 HTML 报告

```bash
retrace report <run-id> [--project DIR] [-o report.html]
```

生成一个自包含 HTML 文件，内嵌运行记录和 stdout/stderr 日志；用 `file://` 直接打开，不需要服务或网络。每路日志上限 2 MiB，完整日志仍在运行目录里。

报告包含原始命令输出，分享前请当作日志包检查。

## 本地只读 Trace Viewer

```bash
retrace ui --project examples/hello
```

默认打开 `http://127.0.0.1:8765/`。

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--project` | `.` | 项目根目录；读取其 `.retrace/runs/`。 |
| `--host` | `127.0.0.1` | 监听地址；默认只允许本机访问。 |
| `--port` | `8765` | 监听端口；传 `0` 让系统分配空闲端口。 |
| `--no-open` | 关闭 | 不自动打开浏览器。 |
| `--verbose` | 关闭 | 打印 HTTP 请求日志。 |

页面支持运行搜索/状态筛选、摘要卡、步骤时间线、stdout/stderr 标签、输入输出哈希、原始 JSON、zip 导出、5 秒静默刷新、hash 路由、`/` 聚焦搜索、`Esc` 退出搜索。重跑记录会显示来源徽章。

UI 服务只有 `GET` 接口；日志路径限制在运行目录内，单次最多 2 MiB；响应带 CSP、`nosniff`、`X-Frame-Options: DENY`、`no-referrer`、`no-store`。

## 安全与隐私

- Retrace 不是沙箱：命令以当前用户权限执行。
- 日志和命令可能包含敏感信息；Retrace 不会自动脱敏。
- `env_allowlist` 只记录存在性和 SHA-256，但低熵值仍可能被猜出；不要把密钥放进去。
- UI 默认监听 `127.0.0.1`；改成非 loopback 地址会打印警告，不要暴露到不可信网络。
- 离线报告内嵌原始日志，只发给应该看到这些日志的人。

## 测试

```bash
python3 -m unittest discover -s tests -v
python3 -m ruff check .
python3 -m ruff format --check .
```

开发与发布流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 和同类项目怎么区分？

- **just / Task / Make**：成熟的任务运行器，但不会为每次运行保存 stdout/stderr、退出码、产物哈希和可浏览的历史。
- **Snakemake / Nextflow / DVC / Dagster**：带 DAG、缓存、环境和调度器的工作流平台。Retrace 刻意更小：线性步骤，不做调度器，不做容器运行时。
- **AI Agent 飞行记录器**：捕获 prompt、HTTP/MCP 调用、签名证据和回放。Retrace 专注普通 shell 脚本和 cron 任务。

Retrace 适合“不想上工作流平台，只想给脚本套个可读的本地黑匣子”的场景。

## 状态与不做的事

Retrace 仍是早期项目。它不是工作流平台、容器运行时、AI Agent 可观测套件，也不是审计级证据系统。

不做：

- 不做拖拽式编排或能修改状态 Web 控制台；
- 不做 DAG、并行、重试策略或分布式 worker；
- 不做容器隔离或完整环境快照；
- 不做账号、SaaS、团队权限；
- 不内置大模型/Agent 运行时；
- 不承诺 100% 跨机器复现。

完整边界见 [docs/non-goals.md](docs/non-goals.md)。

## 路线图

近期候选：

1. 导出和报告生成前的敏感信息扫描/脱敏。
2. 输入输出快照或内容寻址存储。
3. UI 中查看两次运行 diff。
4. 加强 Windows/macOS 覆盖，并推进单二进制。
5. 发布 PyPI 包与签名 release。

## License

[MIT](LICENSE)