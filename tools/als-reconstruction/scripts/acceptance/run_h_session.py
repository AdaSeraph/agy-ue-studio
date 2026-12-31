"""Start the fresh-session acceptance (requirement H) as an isolated headless agent session (operator step).

Usage: py -3 run_h_session.py <AttemptDir> [--runner-cmd <template>] [--max-turns 400]

Launches the operator-supplied runner command from --runner-cmd or the AGY_CMD environment variable (no
runtime-specific CLI flags are hardcoded). Supported placeholders in the command template:
  {request_file}  <AttemptDir>/session/request.md
  {policy_file}   <AttemptDir>/session/boundary-policy.json
  {cwd}           <AttemptDir>/delivery
  {max_turns}     value passed via --max-turns (default 400)

The command runs detached with working directory <AttemptDir>/delivery (so only the delivery's skill and
agent load and no other project AGENTS.md, hooks or memory apply) and the environment from session/env.json.
Stdout is written to session/stream.jsonl, stderr to session/stderr.log, and metadata to session/run.json.
If AGY_CMD / --runner-cmd is unset, exits with instructions to configure it or run the session manually in
an isolated AGY workspace using session/request.md, session/env.json, and session/boundary-policy.json.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import time


def parse_args(argv):
    opts = {}
    positional = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ('--runner-cmd', '--max-turns') and i + 1 < len(argv):
            opts[arg] = argv[i + 1]
            i += 2
        elif arg.startswith('--runner-cmd='):
            opts['--runner-cmd'] = arg.split('=', 1)[1]
            i += 1
        elif arg.startswith('--max-turns='):
            opts['--max-turns'] = arg.split('=', 1)[1]
            i += 1
        else:
            positional.append(arg)
            i += 1
    if not positional:
        raise SystemExit('Usage: py -3 run_h_session.py <AttemptDir> [--runner-cmd <template>] [--max-turns 400]')
    return positional[0].replace('\\', '/').rstrip('/'), opts


def main():
    attempt, opts = parse_args(sys.argv[1:])
    session = f'{attempt}/session'
    if os.path.exists(f'{session}/run.json'):
        raise SystemExit(f'{session}/run.json exists: this attempt was started already')

    request_file = f'{session}/request.md'
    policy_file = f'{session}/boundary-policy.json'
    env_file = f'{session}/env.json'
    for required in (request_file, policy_file, env_file):
        if not os.path.isfile(required):
            raise SystemExit(f'missing required session file: {required} (run prepare_h_workspace.py first)')

    runner_template = opts.get('--runner-cmd', os.environ.get('AGY_CMD', '')).strip()
    if not runner_template:
        raise SystemExit(
            'AGY_CMD is not set and --runner-cmd was not provided.\n'
            'No runtime-specific CLI flags are hardcoded in this script.\n'
            'Set AGY_CMD (or pass --runner-cmd) to your headless AGY runner template using placeholders '
            '{request_file}, {policy_file}, {cwd}, {max_turns}, or run the attempt manually in an isolated '
            f'AGY workspace at {attempt}/delivery with {request_file}, {env_file}, and {policy_file}.'
        )

    cwd = f'{attempt}/delivery'
    max_turns = opts.get('--max-turns', '400')
    subs = {
        '{request_file}': request_file,
        '{policy_file}': policy_file,
        '{cwd}': cwd,
        '{max_turns}': str(max_turns),
    }
    raw_tokens = shlex.split(runner_template, posix=(os.name != 'nt'))
    if not raw_tokens:
        raise SystemExit('AGY_CMD / --runner-cmd parsed to an empty command')
    cmd = []
    for tok in raw_tokens:
        for placeholder, value in subs.items():
            tok = tok.replace(placeholder, value)
        cmd.append(tok)

    exe = cmd[0]
    resolved_exe = exe if os.path.isfile(exe) else shutil.which(exe)
    if not resolved_exe:
        raise SystemExit(f'runner executable not found: {exe}')
    cmd[0] = resolved_exe

    env_overrides = json.load(open(env_file, encoding='utf-8'))
    env = dict(os.environ)
    env.update(env_overrides)
    out = open(f'{session}/stream.jsonl', 'w', encoding='utf-8')
    err = open(f'{session}/stderr.log', 'w', encoding='utf-8')
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                            creationflags=flags)
    run = {
        'started': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'pid': proc.pid,
        'cwd': cwd,
        'command': cmd,
        'boundary_policy': policy_file,
        'env_overrides': env_overrides,
    }
    with open(f'{session}/run.json', 'w', encoding='utf-8', newline='\n') as f:
        json.dump(run, f, indent=1)
    print(json.dumps(run, indent=1))


if __name__ == '__main__':
    main()
