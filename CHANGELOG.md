# Changelog

## 0.6.2

产品可靠性与 AI Agent 体验优化：

- **MCP 只读日志工具**：新增 `retrace_read_log`，AI 助手可按步骤 ID 或 1-based 序号读取 stdout/stderr，支持 `offset` / `max_chars` 分页与 `tail` 末尾模式；单次读取上限 2 MiB，避免长日志尾部报错被截断。只读边界不变，不会执行命令。
- **watch 抗临时错误**：监听期间遇到 manifest 尚未保存完整（无效 JSON）或运行错误时不再直接退出，而是输出错误提示并继续监听；新增 `on_error` 回调供 SDK / 脚本使用，下一次保存有效后仍会自动重跑。
- **大日志流式脱敏**：日志不超过 8 MiB 时保持整篇处理（保留跨行自定义正则）；超过 8 MiB 时逐行流式处理，避免读取超大日志占用过多内存，同时继续保留 GBK 等非 UTF-8 原始字节。
- **Windows 任务目录兜底**：桌面版“写两行命令”对 `CON`、`NUL`、`COM1`、`LPT9` 等 Windows 保留设备名自动追加 `-task` 后缀，避免创建任务文件夹失败。
- 版本升级到 0.6.2；新增 3 个回归测试（大日志流式脱敏、watch 临时错误恢复、Windows 保留名），全套 55 个测试通过；Ruff 检查与格式检查通过。

## 0.6.1

稳定性与边界修复版本：

- 修复 zsh 补全脚本输出字面量 `{{` / `}}` 导致语法错误的问题；补齐 bash / zsh / fish / PowerShell 的分命令选项补全，避免不同子命令之间串用参数。
- 修复日志脱敏会损坏非 UTF-8 或二进制日志的问题：`redact_file` 改用 `surrogateescape` 保留原始字节，无匹配时不再重写文件；GBK 等输出与混合密钥文本都能安全处理。
- 扩大脱敏覆盖：项目名、`manifest_path`、`cwd`、环境摘要、输入输出路径与 `missing_outputs` 一并脱敏，使 `run.json` / `meta.json` / 保存的 manifest 与文档承诺一致。
- `watch` 现在会追踪尚不存在的已声明 `inputs` 与 `--path` 文件，创建后自动触发重跑。
- 修复 `run --dry-run` 不显示 `timeout_seconds`、不校验 `--label` / `--redact` 的问题，并展示合并后的标签。
- 修正 README：离线报告不提供在线对比、快速上手移除阻塞的 watch 示例、修正 bash 补全加载方式与首次 diff 示例的运行顺序。
- 版本升级到 0.6.1；新增 5 个回归测试（非 UTF-8 脱敏、路径脱敏、缺失输入 watch、补全脚本有效性与分命令选项、dry-run 校验），全套 52 个测试通过；Ruff 检查与格式检查通过。

## 0.6.0

把同类项目里成熟、但 Retrace 还缺的四项能力补齐，做成开箱即用的产品能力：

- **运行标签与分支谱系**：`run` / `rerun` 支持 `--label KEY=VALUE`、`--tag`；manifest 顶层支持 `labels`；新增 `retrace branch <run-id> --reason "..."` 从任意运行派生新运行并继承标签，记录 `parent_run_id`、`branch_reason`；`list` / `search` 支持 `--label` 过滤；`diff` 单独输出 `label_changes` 且不影响语义一致性判定。
- **日志自动脱敏**：新增 `retrace/redact.py`，内置 GitHub / AWS / Slack / OpenAI 风格令牌、`Bearer`、URL 账号密码与 `password/token/secret/api_key` 赋值规则；支持 `--redact <正则>` 与 manifest `"redact"`；命令、stdout/stderr、错误、`run.json` 与保存的 `manifest.json` 自动替换为 `[REDACTED]`。注意是步骤结束后的写回脱敏，不是执行沙箱。
- **查看器双运行对比**：本地只读查看器与桌面版新增 `GET /api/runs/<left>/diff/<right>` 只读接口与“对比”弹层，直接展示标签变化、运行信息变化、环境变化、步骤增减、命令/日志摘要差异与耗时变化；运行头部展示标签、父运行与分支原因。离线 HTML 报告同步展示标签，不提供在线对比。
- **监听自动重跑与 shell 补全**：新增 `retrace watch [retrace.json]`，轮询 manifest、步骤 `inputs` 与 `--path` 文件，变化后自动重跑（`--interval`、`--run-immediately`、`--max-runs`）；新增 `retrace completion bash|zsh|fish|powershell`。
- 版本升级到 0.6.0；新增 `tests/test_v06_features.py`（6 个测试：标签过滤与校验、分支谱系、脱敏、watch、补全、查看器 diff 接口），全套 47 个测试通过；README / SECURITY 补充新能力与边界说明。

## 0.5.0

向同类优秀开源项目取长补短，把 Retrace 补成更完整的产品：

- 新增 `retrace search <关键词>`：在运行 ID、步骤 ID、命令、stdout、stderr 里全文搜索，支持 `--status`、`--since 30m/24h/7d/ISO 日期`、`--limit`、`--context`、`--json`，不依赖外部服务或索引。
- 新增只读 MCP 服务 `retrace mcp --project <目录>`：通过 stdio 向 Claude Code、Cursor、Codex 等客户端提供 `retrace_list_runs`、`retrace_get_run`、`retrace_diff_runs`、`retrace_search_runs`，仅读取本地记录，不执行命令。
- 新增 `retrace run --dry-run`：只打印步骤执行计划，不执行命令、不写运行记录。
- 新增 `retrace list --status/--limit/--json` 与 `retrace prune --keep N [--dry-run] [--json]`，方便脚本集成与清理旧运行。
- `init` 与 `run` 自动写入 `.retrace/.gitignore`，默认避免把可能含敏感信息的运行日志提交进 Git；不覆盖用户已有文件。
- Windows 发布包新增控制台版 `retrace-cli.exe`（`Retrace.exe` 仍为双击即用的桌面版），用于 PowerShell、计划任务、批处理与 MCP；Release 同时生成 `SHA256SUMS.txt`。
- 新增 `tests/test_product_features.py`（6 个测试），覆盖搜索、清理、dry-run、列表过滤、状态目录 .gitignore 与 MCP 协议；全套测试 41 个通过。
- README 增加与 ocura-oss、backscroll、mise、RunWisp 等同类项目的定位对比，以及 MCP 配置说明；版本升级到 0.5.0。

## 0.4.0

小白也能直接用的中文桌面版：

- 新增 `retrace desktop` 与 PyInstaller 入口 `retrace_desktop.py`：Windows 单文件 `Retrace.exe` 双击即用，自带运行环境，不需要安装 Python 或敲命令。
- 新增中文桌面首页（`retrace/web/desktop.html`）：内置 3 次示例运行（通过 / 失败 / 重跑修复）、无需命令行的多步骤任务表单、打开已有项目、手机访问开关。
- 新增手机访问：同一 Wi-Fi 下开启只读局域网查看器，自动显示并复制手机链接；默认关闭，开启后提示“拿到链接即可查看日志”的安全边界。
- 桌面首页只监听 `127.0.0.1`，API 使用随机桌面令牌校验；任务执行与项目切换只在本地桌面控制页完成，Trace Viewer 仍保持只读。
- Trace Viewer 与离线报告界面全面中文化：运行详情、步骤、执行命令、标准输出 / 标准错误、开始/结束时间、耗时、退出码、工作目录、输入与输出。
- `pyproject.toml` 打包元数据补齐桌面页面与内置示例运行；`release.yml` 增加 Windows runner，自动构建并上传 `Retrace.exe` 到对应 Release。
- 新增 `tests/test_desktop.py`，覆盖内置示例、中文首页、令牌校验、无命令行新建任务、手机访问开关和错误输入。

## 0.3.0

从原型走向可开源分发的产品版本：

- 新增 `retrace diff <left> <right>`：语义比较运行状态、环境摘要、步骤增删、命令、退出码、stdout/stderr 摘要、输入输出哈希和缺失输出；耗时差异单独列在 `timing`，不影响一致性判定；支持 `--json`；退出码 0/1/2。
- 新增 `retrace rerun <run-id> --from <step>`：用原运行保存的 manifest 从指定步骤重跑，跳过前面步骤；新运行记录 `rerun_of`、`rerun_from`、`rerun_from_index`。
- 新增 `retrace report <run-id>`：生成单文件离线 HTML 报告，内嵌运行记录和 stdout/stderr 日志，无需服务端即可打开；报告路径和日志路径做越界检查，内嵌 JSON 做 `</script>` 转义。
- 前端支持离线报告模式：自动关闭实时刷新/刷新按钮，隐藏 ZIP 导出入口，改用内嵌数据与日志；支持显示重跑来源徽章。
- 新增 MIT `LICENSE`、英文 `README.md`、中文 `README.zh-CN.md`、`CONTRIBUTING.md`、`SECURITY.md`、`MANIFEST.in`、GitHub Actions CI（Ubuntu Python 3.9-3.12 全矩阵）、可选 macOS 冒烟工作流（手动/每周）、Issue 模板和 PR 模板。
- 新增 `.github/workflows/release.yml`：推送到 `main` 后自动读取 `pyproject.toml` 版本，构建 wheel/sdist 并创建对应 GitHub Release；版本未变化时跳过。
- README 增加 CI、Release、Python、零依赖和 MIT 徽章、UI 矢量预览，以及从 GitHub 克隆的快速开始。
- `pyproject.toml` 增加许可证、作者、关键词、分类器与 `dev` 可选依赖；`package-data` 继续包含前端 HTML。
- 测试从 22 个增加到 31 个，覆盖 diff、rerun、离线报告、脚本注入转义、路径越界和 CLI 退出码。
- 版本升级到 0.3.0。

## 0.2.0

本地只读 Trace Viewer：

- 新增 `retrace ui` 子命令：`--project`、`--host`（默认 `127.0.0.1`）、`--port`（默认 `8765`）、`--no-open`、`--verbose`。
- 新增 Python 标准库 HTTP 服务 `retrace/ui_server.py`，只提供 `GET` 只读接口：健康检查、运行列表、运行详情、stdout/stderr 日志、运行 zip 导出。
- 日志接口校验路径必须位于运行目录内，单次读取上限 2 MiB，并通过响应头告知是否截断；越界路径返回 400。
- 响应增加 CSP、`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Cache-Control` 等安全头。
- 新增单文件自包含前端 `retrace/web/index.html`：深色玻璃拟态、响应式布局、运行搜索/状态筛选、摘要卡片、步骤时间线、日志/哈希/原始记录标签页、一键复制、ZIP 导出、5 秒自动刷新、hash 路由和键盘快捷键。
- 前端不使用 CDN、外部字体或构建工具；移动端摘要卡改为两列、步骤列表改为纵向排列，避免横向隐藏步骤。
- `pyproject.toml` 增加 `package-data`，安装包会包含 `retrace/web/index.html`。
- 示例 `examples/hello` 的步骤会输出 stdout，方便直接体验日志视图。
- 新增 `tests/test_ui.py`（8 个测试）：覆盖首页与安全头、健康检查、运行列表/详情、stdout/stderr、日志截断、ZIP 导出、404、篡改路径防护和非法服务参数。
- 测试总数从 14 个增加到 22 个；Ruff 检查/格式化通过；Chromium 桌面与移动端冒烟检查 0 console error。

## 0.1.1

全面加固与优化：

- 超时处理改为独立进程组：POSIX 上会清理整个进程组，避免后台孙进程残留。
- 增加 `run.json` / `run_id` 校验，损坏或被改写的运行记录会给出明确错误，而不是堆栈。
- 导出增加保护：运行目录不存在、导出路径落在运行目录内部时直接拒绝。
- 统一捕获文件读写、初始化、导出等 `OSError`，转为可读的 `RetraceError`。
- 环境摘要中的 shell 改为实际执行命令使用的平台 shell，而不是用户登录 shell。
- `timeout_seconds` 拒绝 `NaN` / `Infinity`。
- 时间戳精度提升到毫秒。
- 失败步骤写入 `run.json` 时同步写入 `failed_step` 和 `status`，中途崩溃也能看出失败位置。
- 测试从 8 个增加到 14 个，覆盖超时、子进程清理、运行记录篡改、危险导出路径、非法超时等场景。
- Ruff 检查与格式化全部通过。

## 0.1.0

首个可运行原型：

- `init` / `run` / `list` / `show` / `export`
- 线性步骤执行，失败即停
- 记录命令、耗时、退出码、stdout/stderr、输入输出 SHA-256、环境摘要
- 本地 `.retrace/runs/<run-id>/` 存储
- 只读 trace 查看与 zip 导出
