"""Owner-scoped self-repair evidence, without evaluating scripts or exposing secrets."""

import ast
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess


def git_head(repo):
    try:
        result = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', 'HEAD'],
                                capture_output=True, text=True, timeout=5)
        value = result.stdout.strip()
        return value if result.returncode == 0 and len(value) == 40 and all(c in '0123456789abcdef' for c in value) else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def briefing_binding(home, database, aliases):
    result = {'script_present': False, 'database_matches': None, 'target_captured': None,
              'target_currently_authorized': None}
    script = Path(home) / 'scripts/john-briefing-digest.py'
    if not script.is_file():
        return result
    result['script_present'] = True
    try:
        # Parse literals only. Never import/execute a generated delivery script.
        tree = ast.parse(script.read_text(encoding='utf-8'))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == '_digest_main']
        if len(calls) != 1 or len(calls[0].args) != 2:
            raise ValueError('Unexpected entrypoint')
        captured_db, captured_aliases = (ast.literal_eval(arg) for arg in calls[0].args)
        if not isinstance(captured_db, str) or not isinstance(captured_aliases, (list, tuple)):
            raise ValueError('Invalid binding')
        result['database_matches'] = Path(captured_db).resolve() == Path(database).resolve()
        with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True)) as db:
            row = db.execute('SELECT value FROM bot_settings WHERE key=?', ('john_briefing_chat',)).fetchone()
        target = row[0] if row else ''
        result['target_captured'] = bool(target and target in captured_aliases)
        result['target_currently_authorized'] = bool(target and target in aliases)
    except (OSError, ValueError, SyntaxError, TypeError, sqlite3.Error):
        result['error'] = 'BINDING_UNREADABLE'
    return result


def inspect_runtime(caller, read_config):
    caller.require_owner()
    from hermes_constants import get_hermes_home
    from hermes_cli.config import load_config_readonly
    from .identity import owner_aliases

    home = get_hermes_home()
    config = load_config_readonly()
    agent = config.get('agent') or {}
    database = read_config('JOHN_DB_PATH', '') or ''
    ids = read_config('JOHN_OWNER_IDS', '') or ''
    aliases = owner_aliases(ids) if ids else frozenset()
    source = Path(__file__).resolve().parents[3]
    # Business checkout is derived from the configured DB; no model-supplied path.
    checkout = Path(database).resolve().parent.parent if database else None
    return {
        'scope': 'authenticated_owner_dm',
        'profile_home': str(home),
        'profile_secrets': {'owner_ids_present': bool(ids), 'database_configured': bool(database)},
        'source_directory': str(source),
        'source_revision': source.name if len(source.name) == 40 else git_head(source),
        'business_checkout_head': git_head(checkout) if checkout else None,
        'execution': {'max_turns': agent.get('max_turns'),
                      'auto_recovery_cycles': agent.get('auto_recovery_cycles', 5),
                      'delegation_disabled': 'delegation' in (agent.get('disabled_toolsets') or [])},
        'briefing_script': briefing_binding(home, database, aliases),
        'limits': 'Checkout HEAD is not remote freshness; script binding is not delivery proof. '
                  'Terminal children do not inherit task-local secret scope. Never print secret values.',
    }
