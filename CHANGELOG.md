# Changelog

## 0.12.0

面向“定时任务失败不再是黑盒”的故障分诊与主动告警版本：

- **搜索完整日志，消除尾段盲区**：`retrace search` 改为分块流式扫描完整 stdout/stderr（块间保留重叠窗口），日志尾部超过 256 KiB 的关键词不再漏搜，同时保持内存占用有界；仍支持状态、时间、标签过滤与 JSON 输出。
- **失败分诊与上次成功对比**：新增 `retrace last-good <run-id>`，自动寻找同一任务上一次通过运行并给出差异、变化步骤、环境变化与修复建议；新增 `retrace report <run-id> --last-good --format md`，导出可贴 Issue 的中文 Markdown 故障报告（失败步骤、命令、错误、输入输出哈希、日志尾部、基线对比与建议）；查看器失败运行详情新增「对比上次成功」按钮，对应只读接口 `/api/runs/<id>/last-good`。
- **失败/恢复通知与定时守护**：`run` / `record` / `rerun` / `branch` 新增可重复 `--notify URL`，manifest 顶层支持 `"notify": "URL"` 或数组；失败与恢复时尽力推送通知（通用 webhook、Slack、Discord、ntfy），只发送项目名、运行 ID、状态、失败步骤与错误摘要，不发送日志，网络失败不影响运行记录。新增 `retrace guard retrace.json --max-age 26h [--notify URL]`，超过允许间隔没有成功运行即返回 1 并告警；新增 `retrace schedule retrace.json --at 03:00 [--notify URL]`，生成可直接粘贴的 Linux cron 与 Windows 计划任务命令（运行 + 守护检查）。
- **状态占用与权限加固**：`retrace prune` 新增 `--max-size 500MB`，按运行目录总大小从最旧开始清理并始终保留最新一次运行，返回释放空间；POSIX 上自动把 `.retrace/` 与运行/步骤目录收紧为 0700，run JSON、日志与 manifest 副本为 0600，`write_json` 临时文件同样为 0600；`retrace doctor` 新增 POSIX 状态目录权限检查，旧目录权限过宽时告警，`--fix` 可收紧为 0700。
- **AI Agent 工具扩展**：MCP 只读工具从 5 个扩展到 8 个，新增 `retrace_failure_context`（失败步骤+日志尾部+上次成功基线+差异）、`retrace_verify_run`（校验运行完整性）、`retrace_stats`（运行统计）。
- **边界与健壮性修正**：`schedule` 与 `mcp --install` 共用可执行文件前缀探测，Windows 免安装版会优先指向同目录 `retrace-cli.exe`，不再生成无效的 `Retrace.exe -m retrace` 命令；`prune --max-size` 与 `--keep 0` 同时使用时返回明确参数错误（避免绕过“至少保留最新一次运行”）；通知 URL 拒绝控制字符与引号，搜索查询限制最大 4096 字符。
- **桌面控制台定时卡片**：新增第 05 张「定时运行与失败提醒」卡片，选择每天运行时间并可选填通知地址，即可在界面内生成 Linux cron 与 Windows 计划任务命令并一键复制，无需手写命令行；切换项目时自动清空旧命令。
- **补全与文档**：shell 补全同步 `last-good`、`guard`、`schedule` 及新选项；README / README.en 补充新功能说明与示例，并修正“完全不联网”的过期 FAQ（现在明确只有显式配置通知才向指定 URL 发送元数据摘要，且通知 URL 会保存在 manifest 副本中）；SECURITY.md 增加通知与 webhook URL 边界说明；修正 `docs/non-goals.md` 中关于脱敏和 Windows 进程树清理的过期描述；版本号统一升级到 0.12.0。
- **测试**：新增 `tests/test_v012_features.py` 覆盖大日志尾段与跨块搜索、失败分诊/CLI/UI 接口、Markdown 报告、通知失败与恢复、guard 新鲜度、prune 按大小清理、POSIX 权限、MCP 新工具、schedule 命令；全套 149 项测试与 Ruff 检查通过。

## 0.11.0

安全加固、手机访问与桌面稳定性收口版本：

- **运行内容封条**：每次运行写入 `.seal.json`，`retrace verify` 和桌面「校验完整性」同时校验输入输出文件哈希、manifest、stdout/stderr 日志和封条，能发现文件被改动、缺失、多出、路径异常或封条损坏；旧版本没有封条但内容一致的记录仍可校验。封条是内部一致性记录，不是加密签名。
- **状态目录与写入路径加固**：`runs_root()`、`run_manifest`、`import_run`、`prune_runs` 拒绝 `.retrace` 或 `.retrace/runs` 符号链接；`write_json`、`init_project`、`ensure_state_gitignore` 拒绝通过符号链接写入临时文件、清单或 `.gitignore`；`doctor --fix` 对 `.retrace` / `.retrace/runs` 符号链接报失败，对 `.retrace/.gitignore` 符号链接给出告警且不写入。
- **自定义脱敏正则 ReDoS 防护**：新增静态风险分析，拒绝嵌套量词、重复组内歧义分支、相邻重叠量词以及超大计数重复，避免恶意或误写的自定义规则拖死进程；常用规则（如 `CUSTOM-\d+`、`(?:foo|bar)+`、`https?://[^\s]+`）继续可用。
- **登录与手机访问更稳**：认证失败限流按来源 IP 隔离并限制跟踪客户端数量；手机端首次用带令牌链接打开后自动设置 Cookie 并跳转到不含令牌的地址；支持多网卡地址下拉选择、链路本地地址提醒，重新开启手机访问时立即刷新网卡列表；优化 390px 手机宽度下的顶部按钮、最近运行卡片和工具按钮布局。
- **搜索、监听与桌面细节**：`--since` 超大数字会返回中文参数错误而不再崩溃；manifest 运行期间临时损坏时 `watch` 不会退出；桌面端存储占用按项目缓存并在运行后失效；桌面端补充校验完整性、导出报告/对比和手机访问地址选择等交互。
- **文档与示例**：新增 `examples/daily-backup` 每日文档备份示例（含中文步骤、PowerShell 脚本和桌面运行说明）；README / README.en 补充小白定位、手机只读访问步骤与常见问题。
- **测试**：新增符号链接防护、脱敏 ReDoS、按 IP 认证限流、手机地址选择与移动端布局、内容封条校验、监听容错等测试；全套测试、Ruff、桌面自检与浏览器冒烟测试通过。

## 0.10.0

小白与 AI 工作流闭环版本：

- **记录任意命令**：新增 `retrace record --project . -- <命令>`，无需先写 `retrace.json` 即可记录一条 shell 命令；支持 `--name`、`--label/--tag`、`--redact`、`--no-logs`（隐私模式）与 `--dry-run`；内部复用 `run_manifest`，因此日志脱敏、标签、退出码、耗时与哈希记录保持一致。
- **MCP 一键接入**：新增 `retrace mcp --project . --install [--force]`，自动生成或合并项目级 `.mcp.json` 中的 `mcpServers.retrace`（绝对项目路径；冻结的 `retrace-cli.exe` 使用自身可执行文件作为 command，源码运行使用当前 Python 解释器）；已有配置需 `--force` 才会更新，合并时保留其他 MCP 服务器。
- **运行完整性校验**：新增 `retrace/verify.py` 与 `retrace verify [run-id] [--json]`；重新计算声明的输入/输出文件 SHA-256 与大小，检查 stdout/stderr 日志文件是否仍在且路径未越界；全部一致返回 0，发现问题列出步骤、类型、原因并返回 1。
- **GitHub Actions 留证模板**：仓库根目录新增 `action.yml`，在 CI 中运行 manifest，失败时仍上传离线 HTML 报告、运行 zip 和运行日志；README / README.en 增加使用说明。
- **补全与测试**：shell 补全表加入 `record`、`verify` 与 `mcp --install/--force`；新增 `tests/test_v010_features.py` 覆盖单命令记录、dry-run、空命令校验、篡改/缺失输出检测、无运行项目、MCP 配置首次写入/已有配置拒绝/`--force` 合并；全套测试、Ruff 与桌面自检通过。

## 0.9.3

桌面首页运行列表查找与筛选：

- **最近运行最多显示 50 条**：桌面端状态中的 `recent_runs` 从 6 条提升到 50 条（新增 `recent_limit`），长列表区域可滚动，不再只能看到最近 6 条。
- **关键词搜索**：桌面版「最近的运行」新增搜索框，可按任务名、运行 ID、失败步骤、状态中文名即时过滤；无结果时给出中文空状态提示。
- **状态筛选**：新增「全部 / 通过 / 失败 / 运行中」筛选按钮（带 `aria-pressed` 与选中高亮），可与关键词搜索叠加使用；列表实时显示「显示 X / 共 Y 条」。
- **测试与文档**：新增状态条数上限单元测试与 Chromium 浏览器搜索/筛选测试（含 768/390 宽度无横向溢出、0 页面 JS 错误）；README / README.en / CHANGELOG / 发布说明同步更新到 0.9.3，全套测试、Ruff 与桌面自检通过。

## 0.9.2

桌面端报告导出闭环与全量复查：

- **桌面首页一键导出离线报告**：在「最近的运行」每条记录旁新增「导出报告」按钮，点击直接下载该次运行的中文单文件 HTML（无需打开查看器或使用命令行）；桌面端新增受令牌保护的 `GET /api/report?run=<id>` 接口，文件名 `retrace-report-<id>.html`。
- **桌面首页两次运行对比**：每条记录可点「加入对比」（最多选两次），顶部「导出对比报告 (0/2 → 2)」按钮可一键下载离线对比 HTML（`GET /api/report?run=<id>&compare=<id>`，文件名 `retrace-compare-<A>-<B>.html`）；选择状态有高亮与提示，选超过两次会给出中文提示。
- **错误处理**：桌面端报告导出对未授权、同一运行对比、找不到运行记录、非法编号等给出中文错误；桌面 GET API 增加 `RetraceError` 的 400 错误响应，不再返回笼统 500。
- **全面复查与测试**：新增桌面端报告接口单元测试（单运行/对比/403/400）与 Chromium 浏览器下载测试（桌面首页导出单报告、选择两次运行导出对比报告、768/390 宽度无横向溢出、0 页面 JS 错误）；全套测试、Ruff 与 Windows 桌面自检通过。

## 0.9.1

离线对比报告闭环版本：

- **离线双运行对比报告**：新增 `retrace report <run-a> --compare <run-b> [-o out.html]`，把两次运行记录、全部日志和 `diff_runs` 语义对比结果嵌入单个 HTML；打开后自动弹出“离线运行对比”，可查看标签/运行信息/环境/步骤/耗时差异，关闭后仍可在左侧切换查看任意一次运行的完整记录与日志；默认文件名为 `retrace-compare-<A>-<B>.html`；拒绝把报告写进任一运行目录。
- **查看器一键导出对比**：在线查看器的对比弹窗新增「导出对比报告」按钮，调用新只读接口 `GET /api/runs/<A>/diff/<B>/report` 下载同样格式的离线对比 HTML，无需命令行。
- **静态查看器增强**：离线报告静态模式支持固定对比对的 `fetch` 数据访问、对比弹窗“离线运行对比”只读布局与自动打开；单运行离线报告保持原样（不显示对比按钮）。
- **测试与文档**：新增离线对比报告单元/接口测试与 Chromium 浏览器测试（自动弹窗、对比内容、关闭后切换两次运行、768/390 宽度无横向溢出、0 页面 JS 错误）；README / README.en / CHANGELOG / 发布说明同步更新到 0.9.1。

## 0.9.0

分享闭环与已有记录安全复核版本（对标同类本地运行记录工具后补齐的高频缺口）：

- **安全导入运行包**：新增 `retrace import <zip> [--replace]`，把 `retrace export` 或查看器导出的运行包还原到任意项目；严格校验 zip 结构，拒绝路径穿越、绝对路径、符号链接、加密条目、重复路径、缺失/非法 `run.json`、日志路径越界和超大包（压缩包 64 MiB、解压 256 MiB、最多 2000 个文件）；默认不覆盖已有同名运行，`--replace` 才覆盖，失败不会留下半成品。
- **桌面端一键导入**：桌面首页“最近的运行”卡片新增「导入运行包…」按钮，选一个 `.zip` 就导入当前项目并自动打开这次运行；错误提示全部中文化（重复导入、损坏包、不安全的包、超大包等），继续沿用本机令牌校验与只读查看器。
- **已有记录密钥复核**：新增 `retrace scan [run-id] [--project .] [--fix] [--json]`，扫描已有运行记录和日志中的疑似密钥/令牌/密码，只报告文件、命中数量和规则名称，不打印密钥原文；`--fix` 就地脱敏（保留非 UTF-8 字节与 JSON 结构）；支持读取保存的 manifest 自定义 `redact` 规则；全部干净返回 0，仍发现疑似密钥返回 1。
- **导出前安全提醒**：命令行 `retrace export` 在打包前自动扫描一次目标运行，发现疑似密钥时在 stderr 提醒先用 `retrace scan --fix` 处理，不阻止导出。
- **脱敏规则增强**：支持带引号的 JSON 字段形式（如 `"password": "..."`），并避免把已经替换的 `[REDACTED]` 再次识别为密钥；结构脱敏会按敏感字段名（password/token/secret/api_key 等）保护字符串值。
- **测试与文档**：新增 5 项测试覆盖导入/导出往返、覆盖导入、恶意 zip 拒绝、扫描与就地脱敏、桌面导入接口与重复导入；README / README.en / CHANGELOG / 发布说明同步更新到 0.9.0。

## 0.8.0

桌面长期使用体验与小白开箱体验收口版本：

- **自动记住上次项目**：桌面版把上次打开的项目路径保存在工作目录状态文件里，下次双击 `Retrace.exe` 直接回到上次项目；如果文件夹已移动、删除或不再像 Retrace 项目，则安全回退到内置示例，不影响启动。
- **Windows 文件夹选择器**：首页第 3 张卡片新增「选择文件夹并打开…」，调用系统原生文件夹选择器，选中后自动填入路径并打开，不再要求新手手动复制粘贴 `C:\Users\...` 路径；其他系统仍可粘贴路径打开。
- **首页最近运行刷新与版本入口**：最近运行卡片新增手动刷新按钮和刷新失败提示；页脚新增「检查新版本」入口，指向 GitHub Releases 最新版，不主动联网、不上传任何信息。
- **单实例防重复启动**：桌面版用跨平台文件锁避免重复双击启动多个后台服务；检测到已运行时直接打开已有页面，并在正常退出时清理实例状态。`--self-test` 不受锁影响。
- **可访问性与细节**：主要按钮和运行卡片补充键盘焦点可见样式，支持系统“减弱动态效果”偏好；新手引导和最近运行的空状态/失败提示保持中文可读。
- **测试**：新增上次项目恢复/失效回退、文件夹选择接口成功/取消、实例信息校验、单实例锁互斥与复用等测试；桌面控制台页面回归检查新增控件与唯一 ID 校验。
- 版本升级到 0.8.0；全套测试与 Ruff 检查通过。

## 0.7.0

面向真实产品使用的体验、可靠性与工程护栏统一收口版本（v0.6.2 之后只发这一个版本）：

- **桌面首页闭环**：新增“最近的运行”卡片（第 5 张），列出当前项目最近 6 次运行，点击直接打开对应运行详情；桌面任务结束后按本次运行 ID 精确打开查看器，失败时直达失败步骤并显示错误信息，提示修改命令后再次运行即可重试；首次打开首页顶部显示可关闭的三步引导（关闭状态保存在工作目录，跨启动生效），空状态与读取失败也有明确提示；窗口重新可见时自动刷新首页状态。
- **查看器日志体验**：超过 2 MiB 的日志新增“开头 / 末尾”两个 2 MiB 窗口切换（接口 `?tail=1`，响应头 `X-Retrace-Mode`）；日志支持关键词搜索高亮与命中计数、复制当前窗口、自动换行切换；切换运行 / 步骤 / 日志流时重置分页状态，旧缓存不会串读。
- **运行列表筛选与标签**：侧栏显示每条运行的标签，新增标签筛选 chips；关键词搜索覆盖运行 ID、项目名、失败步骤和标签；状态筛选与标签筛选可叠加。
- **离线报告一致性**：超长日志在离线报告中同时内嵌开头与末尾窗口，可离线切换；保持只读边界，仍不提供在线对比；单文件打开 0 JS 错误。
- **执行中流式脱敏**：普通模式不再先把原始 stdout/stderr 直接写入磁盘再事后覆盖，而是通过管道按完整行/块流式脱敏后写入日志文件，步骤结束后再执行一次完整 `redact_file` 兜底（处理跨行自定义规则与分块边界）；保留非 UTF-8 字节（如 GBK），超长无换行输出按 64 KiB 块流式处理，超时/异常仍会终止进程组并回收读取线程。新增“命令退出前日志已脱敏”的回归测试。
- **新手体检与运行统计**：新增 `retrace doctor`（只读检查 Python、项目目录是否可写、manifest 是否有效、`.retrace` / `.gitignore` 状态、本地查看器端口，支持 `--json`，有失败返回 1；`--fix` 只创建安全的 `.retrace/.gitignore`）与 `retrace stats`（汇总运行数、通过/失败/运行中、通过率、步骤耗时、`.retrace` 占用、失败最多的步骤和最近一次运行，支持 `--json`）；桌面首页“最近的运行”卡片同步展示运行数、通过率、失败数、最常失败步骤。补充 shell 补全表与 CLI parser 一致性测试。
- **隐私模式（不保存输出日志）**：新增 `retrace run --no-logs`、manifest 顶层 `"record_logs": false`、`rerun` / `branch --no-logs` 与桌面版“新建任务”里的“隐私模式”复选框。子进程 stdout/stderr 直接丢弃，不写入运行目录；命令、退出码、耗时、输入输出 SHA-256 和对比能力仍保留；查看器、离线报告与 MCP 明确提示日志未保存（MCP 读取日志返回隐私模式错误），便于处理高敏感输出。
- **查看器与桌面防 DNS rebinding**：HTTP `Host` 校验只接受 `localhost` / `*.localhost` / IP 字面量，陌生域名直接返回 403，防止恶意网页通过 DNS rebinding 读取本地运行日志或桌面令牌；局域网手机仍可通过桌面打印的 IP 链接访问。
- **可靠性与安全清理**：损坏的 `run.json` 不影响其他运行在查看器、桌面首页和 API 中的显示；`watch` 连续多次遇到无效 manifest 后仍能恢复；`retrace prune` 默认先预览并要求交互确认（脚本用 `--yes`，非交互环境无 `--yes` 直接拒绝），删除后输出明确结果。
- **桌面边界与测试**：补充超长任务名、空命令、失败步骤重试、中文路径与重复打开项目、损坏运行记录等测试；新增 CLI parser 选项与 shell 补全表自动对比测试；新增可选 Playwright 无头浏览器冒烟测试，覆盖桌面首页、查看器、离线报告的桌面与手机宽度、标签筛选、日志搜索/换行/头尾切换、0 页面 JS 错误与无横向溢出。
- **文档**：README / README.en 更新为五张卡片与新手路径，补齐 Windows 未知发布者提示、双击无反应排查、超长日志、损坏记录、清理确认与安全边界 FAQ；新增本版本发布说明。
- 版本升级到 0.7.0；全套测试与 Ruff 检查通过。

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
