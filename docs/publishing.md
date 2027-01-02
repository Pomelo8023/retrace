# 发布与分发清单

Retrace 目前通过 GitHub Releases 分发 Windows 可执行文件与 Python wheel/sdist。PyPI 包名 `retrace-local` 目前尚未发布，下面记录后续首次发布到 PyPI 的准备步骤，避免每次发布靠手工记忆。

## 1. 发布前检查

1. 统一版本号：`pyproject.toml`、`retrace/core.py::RETRACE_VERSION`、`action.yml`、`retrace/web/index.html`、`README.md` / `README.en.md` 中的 wheel 文件名。
2. 写 `CHANGELOG.md` 与 `docs/releases/vX.Y.Z.md`。
3. 运行完整检查：

   ```bash
   python3 -m unittest discover -s tests -q
   python3 -m ruff check retrace tests
   python3 -m retrace desktop --self-test --no-open
   ```

4. 构建并检查 Python 包：

   ```bash
   python3 -m build
   python3 -m twine check dist/*
   ```

   如果本机没有安装 `build` / `twine`，可先只验证 wheel：

   ```bash
   python3 -m pip wheel --no-deps --no-build-isolation . -w dist
   ```

5. 打 tag 并推送，等待 `.github/workflows/release.yml` 生成 `Retrace.exe`、`retrace-cli.exe`、wheel、sdist 与 `SHA256SUMS.txt`。

## 2. 首次发布到 PyPI（Trusted Publishing）

1. 在 PyPI 注册 `retrace-local` 项目（或先创建待发布项目占位）。
2. 打开 PyPI → Project → Publishing → Add a new trusted publisher：
   - Owner：`Pomelo8023`
   - Repository：`retrace`
   - Workflow name：`publish-pypi.yml`
   - Environment：`pypi`
3. 在 GitHub 仓库 Settings → Environments 新建 `pypi` 环境（可加 required reviewers）。
4. 增加 `.github/workflows/publish-pypi.yml`：

   ```yaml
   name: publish-pypi
   on:
     release:
       types: [published]
   jobs:
     publish:
       runs-on: ubuntu-latest
       environment: pypi
       permissions:
         id-token: write
       steps:
         - uses: actions/checkout@v4
         - uses: actions/setup-python@v5
           with:
             python-version: "3.12"
         - run: python -m pip install build
         - run: python -m build
         - uses: pypa/gh-action-pypi-publish@release/v1
   ```

5. 先发一次 tag / pre-release 验证构建产物；确认 PyPI 页面与 `pip install retrace-local` 成功后再正式宣布。

在此之前，README 仍以 GitHub Releases 下载为主，不把未验证的 PyPI 安装命令写成默认路径。

## 3. 发布后核对

- `Retrace.exe`、`retrace-cli.exe`、wheel、sdist、`SHA256SUMS.txt` 是否齐全。
- 用全新目录安装 wheel 并执行 `retrace --version`、`retrace doctor`、一次真实 `run`。
- 检查 Release 页面下载链接与 README 首屏主按钮是否指向最新资产。
- 把 Release 链接同步到 README、发布文案与 Issue 模板（如需要）。
