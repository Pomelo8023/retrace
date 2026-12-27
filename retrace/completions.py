"""Shell completion scripts for Retrace (no external dependencies)."""

from __future__ import annotations

COMMANDS = (
    "init run list search prune mcp branch watch show export ui desktop "
    "diff rerun report completion"
)

BASH = f"""# bash completion for retrace
_retrace() {{
  local cur prev words cword
  _init_completion || return
  local commands="{COMMANDS}"
  if [[ ${{cword}} -eq 1 ]]; then
    COMPREPLY=( $(compgen -W "$commands --version --help" -- "$cur") )
    return
  fi
  case "${{words[1]}}" in
    run|branch|watch)
      COMPREPLY=( $(compgen -W "--project --label --tag --reason --redact --dry-run --path --interval --run-immediately --no-open" -- "$cur") )
      ;;
    init|list|search|prune|show|export|diff|rerun|report|mcp|desktop)
      COMPREPLY=( $(compgen -W "--project --status --since --limit --json --dry-run --keep --help" -- "$cur") )
      ;;
    completion)
      COMPREPLY=( $(compgen -W "bash zsh fish powershell" -- "$cur") )
      ;;
  esac
}}
complete -F _retrace retrace
"""

ZSH = """#compdef retrace
_retrace() {{
  local -a commands
  commands=(
    'init:create a starter retrace.json'
    'run:run a manifest and record a trace'
    'list:list recorded runs'
    'search:search runs, commands and logs'
    'prune:remove old recorded runs'
    'mcp:serve read-only MCP tools over stdio'
    'branch:start a new attempt based on a recorded run'
    'watch:rerun when watched files change'
    'show:show one recorded run'
    'export:zip one run directory'
    'ui:start the read-only trace viewer'
    'desktop:open the Chinese desktop console'
    'diff:compare two recorded runs'
    'rerun:rerun from a recorded step'
    'report:write a single-file offline report'
    'completion:print shell completion script'
  )
  _arguments -C '1:command:->cmds' '*::arg:->args'
  case $state in
    cmds) _describe 'command' commands ;;
    args)
      case $words[1] in
        completion) _values 'shell' bash zsh fish powershell ;;
        run|branch|watch) _arguments '--project[project directory]:path:_files -/' '--label[run label]:label:' '--reason[branch reason]:reason:' '--redact[redact regex]:regex:' '--dry-run[print plan only]' '--path[extra watch path]:path:_files' '--interval[poll seconds]:seconds:' '--run-immediately[run once at start]' ;;
        list|search|prune|show|export|diff|rerun|report|mcp|desktop) _arguments '--project[project directory]:path:_files -/' '--status[filter by status]:status:(passed failed running)' '--limit[maximum results]:number:' '--json[print JSON]' '--dry-run[do not modify files]' '--keep[number of runs to keep]:number:' ;;
      esac ;;
  esac
}}
compdef _retrace retrace
"""

FISH = f"""# fish completion for retrace
complete -c retrace -f
for cmd in (string split ' ' '{COMMANDS}')
    complete -c retrace -n '__fish_use_subcommand' -a $cmd
end
complete -c retrace -n '__fish_seen_subcommand_from completion' -a 'bash zsh fish powershell'
complete -c retrace -n '__fish_seen_subcommand_from run branch watch list search prune show export diff rerun report mcp desktop' -l project -d 'Project directory' -r -a '(__fish_complete_directories)'
complete -c retrace -n '__fish_seen_subcommand_from run branch rerun' -l label -d 'Run label key=value' -r
complete -c retrace -n '__fish_seen_subcommand_from run branch rerun' -l reason -d 'Reason for this attempt' -r
complete -c retrace -n '__fish_seen_subcommand_from run branch rerun' -l redact -d 'Custom redact regex' -r
complete -c retrace -n '__fish_seen_subcommand_from watch' -l path -d 'Extra file or directory to watch' -r -a '(__fish_complete_path)'
complete -c retrace -n '__fish_seen_subcommand_from watch' -l interval -d 'Polling interval seconds' -r
complete -c retrace -n '__fish_seen_subcommand_from run' -l dry-run -d 'Print plan without executing'
complete -c retrace -n '__fish_seen_subcommand_from list search' -l status -d 'Filter by status' -r -a 'passed failed running'
complete -c retrace -n '__fish_seen_subcommand_from list search' -l json -d 'Print JSON'
complete -c retrace -n '__fish_seen_subcommand_from search' -l since -d 'Since 30m/24h/7d or date' -r
complete -c retrace -n '__fish_seen_subcommand_from prune' -l keep -d 'Number of newest runs to keep' -r
"""

POWERSHELL = f"""# PowerShell completion for retrace
Register-ArgumentCompleter -Native -CommandName retrace -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $commands = '{COMMANDS}'.Split(' ')
    $tokens = $commandAst.CommandElements | ForEach-Object {{ $_.ToString() }}
    if ($tokens.Count -le 2) {{
        $commands + '--version', '--help' | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
            [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
        }}
        return
    }}
    $options = '--project', '--label', '--tag', '--reason', '--redact', '--dry-run', '--status', '--since', '--limit', '--json', '--keep', '--interval', '--path', '--run-immediately', '--help'
    if ($tokens[1] -eq 'completion') {{ $options = 'bash', 'zsh', 'fish', 'powershell' }}
    $options | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }}
}}
"""

SCRIPTS = {
    "bash": BASH,
    "zsh": ZSH,
    "fish": FISH,
    "powershell": POWERSHELL,
}


def completion_script(shell: str) -> str:
    if shell not in SCRIPTS:
        raise ValueError(f"unsupported shell: {shell}")
    return SCRIPTS[shell]


__all__ = ["COMMANDS", "SCRIPTS", "completion_script"]
