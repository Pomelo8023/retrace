# 每日文档备份（给新手自己用的 Retrace 场景）

这个示例不依赖任何第三方软件，只用 Windows 自带的 PowerShell：

- 把“文档”文件夹里 **最近 24 小时改动过** 的文件复制到 `%USERPROFILE%\RetraceBackups\yyyyMMdd-HHmmss\`；
- 在本次 Retrace 运行记录里留下 `backup-report.txt`，记录复制了多少文件、跳过了哪些过大的文件、备份到了哪里；
- 只复制，不删除源文件，也不会上传任何内容。

## 最快试一次（桌面版，不用命令行）

1. 打开 `Retrace.exe` 的中文控制台。
2. 在「写两行命令，立即运行」的任务名称里填：`每日文档备份`。
3. 命令框粘贴下面这一行，并把路径改成你电脑上本项目的实际位置：

   ```bat
   powershell -NoProfile -ExecutionPolicy Bypass -File "C:\path\to\retrace\examples\daily-backup\scripts\daily-backup.ps1"
   ```

4. 点「开始运行并查看」。成功后打开这次运行记录，就能看到报告内容和输出文件哈希；失败时会直接标出失败步骤。

> 也可以直接打开本文件所在文件夹（桌面版首页「打开电脑里已有的项目」→ 选择 `examples\daily-backup`），用命令行运行 `retrace.json` 后查看记录。

## 用命令行运行（可选）

在 `examples\daily-backup` 目录里执行（把 `retrace-cli.exe` 换成你的实际路径）：

```bat
cd C:\path\to\retrace\examples\daily-backup
C:\path\to\retrace-cli.exe run retrace.json
```

如果想备份别的文件夹、放宽时间范围或跳过更大的文件：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily-backup.ps1 -Source "D:\照片" -Days 7 -MaxFileMB 500
```

只想先看看会复制哪些文件、不真正复制：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily-backup.ps1 -DryRun
```

参数说明：

| 参数 | 默认值 | 含义 |
| :--- | :--- | :--- |
| `-Source` | 当前用户的「文档」文件夹 | 要备份的文件夹 |
| `-Dest` | `%USERPROFILE%\RetraceBackups` | 备份根目录，每次运行新建时间戳子目录 |
| `-Days` | `1` | 只处理最近 N 天内修改过的文件 |
| `-MaxFileMB` | `200` | 超过这个大小的文件跳过并写入报告 |
| `-DryRun` | 关闭 | 只列出将要复制的文件，不实际复制 |

## 每天自动跑一次（可选）

先用上面的桌面版或命令行手动跑通过一次，再设置 Windows 计划任务。推荐在“任务计划程序”里新建任务：

1. 打开「任务计划程序」→「创建基本任务」，名称填 `Retrace Daily Backup`，触发器选「每天」，时间例如 `09:00`。
2. 操作选「启动程序」：
   - 程序或脚本：`retrace-cli.exe` 的实际路径；
   - 添加参数：
     ```bat
     record --project "C:\path\to\retrace\examples\daily-backup" --name "每日文档备份" -- powershell -NoProfile -ExecutionPolicy Bypass -File "C:\path\to\retrace\examples\daily-backup\scripts\daily-backup.ps1"
     ```
   - 起始于：`C:\path\to\retrace\examples\daily-backup`
3. 保存后右键任务点「运行」测试一次；然后打开桌面版，用「打开电脑里已有的项目」选择 `examples\daily-backup`，就能在「最近的运行」看到计划任务产生的记录。

如果系统提示权限或路径问题，先确认 `retrace-cli.exe` 和 `daily-backup.ps1` 的路径存在且包含空格时已经加引号；也可以用「任务计划程序」的「浏览」按钮选择文件，避免手写路径出错。

## 注意

- 备份会一直累积在 `%USERPROFILE%\RetraceBackups`，需要空间时请手动清理旧的时间戳目录；脚本不会自动删除旧备份。
- 首次运行建议加 `-DryRun` 或把 `-Source` 指向一个测试文件夹，确认报告符合预期。
- 这个示例只使用 Retrace 运行记录功能，不会修改系统设置；计划任务需要你自己创建和删除。
