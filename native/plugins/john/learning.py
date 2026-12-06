"""Auto-learning write-back for Layer 3 (knowledge/).

Spec learning rules:
- communication preferences: auto
- corrections: auto
- world knowledge (topics, URLs): auto
- factual personal data and people info: explicit only (never written here)

Writes are append-only markdown bullets, deduplicated by note text, and cannot
escape the knowledge root.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

from .knowledge import default_knowledge_root
from .locks import exclusive_lock

WIB = timezone(timedelta(hours=7))
DEFAULT_ROOT = default_knowledge_root(__file__)

MAX_WORLD_BULLETS = 50
AUTO_WRITE_CATEGORIES = frozenset({'preferences', 'world', 'learned'})
EXPLICIT_ONLY_CATEGORIES = frozenset({'people', 'facts'})

CORRECTION_MARKERS = ('bukan gitu', 'bukan begitu', 'maksudku', 'maksudnya',
                      'salah,', 'jangan pakai', 'keliru')
PREFERENCE_MARKERS = ('panggil aku', 'panggil gw', 'panggil saya', 'pakai gw/lu',
                      'jangan panggil', 'gaya bahasa', 'singkat aja', 'jangan bertele')
URL_RE = re.compile(r'https?://[^\s<>\)]+', re.IGNORECASE)


def _stem(value):
    text = re.sub(r'[^\w\s-]', '', str(value or '').strip().casefold())
    return re.sub(r'\s+', '_', text) or 'umum'


def _stamp(now=None):
    return (now or datetime.now(WIB)).strftime('%Y-%m-%d %H:%M WIB')


def _strip_url_query_fragment(url):
    parts = urlsplit(str(url or ''))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))


def _write_note(folder, filename, heading, note, *, knowledge_root=None, now=None):
    root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
    directory = (root / folder).resolve()
    path = (directory / filename).resolve()
    if directory != path.parent and directory not in path.parents:
        raise ValueError('knowledge path escapes root')
    note = ' '.join(str(note or '').split())
    if not note:
        raise ValueError('empty learning note')
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(f'.{path.name}.lock')
    with exclusive_lock(lock_path):
        existing = path.read_text(encoding='utf-8') if path.is_file() else f'# {heading}\n'
        lines = existing.splitlines()
        bullets = [ln for ln in lines if ln.startswith('- [')]
        recorded = {ln.split('] ', 1)[-1].strip() for ln in bullets}
        if note not in recorded:
            non_bullets = [ln for ln in lines if not ln.startswith('- [')]
            if not non_bullets:
                non_bullets = [f'# {heading}']
            bullets.append(f'- [{_stamp(now)}] {note}')
            if folder == 'world' and len(bullets) > MAX_WORLD_BULLETS:
                bullets = bullets[-MAX_WORLD_BULLETS:]
            content = '\n'.join([*non_bullets, *bullets]) + '\n'
            tmp = path.with_suffix(path.suffix + '.new')
            tmp.write_text(content, encoding='utf-8')
            tmp.replace(path)
    return path


def record_preference(sender, note, *, knowledge_root=None, now=None):
    """Append a communication-style preference for *sender*."""
    return _write_note('preferences', f'{_stem(sender)}_comm.md',
                       f'Preferensi komunikasi - {_stem(sender)}', note,
                       knowledge_root=knowledge_root, now=now)


def record_correction(sender, pattern, *, knowledge_root=None, now=None):
    """Append a correction pattern so John stops repeating the mistake."""
    return _write_note('learned', f'{_stem(sender)}_corrections.md',
                       f'Koreksi - {_stem(sender)}', pattern,
                       knowledge_root=knowledge_root, now=now)


def record_world(topic, note, *, knowledge_root=None, now=None):
    """Append world knowledge (topics discussed, URLs shared)."""
    return _write_note('world', f'{_stem(topic)}.md',
                       f'World - {topic}', note,
                       knowledge_root=knowledge_root, now=now)


def apply_hook(event, reply_text='', *, knowledge_root=None, enabled=False, now=None,
               sender=None, allow_preferences=True, allow_commitments=False,
               allow_corrections=True, allow_world=True):
    """Deterministically learn from one turn. Returns paths written."""
    if not enabled:
        return []
    text = str(getattr(event, 'text', '') or '')
    if not text:
        return []
    lowered = text.casefold()
    source = getattr(event, 'source', None)
    sender = sender or getattr(source, 'user_id', '') or getattr(source, 'user_name', '') or 'umum'
    written = []
    try:
        if allow_corrections and any(marker in lowered for marker in CORRECTION_MARKERS):
            written.append(record_correction(sender, text, knowledge_root=knowledge_root, now=now))
        if allow_preferences and any(marker in lowered for marker in PREFERENCE_MARKERS):
            written.append(record_preference(sender, text, knowledge_root=knowledge_root, now=now))
        if allow_commitments:
            from .evolution import COMMITMENT_MARKERS, record_commitment
            if any(marker in lowered for marker in COMMITMENT_MARKERS):
                root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
                commit_now = int(now.timestamp() * 1000) if hasattr(now, 'timestamp') else now
                written.append(record_commitment(root, text, now=commit_now))
        if allow_world:
            for url in URL_RE.findall(text):
                clean_url = _strip_url_query_fragment(url)
                host = clean_url.split('//', 1)[-1].split('/', 1)[0] or 'tautan'
                written.append(record_world(host, clean_url, knowledge_root=knowledge_root, now=now))
    except (OSError, ValueError):
        return written
    return written
