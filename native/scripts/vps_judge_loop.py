"""Standalone opt-in Fresh Zero-Memory Judge loop CLI for non-John VPS repos (Route B)."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


DEFAULT_MAX_ROUNDS = 4
DEFAULT_CODEX_MODEL = 'gpt-6.3-astra'
DEFAULT_AGY_MODEL = 'gemini-helium-high'
WORKER_SKILLS_DIR = Path(__file__).resolve().parents[1] / 'worker_skills'

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
import workflow_sandbox as _sandbox


def read_rubric():
    rubric = WORKER_SKILLS_DIR / 'judge-rubric.md'
    if rubric.is_file():
        return rubric.read_text(encoding='utf-8')
    return (
        'Audit the repository read-only against the accepted plan. '
        'Return only JSON with approved, summary, findings, revision_instructions.'
    )


def build_implementer_prompt(repo, plan_text, revision_feedback=''):
    skills = ', '.join(
        f'{WORKER_SKILLS_DIR / name}'
        for name in (
            'using-skill.md', 'ponytail.md', 'systematic-debugging.md',
            'build-error-resolver.md', 'safe-refactoring.md',
            'api-and-interface-design.md', 'verification-before-completion.md',
            'security-review.md', 'frontend-design.md', 'noslop.md',
        )
    )
    parts = [
        '# Implementer Task',
        f'Repository: {Path(repo).resolve()}',
        f'Consult worker skills if relevant: {skills}',
        'Apply minimal, complete changes matching the accepted plan. Do not commit or push.',
        '',
        '## Accepted Plan',
        str(plan_text).strip(),
    ]
    if revision_feedback:
        parts.extend(['', '## Revision Feedback', str(revision_feedback).strip()])
    return '\n'.join(parts) + '\n'


def build_judge_prompt(repo, plan_text, rubric_text=None):
    """Build strictly isolated Judge prompt: zero round numbers, history, or implementer summary."""
    rubric = rubric_text if rubric_text is not None else read_rubric()
    return (
        '# Independent Read-Only Audit\n\n'
        f'Repository: {Path(repo).resolve()}\n\n'
        '## Rubric\n' + rubric.strip() + '\n\n'
        '## Accepted Plan\n' + str(plan_text).strip() + '\n\n'
        '## Required JSON Output Schema\n'
        'Return ONLY one valid JSON object:\n'
        '{"approved": true|false, "summary": "...", '
        '"findings": [{"severity": "blocker|major|minor", "file": "...", "line": 0, '
        '"issue": "...", "fix": "..."}], "revision_instructions": "..."}\n'
    )


def _extract_json_object(text):
    raw = str(text or '').strip()
    if not raw:
        raise ValueError('Empty judge output.')
    fenced = re.search(r'```(?:json)?\s*(\{.*\})\s*```', raw, re.S)
    if fenced:
        return json.loads(fenced.group(1))
    try:
        return json.loads(raw)
    except ValueError:
        start, end = raw.find('{'), raw.rfind('}')
        if start != -1 and end > start:
            return json.loads(raw[start:end + 1])
        raise ValueError('No JSON object found in judge output.')


def parse_verdict(raw_text):
    text = str(raw_text or '').strip()
    if not text:
        raise ValueError('Empty judge output.')
    candidates = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            if 'approved' in event and 'findings' in event:
                candidates.append(json.dumps(event))
            elif isinstance(event.get('result'), str):
                candidates.append(event['result'])
            elif isinstance(event.get('item'), dict) and isinstance(event['item'].get('text'), str):
                candidates.append(event['item']['text'])
    for candidate in reversed(candidates):
        try:
            data = _extract_json_object(candidate)
            if isinstance(data, dict) and 'approved' in data:
                return _validate_verdict(data)
        except ValueError:
            continue
    return _validate_verdict(_extract_json_object(text))


def _validate_verdict(data):
    if (not isinstance(data, dict) or not isinstance(data.get('approved'), bool)
            or not isinstance(data.get('summary'), str)
            or not isinstance(data.get('findings'), list)
            or not isinstance(data.get('revision_instructions'), str)):
        raise ValueError('Malformed judge verdict schema.')
    findings = []
    for item in data['findings']:
        if not isinstance(item, dict):
            raise ValueError('Malformed finding entry.')
        severity = str(item.get('severity', '')).strip().lower()
        if severity not in {'blocker', 'major', 'minor'}:
            raise ValueError('Invalid finding severity.')
        findings.append({
            'severity': severity,
            'file': str(item.get('file', ''))[:240],
            'line': int(item['line']) if isinstance(item.get('line'), int) else 0,
            'issue': str(item.get('issue', ''))[:500],
            'fix': str(item.get('fix', ''))[:500],
        })
    return {
        'approved': data['approved'],
        'summary': data['summary'][:500],
        'findings': findings,
        'revision_instructions': data['revision_instructions'][:4000],
    }


def verdict_approved(verdict):
    if not isinstance(verdict, dict) or verdict.get('approved') is not True:
        return False
    findings = verdict.get('findings')
    if not isinstance(findings, list):
        return False
    return not any(
        isinstance(f, dict) and str(f.get('severity', '')).lower() in {'blocker', 'major'}
        for f in findings
    )


def _engine_argv(engine, model, repo, prompt_file, *, sandbox_mode='implementer'):
    if engine == 'codex':
        selected = model or DEFAULT_CODEX_MODEL
        argv = [
            'codex', 'exec', '--skip-git-repo-check', '--model', selected,
            '-c', 'model_reasoning_effort=medium', '--ephemeral', '--json',
        ]
        if sandbox_mode == 'implementer':
            argv.append('--full-auto')
        elif sandbox_mode == 'judge_bwrap':
            argv.append('--dangerously-bypass-approvals-and-sandbox')
        argv.extend(['-C', str(repo), '-'])
        return argv
    if engine == 'agy':
        selected = model or DEFAULT_AGY_MODEL
        return [
            'agy', '--model', selected, '--output-format', 'stream-json',
            '-p=Follow instructions in ' + str(prompt_file),
        ]
    raise ValueError('Unsupported engine: ' + str(engine))


def build_judge_bwrap_argv(repo, inner_argv, prompt_file, *, engine='codex',
                           home_dir=None, state_dir=None, round_num=1):
    """Wrap Judge command in read-only bwrap with CLI/node/auth and fresh per-round state."""
    round_num = int(round_num)
    if round_num < 1:
        raise ValueError('round_num must be >= 1')
    repo_str = str(Path(repo).resolve())
    prompt_str = str(Path(prompt_file).resolve())
    host_home = Path(home_dir) if home_dir is not None else Path.home()
    state_root = Path(state_dir) if state_dir is not None else Path(prompt_file).resolve().parent
    raw_exe = inner_argv[0]
    found_exe = shutil.which(raw_exe) or (raw_exe if Path(raw_exe).is_file() else None)
    resolved_exe = str(Path(found_exe).resolve()) if found_exe else raw_exe
    node_dir = _sandbox.resolve_node_dir(resolved_exe) if found_exe else None
    path_env = f'{node_dir}/bin:/usr/local/bin:/usr/bin:/bin' if node_dir else '/usr/local/bin:/usr/bin:/bin'

    argv = [
        '/usr/bin/bwrap', '--die-with-parent', '--new-session', '--unshare-all',
        '--clearenv', '--ro-bind', '/usr', '/usr', '--dev', '/dev', '--proc', '/proc',
        '--tmpfs', '/tmp', '--dir', '/tmp/home',
        '--setenv', 'HOME', '/tmp/home',
        '--setenv', 'LANG', 'C.UTF-8',
        '--setenv', 'GIT_TERMINAL_PROMPT', '0',
        '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
        '--setenv', 'PATH', path_env,
        '--share-net',
    ]
    for name in ('/bin', '/sbin', '/lib', '/lib64', '/etc/ld.so.cache', '/etc/alternatives',
                 '/etc/ssl/certs', '/etc/passwd', '/etc/group', '/etc/localtime',
                 '/etc/resolv.conf', '/etc/hosts'):
        argv.extend(['--ro-bind-try', name, name])

    if engine == 'codex':
        auth = host_home / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        codex_home = state_root / f'codex-home-judge-{round_num}'
        codex_home.mkdir(parents=True, mode=0o700, exist_ok=True)
        argv.extend([
            '--setenv', 'CODEX_HOME', _sandbox.SANDBOX_CODEX_HOME,
            '--bind', str(codex_home), _sandbox.SANDBOX_CODEX_HOME,
            '--ro-bind', str(auth), f'{_sandbox.SANDBOX_CODEX_HOME}/auth.json',
        ])
    elif engine == 'agy':
        gemini_dir = host_home / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        agy_state = state_root / f'agy-state-judge-{round_num}'
        (agy_state / 'cache').mkdir(parents=True, mode=0o700, exist_ok=True)
        (agy_state / 'state').mkdir(parents=True, mode=0o700, exist_ok=True)
        agy_gemini = state_root / f'agy-gemini-judge-{round_num}'
        (agy_gemini / 'antigravity-cli').mkdir(parents=True, mode=0o700, exist_ok=True)
        argv.extend([
            '--setenv', 'XDG_CACHE_HOME', f'{_sandbox.SANDBOX_AGY_STATE}/cache',
            '--setenv', 'XDG_STATE_HOME', f'{_sandbox.SANDBOX_AGY_STATE}/state',
            '--bind', str(agy_state), _sandbox.SANDBOX_AGY_STATE,
            '--bind', str(agy_gemini), '/tmp/home/.gemini',
        ])
        for rel in ('antigravity-cli/antigravity-oauth-token-unified', 'antigravity-unified-session',
                    'antigravity-cli/installation_id', 'oauth_creds.json', 'settings.json'):
            src = gemini_dir / rel
            if src.is_file():
                argv.extend(['--ro-bind', str(src), f'/tmp/home/.gemini/{rel}'])
    else:
        raise ValueError('Unsupported engine: ' + str(engine))

    if node_dir is not None:
        argv.extend(['--ro-bind', str(node_dir), str(node_dir)])
    if found_exe and (node_dir is None or not Path(resolved_exe).is_relative_to(node_dir)):
        argv.extend(['--ro-bind', resolved_exe, resolved_exe])
    if WORKER_SKILLS_DIR.is_dir():
        argv.extend(['--ro-bind', str(WORKER_SKILLS_DIR), str(WORKER_SKILLS_DIR)])
    argv.extend([
        '--ro-bind', repo_str, repo_str,
        '--ro-bind', prompt_str, prompt_str,
        '--chdir', repo_str,
        resolved_exe, *inner_argv[1:],
    ])
    return argv


def _git_status(repo, runner=subprocess.run):
    res = runner(
        ['git', '-C', str(repo), 'status', '--porcelain'],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return res.stdout


def _format_feedback(verdict):
    lines = [f"Summary: {verdict['summary']}"]
    for item in verdict['findings']:
        loc = f"{item['file']}:{item['line']}" if item['line'] else item['file']
        lines.append(f"- [{item['severity']}] {loc}: {item['issue']} (fix: {item['fix']})")
    if verdict['revision_instructions']:
        lines.append('')
        lines.append(verdict['revision_instructions'])
    return '\n'.join(lines)


def run_loop(repo, plan_text, *, engine='codex', max_rounds=DEFAULT_MAX_ROUNDS,
             model=None, runner=subprocess.run, bwrap_path='/usr/bin/bwrap',
             is_linux=None):
    """Run Implementer -> Fresh Zero-Memory Judge loop inside repo."""
    repo = Path(repo).resolve()
    if max_rounds < 1:
        raise ValueError('max_rounds must be >= 1')
    if engine not in {'codex', 'agy'}:
        raise ValueError('engine must be codex or agy')
    use_bwrap = (
        (sys.platform.startswith('linux') if is_linux is None else bool(is_linux))
        and Path(bwrap_path).is_file()
    )
    revision_feedback = ''
    history = []
    with tempfile.TemporaryDirectory(prefix='vps-judge-loop-') as tmpdir:
        tmp = Path(tmpdir)
        for round_num in range(1, max_rounds + 1):
            impl_prompt_file = tmp / f'impl-{round_num}.md'
            impl_prompt_file.write_text(
                build_implementer_prompt(repo, plan_text, revision_feedback), encoding='utf-8',
            )
            impl_argv = _engine_argv(
                engine, model, repo, impl_prompt_file, sandbox_mode='implementer',
            )
            impl_stdin = impl_prompt_file.read_text(encoding='utf-8') if engine == 'codex' else None
            impl_res = runner(
                impl_argv, input=impl_stdin, capture_output=True, text=True,
                cwd=str(repo), check=False,
            )
            if impl_res.returncode != 0:
                return {
                    'ok': False,
                    'status': 'implementer_failed',
                    'rounds_run': round_num,
                    'engine': engine,
                    'approved': False,
                    'summary': f'Implementer exited with code {impl_res.returncode}.',
                    'findings': [],
                    'history': history,
                }

            before_status = _git_status(repo, runner=runner)
            judge_prompt_file = tmp / f'judge-{round_num}.md'
            judge_prompt_file.write_text(
                build_judge_prompt(repo, plan_text), encoding='utf-8',
            )
            judge_inner = _engine_argv(
                engine, model, repo, judge_prompt_file,
                sandbox_mode='judge_bwrap' if use_bwrap else 'judge',
            )
            judge_argv = (
                build_judge_bwrap_argv(
                    repo, judge_inner, judge_prompt_file,
                    engine=engine, state_dir=tmp, round_num=round_num,
                )
                if use_bwrap else judge_inner
            )
            judge_stdin = judge_prompt_file.read_text(encoding='utf-8') if engine == 'codex' else None
            judge_res = runner(
                judge_argv, input=judge_stdin, capture_output=True, text=True,
                cwd=str(repo), check=False,
            )
            after_status = _git_status(repo, runner=runner)
            if after_status != before_status:
                return {
                    'ok': False,
                    'status': 'judge_mutated_repo',
                    'rounds_run': round_num,
                    'engine': engine,
                    'approved': False,
                    'summary': 'Judge mutated the repository; failing closed.',
                    'findings': [],
                    'history': history,
                }
            if judge_res.returncode != 0:
                return {
                    'ok': False,
                    'status': 'judge_failed',
                    'rounds_run': round_num,
                    'engine': engine,
                    'approved': False,
                    'summary': f'Judge exited with code {judge_res.returncode}.',
                    'findings': [],
                    'history': history,
                }
            try:
                verdict = parse_verdict(judge_res.stdout)
            except (ValueError, json.JSONDecodeError) as err:
                return {
                    'ok': False,
                    'status': 'judge_malformed_verdict',
                    'rounds_run': round_num,
                    'engine': engine,
                    'approved': False,
                    'summary': f'Malformed judge verdict: {err}',
                    'findings': [],
                    'history': history,
                }
            approved = verdict_approved(verdict)
            history.append({
                'round': round_num,
                'approved': approved,
                'summary': verdict['summary'],
                'finding_count': len(verdict['findings']),
            })
            if approved:
                return {
                    'ok': True,
                    'status': 'approved',
                    'rounds_run': round_num,
                    'engine': engine,
                    'approved': True,
                    'summary': verdict['summary'],
                    'findings': verdict['findings'],
                    'history': history,
                }
            revision_feedback = _format_feedback(verdict)

    return {
        'ok': False,
        'status': 'max_rounds_reached',
        'rounds_run': max_rounds,
        'engine': engine,
        'approved': False,
        'summary': f'Not approved after {max_rounds} rounds.',
        'findings': verdict['findings'],
        'history': history,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Opt-in Fresh Zero-Memory Judge loop for VPS repos.')
    parser.add_argument('--repo', required=True, help='Target git repository path.')
    parser.add_argument('--plan-file', required=True, help='Path to accepted Markdown plan file.')
    parser.add_argument('--engine', choices=('codex', 'agy'), default='codex', help='Worker CLI engine.')
    parser.add_argument('--max-rounds', type=int, default=DEFAULT_MAX_ROUNDS, help='Maximum judge rounds.')
    parser.add_argument('--model', default=None, help='Optional model slug override.')
    args = parser.parse_args(argv)
    plan_text = Path(args.plan_file).read_text(encoding='utf-8')
    result = run_loop(
        args.repo, plan_text, engine=args.engine,
        max_rounds=args.max_rounds, model=args.model,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
