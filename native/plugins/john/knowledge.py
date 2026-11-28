"""Knowledge base loader with keyword search for LLM context injection.

Layers 1-2 (personality, secretary rules) are frozen prompt content. This
module supplies Layer 3: who the sender is, what John remembers, and what tools
exist. Loading is selective — never the whole tree.
"""

from pathlib import Path
import re

DEFAULT_ROOT = Path(__file__).resolve().parents[3] / 'knowledge'
MAX_CONTEXT_CHARS = 12000  # ~4000 tokens budget for knowledge
MAX_FILE_CHARS = 3000


def _safe_stem(value):
    """Normalize a sender name or key into a safe filename stem."""
    text = re.sub(r'[^\w\s-]', '', str(value or '').strip().casefold())
    return re.sub(r'\s+', '_', text)


def _read_safe(path, max_chars=MAX_FILE_CHARS):
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return ''
    return text[:max_chars] if len(text) > max_chars else text


def _keyword_match(filename, hints):
    name = filename.casefold().removesuffix('.md').replace('_', ' ')
    return any(str(hint).casefold() in name for hint in hints if hint)


def load_context(sender_name, topic_hints=None, *, knowledge_root=None):
    """Return a markdown context string of relevant knowledge files.

    Always loaded: ``people/{sender}.md``, ``preferences/{sender}_comm.md`` and
    ``tools/inventory.md``. Loaded on demand: ``facts/``, ``world/`` and
    ``learned/`` entries whose filename matches a topic hint.
    """
    root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
    if not root.is_dir():
        return ''

    parts = []
    total = 0

    def _add(label, content):
        nonlocal total
        if content and total + len(content) < MAX_CONTEXT_CHARS:
            parts.append(f'[{label}]\n{content}')
            total += len(content)

    sender_key = _safe_stem(sender_name)
    if sender_key:
        _add('PENGIRIM', _read_safe(root / 'people' / f'{sender_key}.md'))
        _add('PREFERENSI', _read_safe(root / 'preferences' / f'{sender_key}_comm.md'))

    _add('TOOL INVENTORY', _read_safe(root / 'tools' / 'inventory.md'))

    hints = [str(hint) for hint in (topic_hints or []) if hint]
    if hints:
        for folder, label in (('facts', 'FAKTA'), ('world', 'WORLD'), ('learned', 'PELAJARAN')):
            directory = root / folder
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if path.suffix == '.md' and _keyword_match(path.name, hints):
                    _add(f'{label}: {path.stem}', _read_safe(path))

    return '\n\n'.join(parts)


STOP_WORDS = frozenset({
    'yang', 'dan', 'itu', 'ini', 'ada', 'aku', 'kamu', 'gw', 'lu', 'gue', 'elo',
    'saya', 'kita', 'untuk', 'dengan', 'dari', 'ke', 'di', 'pada', 'juga', 'aja',
    'saja', 'sih', 'dong', 'deh', 'ya', 'yah', 'kan', 'lagi', 'mau', 'bisa',
    'tolong', 'coba', 'nanti', 'besok', 'hari', 'jam', 'the', 'and', 'for',
})


def extract_topic_hints(text, limit=5):
    """Pick a few meaningful words from a message for filename matching."""
    words = re.findall(r'[A-Za-z0-9_]{3,}', str(text or '').casefold())
    seen = []
    for word in words:
        if word in STOP_WORDS or word in seen:
            continue
        seen.append(word)
        if len(seen) >= limit:
            break
    return seen
