"""Shell completion scripts for Retrace (no external dependencies)."""

from __future__ import annotations

COMMANDS = (
    "init run record list search stats doctor prune mcp branch watch show export import "
    "verify scan ui desktop diff last-good guard schedule rerun report completion"
)

SHELLS = ("bash", "zsh", "fish", "powershell")

# Keep this table in sync with retrace/cli.py build_parser().
COMMAND_OPTIONS: dict[str, tuple[str, ...]] = {
    "init": (),
    "run": ("--dry-run", "--label", "--tag", "--redact", "--no-logs", "--notify"),
    "record": (
        "--project",
        "--name",
        "--label",
        "--tag",
        "--redact",
        "--no-logs",
        "--dry-run",
        "--notify",
    ),
    "list": ("--project", "--status", "--limit", "--label", "--json"),
    "search": (
        "--project",
        "--status",
        "--since",
        "--label",
        "--limit",
        "--context",
        "--json",
    ),
    "stats": ("--project", "--json"),
    "doctor": ("--project", "--port", "--json", "--fix"),
    "prune": ("--project", "--keep", "--max-size", "--dry-run", "--json", "--yes"),
    "mcp": ("--project", "--install", "--force"),
    "show": ("--project", "--json"),
    "export": ("--project", "-o", "--output"),
    "import": ("--project", "--replace"),
    "verify": ("--project", "--json"),
    "scan": ("--project", "--fix", "--json"),
    "ui": ("--project", "--host", "--port", "--no-open", "--verbose"),
    "desktop": ("--workspace", "--port", "--no-open", "--self-test"),
    "diff": ("--project", "--json"),
    "last-good": ("--project", "--json"),
    "guard": ("--project", "--max-age", "--notify", "--json"),
    "schedule": ("--at", "--notify", "--json"),
    "rerun": (
        "--project",
        "--from",
        "--reason",
        "--label",
        "--tag",
        "--redact",
        "--no-logs",
        "--notify",
    ),
    "branch": (
        "--project",
        "--reason",
        "--label",
        "--tag",
        "--redact",
        "--no-logs",
        "--notify",
    ),
    "watch": ("--path", "--interval", "--run-immediately", "--max-runs"),
    "report": (
        "--project",
        "-o",
        "--output",
        "--compare",
        "--last-good",
        "--format",
    ),
    "completion": (),
}

ZSH_DESCRIPTIONS = {
    "init": "create a starter retrace.json",
    "run": "run a manifest and record a trace",
    "record": "record one shell command without writing a manifest",
    "list": "list recorded runs",
    "search": "search runs, commands and logs",
    "stats": "show aggregate run statistics",
    "doctor": "check project, manifest and viewer port",
    "prune": "remove old recorded runs",
    "mcp": "serve read-only MCP tools over stdio (or write .mcp.json)",
    "branch": "start a new attempt based on a recorded run",
    "watch": "rerun when watched files change",
    "show": "show one recorded run",
    "export": "zip one run directory",
    "import": "import a run zip exported by retrace export",
    "verify": "verify recorded input/output hashes and log files",
    "scan": "scan recorded runs for possible secrets",
    "ui": "start the read-only trace viewer",
    "desktop": "open the Chinese desktop console",
    "diff": "compare two recorded runs",
    "last-good": "compare a run with the previous passed run",
    "guard": "check whether a task has a fresh successful run",
    "schedule": "print cron and Windows Task Scheduler entries",
    "rerun": "rerun from a recorded step",
    "report": "write a single-file offline report",
    "completion": "print shell completion script",
}

ZSH_OPTION_SPECS = {
    "--project": "--project[project directory]:path:_files -/",
    "--status": "--status[filter by status]:status:(passed failed running)",
    "--since": "--since[newer than 30m/24h/7d or ISO date]:date:",
    "--limit": "--limit[maximum results]:number:",
    "--context": "--context[match context characters]:number:",
    "--json": "--json[print JSON]",
    "--label": "--label[run label]:label:",
    "--tag": "--tag[alias for --label]:label:",
    "--redact": "--redact[redact regex]:regex:",
    "--no-logs": "--no-logs[do not save stdout/stderr]",
    "--fix": "--fix[apply safe automatic fixes]",
    "--keep": "--keep[runs to keep]:number:",
    "--max-size": "--max-size[maximum state size]:size:",
    "--max-age": "--max-age[maximum allowed age of latest success]:duration:",
    "--at": "--at[daily run time HH:MM]:time:",
    "--notify": "--notify[notification URL]:url:",
    "--last-good": "--last-good[compare with previous passed run]",
    "--format": "--format[report format]:format:(html md)",
    "--dry-run": "--dry-run[do not execute or write a run]",
    "--yes": "--yes[confirm removal without prompting]",
    "-o": "-o[output path]:path:_files",
    "--output": "--output[output path]:path:_files",
    "--host": "--host[bind address]:host:",
    "--port": "--port[bind port]:port:",
    "--no-open": "--no-open[do not open browser]",
    "--verbose": "--verbose[print request logs]",
    "--workspace": "--workspace[workspace folder]:path:_files -/",
    "--self-test": "--self-test[verify local services then exit]",
    "--reason": "--reason[reason for this attempt]:reason:",
    "--from": "--from[step id or 1-based number]:step:",
    "--path": "--path[extra watch path]:path:_files",
    "--interval": "--interval[poll seconds]:seconds:",
    "--run-immediately": "--run-immediately[run once at start]",
    "--max-runs": "--max-runs[exit after N runs]:number:",
    "--replace": "--replace[overwrite an existing run with the same id]",
    "--compare": "--compare[second run id for offline comparison]:run id:",
    "--name": "--name[task name for record]:name:",
    "--install": "--install[write project-level .mcp.json and exit]",
    "--force": "--force[update existing .mcp.json or overwrite]",
}

FISH_OPTION_SPECS = {
    "--project": "-d 'Project directory' -r -a '(__fish_complete_directories)'",
    "--status": "-d 'Filter by status' -r -a 'passed failed running'",
    "--since": "-d 'Since 30m/24h/7d or ISO date' -r",
    "--limit": "-d 'Maximum results' -r",
    "--context": "-d 'Match context characters' -r",
    "--json": "-d 'Print JSON'",
    "--label": "-d 'Run label key=value' -r",
    "--tag": "-d 'Alias for --label' -r",
    "--redact": "-d 'Custom redact regex' -r",
    "--no-logs": "-d 'Do not save stdout/stderr'",
    "--fix": "-d 'Apply safe automatic fixes'",
    "--keep": "-d 'Number of newest runs to keep' -r",
    "--max-size": "-d 'Maximum state size, e.g. 500MB' -r",
    "--max-age": "-d 'Maximum allowed age of latest successful run' -r",
    "--at": "-d 'Daily run time HH:MM' -r",
    "--notify": "-d 'Notification URL' -r",
    "--last-good": "-d 'Compare with previous passed run'",
    "--format": "-d 'Report format' -r -a 'html md'",
    "--dry-run": "-d 'Do not execute or write a run'",
    "--yes": "-d 'Confirm removal without prompting'",
    "-o": "-d 'Output path' -r -a '(__fish_complete_path)'",
    "--output": "-d 'Output path' -r -a '(__fish_complete_path)'",
    "--host": "-d 'Bind address' -r",
    "--port": "-d 'Bind port' -r",
    "--no-open": "-d 'Do not open browser'",
    "--verbose": "-d 'Print request logs'",
    "--workspace": "-d 'Workspace folder' -r -a '(__fish_complete_directories)'",
    "--self-test": "-d 'Verify local services then exit'",
    "--reason": "-d 'Reason for this attempt' -r",
    "--from": "-d 'Step id or 1-based number' -r",
    "--path": "-d 'Extra file or directory to watch' -r -a '(__fish_complete_path)'",
    "--interval": "-d 'Polling interval seconds' -r",
    "--run-immediately": "-d 'Run once at start'",
    "--max-runs": "-d 'Exit after N runs' -r",
    "--replace": "-d 'Overwrite an existing run with the same id'",
    "--compare": "-d 'Second run id for offline comparison' -r",
    "--name": "-d 'Task name for record' -r",
    "--install": "-d 'Write project-level .mcp.json and exit'",
    "--force": "-d 'Update existing .mcp.json or overwrite'",
}


def _bash_script() -> str:
    lines = [
        "# bash completion for retrace",
        "_retrace() {",
        "  local cur prev words cword",
        "  if declare -F _init_completion >/dev/null 2>&1; then",
        "    _init_completion || return",
        "  else",
        '    cur="${COMP_WORDS[COMP_CWORD]}"',
        "    cword=$COMP_CWORD",
        '    words=("${COMP_WORDS[@]}")',
        "  fi",
        f'  local commands="{COMMANDS}"',
        "  if [[ ${cword} -eq 1 ]]; then",
        '    COMPREPLY=( $(compgen -W "$commands --version --help" -- "$cur") )',
        "    return",
        "  fi",
        '  case "${words[1]}" in',
        "    completion)",
        '      COMPREPLY=( $(compgen -W "bash zsh fish powershell --help" -- "$cur") )',
        "      ;;",
    ]
    for command, options in COMMAND_OPTIONS.items():
        words = " ".join((*options, "--help"))
        lines.extend(
            [
                f"    {command})",
                f'      COMPREPLY=( $(compgen -W "{words}" -- "$cur") )',
                "      ;;",
            ]
        )
    lines.extend(["  esac", "}", "complete -F _retrace retrace", ""])
    return "\n".join(lines)


def _zsh_script() -> str:
    descriptions = "\n".join(
        f"    '{command}:{ZSH_DESCRIPTIONS[command]}'" for command in COMMANDS.split()
    )
    cases = []
    for command in COMMANDS.split():
        if command == "completion":
            cases.append(
                "        completion) _values 'shell' bash zsh fish powershell ;;"
            )
            continue
        options = COMMAND_OPTIONS[command]
        args = " ".join(f"'{ZSH_OPTION_SPECS[option]}'" for option in options)
        suffix = " " + args if args else ""
        cases.append(f"        {command}) _arguments{suffix} ;;")
    case_block = "\n".join(cases)
    return (
        "#compdef retrace\n"
        "_retrace() {\n"
        "  local -a commands\n"
        "  commands=(\n"
        f"{descriptions}\n"
        "  )\n"
        "  _arguments -C '1:command:->cmds' '*::arg:->args'\n"
        "  case $state in\n"
        "    cmds) _describe 'command' commands ;;\n"
        "    args)\n"
        "      case $words[1] in\n"
        f"{case_block}\n"
        "      esac ;;\n"
        "  esac\n"
        "}\n"
        "compdef _retrace retrace\n"
    )


def _fish_script() -> str:
    lines = [
        "# fish completion for retrace",
        "complete -c retrace -f",
        f"for cmd in (string split ' ' '{COMMANDS}')",
        "    complete -c retrace -n '__fish_use_subcommand' -a $cmd",
        "end",
        "complete -c retrace -n '__fish_seen_subcommand_from completion' -a 'bash zsh fish powershell'",
    ]
    for command, options in COMMAND_OPTIONS.items():
        for option in options:
            name = option.lstrip("-")
            flag = f"-l {name}" if option.startswith("--") else f"-s {name}"
            spec = FISH_OPTION_SPECS[option]
            lines.append(
                f"complete -c retrace -n '__fish_seen_subcommand_from {command}' {flag} {spec}"
            )
    lines.append("")
    return "\n".join(lines)


def _powershell_options() -> str:
    lines = []
    for command in COMMANDS.split():
        options = COMMAND_OPTIONS[command]
        quoted = ", ".join(f"'{option}'" for option in options)
        lines.append(f"    '{command}' = @({quoted})")
    return "\n".join(lines)


def _powershell_script() -> str:
    return (
        "# PowerShell completion for retrace\n"
        "Register-ArgumentCompleter -Native -CommandName retrace -ScriptBlock {\n"
        "    param($wordToComplete, $commandAst, $cursorPosition)\n"
        f"    $commands = '{COMMANDS}'.Split(' ')\n"
        "    $tokens = $commandAst.CommandElements | ForEach-Object { $_.ToString() }\n"
        "    if ($tokens.Count -le 2) {\n"
        "        $commands + '--version', '--help' | Where-Object { $_ -like \"$wordToComplete*\" } | ForEach-Object {\n"
        "            [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)\n"
        "        }\n"
        "        return\n"
        "    }\n"
        "    $subcommand = $tokens[1]\n"
        "    if ($subcommand -eq 'completion') {\n"
        "        $options = 'bash', 'zsh', 'fish', 'powershell'\n"
        "    } else {\n"
        "        $optionsByCommand = @{\n"
        f"{_powershell_options()}\n"
        "        }\n"
        "        $options = if ($optionsByCommand.ContainsKey($subcommand)) {\n"
        "            $optionsByCommand[$subcommand] + '--help'\n"
        "        } else {\n"
        "            @('--help')\n"
        "        }\n"
        "    }\n"
        '    $options | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {\n'
        "        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)\n"
        "    }\n"
        "}\n"
    )


SCRIPTS = {
    "bash": _bash_script(),
    "zsh": _zsh_script(),
    "fish": _fish_script(),
    "powershell": _powershell_script(),
}


def completion_script(shell: str) -> str:
    if shell not in SCRIPTS:
        raise ValueError(f"unsupported shell: {shell}")
    return SCRIPTS[shell]


__all__ = ["COMMANDS", "COMMAND_OPTIONS", "SCRIPTS", "SHELLS", "completion_script"]
