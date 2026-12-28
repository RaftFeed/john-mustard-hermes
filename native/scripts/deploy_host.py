"""Apply a tested Git commit to the native host service with code-only rollback."""

import argparse
import fcntl
import importlib.util
import inspect
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

from test_runtime import test_command, test_environment


def checked(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def healthy(root):
    if subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-native']).returncode:
        return False
    try:
        with urllib.request.urlopen('http://127.0.0.1:3010/health', timeout=3) as response:
            data = json.load(response)
            return (data.get('status') == 'connected' and
                    data.get('session') == str(root / 'home/platforms/whatsapp/session'))
    except Exception:
        return False


def validate_runtime_release(release):
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from release_guard import validate_release
    validate_release(release)
    if not (Path(release) / 'skills/john-delegate-opencode/SKILL.md').is_file():
        raise ValueError('Release missing the required deployment worker skill.')


def wait_healthy(root):
    """A single lucky health response is not sufficient activation proof."""
    deadline = time.monotonic() + 100
    consecutive = 0
    while consecutive < 3:
        consecutive = consecutive + 1 if healthy(root) else 0
        if time.monotonic() >= deadline:
            raise RuntimeError('Native gateway/WhatsApp health did not stabilize.')
        if consecutive < 3:
            time.sleep(2)


def wait_dashboard_healthy(release):
    """Confirm the restarted service serves assets from the tested release."""
    expected = (release / 'dashboard/app.js').read_bytes()
    deadline = time.monotonic() + 30
    while True:
        active = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-dashboard']).returncode == 0
        if active:
            try:
                with urllib.request.urlopen('http://127.0.0.1:4600/dashboard/app.js', timeout=3) as response:
                    if response.read(len(expected) + 1) == expected:
                        return
            except OSError:
                pass
        if time.monotonic() >= deadline:
            raise RuntimeError('Dashboard did not serve the tested release.')
        time.sleep(1)


def ensure_external_deploy(cgroup_file=Path('/proc/self/cgroup')):
    """Do not let restarting John kill the deployer's health/rollback process."""
    groups = cgroup_file.read_text()
    if any(part in {'john-native.service', 'john-dashboard.service', 'john-desktop.service'} for line in groups.splitlines()
           for part in line.split('/')):
        raise RuntimeError('Deploy from a separate systemd user unit or operator SSH process, not a John service.')


# The receiver unit allows ten minutes and its tests take about two and a half.
IDLE_WAIT_SECONDS = 300


def desktop_waiting(home, entry):
    """Desktop keeps its entry while a chat is merely open. A running turn also leaves a marker."""
    pid = entry.get('pid') if isinstance(entry, dict) and entry.get('surface') == 'desktop' else None
    if type(pid) is not int or pid <= 0:
        return False
    if not Path(f'/proc/{pid}').exists():
        return True  # Left behind by a stopped service.
    markers = home / 'desktop/interrupted_turns.json'
    if not markers.exists():
        return True
    turns = json.loads(markers.read_text())
    return isinstance(turns, dict) and all(
        isinstance(turn, dict) and turn.get('writer_pid') not in (None, pid) for turn in turns.values())


def ensure_idle(root, timeout=0):
    """Fail closed before switching releases if foreground work is active/unknown."""
    deadline = time.time() + timeout
    while True:
        busy = False
        for home in (root / 'home', root / 'home/profiles/owner'):
            registry = home / 'runtime/active_sessions.json'
            if not registry.exists():
                continue
            state = json.loads(registry.read_text())
            if not isinstance(state, dict) or not isinstance(state.get('entries'), list):
                raise RuntimeError('Cannot verify active conversation state; deployment deferred.')
            if not all(desktop_waiting(home, entry) for entry in state['entries']):
                busy = True
                break
        if not busy:
            return
        if time.time() >= deadline:
            raise RuntimeError('Active conversation; deployment deferred without restart.')
        time.sleep(1)


def deploy(repo, sha, root):
    ensure_external_deploy()
    repo, root = Path(repo).resolve(strict=True), Path(root).resolve(strict=True)
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Commit SHA must be explicit.')
    origin = subprocess.check_output(['git', '-C', str(repo), 'remote', 'get-url', 'origin'], text=True).strip()
    if origin not in {'https://github.com/RaftFeed/john-mustard-hermes.git',
                      'git@github.com:RaftFeed/john-mustard-hermes.git'}:
        raise ValueError('Unexpected source repository.')
    with (root / '.deploy.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return activate_release(repo, sha, root)


def install_managed_link(path, target, root, label, backups):
    original = ('link', path.readlink()) if path.is_symlink() else ('directory', None) if path.exists() else ('absent', None)
    backups.append((path, original, None))
    if path.is_dir() and not path.is_symlink():
        backup = root / ('before-' + label + '-' + str(time.time_ns()))
        path.rename(backup)
        backups[-1] = (path, original, backup)
    if path.is_symlink():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target, target_is_directory=True)


def link_coding_guidance(root, current, backups):
    guides = current / 'native/worker_skills'
    if not (guides / 'john-delegate-coding/SKILL.md').is_file():
        return  # Older releases predate the shared skill.
    owner = root / 'home/profiles/owner'
    install_managed_link(owner / 'skills/john-delegate-coding', guides / 'john-delegate-coding',
                         root, 'owner-delegate-coding', backups)
    install_managed_link(owner / 'worker_skills', guides, root, 'owner-worker-guides', backups)


def upgrade_briefing_script(home, backups):
    """Upgrade the installed managed entrypoint without touching schedule/claims."""
    path = home / 'scripts/john-briefing-digest.py'
    if not path.is_file():
        return
    original = path.read_bytes()
    source = original.decode('utf-8')
    old_import = 'from john.briefing import _run_digest_delivery\n'
    if old_import not in source:
        if 'from john.briefing import _digest_main\n' in source:
            return
        raise ValueError('Unrecognized managed briefing script; refusing overwrite.')
    if '\n_run_digest_delivery(' not in source:
        raise ValueError('Unrecognized managed briefing entrypoint.')
    upgraded = source.replace(old_import, 'from john.briefing import _digest_main\n')
    upgraded = upgraded.replace('\n_run_digest_delivery(', '\n_digest_main(')
    compile(upgraded, str(path), 'exec')
    backups.append((path, original))
    pending = path.with_suffix('.new')
    pending.write_text(upgraded, encoding='utf-8')
    pending.chmod(path.stat().st_mode & 0o777)
    pending.replace(path)


def _read_env(path):
    """Parse KEY=VALUE / KEY="json-string" lines from an existing .env file."""
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or '=' not in stripped:
            continue
        key, raw = stripped.split('=', 1)
        key = key.strip()
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"'):
            try:
                values[key] = str(json.loads(raw))
                continue
            except json.JSONDecodeError:
                pass
        elif raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
            raw = raw[1:-1]
        values[key] = raw
    return values


def check_whatsapp_policy(home):
    """Reject a known startup refusal before touching the current release."""
    path = home / 'config.yaml'
    if not path.is_file():
        return
    from ruamel.yaml import YAML
    config = YAML(typ='safe').load(path.read_text(encoding='utf-8')) or {}
    platform = config.get('platforms', {}).get('whatsapp', {})
    if not platform.get('enabled'):
        return
    extra = platform.get('extra', {})
    env = _read_env(home / '.env')

    def policy(name):
        return str(extra.get(name) or env.get('WHATSAPP_' + name.upper(), '')).strip().lower()

    if policy('dm_policy') == 'open':
        raise RuntimeError('WhatsApp DM access must remain restricted.')
    if policy('group_policy') != 'open':
        return
    if env.get('WHATSAPP_ALLOW_ALL_USERS', '').strip().lower() not in {'true', 'yes', '1'}:
        raise RuntimeError('Open WhatsApp groups require explicit WhatsApp opt-in. Deployment stopped before restart.')
    allowed = extra.get('allow_from') or []
    if (policy('dm_policy') != 'allowlist' or not isinstance(allowed, list) or not allowed
            or any(not re.fullmatch(r'\+?[0-9]+(?:@(?:s\.whatsapp\.net|lid))?', str(item).strip()) for item in allowed)
            or '*' in env.get('WHATSAPP_ALLOWED_USERS', '')):
        raise RuntimeError('Open groups require a nonempty, restricted WhatsApp DM allowlist.')


def ensure_learning_enabled(home, backups):
    """Enable Layer 3 opt-in learning on provisioned .env files unless explicitly set."""
    env_path = home / '.env'
    if not env_path.is_file():
        return
    parsed = _read_env(env_path)
    if parsed.get('JOHN_LEARNING_ENABLED'):
        return
    original = env_path.read_bytes()
    backups.append((env_path, original))
    lines = original.decode('utf-8').splitlines()
    replaced = False
    for index, line in enumerate(lines):
        if line.strip().startswith('JOHN_LEARNING_ENABLED='):
            lines[index] = 'JOHN_LEARNING_ENABLED="1"'
            replaced = True
            break
    if not replaced:
        lines.append('JOHN_LEARNING_ENABLED="1"')
    text = '\n'.join(lines) + '\n'
    pending = env_path.with_name('.env.new')
    pending.write_text(text, encoding='utf-8')
    pending.chmod(env_path.stat().st_mode & 0o777 or 0o600)
    pending.replace(env_path)


def seed_knowledge_from_sqlite(release, root, kroot):
    """Idempotently seed missing people/facts markdown files from configured SQLite."""
    script = release / 'scripts/migrate_knowledge.py'
    if not script.is_file():
        return
    cfg = {**_read_env(root / 'home/profiles/owner/.env'), **_read_env(root / 'home/.env')}
    db_raw = cfg.get('JOHN_DB_PATH', '')
    if not db_raw:
        return
    db_path = Path(db_raw).expanduser()
    if not db_path.is_file():
        return
    spec = importlib.util.spec_from_file_location('john_migrate_knowledge', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.sync_knowledge(
        db_path, kroot, owner_ids=cfg.get('JOHN_OWNER_IDS', ''), skip_existing=True,
    )


def _bridge_port(root):
    """Resolve local WhatsApp bridge port from default profile config.yaml."""
    config_path = Path(root) / 'home/config.yaml'
    if config_path.is_file():
        try:
            text = config_path.read_text(encoding='utf-8')
            try:
                from ruamel.yaml import YAML
                config = YAML(typ='safe').load(text) or {}
                port = ((config.get('platforms') or {}).get('whatsapp') or {}).get('extra', {}).get('bridge_port')
                if isinstance(port, int) and 1 <= port <= 65535:
                    return port
            except Exception:
                match = re.search(r'(?m)^\s*bridge_port\s*:\s*(\d+)\s*$', text)
                if match:
                    port = int(match.group(1))
                    if 1 <= port <= 65535:
                        return port
        except Exception:
            pass
    return 3010


def _load_workflow_notice(root):
    for candidate in (Path(root) / 'code/native/plugins', Path(__file__).resolve().parents[1] / 'plugins'):
        if (candidate / 'john/workflow_notice.py').is_file():
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            from john import workflow_notice
            return workflow_notice
    return None


def snapshot_before_deploy(root, sha):
    """Fail before any live change when the data cannot be copied and verified."""
    from snapshot import read_env, take_snapshot
    env = {**read_env(root / 'home/.env'), **read_env(root / 'home/profiles/owner/.env')}
    if not env.get('JOHN_DB_PATH'):
        return None  # A new installation has no business data yet.
    return take_snapshot(root, sha[:12])


DEFAULT_TOOLSETS = {'john', 'web', 'clarify', 'vision', 'image_gen'}


def check_default_toolsets(home):
    """Groups and other people use this profile, so host tools must never enter it."""
    path = home / 'config.yaml'
    if not path.is_file():
        return
    from ruamel.yaml import YAML
    config = YAML(typ='safe').load(path.read_text(encoding='utf-8')) or {}
    toolsets = (config.get('platform_toolsets') or {}).get('whatsapp')
    if toolsets is None and not ((config.get('platforms') or {}).get('whatsapp') or {}).get('enabled'):
        return
    if not isinstance(toolsets, list) or not set(toolsets) <= DEFAULT_TOOLSETS:
        raise RuntimeError('The default profile must not receive host tools. Deployment stopped before restart.')


def start_native():
    # Earlier restarts count toward the start limit and could refuse this one.
    subprocess.run(['systemctl', '--user', 'reset-failed', 'john-native'], check=False)
    checked(['systemctl', '--user', 'restart', 'john-native'])


def desktop_enabled():
    """The owner switches Desktop off with `systemctl --user disable --now john-desktop`."""
    return (Path.home() / '.config/systemd/user/john-desktop.service').is_file() and subprocess.run(
        ['systemctl', '--user', 'is-enabled', '--quiet', 'john-desktop']).returncode == 0


def _deploy_title(sha):
    # receive_deploy runs this script from the checkout, even after rollback.
    try:
        head, _, subject = subprocess.check_output(
            ['git', '-C', str(Path(__file__).resolve().parents[2]), 'show', '-s', '--format=%H%n%s', 'HEAD'],
            text=True, stderr=subprocess.DEVNULL, timeout=5,
        ).partition('\n')
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return subject.strip() if head == sha else None


def notify_owner(root, sha, *, success):
    """Best-effort WhatsApp completion notice via local bridge + DM context mirror. Never raises."""
    try:
        root = Path(root)
        chat_id = ''
        env_values = _read_env(root / 'home/profiles/owner/.env')
        if not env_values:
            env_values = _read_env(root / 'home/.env')
        owners = [token.strip() for token in env_values.get('JOHN_OWNER_IDS', '').split(',') if token.strip()]
        if owners:
            # Bare digits may be a LID, so prefer an identity that names its domain.
            chat_id = next((owner for owner in owners if '@' in owner), owners[0] + '@s.whatsapp.net')
        if not chat_id:
            return False
        notice_mod = None
        try:
            notice_mod = _load_workflow_notice(root)
        except Exception:
            notice_mod = None
        if notice_mod is not None:
            render = notice_mod.render_deploy_notice
            options = {}
            try:
                parameter = inspect.signature(render).parameters.get('title')
            except (TypeError, ValueError):
                parameter = None
            if parameter and parameter.kind in (inspect.Parameter.KEYWORD_ONLY,
                                                inspect.Parameter.POSITIONAL_OR_KEYWORD):
                options['title'] = _deploy_title(sha)
            message = render(sha, success=success, home=root / 'home/profiles/owner', **options)
        elif success:
            message = "Lord Rafid, versi baru gw udah aktif dan bisa dipakai."
        else:
            message = "Lord Rafid, versi barunya gagal jalan. Gw udah balik ke versi sebelumnya."
        port = _bridge_port(root)
        payload = json.dumps({'chatId': chat_id, 'message': message}).encode('utf-8')
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/send',
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            ok = 200 <= getattr(resp, 'status', 500) < 300
        if ok and notice_mod is not None:
            notice_mod.mirror_owner_delivery(root, chat_id, message)
        return ok
    except Exception:
        return False


def activate_release(repo, sha, root):
    release = root / 'releases' / sha
    if not release.exists():
        archive = subprocess.check_output(['git', '-C', str(repo), 'archive', sha])
        release.mkdir(parents=True, mode=0o700)
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            source.extractall(release, filter='data')
    validate_runtime_release(release)
    # Tests generate scripts/jobs: never point their profile at the live scheduler.
    with tempfile.TemporaryDirectory(prefix='john-deploy-tests-') as test_home, \
            (root / ('tests-' + sha + '.log')).open('w') as log:
        env = test_environment(test_home, root / 'hermes-source')
        env['PATH'] = str(root / 'bin') + ':' + str(Path.home() / '.local/bin') + ':' + env.get('PATH', '')
        smoke = ('import sys;sys.path.insert(0,' + repr(str(root / 'hermes-source')) + ');'
                 'import hermes_bootstrap;from agent.provider_media import GENERATED_SUBDIR,MEDIA_CACHE_MAX_AGE_HOURS;'
                 'from gateway.platforms.base import BasePlatformAdapter')
        checked([sys.executable, '-I', '-c', smoke], env=env, stdout=log, stderr=subprocess.STDOUT, timeout=30)
        checked(test_command(root / 'hermes-source'), cwd=release, env=env,
                stdout=log, stderr=subprocess.STDOUT, timeout=180)
    current = root / 'code'
    previous = current.resolve() if current.exists() else None
    if previous and not previous.is_relative_to(root):
        raise ValueError('Previous release is outside the native installation.')
    was_active = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-native']).returncode == 0
    unit = Path.home() / '.config/systemd/user/john-native.service'
    old_unit = unit.read_bytes() if unit.exists() else None
    launcher = root / 'launchers/desktop_runtime.py'
    old_launcher = launcher.read_bytes() if launcher.exists() else None
    guard_launcher = root / 'launchers/release_guard.py'
    old_guard = guard_launcher.read_bytes() if guard_launcher.exists() else None
    dashboard_unit = Path.home() / '.config/systemd/user/john-dashboard.service'
    dashboard_active = dashboard_unit.is_file() and subprocess.run(
        ['systemctl', '--user', 'is-active', '--quiet', 'john-dashboard']
    ).returncode == 0
    desktop_on = desktop_enabled()
    desktop_stopped = False
    dashboard_link = root / 'dashboard-release'
    dashboard_previous = dashboard_original = None
    if dashboard_active:
        if not dashboard_link.is_symlink():
            raise ValueError('Active dashboard must use the managed dashboard-release link.')
        dashboard_original = dashboard_link.readlink()
        dashboard_previous = dashboard_link.resolve(strict=True)
        if not dashboard_previous.is_relative_to(root):
            raise ValueError('Previous dashboard release is outside the native installation.')
        for name in ('dashboard/app.js', 'src/dashboard/index.js', 'native/scripts/john_dashboard.mjs',
                     'native/scripts/dashboard_native.py', 'native/host/john-dashboard.service'):
            if not (release / name).is_file():
                raise ValueError('Release is missing required dashboard files.')
        if not (dashboard_previous / 'dashboard/app.js').is_file():
            raise ValueError('Previous dashboard release is incomplete; rollback cannot be verified.')
    plugin_backups = []
    soul_backups = []
    restart_attempted = False
    dashboard_restart_attempted = False
    # This check is after test gates, before any live release or policy mutation.
    ensure_idle(root, timeout=IDLE_WAIT_SECONDS)
    check_whatsapp_policy(root / 'home')
    check_default_toolsets(root / 'home')
    snapshot_before_deploy(root, sha)
    try:
        launcher.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary_launcher = launcher.with_suffix('.py.new')
        shutil.copyfile(release / 'native/scripts/desktop_runtime.py', temporary_launcher)
        temporary_launcher.chmod(0o600)
        temporary_launcher.replace(launcher)
        temporary_guard = guard_launcher.with_suffix('.py.new')
        shutil.copyfile(release / 'native/scripts/release_guard.py', temporary_guard)
        temporary_guard.chmod(0o600)
        temporary_guard.replace(guard_launcher)
        if current.is_dir() and not current.is_symlink():
            previous = root / ('pre-release-' + str(int(time.time())))
            current.rename(previous)
        next_link = root / '.code-next'
        if next_link.is_symlink():
            next_link.unlink()
        next_link.symlink_to(release, target_is_directory=True)
        next_link.replace(current)
        # Settings are owner-only and share exact-byte rollback with SOUL/scripts.
        from owner_approvals import apply as apply_owner_approvals
        apply_owner_approvals(root / 'home/profiles/owner', root / 'hermes-source', soul_backups)
        from bridge_resilience import apply as apply_bridge_resilience
        apply_bridge_resilience(root / 'hermes-source', soul_backups)
        for label, home in [('default', root / 'home'), ('owner', root / 'home/profiles/owner')]:
            from natural_reminders import apply as apply_natural_reminders
            apply_natural_reminders(home, root / 'hermes-source', soul_backups)
            from group_sessions import apply as apply_group_sessions
            apply_group_sessions(home, root / 'hermes-source', soul_backups)
            from mention_patterns import apply as apply_mention_patterns
            apply_mention_patterns(home, root / 'hermes-source', soul_backups)
            from default_model import apply as apply_default_model
            apply_default_model(home, root / 'hermes-source', soul_backups)
            from media_models import apply as apply_media_models
            apply_media_models(home, root / 'hermes-source', soul_backups)
            soul = home / 'SOUL.md'
            soul_backups.append((soul, soul.read_bytes() if soul.exists() else None))
            owner_soul_src = release / 'native/host/OWNER_SOUL.md'
            legacy_frozen_soul = Path('/etc/john-native/frozen/native/host/SOUL.md').exists()
            if label == 'owner' and owner_soul_src.is_file():
                staged_owner_soul = home / 'OWNER_SOUL.md'
                soul_backups.append((staged_owner_soul, staged_owner_soul.read_bytes() if staged_owner_soul.exists() else None))
                staged_owner_soul.write_bytes(owner_soul_src.read_bytes())
                if not legacy_frozen_soul:
                    soul.write_bytes(owner_soul_src.read_bytes())
                else:
                    soul.write_bytes((release / 'native/host/SOUL.md').read_bytes())
            else:
                soul.write_bytes((release / 'native/host/SOUL.md').read_bytes())
            if label == 'owner' and (release / 'native/host/HEARTBEAT.md').is_file():
                hb_prompt = home / 'HEARTBEAT.md'
                soul_backups.append((hb_prompt, hb_prompt.read_bytes() if hb_prompt.exists() else None))
                hb_prompt.write_bytes((release / 'native/host/HEARTBEAT.md').read_bytes())
            ensure_learning_enabled(home, soul_backups)
            upgrade_briefing_script(home, soul_backups)
            for name in ['john', 'john_hour']:
                target = current / 'native/plugins' / name
                if not target.is_dir():
                    continue  # rolling back to a release before the optional engine
                plugin = home / 'plugins' / name
                install_managed_link(plugin, target, root, label + '-' + name, plugin_backups)
        if (release / 'knowledge').is_dir():
            kroot = root / 'knowledge'
            for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned', 'episodes', 'chats', 'personal_chats', 'proposals', 'skill_drafts'):
                (kroot / sub).mkdir(parents=True, mode=0o700, exist_ok=True)
            inv = release / 'knowledge/tools/inventory.md'
            if inv.is_file():
                shutil.copyfile(inv, kroot / 'tools/inventory.md')
            seed_knowledge_from_sqlite(release, root, kroot)
        (root / 'personal-wa').mkdir(mode=0o700, exist_ok=True)
        owner_skill = root / 'home/profiles/owner/skills/john-delegate-opencode'
        skill_source = current / 'skills/john-delegate-opencode'
        install_managed_link(owner_skill, skill_source, root, 'owner-deploy-skill', plugin_backups)
        self_update_skill = current / 'skills/john-self-update'
        if self_update_skill.is_dir():
            install_managed_link(root / 'home/profiles/owner/skills/john-self-update',
                                 self_update_skill, root, 'owner-self-update-skill', plugin_backups)
        coding_router_skill = current / 'skills/john-coding-router'
        if coding_router_skill.is_dir():
            install_managed_link(root / 'home/profiles/owner/skills/john-coding-router',
                                 coding_router_skill, root, 'owner-coding-router-skill', plugin_backups)
        for jarvis_skill in ('john-secretary', 'john-jarvis-ops', 'john-web-scraping',
                             'john-video-pipeline', 'john-laptop-bridge', 'saved-library'):
            skill_path = current / 'skills' / jarvis_skill
            if skill_path.is_dir():
                install_managed_link(root / 'home/profiles/owner/skills' / jarvis_skill,
                                     skill_path, root, 'owner-' + jarvis_skill, plugin_backups)
        link_coding_guidance(root, current, plugin_backups)
        shutil.copyfile(release / 'native/host/john-native.service', unit)
        if dashboard_active:
            soul_backups.append((dashboard_unit, dashboard_unit.read_bytes()))
            shutil.copyfile(release / 'native/host/john-dashboard.service', dashboard_unit)
        p_unit_src = release / 'native/host/john-personal-wa.service'
        p_unit = Path.home() / '.config/systemd/user/john-personal-wa.service'
        restart_personal_wa = False
        if p_unit_src.is_file():
            was_personal_wa_active = p_unit.exists() and subprocess.run(
                ['systemctl', '--user', 'is-active', '--quiet', 'john-personal-wa']
            ).returncode == 0
            old_p_unit = p_unit.read_bytes() if p_unit.exists() else None
            new_p_unit = p_unit_src.read_bytes()
            prev_listener = (previous / 'native/personal_wa/listener.mjs') if previous else None
            rel_listener = release / 'native/personal_wa/listener.mjs'
            old_listener = prev_listener.read_bytes() if (prev_listener and prev_listener.is_file()) else None
            new_listener = rel_listener.read_bytes() if rel_listener.is_file() else None
            restart_personal_wa = was_personal_wa_active and (
                old_p_unit != new_p_unit or old_listener != new_listener
            )
            soul_backups.append((p_unit, old_p_unit))
            p_unit.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            shutil.copyfile(p_unit_src, p_unit)
        desktop_source = release / 'native/host/john-desktop.service'
        if desktop_source.is_file():
            desktop_unit = Path.home() / '.config/systemd/user/john-desktop.service'
            soul_backups.append((desktop_unit, desktop_unit.read_bytes() if desktop_unit.exists() else None))
            shutil.copyfile(desktop_source, desktop_unit)
        checked(['systemctl', '--user', 'daemon-reload'])
        ensure_idle(root)
        if desktop_on:
            # No Desktop turn can start between the idle check and the new release.
            desktop_stopped = True
            subprocess.run(['systemctl', '--user', 'stop', 'john-desktop'], check=False)
        restart_attempted = True
        start_native()
        wait_healthy(root)
        if current.resolve() != release.resolve():
            raise RuntimeError('Startup guard restored another release; activation rejected.')
        if dashboard_active:
            next_dashboard = root / '.dashboard-next'
            if next_dashboard.is_symlink():
                next_dashboard.unlink()
            next_dashboard.symlink_to(release, target_is_directory=True)
            next_dashboard.replace(dashboard_link)
            dashboard_restart_attempted = True
            checked(['systemctl', '--user', 'restart', 'john-dashboard'])
            wait_dashboard_healthy(release)
        if restart_personal_wa:
            subprocess.run(['systemctl', '--user', 'restart', 'john-personal-wa'], check=False)
        if desktop_stopped:
            # Desktop is optional: its failure must not roll back a healthy John.
            subprocess.run(['systemctl', '--user', 'start', 'john-desktop'], check=False)
    except Exception:
        if dashboard_restart_attempted:
            rollback_dashboard = root / '.dashboard-rollback'
            if rollback_dashboard.is_symlink():
                rollback_dashboard.unlink()
            rollback_dashboard.symlink_to(dashboard_original, target_is_directory=True)
            rollback_dashboard.replace(dashboard_link)
        if restart_attempted:
            subprocess.run(['systemctl', '--user', 'stop', 'john-native'], check=False)
        if previous:
            rollback = root / '.code-rollback'
            if rollback.is_symlink():
                rollback.unlink()
            rollback.symlink_to(previous, target_is_directory=True)
            rollback.replace(current)
        for plugin, original, backup in reversed(plugin_backups):
            if plugin.is_symlink():
                plugin.unlink()
            if backup and backup.exists():
                backup.rename(plugin)
            elif original[0] == 'link':
                plugin.symlink_to(original[1], target_is_directory=True)
        for soul, content in reversed(soul_backups):
            if content is None:
                soul.unlink(missing_ok=True)
            else:
                soul.write_bytes(content)
        if old_launcher is None:
            launcher.unlink(missing_ok=True)
        else:
            launcher.write_bytes(old_launcher)
        if old_guard is None:
            guard_launcher.unlink(missing_ok=True)
        else:
            guard_launcher.write_bytes(old_guard)
        if old_unit is not None:
            unit.write_bytes(old_unit)
        else:
            unit.unlink(missing_ok=True)
        checked(['systemctl', '--user', 'daemon-reload'])
        try:
            if restart_attempted and was_active and previous:
                start_native()
                wait_healthy(root)
        finally:
            if desktop_stopped:
                subprocess.run(['systemctl', '--user', 'start', 'john-desktop'], check=False)
            if dashboard_restart_attempted:
                checked(['systemctl', '--user', 'restart', 'john-dashboard'])
                wait_dashboard_healthy(dashboard_previous)
        try:
            notify_owner(root, sha, success=False)
        except Exception:
            pass
        raise
    state = {'sha': sha, 'previous': str(previous) if previous else None, 'time': int(time.time())}
    pending = root / '.active-release.json'
    pending.write_text(json.dumps(state))
    pending.replace(root / 'active-release.json')
    verified = root / '.last-healthy-release.json'
    verified.write_text(json.dumps(state))
    verified.replace(root / 'last-healthy-release.json')
    prune_old_releases(root, active_sha=sha, previous_path=previous, dashboard_previous_path=dashboard_previous)
    print(json.dumps({'deployed': sha, 'health': 'connected'}))
    try:
        notify_owner(root, sha, success=True)
    except Exception:
        pass


def prune_old_releases(root, *, active_sha, previous_path=None, dashboard_previous_path=None,
                       keep_releases=5, keep_logs=10):
    """Remove old release directories and test logs while preserving active/previous."""
    root = Path(root)
    releases_dir = root / 'releases'
    if releases_dir.is_dir():
        protected = {(releases_dir / active_sha).resolve()} if active_sha else set()
        if previous_path:
            protected.add(Path(previous_path).resolve())
        if (root / 'dashboard-release').is_symlink():
            protected.add((root / 'dashboard-release').resolve())
        if dashboard_previous_path:
            protected.add(Path(dashboard_previous_path).resolve())
        releases = [p for p in releases_dir.iterdir() if p.is_dir() and not p.is_symlink()]
        releases.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
        for old in releases[max(0, keep_releases):]:
            if old.resolve() not in protected:
                shutil.rmtree(old, ignore_errors=True)
    active_log = (root / ('tests-' + active_sha + '.log')).resolve() if active_sha else None
    logs = [p for p in root.glob('tests-*.log') if p.is_file() and not p.is_symlink()]
    logs.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    for old_log in logs[max(0, keep_logs):]:
        if active_log is None or old_log.resolve() != active_log:
            old_log.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--sha', required=True)
    parser.add_argument('--root', required=True)
    args = parser.parse_args()
    deploy(args.repo, args.sha, args.root)
