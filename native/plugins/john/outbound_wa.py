"""One admitted owner DM, one immutable WhatsApp request, at most one POST."""
from contextlib import closing
import hashlib
import json
import re
import secrets
import sys
import threading
import time
from types import ModuleType
import urllib.error
import urllib.request

from .identity import require_wa_sender, transport_aliases
from .mentions import is_bare_silence_marker
from .permission_gate import wa_requires_confirmation
from .shared_delivery import before_delivery_marker
from .store import Store

# Default receives the bridge event, the routed owner loads another plugin
# module. Share short-lived evidence only, never DB paths or draft contents.
_shared = sys.modules.setdefault('_john_wa_ingress', ModuleType('_john_wa_ingress'))
_events, _lock = vars(_shared).setdefault('events', ({}, threading.Lock()))
_COMMAND = re.compile(r'(kirim|batal) WA ([0-9a-f]{10})', re.I | re.ASCII)
_DENIED = {'ok': False, 'error': 'Permintaan WA ditolak. Lanjutkan lewat DM owner.'}


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def capture_wa(event):
    source = getattr(event, 'source', None)
    if (getattr(getattr(source, 'platform', None), 'value', '') != 'whatsapp'
            or getattr(source, 'chat_type', '') != 'dm'):
        return
    mid = getattr(event, 'message_id', None)
    if not isinstance(mid, str) or not mid.strip():
        return
    key = (getattr(source, 'chat_id', None), getattr(source, 'user_id', None), mid)
    if not all(isinstance(v, str) and v.strip() for v in key):
        return
    raw = getattr(event, 'raw_message', None)
    text = getattr(event, 'text', None)
    with _lock:
        _events.pop(key, None)
        if (not isinstance(raw, dict) or not isinstance(text, str) or not text.strip()
                or raw.get('body') != text or raw.get('messageId') != mid
                or raw.get('chatId') != key[0] or raw.get('senderId') != key[1]
                or raw.get('nativeType') not in ('conversation', 'extendedTextMessage')
                or any(raw.get(k) is not False for k in ('isForwarded', 'isGroup', 'hasMedia', 'fromOwner'))
                or type(raw.get('hasQuotedMessage')) is not bool
                or any(raw.get(k) for k in ('fromMe', 'internal', 'synthetic', 'forwardingScore'))
                or any(getattr(event, k, False) for k in ('internal', 'synthetic', 'scheduled_heartbeat'))):
            return
        receipt = raw.get('readReceiptKey')
        bots = raw.get('botIds')
        if (not isinstance(receipt, dict) or receipt.get('fromMe') is not False or receipt.get('id') != mid
                or not isinstance(bots, list) or not bots or not all(isinstance(b, str) and b for b in bots)):
            return
        quoted = any(raw.get(k) for k in ('hasQuotedMessage', 'quotedMessageId', 'quotedText',
                                          'quotedParticipant', 'quotedMediaUrls')) or any(
            getattr(event, k, None) for k in ('reply_to_text', 'reply_to_message_id', 'reply_to_author_id'))
        if quoted and not re.search(r'\b(?:kirim\w*|teruskan|forward|send|wa|whatsapp)\b', text, re.I):
            return
        if len(_events) >= 256:
            _events.pop(next(iter(_events)))
        _events[key] = (time.monotonic(), _digest(text), quoted, tuple(bots), False)


def admit_wa(*, source, text, message_id=None, read_config=None, **kwargs):
    if source.get('platform') != 'whatsapp' or source.get('chat_type') != 'dm' or not isinstance(text, str):
        return
    key = (source.get('chat_id'), source.get('user_id'), message_id)
    if not all(isinstance(v, str) and v.strip() for v in key):
        return
    command = _COMMAND.fullmatch(text)
    with _lock:
        evidence = _events.pop(key, None)
        if (not evidence or evidence[-1] or evidence[1] != _digest(text)
                or source.get('message_id', message_id) != message_id or time.monotonic() - evidence[0] > 120):
            return
        if not command:
            _events[key] = (*evidence[:-1], True)
            return
    if evidence[2]:
        return
    if read_config is None:
        from agent.secret_scope import get_secret
        read_config = get_secret
    session = {'HERMES_SESSION_' + k.upper(): source.get(k) for k in ('platform', 'chat_type', 'chat_id', 'user_id')}
    session['HERMES_SESSION_MESSAGE_ID'] = message_id
    action = 'confirm' if command[1].lower() == 'kirim' else 'cancel'
    result = _run({'action': action, 'request_id': command[2].upper()}, session.get, read_config, evidence)
    if result['ok']:
        return {'action': 'handled', 'reply': 'Lord Rafid, status WA ' + result['result']['status'] + '.'}
    return {'action': 'handled', 'reply': 'Permintaan WA tidak valid atau sudah kedaluwarsa.'}


def execute_wa(args, session, config):
    if args.get('action') not in ('prepare', 'send', 'status', 'cancel'):
        return _DENIED
    return _run(args, session, config)


def _run(args, session, config, approval=None):
    claimed = False
    try:
        from hermes_constants import get_hermes_home, get_default_hermes_root
        mapping = config('JOHN_WHATSAPP_SESSION', '') or None
        owners = config('JOHN_OWNER_IDS', '')
        chat, sender = require_wa_sender(session, owners, mapping)
        if get_hermes_home().resolve() != get_default_hermes_root().resolve() / 'profiles/owner':
            return _DENIED
        key = (chat, sender, session('HERMES_SESSION_MESSAGE_ID', ''))
        with _lock:
            evidence = approval or _events.get(key)
        if not evidence or not (approval or evidence[-1]) or time.monotonic() - evidence[0] > 300:
            return _DENIED
        _, digest, quoted, bots, _ = evidence
        if not any(re.fullmatch(r'[0-9]+@s\.whatsapp\.net', alias)
                   for bot in bots for alias in transport_aliases(bot, mapping)):
            return _DENIED
        with closing(Store(config('JOHN_DB_PATH', ''))) as store:
            store.ensure_wa_requests()
            db = store.db
            with db:
                db.execute('BEGIN IMMEDIATE')
                now = int(time.time())
                db.execute("""UPDATE wa_outbound_requests SET status='expired', jid=NULL, body=NULL
                              WHERE status='pending_confirmation' AND created<=?""", (now-300,))
                db.execute("""UPDATE wa_outbound_requests SET status='unknown'
                              WHERE status='sending' AND claimed<=?""", (now-300,))
                result = _transaction(db, args, _digest(owners), _digest(*key), now, mapping, bots,
                                      None if quoted else digest)
            if not isinstance(result, tuple):
                return result
            code, jid, body = result
            claimed = True
            status = _post(jid, body)
            with db:
                db.execute("""UPDATE wa_outbound_requests SET status=?
                              WHERE request_id=? AND status='sending'""", (status, code))
            return _result(code, status)
    except Exception:
        # Never propagate bridge errors, SQLite details or contact data.
        return _result(code, 'unknown') if claimed else _DENIED


def _result(code, status):
    return {'ok': True, 'result': {'request_id': code, 'status': status, 'sent': status == 'sent'}}


def _validate(jid, body, mapping, bots):
    if (not isinstance(body, str) or not body.strip() or len(body) > 4096
            or before_delivery_marker(body) != body or is_bare_silence_marker(body)
            or re.search(r'@(?:all|semua)\b|[\x00-\x08\x0b-\x1f]', body, re.I | re.ASCII)):
        raise ValueError
    if re.fullmatch(r'[0-9]+(?:-[0-9]+)?@g\.us', jid):
        return
    aliases = set().union(*(transport_aliases(bot, mapping) for bot in bots))
    if (not re.fullmatch(r'[1-9][0-9]{7,14}@s\.whatsapp\.net', jid)
            or aliases & transport_aliases(jid, mapping)):
        raise ValueError


def _resolve(db, kind, target, mapping):
    if not isinstance(target, str) or not target.strip() or len(target) > 200:
        raise ValueError
    if kind == 'group' and re.fullmatch(r'[0-9]+(?:-[0-9]+)?@g\.us', target):
        return target
    if kind == 'contact':
        def normalized(name):
            return ' '.join(name.casefold().split())
        if re.fullmatch(r'[+0-9 -]+', target) or '@' in target:
            raise ValueError
        target, = [phone for name, phone in db.execute('SELECT name,phone FROM contacts')
                   if normalized(name) == normalized(target)]
        if re.fullmatch(r'[0-9]+@lid', target):
            target, = [v for v in transport_aliases(target, mapping) if v.endswith('@s.whatsapp.net')]
        target = target.removesuffix('@s.whatsapp.net').removesuffix('@c.us')
    elif kind != 'phone':
        raise ValueError
    if not re.fullmatch(r'(?:\+?[1-9]|08)[0-9]*(?:[ -][0-9]+)*', target):
        raise ValueError
    number = target.replace(' ', '').replace('-', '').removeprefix('+')
    if number.startswith('08'):
        number = '62' + number[1:]
    return number + '@s.whatsapp.net'


def _transaction(db, args, owner, origin, now, mapping, bots, digest):
    action = args['action']
    if action in ('prepare', 'send'):
        if set(args) != {'action', 'recipient_type', 'recipient', 'message'}:
            return _DENIED
        target, body = args['recipient'], args['message']
        jid = _resolve(db, args['recipient_type'], target, mapping)
        _validate(jid, body, mapping, bots)
        fingerprint = _digest(jid, body)
        prior = db.execute("""SELECT * FROM wa_outbound_requests WHERE owner=? AND
            (origin=? OR (fingerprint=? AND max(created,coalesce(claimed,0))>?)) ORDER BY created DESC LIMIT 1""",
                           (owner, origin, fingerprint, now-300)).fetchone()
        if prior:
            return _result(prior['request_id'], prior['status']) if prior['fingerprint'] == fingerprint else _DENIED
        direct = (action == 'send' and ':' not in target and '\n' not in target
                  and digest == _digest(f'kirim WA {target}: {body}') and not wa_requires_confirmation(args))
        if not direct:
            active = db.execute("SELECT count(*) FROM wa_outbound_requests WHERE status='pending_confirmation'")
            if active.fetchone()[0] >= 5:
                return _DENIED
        code = secrets.token_hex(5).upper()
        db.execute("""INSERT INTO wa_outbound_requests
            (request_id,owner,origin,fingerprint,created,status,jid,body) VALUES (?,?,?,?,?,?,?,?)""",
                   (code, owner, origin, fingerprint, now, 'approved' if direct else 'pending_confirmation', jid, body))
        if not direct:
            result = _result(code, 'pending_confirmation')
            result['result'].update(recipient=jid, message=body,
                                    instructions=f'kirim WA {code} / batal WA {code} (5 menit)')
            return result
    else:
        if set(args) != {'action', 'request_id'} or not isinstance(args['request_id'], str):
            return _DENIED
        code = args['request_id']
        row = db.execute('SELECT * FROM wa_outbound_requests WHERE owner=? AND request_id=?', (owner, code)).fetchone()
        if not row:
            return _DENIED
        if action == 'status' or row['status'] != 'pending_confirmation':
            return _result(code, row['status'])
        if action == 'cancel':
            db.execute("UPDATE wa_outbound_requests SET status='cancelled',jid=NULL,body=NULL WHERE request_id=?", (code,))
            return _result(code, 'cancelled')
        if action != 'confirm' or row['origin'] == origin:
            return _DENIED
        jid, body = row['jid'], row['body']
        _validate(jid, body, mapping, bots)
        db.execute("UPDATE wa_outbound_requests SET status='approved' WHERE request_id=?", (code,))
    minute, hour = db.execute('SELECT count(CASE WHEN claimed>? THEN 1 END), count(*) '
                              'FROM wa_outbound_requests WHERE claimed>?', (now-60, now-3600)).fetchone()
    if minute >= 3 or hour >= 20:
        db.execute("UPDATE wa_outbound_requests SET status='failed',jid=NULL,body=NULL WHERE request_id=?", (code,))
        return _result(code, 'failed')
    if db.execute("""UPDATE wa_outbound_requests SET status='sending', claimed=?, jid=NULL, body=NULL
                     WHERE request_id=? AND status='approved' AND created>?""", (now, code, now-300)).rowcount != 1:
        raise ValueError
    return code, jid, body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _post(jid, body):
    request = urllib.request.Request('http://127.0.0.1:3010/send',
                                     json.dumps({'chatId': jid, 'message': body}).encode(),
                                     {'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            data = json.loads(response.read(65536))
        if data.get('suppressed') or data.get('messageId') == 'suppressed' or data.get('success') is False:
            return 'failed'
        receipt = data.get('messageId')
        return 'sent' if data.get('success') is True and isinstance(receipt, str) and receipt.strip() else 'unknown'
    except urllib.error.HTTPError as exc:
        return 'failed' if exc.code < 500 else 'unknown'
    except (OSError, ValueError, AttributeError):
        return 'unknown'
