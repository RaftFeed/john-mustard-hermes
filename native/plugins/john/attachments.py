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


async def analyze_video(path, question):
    from tools import vision_tools as vision

    model = vision._configured_aux_model(('video', 'vision'), ('AUXILIARY_VIDEO_MODEL', 'AUXILIARY_VISION_MODEL'))
    route = vision._cfg_auxiliary('vision', default={}) or {}
    base = str(route.get('base_url') or '').rstrip('/')
    mime = vision._detect_video_mime_type(path)
    if (route.get('provider') != 'custom' or not (model or '').startswith('ag/') or not mime
            or base not in {'http://localhost:20128/v1', 'http://127.0.0.1:20128/v1', 'https://ai.raftfeed.dev/v1'}):
        return await vision._handle_video_analyze({'video_url': str(path), 'question': question})

    async def stage(prompt, _debug, _temporary_paths):
        from agent.file_safety import raise_if_read_blocked

        raise_if_read_blocked(str(path))
        data_url = vision._video_to_base64_data_url(path, mime)
        # 9Router carries this data URL into Gemini inlineData with its video MIME.
        messages = vision._media_messages(prompt, 'image_url', data_url)
        options = vision._aux_call_kwargs(messages, model, 180.0, min_timeout=180.0)
        analysis = await vision._call_vision_llm(options, 'Empty video response, retrying once')
        if not analysis:
            raise ValueError('Model video tidak mengembalikan hasil analisis.')
        return analysis, None

    prompt = ('Jelaskan isi video yang benar-benar terlihat atau terdengar, termasuk gerak, suara, '
              'dan teks bila relevan. Jawab pertanyaan pengguna berdasarkan video.\n\n' + question)
    return await vision._run_analysis('video', str(path), prompt, model, stage)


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
            return await analyze_video(path, question)
        except Exception:
            return json.dumps({'success': False, 'error': 'Video turn ini belum berhasil dianalisis; jangan mengarang isinya.'})
    ctx.register_tool(name='john_attached_video', toolset='john', handler=analyze, is_async=True,
        description='Analyze only the video attached to this authenticated WhatsApp turn. No file/URL argument.',
        schema={'name': 'john_attached_video', 'description': 'Analyze the current turn video only.',
                'parameters': {'type': 'object', 'properties': {'question': {'type': 'string', 'maxLength': 2000}},
                               'additionalProperties': False}})
