"""One admitted owner instruction, one immutable WhatsApp request, at most one POST."""
from contextlib import closing
import hashlib
import http.client
import json
import re
import secrets
import sys
import threading
import time
from types import ModuleType
from typing import NamedTuple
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


class _Evidence(NamedTuple):
    captured: float
    digest: str
    quoted: bool
    bots: tuple
    instruction: str | None
    participant: str | None
    admitted: bool = False


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


_drafts = vars(_shared).setdefault('drafts', {})
_SEND = re.compile(r'(?:john[, ]+)?(?:tolong )?kirim WA ([^:\r\n]+): (.+)', re.I | re.S)
_DRAFT = re.compile(r'Draft WA ([^:\r\n]+): (.+)', re.I | re.S)


def remember_draft(chat, text, result):
    mid = getattr(result, 'message_id', None)
    raw = getattr(result, 'raw_response', None)
    if (not isinstance(text, str) or not _DRAFT.fullmatch(text)
            or not isinstance(mid, str) or not mid or mid == 'suppressed'
            or getattr(result, 'success', False) is not True
            or not isinstance(raw, dict) or raw.get('suppressed') or raw.get('success') is not True):
        return
    with _lock:
        if len(_drafts) >= 256:
            _drafts.pop(next(iter(_drafts)))
        _drafts[chat, mid] = (time.monotonic(), _digest(text))


def _group_instruction(raw, text, quoted, bots):
    if not quoted:
        match = _SEND.fullmatch(text)
    else:
        if (not raw['hasQuotedMessage'] or raw.get('quotedParticipant') not in bots
                or raw.get('quotedRemoteJid') not in (None, '', raw['chatId'])
                or raw.get('quotedMediaUrls') or raw.get('quotedMediaType') or not isinstance(raw.get('quotedMessageId'), str)
                or not isinstance(raw.get('quotedText'), str)
                or not re.fullmatch(r'kirim(?: aja)?(?: brochacho)?[!.]?', text, re.I)):
            return
        draft = _drafts.get((raw['chatId'], raw['quotedMessageId']))
        if not draft or time.monotonic() - draft[0] > 300 or draft[1] != _digest(raw['quotedText']):
            return
        match = _DRAFT.fullmatch(raw['quotedText'])
    if match:
        return _digest(*match.groups())


def capture_wa(event):
    source = getattr(event, 'source', None)
    if (getattr(getattr(source, 'platform', None), 'value', '') != 'whatsapp'
            or getattr(source, 'chat_type', '') not in ('dm', 'group')):
        return
    group = source.chat_type == 'group'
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
                or raw.get('isGroup') is not group or raw.get('messageId') != mid
                or raw.get('chatId') != key[0] or raw.get('senderId') != key[1]
                or raw.get('nativeType') not in ('conversation', 'extendedTextMessage')
                or any(raw.get(k) is not False for k in ('isForwarded', 'hasMedia', 'fromOwner'))
                or type(raw.get('hasQuotedMessage')) is not bool
                or any(raw.get(k) for k in ('fromMe', 'internal', 'synthetic', 'forwardingScore'))
                or any(getattr(event, k, False) for k in ('internal', 'synthetic', 'scheduled_heartbeat'))):
            return
        receipt = raw.get('readReceiptKey')
        bots = raw.get('botIds')
        if (not isinstance(receipt, dict) or receipt.get('fromMe') is not False or receipt.get('id') != mid
                or not isinstance(bots, list) or not bots or not all(isinstance(b, str) and b for b in bots)):
            return
        body = raw.get('body')
        if group:
            if (receipt.get('remoteJid') != key[0] or not isinstance(receipt.get('participant'), str)
                    or not isinstance(body, str)):
                return
            for bot in bots:
                body = re.sub(r'^@' + re.escape(bot.split('@')[0]) + r'\b[,:-]*\s*', '', body)
            body = body.strip()
        if body != text:
            return
        quoted = any(raw.get(k) for k in ('hasQuotedMessage', 'quotedMessageId', 'quotedText',
                                          'quotedParticipant', 'quotedMediaUrls')) or any(
            getattr(event, k, None) for k in ('reply_to_text', 'reply_to_message_id', 'reply_to_author_id'))
        if quoted and not re.search(r'\b(?:kirim\w*|teruskan|forward|send|wa|whatsapp)\b', text, re.I):
            return
        instruction = _group_instruction(raw, text, quoted, bots) if group else None
        if group and not instruction:
            return
        if len(_events) >= 256:
            _events.pop(next(iter(_events)))
        _events[key] = _Evidence(time.monotonic(), _digest(text), quoted, tuple(bots),
                                 instruction, receipt.get('participant'))


def admit_wa(*, source, text, message_id=None, read_config=None, **kwargs):
    if source.get('platform') != 'whatsapp' or source.get('chat_type') not in ('dm', 'group') or not isinstance(text, str):
        return
    key = (source.get('chat_id'), source.get('user_id'), message_id)
    if not all(isinstance(v, str) and v.strip() for v in key):
        return
    command = _COMMAND.fullmatch(text)
    with _lock:
        evidence = _events.pop(key, None)
        if (not evidence or bool(evidence.instruction) != (source['chat_type'] == 'group')
                or evidence.admitted or evidence.digest != _digest(text)
                or source.get('message_id', message_id) != message_id or time.monotonic() - evidence.captured > 120):
            return
        if not command:
            _events[key] = evidence._replace(admitted=True)
            return
    if evidence.quoted:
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
    if session('HERMES_SESSION_CHAT_TYPE', '') != 'group':
        return _run(args, session, config)
    if args['action'] != 'send':
        return _DENIED
    result = _run(args, session, config)
    if not result['ok']:
        return {'ok': False, 'error': 'Minta klarifikasi tujuan dan isi WA lewat DM owner.'}
    status = result['result']['status']
    return {'ok': True, 'result': {'status': status, 'sent': status == 'sent'}}


def _run(args, session, config, approval=None, routed=False):
    claimed = False
    try:
        from hermes_constants import get_hermes_home, get_default_hermes_root
        mapping = config('JOHN_WHATSAPP_SESSION', '') or None
        owners = config('JOHN_OWNER_IDS', '')
        chat, sender = require_wa_sender(session, owners, mapping)
        key = (chat, sender, session('HERMES_SESSION_MESSAGE_ID', ''))
        with _lock:
            evidence = approval or _events.get(key)
        if not evidence or not (approval or evidence.admitted) or time.monotonic() - evidence.captured > 300:
            return _DENIED
        bots = evidence.bots
        group = session('HERMES_SESSION_CHAT_TYPE', '') == 'group'
        if group != bool(evidence.instruction):
            return _DENIED
        root = get_default_hermes_root().resolve()
        home = get_hermes_home().resolve()
        if group:
            aliases = transport_aliases(sender, mapping)
            if (not re.fullmatch(r'[0-9]+@(?:lid|s\.whatsapp\.net|c\.us)', evidence.participant)
                    or evidence.participant not in aliases
                    or evidence.instruction != _digest(args['recipient'], args['message'])
                    or args['recipient'] == chat or aliases.intersection(bots)):
                return _DENIED
            if home == root and not routed:
                # Recheck identity and admission under the owner's own config.
                from gateway.run import _profile_runtime_scope
                from agent.secret_scope import get_secret
                with _profile_runtime_scope(root / 'profiles/owner'):
                    return _run(args, session, get_secret, routed=True)
        if home != root / 'profiles/owner':
            return _DENIED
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
                                      evidence)
            if not isinstance(result, tuple):
                if group and 'instructions' in result.get('result', {}):
                    draft = result['result']
                    notice = f"WA ke {draft['recipient']}\n{draft['message']}\n\n{draft['instructions']}"
                    dm = next((v for v in aliases if v.endswith('@s.whatsapp.net')), sender)
                    delivery = _post(dm, notice)
                    if delivery != 'sent':
                        with db:
                            db.execute("""UPDATE wa_outbound_requests SET status=?, jid=NULL, body=NULL
                                          WHERE request_id=? AND status='pending_confirmation'""",
                                       (delivery, draft['request_id']))
                        return _result(draft['request_id'], delivery)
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


def _transaction(db, args, owner, origin, now, mapping, bots, evidence):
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
        explicit = evidence.instruction or (not evidence.quoted and ':' not in target and '\n' not in target
                                             and evidence.digest == _digest(f'kirim WA {target}: {body}'))
        direct = action == 'send' and explicit and not wa_requires_confirmation(args)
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
    return _bridge_post('send', {'chatId': jid, 'message': body})


def send_document(jid, path, caption):
    return _bridge_post('send-media', {'chatId': jid, 'filePath': str(path), 'mediaType': 'document',
                                       'fileName': path.name, 'caption': caption})


def _bridge_post(endpoint, payload):
    request = urllib.request.Request('http://127.0.0.1:3010/' + endpoint,
                                     json.dumps(payload).encode(), {'Content-Type': 'application/json'})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(request, timeout=10) as response:
            data = json.loads(response.read(65536))
        if data.get('suppressed') or data.get('messageId') == 'suppressed' or data.get('success') is False:
            return 'failed'
        receipt = data.get('messageId')
        return 'sent' if data.get('success') is True and isinstance(receipt, str) and receipt.strip() else 'unknown'
    except urllib.error.HTTPError as exc:
        return 'failed' if exc.code < 500 else 'unknown'
    except (OSError, ValueError, AttributeError, http.client.HTTPException, RecursionError):
        return 'unknown'
