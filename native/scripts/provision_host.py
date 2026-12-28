"""Prepare a separate native home with WA disabled and copied business data."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys


def env_text(values):
    return ''.join(key + '=' + json.dumps(str(value), ensure_ascii=False) + '\n'
                   for key, value in values.items() if value is not None)


def owner_routes(phone):
    """One route per person, not per alias: native matching expands phone/LID."""
    if not re.fullmatch(r'\d{5,20}', phone):
        raise ValueError('Owner route requires a configured international phone number.')
    return [{'name': 'owner-dm', 'platform': 'whatsapp', 'profile': 'owner',
             'chat_id': phone + '@s.whatsapp.net'}]


def install_coding_guidance(profile):
    guides = Path(__file__).resolve().parents[1] / 'worker_skills'
    skill = 'john-delegate-coding'
    shutil.copytree(guides / skill, profile / 'skills' / skill, dirs_exist_ok=True)
    shutil.copytree(guides, profile / 'worker_skills', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(skill))


def prepare(root, legacy, *, live=False):
    from dotenv import dotenv_values
    sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
    from john.identity import owner_aliases
    root, legacy = Path(root).resolve(), Path(legacy).resolve(strict=True)
    launcher = root / 'launchers/desktop_runtime.py'
    launcher.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name('desktop_runtime.py'), launcher)
    launcher.chmod(0o600)
    guard = launcher.with_name('release_guard.py')
    shutil.copyfile(Path(__file__).with_name('release_guard.py'), guard)
    guard.chmod(0o600)
    home = root / 'home'
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    (root / 'workspace').mkdir(mode=0o700, exist_ok=True)
    (root / 'group-context').mkdir(mode=0o700, exist_ok=True)
    original = dotenv_values(legacy / '.env')
    owner = original.get('OWNER_PHONE') or original.get('PRIMARY_USER_PHONE') or (original.get('ALLOWED_PHONE') or '').split(',')[0]
    aliases = set(owner_aliases(owner or ''))
    mapping = root / 'private/owner-lid.json'
    if mapping.is_file():
        verified = json.loads(mapping.read_text())
        if verified.get('phone') != re.sub(r'\D', '', owner.split('@')[0]):
            raise ValueError('Transport owner mapping does not match configured phone.')
        aliases.update(owner_aliases(str(verified['lid']).removesuffix('@lid') + '@lid'))
    # Only use explicit persisted LID mappings, not arithmetic inference.
    phone = re.sub(r'\D', '', owner.split('@')[0])
    session = legacy / 'hermes_whatsapp_session'
    for path in session.glob('lid-mapping-*.json'):
        if phone in path.name:
            value = json.loads(path.read_text())
            if isinstance(value, str) and re.fullmatch(r'\d+(?:@lid)?', value):
                aliases.update(owner_aliases(value.removesuffix('@lid') + '@lid'))
    ids = ','.join(sorted(aliases))
    router = json.loads((Path.home() / '.config/opencode/opencode.jsonc').read_text())['provider']['9router']['options']
    base = router['baseURL'].rstrip('/')
    if base not in {'http://127.0.0.1:20128/v1', 'https://ai.raftfeed.dev/v1'} or not router.get('apiKey'):
        raise ValueError('Expected provisioned 9Router configuration is unavailable.')
    database = legacy / 'data/bot.db'
    copy = root / 'staging/bot.db'
    copy.parent.mkdir(mode=0o700, exist_ok=True)
    if not live:
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        database = copy
    vault = legacy / 'vault' if live else root / 'staging/vault'
    if not live and not vault.exists():
        shutil.copytree(legacy / 'vault', vault)
    common_env = {'OPENAI_API_KEY': router['apiKey'], 'OPENAI_BASE_URL': base,
                  'JOHN_DB_PATH': str(database), 'JOHN_OWNER_IDS': ids,
                  'JOHN_VAULT_ROOT': str(vault), 'JOHN_EXPORT_ROOT': str(root / 'exports'),
                  'JOHN_MEDIA_CACHE_ROOTS': ','.join(str(profile / cache)
                      for profile in [home, home / 'profiles/owner']
                      for cache in ['cache', 'image_cache', 'audio_cache', 'video_cache', 'document_cache']),
                  'JOHN_KNOWLEDGE_ROOT': str(root / 'knowledge'),
                  'JOHN_LEGACY_VAULT_ROOTS': '/app/vault', 'WHATSAPP_MODE': 'bot'}
    common_env['JOHN_WHATSAPP_SESSION'] = str(home / 'platforms/whatsapp/session')
    allowed = original.get('WHITELIST_PHONE') or original.get('ALLOWED_PHONE') or phone
    common_env['WHATSAPP_ALLOWED_USERS'] = allowed
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as connection:
        groups = sorted({row[0] for table in ['todos', 'notes', 'reminders']
                         for row in connection.execute(f"SELECT DISTINCT chat_id FROM {table} WHERE chat_id LIKE '%@g.us'")})
    routes = owner_routes(phone)
    from operational_config import profile_settings
    base_settings = {'timezone': 'Asia/Jakarta', 'plugins.enabled': ['john'],
        'cron.wrap_response': False,
        'context.engine': 'john_hour',
        **profile_settings('default'),
        'model.provider': 'custom',
        'model.base_url': base, 'model.api_mode': 'chat_completions',
        'image_gen.provider': 'openai', 'image_gen.openai.base_url': base,
        'image_gen.openai.key_env': 'OPENAI_API_KEY',
        'image_gen.openai.model': 'ag/gemini-3.1-flash-image',
        'model.key_env': 'OPENAI_API_KEY', 'terminal.backend': 'local',
        'browser.backend': 'browser-use', 'browser.cloud_provider': 'local',
        'computer_use.no_overlay': True,
        'auxiliary.vision.provider': 'custom', 'auxiliary.vision.model': 'cx/gpt-6-luna',
        'auxiliary.vision.base_url': base, 'auxiliary.vision.key_env': 'OPENAI_API_KEY',
        'auxiliary.video.provider': 'custom',
        'auxiliary.video.base_url': base, 'auxiliary.video.key_env': 'OPENAI_API_KEY',
        'terminal.cwd': str(root / 'workspace'), 'terminal.timeout': 60,
        'approvals.mode': 'smart', 'memory.memory_enabled': False,
        'memory.user_profile_enabled': False, 'stt.enabled': True,
        'stt.provider': 'local', 'stt.local.model': 'base', 'stt.local.language': 'id',
        'stt.prompt': 'Percakapan Bahasa Indonesia. John Mustard, OpenCode, Hermes, VPS, GitHub, logbook, IPB.'}
    from mention_patterns import DEFAULT_MENTION_PATTERNS
    profile_settings = {
        home: {**base_settings, 'gateway.multiplex_profiles': True,
            'gateway.group_sessions_per_user': False,
            'whatsapp.require_mention': True, 'whatsapp.free_response_chats': [],
            'whatsapp.mention_patterns': list(DEFAULT_MENTION_PATTERNS),
            'terminal.cwd': str(root / 'group-context'),
            'gateway.profile_routes': routes, 'platform_toolsets.whatsapp': ['john', 'web', 'clarify', 'vision', 'image_gen'],
            'platforms.whatsapp.enabled': live and profile_settings('default')['platforms.whatsapp.enabled'], 'platforms.whatsapp.extra': {
                'bridge_port': 3010, 'session_path': str(home / 'platforms/whatsapp/session'),
                'bridge_script': str(root / 'hermes-source/scripts/whatsapp-bridge/bridge.js'),
                'dm_policy': 'allowlist', 'allow_from': allowed.split(','),
                'group_policy': 'open', 'group_allow_from': groups,
                'reply_prefix': '', 'send_read_receipts': False},
            'whatsapp.unauthorized_dm_behavior': 'ignore'},
        home / 'profiles/owner': {**base_settings, **profile_settings('owner'),
            'platform_toolsets.whatsapp': ['john', 'terminal', 'file', 'web', 'vision', 'video',
                'tts', 'skills', 'memory', 'session_search', 'cronjob', 'delegation', 'todo', 'clarify',
                'browser', 'computer_use', 'code_execution', 'image_gen'],
            'image_gen.provider': 'openai', 'image_gen.openai.base_url': base,
            'image_gen.openai.key_env': 'OPENAI_API_KEY',
            'image_gen.openai.model': 'ag/gemini-3.1-flash-image',
            'memory.memory_enabled': True, 'memory.user_profile_enabled': True,
            'tts.provider': 'john-fish'},
    }
    from owner_approvals import SETTINGS as owner_approval_settings
    profile_settings[home / 'profiles/owner'].update(owner_approval_settings)
    for profile, settings in profile_settings.items():
        profile.mkdir(parents=True, mode=0o700, exist_ok=True)
        secrets = dict(common_env)
        if profile != home:
            secrets['JOHN_ALLOW_OWNER_CRON_READS'] = 'true'
            github_key = Path.home() / '.ssh/john-native-github'
            if (root / 'private/github-access.json').is_file() and github_key.is_file():
                secrets['GIT_SSH_COMMAND'] = shlex.join(['ssh', '-i', str(github_key), '-o', 'IdentitiesOnly=yes',
                    '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + str(root / 'private/github_known_hosts'),
                    '-o', 'BatchMode=yes'])
                secrets['GIT_TERMINAL_PROMPT'] = '0'
            for key in ['FISH_API_KEY', 'FISH_AUDIO_MODEL', 'FISH_AUDIO_VOICE_ID',
                        'LOGBOOK_FOLDER_ID', 'LOGBOOK_SHEET_ID']:
                if original.get(key):
                    secrets[key] = original[key]
            if not secrets.get('FISH_AUDIO_VOICE_ID'):
                voice_tts = legacy / 'src/voice-tts.js'
                if voice_tts.is_file():
                    match = re.search(r"reference_id:'([a-f0-9]{32})'", voice_tts.read_text())
                    if match:
                        secrets['FISH_AUDIO_VOICE_ID'] = match[1]
            credential = original.get('LOGBOOK_GOOGLE_CREDENTIALS')
            if credential:
                mapped = legacy / credential.removeprefix('/app/') if credential.startswith('/app/') else Path(credential)
                if not mapped.is_file():
                    raise ValueError('Configured Google credentials are unavailable on host.')
                secrets['LOGBOOK_GOOGLE_CREDENTIALS'] = str(mapped)
        private_env = profile / '.env'
        prior = dict(dotenv_values(private_env)) if private_env.exists() else {}
        secrets['JOHN_LEARNING_ENABLED'] = prior.get('JOHN_LEARNING_ENABLED') or '1'
        private_env.write_text(env_text({**prior, **secrets}), encoding='utf-8')
        private_env.chmod(0o600)
        for name in ['john', 'john_hour']:
            shutil.copytree(Path(__file__).parents[1] / 'plugins' / name, profile / 'plugins' / name,
                            dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(Path(__file__).parents[1] / 'host/SOUL.md', profile / 'SOUL.md')
        if profile != home:
            owner_soul = Path(__file__).parents[1] / 'host/OWNER_SOUL.md'
            if owner_soul.is_file():
                shutil.copyfile(owner_soul, profile / 'OWNER_SOUL.md')
                if not Path('/etc/john-native/frozen/native/host/SOUL.md').exists():
                    shutil.copyfile(owner_soul, profile / 'SOUL.md')
            heartbeat_prompt = Path(__file__).parents[1] / 'host/HEARTBEAT.md'
            if heartbeat_prompt.is_file():
                shutil.copyfile(heartbeat_prompt, profile / 'HEARTBEAT.md')
            skills = root / 'imported-skills'
            if not skills.is_dir():
                skills = legacy / 'data/agent-skills'
            if skills.is_dir():
                shutil.copytree(skills, profile / 'skills', dirs_exist_ok=True)
            shutil.copytree(Path(__file__).parents[1] / 'skills', profile / 'skills',
                            dirs_exist_ok=True)
            shutil.copytree(Path(__file__).parents[2] / 'skills/john-delegate-opencode',
                            profile / 'skills/john-delegate-opencode', dirs_exist_ok=True)
            shutil.copytree(Path(__file__).parents[2] / 'skills/john-self-update',
                            profile / 'skills/john-self-update', dirs_exist_ok=True)
            coding_router = Path(__file__).parents[2] / 'skills/john-coding-router'
            if coding_router.is_dir():
                shutil.copytree(coding_router, profile / 'skills/john-coding-router', dirs_exist_ok=True)
            for jarvis_skill in ('john-secretary', 'john-jarvis-ops', 'john-web-scraping',
                                 'john-video-pipeline', 'john-laptop-bridge', 'saved-library'):
                src_skill = Path(__file__).parents[2] / 'skills' / jarvis_skill
                if src_skill.is_dir():
                    shutil.copytree(src_skill, profile / 'skills' / jarvis_skill, dirs_exist_ok=True)
            install_coding_guidance(profile)
            # The upstream image cache uses the gateway model ID in its filename.
            # Provision its slash-prefixed directory for this configured model.
            (profile / 'cache/generated/images/openai_ag').mkdir(
                parents=True, exist_ok=True, mode=0o700)
        env = os.environ.copy()
        env['HERMES_HOME'] = str(profile)
        # Use the same public implementation as `hermes config set`.
        program = ('import sys,json,os;sys.path.insert(0,os.environ["JOHN_HERMES_SOURCE"]);'
                   'import hermes_bootstrap;from hermes_cli.config import set_config_value;'
                   'values=json.loads(sys.stdin.read());'
                   '[set_config_value(k,json.dumps(v) if isinstance(v,(list,dict,bool)) else str(v)) for k,v in values.items()]')
        subprocess.run([sys.executable, '-c', program], input=json.dumps(settings), text=True, env=env, check=True,
                       stdout=subprocess.DEVNULL)
    if (home / 'platforms/whatsapp/session' / f'lid-mapping-{phone}.json').is_file():
        sys.path.insert(0, str(Path(__file__).parent))
        from owner_transport_identity import link_owner_mapping
        link_owner_mapping(home, phone)
    return {'profiles': 2, 'owner_routes': len(routes), 'allowed_groups': len(groups), 'live': live}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--legacy-repo', required=True)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    print(json.dumps(prepare(args.root, args.legacy_repo, live=args.live)))
