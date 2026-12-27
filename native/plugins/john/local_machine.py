"""Owner-DM-only client for the loopback-tunneled local Windows machine bridge."""

import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request

APPROVAL_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{1,80}$')
ALLOWED_HOSTS = frozenset({'127.0.0.1', 'localhost'})
TAILSCALE_NET = ipaddress.ip_network('100.64.0.0/10')


def is_allowed_bridge_host(host):
    """Allow strictly loopback (127.0.0.1 / localhost) or Tailscale CGNAT (100.64.0.0/10)."""
    cleaned = str(host or '').strip().lower()
    if cleaned in ALLOWED_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return ip.version == 4 and ip in TAILSCALE_NET


def validate_bridge_url(raw_url):
    """Ensure the local machine bridge URL is strictly loopback or Tailscale HTTP."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError('JOHN_LOCAL_BRIDGE_URL kosong.')
    parsed = urllib.parse.urlparse(raw_url.strip())
    if parsed.scheme != 'http' or parsed.username or parsed.password:
        raise ValueError('JOHN_LOCAL_BRIDGE_URL harus berupa http://<loopback|tailscale>:<port> tanpa kredensial.')
    if not is_allowed_bridge_host(parsed.hostname):
        raise ValueError('JOHN_LOCAL_BRIDGE_URL hanya mengizinkan loopback (127.0.0.1 / localhost) atau Tailscale (100.64.0.0/10).')
    if parsed.path not in {'', '/'} or parsed.query or parsed.fragment:
        raise ValueError('JOHN_LOCAL_BRIDGE_URL tidak boleh memiliki path atau query.')
    port = parsed.port or 4720
    return f'http://{parsed.hostname}:{port}'


def bridge_request(base_url, token, method, path, payload=None, timeout=15):
    """Send an authenticated JSON request to the loopback bridge."""
    root = validate_bridge_url(base_url)
    if not isinstance(token, str) or not token.strip():
        raise ValueError('JOHN_LOCAL_BRIDGE_TOKEN belum diatur.')
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    headers = {'Authorization': f'Bearer {token.strip()}'}
    if data is not None:
        headers['Content-Type'] = 'application/json; charset=utf-8'
    req = urllib.request.Request(f'{root}{path}', data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode('utf-8', errors='replace')
        msg = body
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and parsed.get('error'):
                msg = parsed['error']
        except ValueError:
            pass
        if exc.code in {401, 403}:
            raise PermissionError(msg or 'Akses ke local machine bridge ditolak.') from exc
        if exc.code == 400:
            raise ValueError(msg or 'Permintaan local machine bridge tidak valid.') from exc
        raise RuntimeError(msg or f'Local machine bridge mengembalikan HTTP {exc.code}.') from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError('Local machine bridge sedang offline atau tunnel SSH belum terhubung.') from exc


def execute_local_machine(name, args, *, caller, read_config):
    """Execute owner-DM-only local Windows machine operations."""
    del name
    caller.require_owner()
    if caller.chat_id.endswith('@g.us'):
        raise PermissionError('john_local_machine hanya tersedia di DM owner.')

    action = args.get('action')
    raw_url = (read_config('JOHN_LOCAL_BRIDGE_URL', '') or '').strip()
    token = (read_config('JOHN_LOCAL_BRIDGE_TOKEN', '') or '').strip()

    if action == 'status':
        if not raw_url or not token:
            return {
                'configured': False,
                'connected': False,
                'error': 'JOHN_LOCAL_BRIDGE_URL atau JOHN_LOCAL_BRIDGE_TOKEN belum dikonfigurasi.',
            }
        validate_bridge_url(raw_url)
        try:
            health = bridge_request(raw_url, token, 'GET', '/health')
            approvals = bridge_request(raw_url, token, 'GET', '/approvals')
            return {'configured': True, 'connected': True, **health, 'pending': approvals.get('pending', [])}
        except ConnectionError as exc:
            return {'configured': True, 'connected': False, 'error': str(exc)}

    if not raw_url or not token:
        raise RuntimeError('Local machine bridge belum dikonfigurasi.')

    if action == 'list_approvals':
        return bridge_request(raw_url, token, 'GET', '/approvals')

    if action in {'approve', 'reject'}:
        aid = args.get('approval_id')
        if not isinstance(aid, str) or not APPROVAL_ID_RE.fullmatch(aid):
            raise ValueError('approval_id tidak valid.')
        return bridge_request(raw_url, token, 'POST', f'/approvals/{aid}/{action}', {})

    if action == 'set_read_only':
        if type(args.get('read_only_auto')) is not bool:
            raise ValueError('read_only_auto harus boolean.')
        payload = {'read_only_auto': args['read_only_auto']}
        if 'ttl_minutes' in args:
            payload['ttl_minutes'] = args['ttl_minutes']
        return bridge_request(raw_url, token, 'POST', '/policy', payload)

    if action in {'list_dir', 'read_file', 'write_file', 'run_command', 'brain_recall', 'brain_search'}:
        payload = {'op': action}
        for key in ('path', 'content', 'command', 'cwd', 'reason', 'timeout_sec',
                    'query', 'domain', 'session', 'limit'):
            if key in args:
                payload[key] = args[key]
        return bridge_request(raw_url, token, 'POST', '/request', payload)

    raise ValueError('Aksi john_local_machine tidak valid.')
