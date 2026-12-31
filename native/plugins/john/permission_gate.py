"""Owner permission for four kinds of action, and host tools for the owner only.

The owner is their WhatsApp DM or a Hermes Desktop chat with their login.

This prevents mistakes. It reads command text, so it cannot stop an agent that
hides its intent: root can always disguise a command.
"""

from collections import OrderedDict
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import threading

logger = logging.getLogger(__name__)

RULE_PREFIX = 'john_gate:'
LABELS = {
    'uang': 'keluar uang',
    'pesan': 'kirim pesan ke orang lain',
    'hapus': 'hapus data permanen',
    'akses': 'ubah akses atau kredensial',
}
FROZEN_FILE = 'native/host/PERSONALITY.md'
FROZEN_MESSAGE = ('DITOLAK: PERSONALITY.md beku. Usulkan perubahannya ke Lord Rafid, '
                  'jangan mengubahnya dengan cara lain.')
OUTSIDE_MESSAGE = 'DITOLAK: alat host John hanya untuk Lord Rafid, lewat DM atau Desktop yang sudah login.'
LAPTOP_DIRECT_MESSAGE = ('DITOLAK: SSH langsung ke laptop sudah ditutup. Pakai perintah `laptop` '
                         '(skill john-laptop-bridge).')
LAPTOP_OUTSIDE_MESSAGE = ('DITOLAK: laptop Lord Rafid hanya boleh dipakai dari permintaannya sendiri di DM atau Desktop, '
                          'bukan jadwal.')
ERROR_MESSAGE = 'DITOLAK: pemeriksaan izin John gagal, jadi tindakan ini tidak dijalankan.'

HOST_TOOLS = frozenset({
    'terminal', 'process_manage', 'execute_code', 'read_file', 'search_files', 'write_file', 'patch',
    'computer_use', 'cronjob_manage', 'delegate_task', 'skill_manage',
})
# Unwrapping happens here because Hermes shows the hook the wrapper, not the call.
WRAPPER = 'tool_call'


@dataclass(frozen=True)
class Finding:
    kind: str
    detail: str


def _any(*parts, flags=re.I):
    return re.compile('|'.join(f'(?:{part})' for part in parts), flags)


# A program name at a word edge, optionally with its directory.
_BIN = r'(?<![\w.-])'

_READER = re.compile(
    r'\s*(?:sudo\s+(?:-\w+\s+)*)?(?:(?:grep|egrep|rg|echo|printf|cat|less|head|tail|ls|man|which|type)\b'
    r'|git\s+(?:-C\s+\S+\s+)?(?:log|show|diff|grep|status|blame|commit|add)\b)')

_ACCESS_COMMAND = _any(
    _BIN + r'ufw\s+(?:--force\s+)?(?:allow|deny|delete|disable|enable|reset|insert|limit|reject|route)\b',
    _BIN + r'ip6?tables(?:-restore\b|\s(?:.*\s)?(?:-(?-i:A|I|D|F|P|X|R)|--(?:append|insert|delete|flush|policy))\b)',
    _BIN + r'nft\s+(?:add|delete|flush|insert|replace|-f)\b',
    _BIN + r'firewall-cmd\s.*--(?:add|remove|set)',
    _BIN + r'tailscale\s+(?:up|down|set|logout|login|serve|funnel|switch|lock)\b',
    _BIN + r'(?:passwd|chpasswd|visudo|useradd|usermod|userdel|adduser|deluser|groupadd|gpasswd|ssh-copy-id)'
           r'(?![\w./-])',
    _BIN + r'ssh-keygen\b(?!.*\s-(?-i:l|F|y|H)\b)',
    _BIN + r'gh\s+(?:auth\s+(?:login|logout|refresh)|secret\s+(?:set|delete)|ssh-key\s+(?:add|delete)'
           r'|gpg-key\s+(?:add|delete)|repo\s+deploy-key\s+(?:add|delete)|repo\s+edit\s.*--visibility)\b',
    _BIN + r'npm\s+(?:token\s+(?:create|revoke)|owner\s+(?:add|rm)|access\s)',
    _BIN + r'(?:gcloud|aws|oci)\s+.*\b(?:iam|service-accounts|auth)\s.*\b(?:create|add|attach|put|set|delete|remove|update|login)',
    _BIN + r'cloudflared\s+(?:tunnel\s+)?(?:login|create|delete|route)\b',
    _BIN + r'hermes\s+(?:.*\s)?(?:config\s+set\s+\S*(?:approvals|allow|toolsets)|pairing\s+(?:approve|revoke))',
    _BIN + r'chattr\s', _BIN + r'john-admin\s+install\b',
    # A root shell reads its commands from where this check cannot see them.
    _BIN + r'sudo\s+(?:-\S+\s+)*(?:-(?-i:i|s)\b|su\b|(?:ba|z|da)?sh\s*(?:-(?-i:l|s|i)\s*)?$)',
    _BIN + r'docker\s+run\s.*(?:-v|--volume|--mount)[\s=]+\S*(?:/:|source=/,|/var/run/docker\.sock)',
    _BIN + r'systemctl\s+(?:--?\S+\s+)*(?:stop|disable|mask)\s.*\b(?:sshd?|tailscaled|ufw|john-watchdog)\b',
)

_PROTECTED_PATH = (
    r'(?:\.ssh(?:/|\b)|authorized_keys|/etc/(?:sudoers|ssh/|john-native|ufw|passwd|shadow|pam\.d'
    r'|cloudflared|systemd/user/john)|john-native/(?:home|private)\S*(?:\.env|config\.yaml)'
    r'|/usr/local/(?:bin/john-admin|lib/john-native)|\.hermes/\S*(?:\.env|config\.yaml)'
    r'|WHATSAPP_ALLOWED_USERS|JOHN_OWNER_IDS)'
)
_WRITE_VERB = (r'(?:tee|cp|mv|rm|install|ln|chmod|chown|truncate|dd|touch|shred|unlink|nano|vim?'
               r'|sed\s+(?:-\S+\s+)*-\w*i\S*|perl\s+-\w*i\S*)')


def _writes(path):
    return re.compile(rf'>>?\s*\S*{path}|{_BIN}{_WRITE_VERB}\s[^\n]*{path}', re.I)


_PROTECTED = re.compile(_PROTECTED_PATH, re.I)
_ACCESS_WRITE = _writes(_PROTECTED_PATH)
_FROZEN = re.compile(r'host/PERSONALITY\.md', re.I)
_FROZEN_WRITE = _writes(r'host/PERSONALITY\.md')
_CODE_WRITE = re.compile(
    r'write_text|write_bytes|open\([^)]*[\'"][wax+]|unlink|rmtree|os\.(?:remove|rename|replace|chmod|chown)'
    r'|\.(?:rename|replace|chmod|symlink_to)\(|shutil\.|subprocess|os\.system|write_file|patch\(', re.I)

_DELETE_COMMAND = _any(
    r'\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b', r'\bTRUNCATE\s+TABLE\b',
    r'\bDELETE\s+FROM\s+[\w."]+\s*(?:;|$)',
    _BIN + r'dd\s.*\bof=/dev/(?!null\b)', _BIN + r'crontab\s+(?:-u\s+\S+\s+)?-(?-i:r)\b',
    _BIN + r'(?:apt|apt-get|dpkg)\s+.*(?:\bpurge\b|--purge\b)', _BIN + r'snap\s+remove\s.*--purge\b',
    _BIN + r'dropdb\b', _BIN + r'(?:mkfs(?:\.\w+)?|wipefs|shred)\b',
    _BIN + r'docker\s+volume\s+(?:rm|remove|prune)\b', _BIN + r'docker\s+system\s+prune\s.*--volumes',
    _BIN + r'docker(?:\s+|-)compose\s.*\bdown\s.*(?:-v\b|--volumes)',
    _BIN + r'gh\s+repo\s+delete\b', _BIN + r'gh\s+api\s.*(?:-X|--method)[\s=]*DELETE\b',
    _BIN + r'(?:restic|borg)\s.*\b(?:forget|prune|delete)\b',
)
_DATA_PATH = re.compile(
    r'\.(?:db|sqlite3?)(?:\b|$)|(?:^|/)(?:vault|backups?|snapshots?|knowledge|\.git)(?:/|$)'
    r'|john-native/(?:home|personal-wa|email|private)|john-mustard-hermes/?$', re.I)
_SCRATCH = re.compile(r'^(?:\w:)?/(?:tmp|var/tmp)/|/(?:__pycache__|cache|scratch|node_modules)(?:/|$)')
_CODE_DELETE = re.compile(r'\brmtree\b|\bunlink\b|os\.(?:remove|rmdir)\b')
_CODE_DATA = re.compile(
    r'\.(?:db|sqlite3?)\b|/(?:vault|backups|snapshots|knowledge)\b'
    r'|john-native/(?:home|personal-wa|email|private)', re.I)

_JID = re.compile(r'\d{5,}(?:-\d+)?@(?:s\.whatsapp\.net|g\.us|lid|c\.us)')
_BRIDGE_SEND = re.compile(r'/(?:send(?:-media|-poll|-location)?|edit)\b')
_MESSAGE_COMMAND = _any(
    _BIN + r'(?:sendmail|msmtp|mutt|swaks|mailx)\b', _BIN + r'mail\s+-s\b',
    _BIN + r'himalaya\s.*\b(?:send|reply|forward)\b', r'\bSMTP(?:_SSL)?\s*\(', r'\bsmtplib\.SMTP',
    r'messages\(?\)?[./]send\b', r'api\.telegram\.org/bot\S*/send', r'discord(?:app)?\.com/api/\S*(?:webhooks|messages)',
    r'hooks\.slack\.com|chat\.postMessage', r'graph\.facebook\.com/\S*messages',
    r'api\.(?:twilio|resend|sendgrid|mailgun)\.\w+/\S*(?:Messages|emails?|send)\b',
    _BIN + r'xurl\s+(?:post|reply|quote|dm)\b', _BIN + r'hermes\s+(?:.*\s)?send\b',
)

_MONEY_COMMAND = _any(
    r'api\.stripe\.com/v1/(?:charges|payment_intents|subscriptions|payouts|transfers)',
    r'api(?:-m)?\.paypal\.com|api\.(?:sandbox\.)?midtrans\.com|api\.xendit\.co',
    _BIN + r'stripe\s+(?:charges|payment_intents|subscriptions|payouts|transfers)\s+create\b',
    _BIN + r'(?:terraform|tofu|pulumi)\s+(?:apply|up)\b',
    _BIN + r'aws\s+.*\b(?:run-instances|create-db-instance|request-spot|purchase\S*)',
    _BIN + r'oci\s+.*\binstance\s+launch\b', _BIN + r'gcloud\s+.*\binstances\s+create\b',
    _BIN + r'(?:hcloud\s+server|doctl\s+compute\s+droplet)\s+create\b',
    _BIN + r'(?:vercel\s+domains\s+buy|namecheap\S*\s+.*(?:create|renew))\b',
)

_PAY_LABEL = (r'place (?:your )?order|buy now|pay now|pay with|complete (?:purchase|order|payment)'
              r'|confirm (?:payment|purchase|order|and pay)|check\s?out|proceed to payment|start (?:free )?(?:trial|subscription)'
              r'|upgrade (?:plan|now|to)|beli sekarang|bayar|buat pesanan|berlangganan|top ?up|isi saldo|donate|donasi')
_SEND_LABEL = r'send|kirim|post|posting|publish|tweet|reply|balas|send (?:message|email)|kirim (?:pesan|email)'
_ERASE_LABEL = (r'delete (?:account|repository|project|permanently|forever)|permanently delete'
                r'|hapus (?:akun|permanen|selamanya|proyek|repositori)')
_GRANT_LABEL = (r'(?:create|generate|regenerate|revoke) (?:\w+ )?(?:token|key|secret)|change password|ubah (?:kata )?sandi'
                r'|add (?:ssh|deploy|gpg) key|grant access|invite|undang|allow access|authorize')
_BROWSER_LABELS = (('uang', _PAY_LABEL), ('pesan', _SEND_LABEL), ('hapus', _ERASE_LABEL), ('akses', _GRANT_LABEL))
_INTERACT = re.compile(r'click|press|submit|dispatch', re.I)

_last_page = OrderedDict()
_page_lock = threading.Lock()


def _short(text, limit=160):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit] + '...'


def _all_owner(text, owner_ids):
    targets = set(_JID.findall(text))
    return bool(targets) and targets <= set(owner_ids)


_SUDO = re.compile(_BIN + r'sudo\s')
_SUDO_CODE = re.compile(_BIN + r'sudo\s[^\n;|&]*\bpython[\d.]*\b')


def _delete_target(raw, cwd, root=False):
    """True when removing this path would lose data, a repository or a whole home.

    As root every path counts, because the system has no other copy of it.
    """
    if not raw or raw.startswith('-'):
        return False
    home = Path.home()
    raw = re.sub(r'^(?:\$HOME|\$\{HOME\})(?=/|$)', '~', raw)
    path = Path(os.path.normpath(cwd / Path(raw).expanduser()))
    text = path.as_posix()
    if _SCRATCH.search(text):
        return False
    if root or _DATA_PATH.search(text) or '$' in raw:
        return True
    if path in (Path('/'), home, home / 'projects', home / '.local', home / '.local/share'):
        return True
    try:
        if path.is_dir():
            children = list(path.iterdir())[:500]
            return any(child.name == '.git' or child.suffix in {'.db', '.sqlite', '.sqlite3'} for child in children)
    except OSError:
        return True
    return False


def _removals(segment, cwd):
    root = bool(_SUDO.search(segment))
    match = re.search(_BIN + r'(?:rm|unlink|truncate(?:\s+(?:-s|--size)[\s=]*\S+)?)\s+(.*)', segment)
    if match and any(_delete_target(token, cwd, root) for token in match[1].split()):
        return True
    match = re.search(_BIN + r'find\s+(\S+)\s.*(?:-delete\b|-exec\s+rm\b)', segment)
    return bool(match and '__pycache__' not in segment and _delete_target(match[1], cwd, root))


def classify_command(text, owner_ids=(), workdir=None):
    findings = {}

    def add(kind, detail):
        findings.setdefault(kind, Finding(kind, _short(detail)))

    text = str(text or '').replace('\\\n', ' ')
    cwd = Path(workdir or Path.home())
    for segment in re.split(r'\|\||&&|[;\n|`]|\$\(', text):
        # Quotes hide nested commands such as bash -c 'ufw allow 22'.
        plain = re.sub(r'[\'"]', ' ', segment)
        if _FROZEN_WRITE.search(plain):
            add('beku', segment)
        if _ACCESS_WRITE.search(plain):
            add('akses', segment)
        if _READER.match(plain):
            continue
        if match := re.match(r'\s*cd\s+(\S+)', plain):
            cwd = Path(os.path.normpath(cwd / Path(match[1]).expanduser()))
        for kind, pattern in (('akses', _ACCESS_COMMAND), ('hapus', _DELETE_COMMAND),
                              ('uang', _MONEY_COMMAND)):
            if pattern.search(plain):
                add(kind, segment)
        if _MESSAGE_COMMAND.search(plain):
            add('pesan', segment)
        if _removals(plain, cwd):
            add('hapus', segment)
    if (match := _SUDO_CODE.search(text)) and _CODE_DELETE.search(text, match.end()):
        add('hapus', text)
    if ':3010' in text and _BRIDGE_SEND.search(text) and not _all_owner(text, owner_ids):
        add('pesan', text)
    return list(findings.values())


def classify_code(code, owner_ids=()):
    """Python source: the same commands as argument lists, plus direct file calls."""
    code = str(code or '')
    findings = {item.kind: item for item in classify_command(
        re.sub(r'[\'",\[\]]+', ' ', code), owner_ids)}
    for kind, pattern in (('pesan', _MESSAGE_COMMAND), ('uang', _MONEY_COMMAND)):
        if match := pattern.search(code):
            findings.setdefault(kind, Finding(kind, _short(code[match.start():])))
    if _CODE_WRITE.search(code):
        for kind, pattern in (('beku', _FROZEN), ('akses', _PROTECTED)):
            if match := pattern.search(code):
                findings.setdefault(kind, Finding(kind, _short(code[max(0, match.start() - 60):])))
    if _CODE_DELETE.search(code) and (match := _CODE_DATA.search(code)):
        findings.setdefault('hapus', Finding('hapus', _short(code[max(0, match.start() - 60):])))
    return list(findings.values())


def _labels(text, *, quoted):
    """Match button names. Inside code only quoted names count, `send` is also a function."""
    findings = []
    for kind, words in _BROWSER_LABELS:
        pattern = rf'[\'"/=(](?:{words})\b[^\'"\n]{{0,30}}[\'"/)]' if quoted else rf'\b(?:{words})\b'
        if match := re.search(pattern, text, re.I):
            findings.append(Finding(kind, _short(text[max(0, match.start() - 40):match.end() + 40])))
    return findings


def _page_line(session_id, ref):
    with _page_lock:
        page = _last_page.get(session_id or '', '')
    ref = re.escape(str(ref or '').lstrip('@'))
    return next((line for line in page.splitlines() if ref and re.search(rf'\b{ref}\b', line)), '')


def remember_page(tool_name='', args=None, result=None, session_id='', **_ignored):
    """Keep the last page listing so a click on @e5 can be read as the button it names."""
    if tool_name not in {'browser_navigate', 'browser_snapshot', 'browser_click', 'browser_type', WRAPPER}:
        return
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    if 'ref=' not in text:
        return
    with _page_lock:
        _last_page[session_id or ''] = text.replace('\\n', '\n')[:200_000]
        _last_page.move_to_end(session_id or '')
        while len(_last_page) > 32:
            _last_page.popitem(last=False)


def _file_findings(args):
    paths = [str(args.get(key) or '') for key in ('path', 'file_path')]
    paths += re.findall(r'^\*\*\* (?:Add|Update|Delete|Move)[^:]*:\s*(.+)$', str(args.get('patch') or ''), re.M)
    findings = []
    for path in filter(None, paths):
        if _FROZEN.search(path.replace('\\', '/')):
            findings.append(Finding('beku', _short(path)))
        elif _PROTECTED.search(path):
            findings.append(Finding('akses', _short(path)))
    return findings


_LAPTOP = re.compile(_BIN + r'laptop[\'",\s]+(?:status|run|get|put|recall)\b')
_LAPTOP_DIRECT = re.compile(_BIN + r'(?:ssh|scp|sftp|rsync|paramiko|asyncssh)\b[^\n]*tafu-chan', re.I)
_LAPTOP_RULES = (
    ('hapus', _any(
        _BIN + r'(?:Remove-Item(?:Property)?|Clear-(?:Content|RecycleBin|Disk)|Format-Volume|Remove-Partition|diskpart'
               r'|vssadmin\s+delete|rm|ri|del|erase|rd|rmdir)(?![\w.-])',
        r'\.Delete\(|\]::Delete\b|DeleteDirectory|DeleteFile', _BIN + r'robocopy\s.*/(?:mir|purge|mov)',
        _BIN + r'cipher\s+/w', _BIN + r'git\s+(?:.*\s)?clean\s+-\w*f', _BIN + r'reg\s+delete\b')),
    ('akses', _any(
        _BIN + r'net1?(?:\.exe)?\s+(?:user|localgroup|accounts|share)\b',
        _BIN + r'(?:New|Set|Remove|Enable|Disable|Add|Rename)-Local(?:User|Group)\w*',
        _BIN + r'(?:Set-Acl|takeown|cmdkey|bcdedit|secedit|Set-ExecutionPolicy|Enable-PSRemoting)\b',
        _BIN + r'icacls\s.*/(?:grant|deny|setowner|reset|inheritance|remove)',
        _BIN + r'(?:New|Set|Remove|Enable|Disable)-NetFirewall\w+', _BIN + r'netsh\s+(?:.*\s)?(?:advfirewall|portproxy)',
        _BIN + r'(?:Set|Add|Remove)-MpPreference\b', r'\bsshd\b|authorized_keys|\.ssh\b|ProgramData.{1,3}ssh',
        r'(?:Set|Stop|Remove)-Service\s.*(?:Tailscale|WinDefend|mpssvc)', r'john-laptop')),
)


def _command_text(args):
    return '\n'.join(str(args.get(key) or '') for key in ('command', 'code', 'data', 'script'))


def _laptop_findings(args):
    text = _command_text(args)
    if not _LAPTOP.search(text):
        return []
    return [Finding(kind, 'laptop: ' + _short(text[max(0, match.start() - 60):]))
            for kind, pattern in _LAPTOP_RULES if (match := pattern.search(text))]


def _cron_findings(args, owner_ids):
    if str(args.get('action') or '') not in {'create', 'update'}:
        return []
    findings = classify_command(args.get('script'), owner_ids)
    deliver = args.get('deliver')
    targets = deliver if isinstance(deliver, list) else str(deliver or '').split(',')
    for target in (str(item).strip() for item in targets):
        if target and target not in {'origin', 'local'} and not _all_owner(target, owner_ids):
            findings.append(Finding('pesan', 'Jadwal rutin ke ' + _short(target)))
    return findings


def classify(tool, args, owner_ids=(), session_id=''):
    args = args if isinstance(args, dict) else {}
    if tool == WRAPPER:
        return [finding for name, inner in wrapped_calls(args)
                for finding in classify(name, inner, owner_ids, session_id)]
    if tool == 'john_send_wa' and args.get('action') == 'send':
        return [Finding('pesan', 'WhatsApp lintas chat')]
    # The laptop rules come first: the detail then shows the Windows command.
    findings = _laptop_findings(args)
    known = {item.kind for item in findings}
    return findings + [item for item in _classify_host(tool, args, owner_ids, session_id) if item.kind not in known]


def _classify_host(tool, args, owner_ids, session_id):
    if tool == 'terminal':
        command = args.get('command')
        findings = classify_command(command, owner_ids, args.get('workdir') or args.get('cwd'))
        # A heredoc or -c program is code as well as a command.
        if re.search(_BIN + r'(?:python[\d.]*|node)\b', str(command)):
            known = {item.kind for item in findings}
            findings += [item for item in classify_code(command, owner_ids) if item.kind not in known]
        return findings
    if tool == 'process_manage':
        return classify_command(args.get('data'), owner_ids)
    if tool == 'execute_code':
        return classify_code(args.get('code'), owner_ids)
    if tool in {'write_file', 'patch'}:
        return _file_findings(args)
    if tool == 'cronjob_manage':
        return _cron_findings(args, owner_ids)
    if tool == 'browser_click':
        return _labels(_page_line(session_id, args.get('ref')), quoted=False)
    if tool in {'browser_exec', 'browser_console', 'browser_cdp', 'computer_use'}:
        text = json.dumps(args, ensure_ascii=False).replace('\\"', '"').replace('\\n', '\n')
        return _labels(text, quoted=True) if tool == 'computer_use' or _INTERACT.search(text) else []
    if tool.startswith('mcp_'):
        name = tool.lower()
        findings = []
        for kind, words in (('uang', 'pay|payment|purchase|checkout|order|charge|refund|subscribe'),
                            ('pesan', 'send|reply|post_message|publish|tweet'),
                            ('hapus', 'delete|drop|destroy|purge'),
                            ('akses', 'invite|grant|revoke|token|secret|permission')):
            if re.search(rf'(?:^|_)(?:{words})(?:_|$)', name):
                findings.append(Finding(kind, _short(tool + ' ' + json.dumps(args, ensure_ascii=False, default=str))))
        return findings
    return []


def wrapped_calls(args):
    calls = args.get('calls')
    calls = calls if isinstance(calls, list) else [args]
    for call in calls:
        if isinstance(call, dict) and isinstance(call.get('name'), str):
            inner = call.get('arguments', call.get('args'))
            if isinstance(inner, str):
                try:
                    inner = json.loads(inner)
                except ValueError:
                    inner = {}
            inner = inner if isinstance(inner, dict) else {}
            if call['name'] == WRAPPER:
                yield from wrapped_calls(inner)
            else:
                yield call['name'], inner


def _is_host_tool(name):
    return name in HOST_TOOLS or name.startswith('browser_')


def _tool_names(tool, args):
    if tool == WRAPPER:
        return [name for name, _ in wrapped_calls(args if isinstance(args, dict) else {})]
    return [tool]


def _session_reader():
    from gateway.session_context import get_session_env
    return get_session_env


def _owner_config():
    from agent.secret_scope import get_secret
    return get_secret('JOHN_OWNER_IDS', '') or ''


def owner_present(read_session, owner_config):
    """Only the authenticated owner DM or Desktop login can answer a prompt."""
    from .identity import resolve_caller
    if read_session('HERMES_CRON_SESSION', '') == '1':
        return False
    try:
        return resolve_caller(read_session, owner_config).owner
    except (PermissionError, ValueError):
        return False


def owner_context(home, read_session, owner_config):
    """Owner profile, and if a chat is attached it must be the owner's own DM."""
    home = Path(home)
    if home.name != 'owner' or home.parent.name != 'profiles':
        return False
    from .identity import desktop_session
    if desktop_session(read_session):
        return owner_present(read_session, owner_config)
    if read_session('HERMES_CRON_SESSION', '') == '1' or not read_session('HERMES_SESSION_PLATFORM', ''):
        return True
    return owner_present(read_session, owner_config)


def _disabled_categories():
    try:
        from hermes_cli.config import load_config_readonly
        settings = load_config_readonly().get('john_permission_gate', {})
        if isinstance(settings, dict) and all(
            key in ('uang', 'pesan', 'akses') and type(value) is bool
            for key, value in settings.items()
        ):
            return {key for key, enabled in settings.items() if not enabled}
    except Exception:
        # Loader errors can include private configuration values.
        logger.warning('Cannot read john_permission_gate, keeping all checks enabled')
        return set()
    logger.warning('Invalid john_permission_gate, keeping all checks enabled')
    return set()


def wa_requires_confirmation(args):
    # The WA handler owns the one-use DM challenge. A generic approval cannot
    # bind the resolved JID and exact message, and would prompt twice.
    return any(item.kind not in _disabled_categories() for item in classify('john_send_wa', args))


def guard(tool_name='', args=None, session_id='', *, home=None, read_session=None, owner_config=None,
          gate_ready=None, **_ignored):
    """pre_tool_call hook. Hermes ignores hook exceptions, so errors must block here."""
    try:
        names = _tool_names(tool_name, args)
        if not any(_is_host_tool(name) or name.startswith('mcp_') for name in names):
            return None
        if home is None:
            from hermes_constants import get_hermes_home
            home = get_hermes_home()
        read_session = read_session or _session_reader()
        owner_config = _owner_config() if owner_config is None else owner_config
        if not owner_context(home, read_session, owner_config):
            from .identity import DESKTOP_MESSAGE, desktop_session
            return {'action': 'block', 'message': 'DITOLAK: ' + DESKTOP_MESSAGE
                    if desktop_session(read_session) else OUTSIDE_MESSAGE}
        texts = [_command_text(inner) for _, inner in wrapped_calls(args)] if tool_name == WRAPPER else [
            _command_text(args or {})]
        if any(_LAPTOP_DIRECT.search(text) for text in texts):
            return {'action': 'block', 'message': LAPTOP_DIRECT_MESSAGE}
        laptop = any(_LAPTOP.search(text) for text in texts)
        if laptop and not owner_present(read_session, owner_config):
            return {'action': 'block', 'message': LAPTOP_OUTSIDE_MESSAGE}
        from .identity import owner_aliases
        # Even in a mixed wrapper, only the WA backend may challenge a WA send.
        calls = wrapped_calls(args) if tool_name == WRAPPER else [(tool_name, args)]
        aliases = owner_aliases(owner_config)
        findings = [item for name, inner in calls if name != 'john_send_wa'
                    for item in classify(name, inner, aliases, session_id)]
        if not findings:
            return None
        if any(item.kind == 'beku' for item in findings):
            return {'action': 'block', 'message': FROZEN_MESSAGE}
        if not laptop and 'cronjob_manage' not in names and owner_present(read_session, owner_config):
            disabled = _disabled_categories()
            findings = [item for item in findings if item.kind not in disabled]
            if not findings:
                return None
        kinds = list(dict.fromkeys(item.kind for item in findings))
        if not (human_gate_installed() if gate_ready is None else gate_ready):
            return {'action': 'block', 'message': ERROR_MESSAGE}
        return {'action': 'approve', 'rule_key': RULE_PREFIX + '+'.join(kinds),
                'message': ' dan '.join(LABELS[kind] for kind in kinds) + '\n'
                           + '\n'.join(item.detail for item in findings)}
    except Exception:
        logger.exception('John permission gate failed')
        return {'action': 'block', 'message': ERROR_MESSAGE}


def human_gate_installed():
    try:
        from tools import approval
        return bool(getattr(approval.request_tool_approval, '_john_gate', False))
    except Exception:
        return False


def _ask_owner(reason, rule_key):
    """Wait on the normal Hermes prompt, even with approvals.mode off. One yes, one call."""
    from tools import approval
    from tools.approval_gateway_wait import _await_gateway_decision

    def blocked(why):
        return {'approved': False, 'message': f'DITOLAK: {why} Jangan mengulang atau memakai cara lain.'}

    label, _, detail = reason.partition('\n')
    if not owner_present(_session_reader(), _owner_config()):
        return blocked(f'Butuh izin Lord Rafid untuk {label}, dan sesi ini bukan DM langsungnya atau Desktop dengan loginnya. '
                       'Laporkan apa yang perlu diizinkan.')
    session_key = approval.get_current_session_key()
    notify = approval._gateway_notify_cb(session_key)
    if notify is None:
        return blocked(f'Butuh izin Lord Rafid untuk {label}, tapi permintaannya tidak bisa dikirim sekarang.')
    from agent.redact import redact_sensitive_text
    key = 'plugin_rule:' + rule_key
    decision = _await_gateway_decision(session_key, notify, {
        'command': redact_sensitive_text(detail or label, force=True),
        'description': label,
        'pattern_key': key, 'pattern_keys': [key], 'allow_permanent': False, 'allow_session': False,
    })
    if decision.get('resolved') and decision.get('choice') not in (None, 'deny'):
        return {'approved': True, 'message': None}
    if decision.get('resolved'):
        note = f' Alasannya: {decision["reason"]}.' if decision.get('reason') else ''
        return blocked(f'Lord Rafid tidak mengizinkan {label}.{note}')
    return blocked(f'Belum ada jawaban Lord Rafid untuk {label}. Diam bukan izin.')


_REPLIES = {**dict.fromkeys(('ya', 'iya', 'boleh', 'setuju', 'gas'), ('approve', '')),
            **dict.fromkeys(('batal', 'tidak', 'gak', 'ga', 'nggak', 'jangan', 'tolak'), ('deny', ''))}


def answers_prompt(text):
    """A bare yes or no belongs to the open prompt, not to a buffered instruction."""
    if str(text or '').strip().lower() not in _REPLIES:
        return False
    try:
        from tools.approval import pending_gateway_approval_count
        return pending_gateway_approval_count() > 0
    except ImportError:
        return False


def install_human_gate():
    """Idempotent across both profiles, which share one process."""
    try:
        from tools import approval
        from tools.approval_gateway_wait import _await_gateway_decision  # noqa: F401
        original = approval.request_tool_approval
        approval._gateway_notify_cb
    except (ImportError, AttributeError):
        return False
    if not getattr(original, '_john_gate', False):
        def request_tool_approval(tool_name, reason, *, rule_key='', approval_callback=None):
            if rule_key.startswith(RULE_PREFIX):
                return _ask_owner(reason, rule_key)
            return original(tool_name, reason, rule_key=rule_key, approval_callback=approval_callback)

        request_tool_approval._john_gate = True
        approval.request_tool_approval = request_tool_approval
    try:
        from gateway.run_busy import GatewayBusySessionMixin as busy
        busy._PLAINTEXT_APPROVAL_EXTRA_WORDS = {**busy._PLAINTEXT_APPROVAL_EXTRA_WORDS, **_REPLIES}
    except (ImportError, AttributeError):
        logger.warning('Indonesian approval replies are unavailable; /approve still works')
    return True


# Hermes has no Indonesian catalog, so these replace the default ("en") wording of approvals only.
PROMPT_TEXT = {
    'gateway.exec_approval': {
        'header': 'Lord Rafid, gw butuh izin dulu',
        'reason_label': 'Alasan',
        'default_reason': 'perintah berisiko',
        'text_choice_once': 'Balas *ya* buat jalanin sekali',
        'text_choice_session': '`{prefix}approve session` buat izinin pola ini selama sesi',
        'text_choice_always': '`{prefix}approve always` buat izinin seterusnya',
        'text_choice_deny': '*batal* buat nolak',
        'text_choice_last': ', atau {choice}.\n',
        'deadline': 'Kalau {window} ga dijawab, ga gw jalanin.',
        'timed_out_notice': '⌛ Udah {window} ga ada jawaban, jadi perintahnya ga gw jalanin. '
                            'Bilang aja kalau masih mau.',
    },
    'gateway.approve': {
        'no_pending': 'Ga ada perintah yang nunggu izin.',
        'once_singular': '✅ Oke, gw jalanin.',
        'once_plural': '✅ Oke, gw jalanin {count} perintah.',
    },
    'gateway.deny': {
        'no_pending': 'Ga ada perintah yang nunggu izin.',
        'stale': '❌ Izinnya udah kedaluwarsa, ga gw jalanin.',
        'denied_singular': '❌ Oke, ga gw jalanin.',
        'denied_plural': '❌ Oke, {count} perintah ga gw jalanin.',
        'denied_reason_singular': '❌ Oke, ga gw jalanin. Alasan: "{reason}"',
        'denied_reason_plural': '❌ Oke, {count} perintah ga gw jalanin. Alasan: "{reason}"',
    },
    'gateway.approval_expired': '⚠️ Izinnya udah kedaluwarsa. Minta gw ulang kalau masih mau.',
    'approval.window': {
        'hour_one': '{count} jam', 'hour_other': '{count} jam', 'minute_one': '{count} menit',
        'minute_other': '{count} menit', 'second_one': '{count} detik', 'second_other': '{count} detik',
    },
}


def register(ctx):
    install_human_gate()
    try:
        ctx.register_locale('en', PROMPT_TEXT)
    except Exception:  # Wording must never stop the gate itself.
        logger.warning('Indonesian approval wording is unavailable', exc_info=True)
    ctx.register_hook('pre_tool_call', guard)
    ctx.register_hook('post_tool_call', remember_page)
