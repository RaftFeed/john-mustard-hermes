"""Bind direct workflow commands to the original, admitted WhatsApp DM."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sys
import threading
import time
from types import ModuleType

from . import workflow_tool
from .identity import resolve_caller
from .workflow import Workflow


# Hermes loads different plugin modules for transport and routed owner profiles.
# Share only short-lived message digests. Authentication happens after admission.
_shared = sys.modules.setdefault('_john_workflow_ingress', ModuleType('_john_workflow_ingress'))
_pending, _lock = vars(_shared).setdefault('evidence', ({}, threading.Lock()))
_TASK = r'(t_[0-9a-f]{1,32})'
_PREFIX = re.compile(r'(?:(?:perbaiki|update) john |(?:setujui|batal|revisi|acc) t_)', re.I | re.ASCII)
_SHORTCUT = re.compile(r'(?:gas|acc|lanjut|setujui)\Z', re.I | re.ASCII)
_ENGINE = re.compile(
    r'\b(?:pakai|pake|gunakan|via|lewat|use|engine\s*[:=])\s*(codex|agy|antigravity|opencode)\b',
    re.I | re.ASCII)


def capture_workflow_dm(event, **kwargs):
    """Pre-dispatch has the raw bridge payload but no authority to act."""
    source = getattr(event, 'source', None)
    message_id = getattr(event, 'message_id', None)
    if (not source or getattr(source.platform, 'value', '') != 'whatsapp' or source.chat_type != 'dm'
            or not isinstance(message_id, str) or not message_id.strip()):
        return
    key = (source.chat_id, source.user_id, message_id)
    text = getattr(event, 'text', None)
    raw = getattr(event, 'raw_message', None)
    with _lock:
        _pending.pop(key, None)
        if (not isinstance(text, str) or not (_PREFIX.match(text) or _SHORTCUT.fullmatch(text)) or not isinstance(raw, dict)
                or raw.get('messageId') != message_id or raw.get('body') != text
                or raw.get('chatId') != source.chat_id or raw.get('senderId') != source.user_id
                or raw.get('nativeType') not in ('conversation', 'extendedTextMessage')
                or raw.get('isForwarded') is not False or raw.get('hasMedia') is not False
                or raw.get('hasQuotedMessage') is not False
                or any(raw.get(k) for k in ('fromOwner', 'isGroup', 'quotedMessageId', 'quotedText',
                                            'quotedParticipant', 'quotedMediaUrls', 'mediaUrls'))
                or any(getattr(event, k, None) for k in ('internal', 'reply_to_text', 'reply_to_message_id',
                                                         'reply_to_author_id', 'media_urls', 'media_types'))):
            return
        if len(_pending) >= 128:
            _pending.pop(next(iter(_pending)))
        _pending[key] = (time.monotonic(), hashlib.sha256(text.encode()).digest())


def _reply(message):
    return {'action': 'handled', 'reply': 'Lord Rafid, ' + message}


def _ready(action):
    return {'action': 'handled', 'reply': f'Siap, Lord Rafid. Gw {action}.'}


def workflow_dm(*, source, text, message_id=None, read_config=None, home=None, **kwargs):
    """Only the gateway calls this hook. No approval action exists on the model tool."""
    if (source.get('platform') != 'whatsapp' or source.get('chat_type') != 'dm'
            or not isinstance(text, str) or not (_PREFIX.match(text) or _SHORTCUT.fullmatch(text))):
        return None
    session = {'HERMES_SESSION_' + key.upper(): source.get(key, '')
               for key in ('platform', 'chat_type', 'chat_id', 'user_id')}
    session['HERMES_SESSION_MESSAGE_ID'] = message_id
    if read_config is None:
        from agent.secret_scope import get_secret
        read_config = get_secret
    try:
        caller = resolve_caller(session.get, read_config('JOHN_OWNER_IDS', '') or '')
        caller.require_owner()
    except (ValueError, PermissionError):
        return None
    try:
        with _lock:
            evidence = _pending.pop((caller.chat_id, source['user_id'], message_id), None)
        if (not evidence or source.get('message_id', message_id) != message_id
                or time.monotonic() - evidence[0] > 120
                or evidence[1] != hashlib.sha256(text.encode()).digest()):
            return _reply('kirim perintah sebagai teks langsung tanpa balasan, lampiran, atau terusan.')
        if home is None:
            from hermes_constants import get_hermes_home
            home = get_hermes_home()
        if _SHORTCUT.fullmatch(text):
            allowed_states = {
                'acc': {'awaiting_plan'},
                'lanjut': {'awaiting_plan'},
                'setujui': {'awaiting_approval'},
                'gas': {'awaiting_plan', 'awaiting_approval'},
            }[text.lower()]
            with closing(Workflow(Path(home) / 'runtime/john-workflow.db')) as workflow:
                items = workflow.status(caller)
                matches = [item for item in items if item.get('state') in allowed_states]
                if len(matches) > 1:
                    return _reply(f'ada {len(matches)} pekerjaan aktif yang cocok. Kirim perintah eksplisit dengan <id> <sha12>.')
                if not matches:
                    return _reply('tidak ada pekerjaan aktif yang cocok untuk shortcut ini. Kirim perintah eksplisit dengan <id> <sha12>.')
                match = matches[0]
                if match['state'] == 'awaiting_plan':
                    ident = match['task_id']
                    sha12 = match.get('plan_sha12') or ''
                    if not sha12:
                        return _reply(f'SHA rencana {ident} tidak tersedia. Kirim perintah eksplisit acc <id> <sha12>.')
                    workflow.approve_plan(caller, ident, sha12, message_id)
                    try:
                        workflow_tool.ensure_supervisor(Path(home), caller, None)
                    except (ValueError, RuntimeError, OSError, PermissionError, TypeError):
                        workflow.supervisor_setup(caller, ident, False)
                        return _reply('persetujuan lu udah gw simpan, tapi gw belum bisa mulai. Jangan buat ulang ya.')
                    return _ready('kerjain')
                ident = match['task_id']
                sha12 = match.get('sha12') or ''
                if not sha12:
                    return _reply(f'SHA kandidat {ident} tidak tersedia. Kirim perintah eksplisit setujui <id> <sha12>.')
                workflow.approve(caller, ident, sha12, message_id)
                return _ready('lanjut rilisnya')
        if match := re.fullmatch(r'setujui ' + _TASK + r' ([0-9a-f]{12})', text):
            ident, sha12 = match.groups()
            with closing(Workflow(Path(home) / 'runtime/john-workflow.db')) as workflow:
                workflow.approve(caller, ident, sha12, message_id)
            return _ready('lanjut rilisnya')
        if match := re.fullmatch(r'acc ' + _TASK + r' ([0-9a-f]{12})', text):
            ident, sha12 = match.groups()
            with closing(Workflow(Path(home) / 'runtime/john-workflow.db')) as workflow:
                workflow.approve_plan(caller, ident, sha12, message_id)
                try:
                    workflow_tool.ensure_supervisor(Path(home), caller, None)
                except (ValueError, RuntimeError, OSError, PermissionError, TypeError):
                    workflow.supervisor_setup(caller, ident, False)
                    return _reply('persetujuan lu udah gw simpan, tapi gw belum bisa mulai. Jangan buat ulang ya.')
            return _ready('kerjain')
        if re.fullmatch(r'(?:perbaiki|update) john \S.*', text, re.I | re.ASCII | re.S):
            args = dict(action='start', title=text.splitlines()[0][:240], instructions=text)
            if match := _ENGINE.search(text):
                engine = match[1].lower()
                args['engine'] = 'agy' if engine == 'antigravity' else engine
        elif match := re.fullmatch(r'batal ' + _TASK, text):
            args = dict(action='cancel', id=match[1])
        elif match := re.fullmatch(r'revisi ' + _TASK + r' (\S.*)', text, re.S):
            args = dict(action='steer', id=match[1], instructions=match[2])
        else:
            return _reply('format perintah belum sesuai. Ikuti contoh di pesan tinjauan.')
        response = json.loads(workflow_tool.execute(args, read_session=session.get,
                                                    read_config=read_config, home=home))
        if response.get('ok'):
            if response.get('supervisor_active') is False:
                return _reply('udah gw simpan, tapi gw belum bisa lanjut. Jangan buat ulang ya.')
            if args['action'] == 'start':
                return _ready('kerjain')
            return _reply({'cancel': 'udah gw batalin.',
                           'steer': 'revisinya udah gw catat.'}[args['action']])
    except Exception:
        # The gateway falls through to the model on hook exceptions. Consume here.
        pass
    return _reply('perintah belum terkonfirmasi. Cek status pekerjaan sebelum mencoba lagi.')
