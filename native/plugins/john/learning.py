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
    return urlunsplit((parts.scheme, parts.netloc.rsplit('@', 1)[-1], parts.path, '', ''))


def _safe_excerpt(text, limit=160):
    text = URL_RE.sub(lambda match: _strip_url_query_fragment(match.group()), str(text or ''))
    text = re.sub(r'(?i)\b(?:password|passwd|secret|token|api[_ -]?key|authorization|credential)'
                  r'\s*[:=]\s*\S+|\bbearer\s+\S+', '[redacted]', text)
    return ' '.join(text.replace('\u2014', '-').replace('\u2013', '-').split())[:limit]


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
               allow_corrections=True, allow_world=True, defer_stateful=False):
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
        if not defer_stateful and allow_corrections and any(marker in lowered for marker in CORRECTION_MARKERS):
            written.append(record_correction(sender, text, knowledge_root=knowledge_root, now=now))
        if not defer_stateful and allow_preferences and any(marker in lowered for marker in PREFERENCE_MARKERS):
            written.append(record_preference(sender, text, knowledge_root=knowledge_root, now=now))
        if not defer_stateful and allow_commitments:
            from .evolution import is_commitment_candidate, record_commitment
            if is_commitment_candidate(text):
                root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
                commit_now = int(now.timestamp() * 1000) if hasattr(now, 'timestamp') else now
                written.append(record_commitment(root, text, now=commit_now))
        if allow_world:
            for url in URL_RE.findall(text):
                clean_url = _strip_url_query_fragment(url)
                host = clean_url.split('//', 1)[-1].split('/', 1)[0] or 'tautan'
                context = _safe_excerpt(URL_RE.sub('', text))
                note = f'{clean_url} | {context}' if context else clean_url
                written.append(record_world(host, note, knowledge_root=knowledge_root, now=now))
    except (OSError, ValueError):
        return written
    return written


def _substantive_request(text, markers):
    lowered = text.casefold()
    # Questions about a preference do not authorize a new durable preference.
    if '?' in lowered or re.search(r'\b(?:apa(?:kah)?|kenapa|mengapa|gimana|bagaimana|siapa|'
                                    r'kapan|dimana|di mana|berapa)\b', lowered):
        return False
    if not any(marker in lowered for marker in markers):
        return False
    if markers == PREFERENCE_MARKERS and any(marker in lowered for marker in
                                             ('pakai gw/lu', 'singkat aja', 'jangan bertele')):
        return True
    for marker in sorted(markers, key=len, reverse=True):
        lowered = lowered.replace(marker, ' ')
    fillers = {'ya', 'dong', 'aja', 'deh', 'itu', 'ini', 'gitu', 'begitu', 'sih', 'loh', 'lah'}
    return any(word not in fillers for word in re.findall(r'\w+', lowered))


def apply_nightly_learning(turns, extracted, *, sender='rafid', knowledge_root=None, now=None):
    """Apply bounded, user-evidenced learning from a verified owner-DM transcript."""
    if not isinstance(extracted, dict) or not isinstance(turns, list):
        return []
    written = []
    for field, markers, writer in (
            ('new_corrections', CORRECTION_MARKERS, record_correction),
            ('new_preferences', PREFERENCE_MARKERS, record_preference),
            ('new_commitments', None, None)):
        items = extracted.get(field)
        if not isinstance(items, list):
            continue
        for item in items[:10]:
            if not isinstance(item, dict):
                continue
            index, note = item.get('source_turn'), item.get('note')
            if type(index) is not int or not 0 <= index < len(turns) or not isinstance(note, str):
                continue
            source = turns[index]
            if not isinstance(source, dict) or source.get('role') != 'user':
                continue
            text = str(source.get('text') or '').strip()
            if not text:
                continue
            if field == 'new_commitments':
                from .evolution import is_commitment_candidate, record_commitment
                if not is_commitment_candidate(text):
                    continue
                root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
                stamp = int(now.timestamp() * 1000) if hasattr(now, 'timestamp') else now
                written.append(record_commitment(root, text, now=stamp))
            elif _substantive_request(text, markers):
                clean = _safe_excerpt(note, 400)
                if clean:
                    written.append(writer(sender, clean, knowledge_root=knowledge_root, now=now))
    return written
