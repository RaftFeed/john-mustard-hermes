"""Expose only the current authenticated event's cached video, never a model path."""

import json
from pathlib import Path
import threading
import time

from .identity import resolve_caller

_videos = {}
_lock = threading.Lock()
_ttl = 600


def permitted(path, roots):
    path = Path(path).resolve(strict=True)
    if (not path.is_file() or path.suffix.lower() not in {'.mp4', '.webm', '.mov', '.avi', '.wmv', '.3gp'} or
            path.stat().st_size > 10 * 1024 * 1024 or
            not any(path.is_relative_to(Path(root).resolve()) for root in roots if root)):
        raise PermissionError('Video berada di luar cache lampiran atau melampaui batas.')
    return path


def record_video(event, *, read_config, clock=time.monotonic):
    source = event.source
    if not source or getattr(source.platform, 'value', '') != 'whatsapp':
        return
    if getattr(event.message_type, 'value', '') != 'video' or len(event.media_urls or []) != 1:
        return
    values = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': source.chat_id,
              'HERMES_SESSION_USER_ID': source.user_id, 'HERMES_SESSION_CHAT_TYPE': source.chat_type}
    resolve_caller(values.get, read_config('JOHN_OWNER_IDS', '') or '')
    roots = (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',')
    path = permitted(event.media_urls[0], roots)
    key = (source.chat_id, source.user_id, str(event.message_id or ''))
    if not key[2]:
        return
    with _lock:
        for previous in list(_videos):
            if clock() - _videos[previous][0] > _ttl:
                _videos.pop(previous)
        while len(_videos) >= 128:
            _videos.pop(next(iter(_videos)))
        _videos[key] = (clock(), str(path))


def current_video(read_session, read_config, *, clock=time.monotonic):
    resolve_caller(read_session, read_config('JOHN_OWNER_IDS', '') or '')
    key = tuple(read_session('HERMES_SESSION_' + field, '') for field in ['CHAT_ID', 'USER_ID', 'MESSAGE_ID'])
    with _lock:
        record = _videos.get(key)
    if not record or clock() - record[0] > _ttl:
        raise PermissionError('Video turn ini tidak tersedia atau sudah kedaluwarsa.')
    return permitted(record[1], (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(','))


def register(ctx):
    async def analyze(args):
        from gateway.session_context import get_session_env
        from agent.secret_scope import get_secret
        try:
            if not isinstance(args, dict) or args.keys() - {'question'}:
                raise ValueError('Hanya pertanyaan tentang video saat ini yang diterima.')
            question = args.get('question', 'Jelaskan isi video ini secara faktual.')
            if not isinstance(question, str) or not 1 <= len(question) <= 2000:
                raise ValueError('Pertanyaan video tidak valid.')
            path = current_video(get_session_env, get_secret)
            from tools.vision_tools import _handle_video_analyze
            return await _handle_video_analyze({'video_url': str(path), 'question': question})
        except Exception:
            return json.dumps({'success': False, 'error': 'Video turn ini belum berhasil dianalisis; jangan mengarang isinya.'})
    ctx.register_tool(name='john_attached_video', toolset='john', handler=analyze,
        description='Analyze only the video attached to this authenticated WhatsApp turn. No file/URL argument.',
        schema={'name': 'john_attached_video', 'description': 'Analyze the current turn video only.',
                'parameters': {'type': 'object', 'properties': {'question': {'type': 'string', 'maxLength': 2000}},
                               'additionalProperties': False}})
