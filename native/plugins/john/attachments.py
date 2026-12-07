"""Expose only the current authenticated event's cached video, never a model path."""

from functools import wraps
import glob
import json
import logging
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .identity import resolve_caller

logger = logging.getLogger(__name__)

_videos = {}
_lock = threading.Lock()
_ttl = 600

VIDEO_EXTENSIONS = frozenset({'.mp4', '.webm', '.mov', '.avi', '.wmv', '.3gp', '.mkv', '.gif'})
MAX_VIDEO_BYTES = 64 * 1024 * 1024
# 9Router's Gemini translator silently drops `image_url` data URLs whose base64
# payload exceeds 5,242,880 bytes (5 MiB = 3,932,160 raw bytes). Keep raw inline
# video strictly under 3.8 MB (~5.07 MB base64) so frames are never dropped.
MAX_NATIVE_INLINE_BYTES = 3_800_000
_TRANSIENT_VISION_PATTERNS = ('502', 'bad_gateway', 'no active connections', 'connection', 'not found')
_MISSING_VIDEO_REPLY_RE = re.compile(
    r'(?i)(?:'
    r'tidak ada video yang (?:terlampir|dilampirkan|tersedia)|'
    r'belum (?:ada|melampirkan|mengunggah) video|'
    r'silakan (?:unggah|lampirkan|kirim) videonya|'
    r'no video (?:is |was )?(?:attached|provided|included)|'
    r'didn\'?t (?:attach|include|provide) (?:a |any )?video'
    r')'
)


def permitted(path, roots):
    path = Path(path).resolve(strict=True)
    if (not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS or
            path.stat().st_size > MAX_VIDEO_BYTES or
            not any(path.is_relative_to(Path(root).resolve()) for root in roots if root)):
        raise PermissionError('Video berada di luar cache lampiran atau melampaui batas.')
    return path


def _find_binary(name):
    found = shutil.which(name)
    if found:
        return found
    for candidate in sorted(glob.glob(str(Path.home() / f'.hermes/tools/ffmpeg-*/bin/{name}'))):
        if Path(candidate).is_file():
            return candidate
    return None


def _select_video_candidate(event, fallback_video_path=None):
    urls = list(getattr(event, 'media_urls', None) or [])
    mimes = list(getattr(event, 'media_types', None) or [])
    msg_type = getattr(getattr(event, 'message_type', None), 'value', '')
    for index, raw_url in enumerate(urls):
        if not isinstance(raw_url, str) or not raw_url.strip():
            continue
        mime = str(mimes[index] if index < len(mimes) else '').strip().lower()
        suffix = Path(raw_url).suffix.lower()
        if (mime.startswith('video/') or mime == 'image/gif' or
                suffix in VIDEO_EXTENSIONS or (msg_type == 'video' and index == 0)):
            return raw_url
    if fallback_video_path:
        return str(fallback_video_path)
    return ''


def record_video(event, *, read_config, clock=time.monotonic, fallback_video_path=None):
    source = event.source
    if not source or getattr(source.platform, 'value', '') != 'whatsapp':
        return False
    candidate = _select_video_candidate(event, fallback_video_path=fallback_video_path)
    if not candidate:
        return False
    values = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': source.chat_id,
              'HERMES_SESSION_USER_ID': source.user_id, 'HERMES_SESSION_CHAT_TYPE': source.chat_type}
    session_dir = read_config('JOHN_WHATSAPP_SESSION', '') or None
    resolve_caller(values.get, read_config('JOHN_OWNER_IDS', '') or '', mapping_dir=session_dir)
    roots = (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',')
    path = permitted(candidate, roots)
    key = (source.chat_id, source.user_id, str(event.message_id or ''))
    if not key[2]:
        return False
    with _lock:
        for previous in list(_videos):
            if clock() - _videos[previous][0] > _ttl:
                _videos.pop(previous)
        while len(_videos) >= 128:
            _videos.pop(next(iter(_videos)))
        _videos[key] = (clock(), str(path))
    return True


def current_video(read_session, read_config, *, clock=time.monotonic):
    session_dir = read_config('JOHN_WHATSAPP_SESSION', '') or None
    resolve_caller(read_session, read_config('JOHN_OWNER_IDS', '') or '', mapping_dir=session_dir)
    key = tuple(read_session('HERMES_SESSION_' + field, '') for field in ['CHAT_ID', 'USER_ID', 'MESSAGE_ID'])
    with _lock:
        record = _videos.get(key)
    if not record or clock() - record[0] > _ttl:
        raise PermissionError('Video turn ini tidak tersedia atau sudah kedaluwarsa.')
    return permitted(record[1], (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(','))


def _probe_duration_seconds(video_path):
    ffprobe = _find_binary('ffprobe')
    if not ffprobe:
        return 10.0
    try:
        res = subprocess.run(
            [ffprobe, '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'default=noprint_wrappers=1:nokey=1', str(video_path)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if res.returncode == 0:
            dur = float((res.stdout or '').strip())
            if math.isfinite(dur) and dur > 0:
                return dur
    except Exception:
        pass
    return 10.0


def _sample_timestamps(duration, count):
    if count <= 1 or duration <= 0.2:
        return [0.0]
    step = duration / (count + 1)
    return [round(step * (i + 1), 2) for i in range(count)]


def _format_mm_ss(seconds):
    total = max(0, int(round(seconds)))
    return f'{total // 60:02d}:{total % 60:02d}'


def _render_grid_jpeg(labeled_frames, output_path):
    from PIL import Image, ImageDraw

    if not labeled_frames:
        raise ValueError('Tidak ada frame yang berhasil diambil dari media.')
    tile_w, tile_h = 420, 320
    pad = 4
    cols = 3 if len(labeled_frames) >= 5 else min(2, len(labeled_frames))
    rows = math.ceil(len(labeled_frames) / cols)

    resized = []
    for label, img in labeled_frames:
        frame = img.convert('RGB')
        frame.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
        resized.append((label, frame))

    cell_w = max(frame.width for _, frame in resized)
    cell_h = max(frame.height for _, frame in resized)
    canvas_w = min(1280, cols * cell_w + (cols + 1) * pad)
    if canvas_w < cols * cell_w + (cols + 1) * pad:
        cell_w = max(120, (canvas_w - (cols + 1) * pad) // cols)
    canvas_h = rows * cell_h + (rows + 1) * pad
    canvas = Image.new('RGB', (canvas_w, canvas_h), (0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    for idx, (label, frame) in enumerate(resized):
        r, c = divmod(idx, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + pad)
        if frame.width > cell_w or frame.height > cell_h:
            frame.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
        canvas.paste(frame, (x, y))
        if label:
            draw.rectangle([x, y, x + len(label) * 7 + 8, y + 16], fill=(0, 0, 0))
            draw.text((x + 4, y + 2), label, fill=(255, 255, 255))

    output_path = Path(output_path)
    canvas.save(output_path, format='JPEG', quality=85)
    return output_path


def _build_storyboard_jpeg(video_path, output_path, *, max_frames=6):
    from PIL import Image

    video_path = Path(video_path)
    labeled_frames = []
    if video_path.suffix.lower() == '.gif':
        with Image.open(video_path) as img:
            n_frames = max(1, int(getattr(img, 'n_frames', 1) or 1))
            count = min(max_frames, n_frames)
            if count == 1:
                indices = [0]
            else:
                indices = sorted({int(round(i * (n_frames - 1) / (count - 1))) for i in range(count)})
            elapsed_ms = 0
            durations = []
            for f_idx in range(n_frames):
                img.seek(f_idx)
                durations.append(elapsed_ms)
                elapsed_ms += int(img.info.get('duration', 100) or 100)
            for idx in indices:
                img.seek(idx)
                labeled_frames.append((_format_mm_ss(durations[idx] / 1000.0), img.copy().convert('RGB')))
        return _render_grid_jpeg(labeled_frames, output_path)

    ffmpeg = _find_binary('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('ffmpeg tidak tersedia untuk mengekstrak frame video.')
    duration = _probe_duration_seconds(video_path)
    stamps = _sample_timestamps(duration, max_frames)
    with tempfile.TemporaryDirectory(prefix='john-frames-') as tmp_dir:
        tmp = Path(tmp_dir)
        for idx, ts in enumerate(stamps):
            frame_file = tmp / f'f_{idx}.jpg'
            subprocess.run(
                [ffmpeg, '-nostdin', '-y', '-ss', f'{ts:.2f}', '-i', str(video_path),
                 '-frames:v', '1', '-q:v', '2', str(frame_file)],
                capture_output=True, timeout=15, check=False,
            )
            if frame_file.is_file() and frame_file.stat().st_size > 0:
                with Image.open(frame_file) as im:
                    labeled_frames.append((_format_mm_ss(ts), im.copy().convert('RGB')))
        if not labeled_frames:
            fallback_file = tmp / 'f_fallback.jpg'
            subprocess.run(
                [ffmpeg, '-nostdin', '-y', '-ss', '0', '-i', str(video_path),
                 '-frames:v', '1', '-q:v', '2', str(fallback_file)],
                capture_output=True, timeout=15, check=False,
            )
            if fallback_file.is_file() and fallback_file.stat().st_size > 0:
                with Image.open(fallback_file) as im:
                    labeled_frames.append(('00:00', im.copy().convert('RGB')))
    return _render_grid_jpeg(labeled_frames, output_path)


def _extract_video_transcript(video_path, temp_dir):
    if Path(video_path).suffix.lower() == '.gif':
        return ''
    ffmpeg = _find_binary('ffmpeg')
    if not ffmpeg:
        return ''
    wav_path = Path(temp_dir) / 'audio.wav'
    try:
        res = subprocess.run(
            [ffmpeg, '-nostdin', '-y', '-i', str(video_path),
             '-vn', '-ac', '1', '-ar', '16000', '-t', '180', str(wav_path)],
            capture_output=True, timeout=20, check=False,
        )
        if res.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size <= 1024:
            return ''
        from .stt import JohnWhisper
        stt_result = JohnWhisper().transcribe(str(wav_path))
        if isinstance(stt_result, dict) and stt_result.get('success'):
            return str(stt_result.get('transcript') or '').strip()
    except Exception:
        return ''
    return ''


def _adaptive_video_profiles(duration, *, max_bytes=MAX_NATIVE_INLINE_BYTES):
    """Build ordered ffmpeg encode profiles sized from video duration to fit *max_bytes*."""
    dur = max(1.0, float(duration or 10.0))
    target_bytes = int(max_bytes * 0.88)
    total_kbps = int((target_bytes * 8) / (dur * 1000))
    # Too long (>~6 min) to fit intelligible native MP4+audio under 9Router's 5 MiB base64 cap.
    if total_kbps < 72:
        return ()
    audio_kbps = 64 if total_kbps >= 260 else (48 if total_kbps >= 160 else 32)
    video_kbps = max(48, min(900, total_kbps - audio_kbps))
    if video_kbps >= 350:
        max_edge, fps = 640, 12
    elif video_kbps >= 180:
        max_edge, fps = 480, 8
    else:
        max_edge, fps = 360, 5

    profiles = []
    if dur <= 60.0 and video_kbps >= 350:
        profiles.append({'mode': 'crf', 'max_edge': 640, 'crf': 30, 'fps': 12, 'audio_kbps': 64})
    profiles.append({
        'mode': 'cbr', 'max_edge': max_edge, 'video_kbps': video_kbps,
        'fps': fps, 'audio_kbps': audio_kbps,
    })
    tighter_v = max(40, int(video_kbps * 0.75))
    profiles.append({
        'mode': 'cbr', 'max_edge': min(max_edge, 420), 'video_kbps': tighter_v,
        'fps': min(fps, 5), 'audio_kbps': min(audio_kbps, 32),
    })
    return tuple(profiles)


def _transcode_compact_mp4(video_path, output_path, *, max_bytes=MAX_NATIVE_INLINE_BYTES):
    """Downscale an oversized video (landscape or portrait) to MP4+audio under *max_bytes*."""
    ffmpeg = _find_binary('ffmpeg')
    if not ffmpeg:
        return None
    duration = _probe_duration_seconds(video_path)
    profiles = _adaptive_video_profiles(duration, max_bytes=max_bytes)
    if not profiles:
        return None
    out = Path(output_path)
    for prof in profiles:
        max_edge = prof['max_edge']
        cmd = [
            ffmpeg, '-nostdin', '-y', '-i', str(video_path),
            '-vf', f'scale={max_edge}:{max_edge}:force_original_aspect_ratio=decrease,'
                   'scale=trunc(iw/2)*2:trunc(ih/2)*2',
            '-c:v', 'libx264', '-preset', 'ultrafast',
        ]
        if prof['mode'] == 'crf':
            cmd.extend(['-crf', str(prof['crf'])])
        else:
            v_br = f"{prof['video_kbps']}k"
            buf = f"{prof['video_kbps'] * 2}k"
            cmd.extend(['-b:v', v_br, '-maxrate', v_br, '-bufsize', buf])
        cmd.extend([
            '-r', str(prof['fps']),
            '-c:a', 'aac', '-ac', '1', '-b:a', f"{prof['audio_kbps']}k",
            '-movflags', '+faststart',
            str(out),
        ])
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
            if res.returncode == 0 and out.is_file() and 0 < out.stat().st_size <= max_bytes:
                return out
        except Exception:
            return None
    return None


def _looks_like_missing_video_reply(text):
    return bool(_MISSING_VIDEO_REPLY_RE.search(str(text or '')))


async def analyze_video(path, question):
    from tools import vision_tools as vision

    video_path = Path(path)
    model = vision._configured_aux_model(('video', 'vision'), ('AUXILIARY_VIDEO_MODEL', 'AUXILIARY_VISION_MODEL'))
    route = vision._cfg_auxiliary('video', default={}) or vision._cfg_auxiliary('vision', default={}) or {}
    base = str(route.get('base_url') or '').rstrip('/')
    mime = vision._detect_video_mime_type(video_path)

    if route.get('provider') != 'custom':
        try:
            direct = await vision._handle_video_analyze({'video_url': str(video_path), 'question': question})
            parsed = json.loads(direct) if isinstance(direct, str) else direct
            if isinstance(parsed, dict) and parsed.get('success'):
                return direct
        except Exception:
            pass

    if (route.get('provider') == 'custom' and (model or '').startswith('ag/') and mime
            and base in {'http://localhost:20128/v1', 'http://127.0.0.1:20128/v1', 'https://ai.raftfeed.dev/v1'}):
        prompt = ('Jelaskan isi video yang benar-benar terlihat dan terdengar, termasuk gerak, audio/backsound/musik, '
                  'suara/vokal, dan teks bila relevan. Jawab pertanyaan pengguna berdasarkan video.\n\n' + question)
        with tempfile.TemporaryDirectory(prefix='john-video-inline-') as inline_tmp:
            inline_path = video_path
            inline_mime = mime
            can_send_native = True
            try:
                raw_size = video_path.stat().st_size
            except OSError:
                raw_size = 0
            if raw_size > MAX_NATIVE_INLINE_BYTES:
                compact = _transcode_compact_mp4(video_path, Path(inline_tmp) / 'compact.mp4')
                if compact is not None:
                    inline_path = compact
                    inline_mime = 'video/mp4'
                else:
                    can_send_native = False

            if can_send_native:
                async def stage(stage_prompt, _debug, _temporary_paths):
                    from agent.file_safety import raise_if_read_blocked

                    raise_if_read_blocked(str(video_path))
                    data_url = vision._video_to_base64_data_url(inline_path, inline_mime)
                    # 9Router carries this data URL into Gemini inlineData with its video MIME.
                    messages = vision._media_messages(stage_prompt, 'image_url', data_url)
                    options = vision._aux_call_kwargs(messages, model, 180.0, min_timeout=180.0)
                    analysis = await vision._call_vision_llm(options, 'Empty video response, retrying once')
                    if not analysis or _looks_like_missing_video_reply(analysis):
                        raise ValueError('Model video tidak menerima atau gagal menganalisis video.')
                    return analysis, None

                try:
                    native_result = await vision._run_analysis('video', str(video_path), prompt, model, stage)
                    parsed = json.loads(native_result) if isinstance(native_result, str) else native_result
                    if (isinstance(parsed, dict) and parsed.get('success')
                            and not _looks_like_missing_video_reply(parsed.get('analysis'))):
                        return native_result
                except Exception:
                    pass

    vision_model = vision._configured_aux_model(('vision', 'video'), ('AUXILIARY_VISION_MODEL', 'AUXILIARY_VIDEO_MODEL'))
    with tempfile.TemporaryDirectory(prefix='john-video-sb-') as tmp_dir:
        storyboard_path = Path(tmp_dir) / 'storyboard.jpg'
        _build_storyboard_jpeg(video_path, storyboard_path)
        transcript = _extract_video_transcript(video_path, tmp_dir)
        parts = [
            'Gambar berikut adalah storyboard kronologis (kiri ke kanan, atas ke bawah) '
            'berisi cuplikan frame dari video/GIF milik pengguna beserta stempel waktu MM:SS.',
        ]
        if transcript:
            parts.append(f'Transkrip audio video:\n"{transcript}"')
        parts.append(
            'Jelaskan apa yang benar-benar terlihat (dan terdengar jika ada transkrip) secara faktual, '
            f'lalu jawab pertanyaan pengguna:\n\n{question}'
        )
        return await vision.vision_analyze_tool(str(storyboard_path), '\n\n'.join(parts), vision_model)


def _is_transient_vision_error(error_text):
    lowered = str(error_text or '').casefold()
    return any(pattern in lowered for pattern in _TRANSIENT_VISION_PATTERNS)


def _choose_vision_fallback_model(failed_model, main_model):
    candidates = []
    if main_model and main_model != failed_model:
        candidates.append(main_model)
    if 'qd/gmodel' != failed_model:
        candidates.append('qd/gmodel')
    return candidates[0] if candidates else None


def install_vision_resilience():
    """Idempotently wrap vision_analyze_tool to retry once on 502/dead-provider errors."""
    from tools import vision_tools as vision

    original = vision.vision_analyze_tool
    if getattr(original, '_john_vision_resilience', False):
        return

    @wraps(original)
    async def resilient_vision_analyze(image_url, user_prompt, model=None,
                                       task_id=None, region=None):
        result = await original(image_url, user_prompt, model, task_id=task_id, region=region)
        try:
            parsed = json.loads(result) if isinstance(result, str) else result
        except (TypeError, ValueError):
            return result
        if not isinstance(parsed, dict) or parsed.get('success', True) is not False:
            return result
        err = str(parsed.get('error') or '')
        if not _is_transient_vision_error(err):
            return result
        effective_model = model or vision._configured_aux_model(('vision',), ('AUXILIARY_VISION_MODEL',))
        try:
            from agent.auxiliary_client import _read_main_model
            main_model = _read_main_model()
        except Exception:
            main_model = None
        fallback = _choose_vision_fallback_model(effective_model, main_model)
        if not fallback:
            return result
        return await original(image_url, user_prompt, fallback, task_id=task_id, region=region)

    resilient_vision_analyze._john_vision_resilience = True
    vision.vision_analyze_tool = resilient_vision_analyze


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
        except Exception as exc:
            logger.warning('john_attached_video failed (%s)', type(exc).__name__)
            return json.dumps({'success': False, 'error': 'Video turn ini belum berhasil dianalisis; jangan mengarang isinya.'})
    ctx.register_tool(name='john_attached_video', toolset='john', handler=analyze, is_async=True,
        description='Analyze only the video attached to this authenticated WhatsApp turn. No file/URL argument.',
        schema={'name': 'john_attached_video', 'description': 'Analyze the current turn video only.',
                'parameters': {'type': 'object', 'properties': {'question': {'type': 'string', 'maxLength': 2000}},
                               'additionalProperties': False}})
