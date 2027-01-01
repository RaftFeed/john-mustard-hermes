"""Knowledge base loader with keyword search for LLM context injection.

Layers 1-2 (personality, secretary rules) are frozen prompt content. This
module supplies Layer 3: who the sender is, what John remembers, and what tools
exist. Loading is selective — never the whole tree.
"""

from pathlib import Path
import json
import re

def default_knowledge_root(module_file=__file__):
    """Use persistent native root/knowledge on release checkouts; repo/knowledge otherwise."""
    resolved = Path(module_file).resolve()
    if len(resolved.parents) > 5 and resolved.parents[4].name == 'releases':
        return resolved.parents[5] / 'knowledge'
    return resolved.parents[3] / 'knowledge'


DEFAULT_ROOT = default_knowledge_root()
MAX_CONTEXT_CHARS = 12000  # ~4000 tokens budget for knowledge
MAX_FILE_CHARS = 3000
MAX_EPISODE_CHARS = 1200
MAX_PERSONAL_CHAT_CHARS = 1600
RECENT_EPISODES_LIMIT = 2
ARCHIVE_DAYS_LIMIT = 14
MAX_CORRECTION_CHARS = 600


def _safe_stem(value):
    """Normalize a sender name or key into a safe filename stem."""
    text = re.sub(r'[^\w\s-]', '', str(value or '').strip().casefold())
    return re.sub(r'\s+', '_', text)


def safe_chat_key(chat_id):
    """Deterministically sanitize a chat_id into a safe single directory component."""
    cleaned = re.sub(r'[^a-zA-Z0-9_-]+', '_', str(chat_id or '').strip()).strip('_')
    return cleaned[:80]


def _markdown_parts(text):
    """Honor flat temporal status even when the optional search index is unavailable."""
    block = re.match(r'\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)', text, re.DOTALL)
    if not block:
        return True, text
    statuses = re.findall(r'^[ \t]*status\s*:\s*(.*?)\s*$', block[1], re.MULTILINE | re.IGNORECASE)
    if statuses:
        raw = statuses[-1].strip()
        value = raw.split('#', 1)[0].strip().strip('\'"')
        if raw.startswith('"'):
            try:
                decoded, _ = json.JSONDecoder().raw_decode(raw)
                value = decoded if isinstance(decoded, str) else value
            except ValueError:
                pass
        value = value.casefold()
        if value in {'superseded', 'archived'}:
            return False, text[block.end():]
    return True, text[block.end():]


def _is_active_markdown(content):
    return _markdown_parts(content)[0]


def _read_safe(path, max_chars=MAX_FILE_CHARS, *, hints=None):
    try:
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            return ''
        active, text = _markdown_parts(path.read_text(encoding='utf-8'))
        if not active:
            return ''
    except (OSError, UnicodeError):
        return ''
    return _topic_excerpt(text, hints, max_chars) if hints else text[:max_chars]


def _word_boundary_pattern(token):
    suffix = re.fullmatch(r'([a-z0-9_]{3,})-?(?:nya|ku|mu)', token)
    if suffix:
        token = suffix[1]
    escaped = re.escape(token)
    if re.match(r'\w', token) and re.search(r'\w\Z', token):
        return re.compile(rf'\b{escaped}(?:-?(?:nya|ku|mu))?\b')
    return re.compile(rf'(?<!\w){escaped}(?!\w)')


def _keyword_match(filename, hints, content=''):
    raw_name = filename.casefold().removesuffix('.md')
    spaced_name = re.sub(r'[_-]+', ' ', raw_name)
    body = content.casefold() if content else ''
    body_spaced = body.replace('_', ' ') if body else ''
    for hint in hints:
        token = str(hint or '').strip().casefold()
        if not token:
            continue
        pattern = _word_boundary_pattern(token)
        if pattern.search(raw_name) or pattern.search(spaced_name):
            return True
        if body and (pattern.search(body) or pattern.search(body_spaced)):
            return True
        normalized = re.sub(r'[_-]+', ' ', token)
        if normalized != token:
            norm_pat = _word_boundary_pattern(normalized)
            if norm_pat.search(spaced_name) or (body_spaced and norm_pat.search(body_spaced)):
                return True
    return False


def _daily_candidates(directory, hints, ranked_paths=None):
    """Rank topic hits across retained days; ordinary continuity stays latest-two."""
    paths = sorted(
        [p for p in directory.glob('*.md') if re.fullmatch(r'\d{4}-\d{2}-\d{2}', p.stem)],
        key=lambda p: p.stem, reverse=True,
    )[:ARCHIVE_DAYS_LIMIT]
    rank = {path: index for index, path in enumerate(ranked_paths or ())}
    candidates = []
    recent = 0
    for path in paths:
        content = _read_safe(path, hints=hints)
        if content:
            matched = bool(hints and (path in rank if ranked_paths is not None else
                           _keyword_match(f'{directory.name}_{path.name}', hints, content)))
            if matched or recent < RECENT_EPISODES_LIMIT:
                candidates.append((matched, path, content))
            recent += 1
    candidates.sort(key=lambda item: (not item[0], rank.get(item[1], len(rank))))
    return candidates


def _topic_excerpt(content, hints, limit):
    """Keep a late keyword hit visible inside the existing summary budget."""
    if len(content) <= limit or not hints or _keyword_match('', hints, content[:limit]):
        return content[:limit]
    body = content.casefold().replace('_', ' ')
    positions = []
    for hint in hints:
        match = _word_boundary_pattern(str(hint).casefold().replace('_', ' ')).search(body)
        if match:
            positions.append(match.start())
    start = max(0, min(positions) - min(200, limit // 4)) if positions else 0
    return content[start:start + limit]


def load_context(sender_name, topic_hints=None, *, knowledge_root=None,
                 include_people=True, include_preferences=True,
                 include_facts=True, include_inventory=True, include_world=True,
                 include_episodes=False, include_evolution=False,
                 chat_id=None, include_chat_summaries=False,
                 include_personal_chats=False, include_emails=False, extra_sender_keys=None):
    """Return a markdown context string of relevant knowledge files.

    Always loaded when enabled: ``people/{sender}.md``,
    ``preferences/{sender}_comm.md``, and ``tools/inventory.md``.
    Owner-DM continuity: capped sender corrections and latest 2 ``episodes/*.md`` when ``include_episodes=True``,
    and compact pending proposals/drafts/commitments summary when ``include_evolution=True``.
    Per-chat continuity: latest 2 ``chats/{safe_chat_key}/*.md`` when ``include_chat_summaries=True``.
    Topic hints search up to 14 retained daily summaries, prioritizing matches.
    Only owner episode context may search other chats. ``people/``, ``facts/``,
    ``world/``, and ``learned/`` are searched only when their flags permit it.
    """
    root = (Path(knowledge_root) if knowledge_root else DEFAULT_ROOT).resolve()
    if not root.is_dir():
        return ''

    parts = []
    seen = set()
    total = 0

    def _add(label, content, path=None):
        nonlocal total
        if path is not None:
            resolved = str(path)
            if resolved in seen:
                return
            seen.add(resolved)
        rendered = f'[{label}]\n{content}'
        added = len(rendered) + (2 if parts else 0)
        if content and total + added <= MAX_CONTEXT_CHARS:
            parts.append(rendered)
            total += added

    keys = []
    for raw in [sender_name, *(extra_sender_keys or [])]:
        stem = _safe_stem(raw)
        if stem and stem not in keys:
            keys.append(stem)

    hints = [str(hint) for hint in (topic_hints or []) if hint]
    index_search = None
    index_attempted = False

    def _ranked(folders, *, chat_key=None):
        nonlocal index_search, index_attempted
        if not hints:
            return None
        if not index_attempted:
            index_attempted = True
            try:
                from .memory_index import ensure_index_fresh, _search_index_fresh
                ensure_index_fresh(root)
                index_search = _search_index_fresh
            except Exception:
                pass  # Files remain authoritative when the disposable index is unavailable.
        if index_search is None:
            return None
        try:
            hits = index_search(root, ' '.join(hints), folders=folders, chat_key=chat_key, limit=20)
            paths = []
            for hit in hits:
                parts = str(hit.get('path') or '').replace('\\', '/').split('/')
                if (len(parts) < 2 or parts[0] not in folders
                        or any(not part or part.startswith('.') for part in parts)
                        or (chat_key is not None and (len(parts) != 3 or parts[1] != chat_key))):
                    continue
                path = root.joinpath(*parts)
                if path.suffix != '.md' or not path.resolve().is_relative_to(root):
                    continue
                if path not in paths:
                    paths.append(path)
            return paths
        except Exception:
            return None
    if include_episodes:
        correction_budget = MAX_CORRECTION_CHARS
        for sender_key in keys:
            path = root / 'learned' / f'{sender_key}_corrections.md'
            content = _read_safe(path, max_chars=correction_budget) if correction_budget > 0 else ''
            _add('KOREKSI', content, path)
            correction_budget -= len(content)

    for sender_key in keys:
        if include_people:
            people_path = root / 'people' / f'{sender_key}.md'
            _add('PENGIRIM', _read_safe(people_path), people_path)
        if include_preferences:
            pref_path = root / 'preferences' / f'{sender_key}_comm.md'
            _add('PREFERENSI', _read_safe(pref_path), pref_path)

    if include_inventory:
        inv_path = root / 'tools' / 'inventory.md'
        _add('TOOL INVENTORY', _read_safe(inv_path), inv_path)

    if include_episodes:
        ep_dir = root / 'episodes'
        if ep_dir.is_dir():
            ep_budget = 0
            for _, ep_path, content in _daily_candidates(ep_dir, hints, _ranked(('episodes',)))[:RECENT_EPISODES_LIMIT]:
                remaining = MAX_EPISODE_CHARS - ep_budget
                if remaining <= 0:
                    break
                content = _topic_excerpt(content, hints, remaining)
                if content:
                    _add(f'EPISODE: {ep_path.stem}', content, ep_path)
                    ep_budget += len(content)
            weekly_files = sorted(
                [p for p in ep_dir.glob('weekly-*.md') if re.fullmatch(r'weekly-\d{4}-W\d{2}', p.stem)],
                key=lambda p: p.stem,
                reverse=True,
            )[:1]
            for wk_path in weekly_files:
                content = _read_safe(wk_path, max_chars=800)
                if content:
                    _add(f'REVIEW MINGGUAN: {wk_path.stem}', content, wk_path)

    if include_chat_summaries and chat_id:
        chat_key = safe_chat_key(chat_id)
        if chat_key:
            chat_dir = root / 'chats' / chat_key
            if chat_dir.is_dir():
                chat_budget = 0
                for _, chat_path, content in _daily_candidates(chat_dir, hints,
                        _ranked(('chats',), chat_key=chat_key))[:RECENT_EPISODES_LIMIT]:
                    remaining = MAX_EPISODE_CHARS - chat_budget
                    if remaining <= 0:
                        break
                    content = _topic_excerpt(content, hints, remaining)
                    if content:
                        _add(f'RINGKASAN CHAT: {chat_path.stem}', content, chat_path)
                        chat_budget += len(content)

    if include_episodes and hints:
        candidates = []
        ranked_chats = _ranked(('chats',))
        chat_ranks = {path: index for index, path in enumerate(ranked_chats or ())}
        for chat_dir in sorted((root / 'chats').glob('*')):
            if chat_dir.is_dir():
                candidates.extend((path, content) for matched, path, content in _daily_candidates(chat_dir, hints, ranked_chats)
                                  if matched)
        if ranked_chats is None:
            candidates.sort(key=lambda item: item[0].stem, reverse=True)
        else:
            candidates.sort(key=lambda item: chat_ranks[item[0]])
        archive_budget = MAX_EPISODE_CHARS
        for path, content in candidates:
            if archive_budget <= 0:
                break
            excerpt = _topic_excerpt(content, hints, archive_budget)
            _add(f'ARSIP CHAT: {path.parent.name}/{path.stem} (ringkasan)', excerpt, path)
            archive_budget -= len(excerpt)

    if include_personal_chats:
        p_dir = root / 'personal_chats'
        if p_dir.is_dir():
            candidates = []
            ranked_personal = _ranked(('personal_chats',))
            personal_ranks = {path: index for index, path in enumerate(ranked_personal or ())}
            for chat_subdir in sorted(p_dir.iterdir()):
                if not chat_subdir.is_dir():
                    continue
                for matched, p_path, content in _daily_candidates(chat_subdir, hints, ranked_personal):
                    candidates.append((matched, p_path.stem, chat_subdir.name, p_path, content))
            candidates.sort(key=lambda item: (not item[0], personal_ranks.get(item[3], len(personal_ranks)),
                                               -int(item[1].replace('-', ''))))
            p_budget = 0
            for _, stem, chat_key, p_path, content in candidates:
                remaining = MAX_PERSONAL_CHAT_CHARS - p_budget
                if remaining <= 0:
                    break
                excerpt = _topic_excerpt(content, hints, remaining)
                _add(f'KONTEKS WA PRIBADI: {chat_key}/{stem} (ringkasan)', excerpt, p_path)
                p_budget += len(excerpt)

    if include_emails:
        e_dir = root / 'emails'
        if e_dir.is_dir():
            candidates = []
            for acc_subdir in sorted(e_dir.iterdir()):
                if not acc_subdir.is_dir():
                    continue
                for matched, e_path, content in _daily_candidates(acc_subdir, hints, None):
                    candidates.append((matched, e_path.stem, acc_subdir.name, e_path, content))
            candidates.sort(key=lambda item: (not item[0], -int(item[1].replace('-', ''))))
            e_budget = 0
            for _, stem, acc_key, e_path, content in candidates:
                remaining = MAX_PERSONAL_CHAT_CHARS - e_budget
                if remaining <= 0:
                    break
                excerpt = _topic_excerpt(content, hints, remaining)
                _add(f'RINGKASAN EMAIL: {acc_key}/{stem}', excerpt, e_path)
                e_budget += len(excerpt)

    if include_evolution:
        try:
            from .evolution import evolution_context_summary
            summary = evolution_context_summary(root)
            _add('EVOLUSI & KOMITMEN', summary)
        except Exception:
            pass

    if hints:
        folders = []
        if include_people:
            folders.append(('people', 'ORANG'))
        if include_facts:
            folders.append(('facts', 'FAKTA'))
        if include_world:
            folders.extend((('world', 'WORLD'), ('learned', 'PELAJARAN')))
        labels = dict(folders)
        ranked_notes = _ranked(tuple(labels)) if labels else []
        if ranked_notes is None:
            ranked_notes = []
            for folder, _ in folders:
                directory = root / folder
                if directory.is_dir():
                    for path in sorted(directory.glob('*.md')):
                        content = _read_safe(path, hints=hints)
                        if content and _keyword_match(path.name, hints, content):
                            ranked_notes.append(path)
        for path in ranked_notes:
            content = _read_safe(path, hints=hints)
            if content:
                _add(f'{labels[path.relative_to(root).parts[0]]}: {path.stem}', content, path)

    return '\n\n'.join(parts)


STOP_WORDS = frozenset({
    'yang', 'dan', 'itu', 'ini', 'ada', 'aku', 'kamu', 'gw', 'lu', 'gue', 'elo',
    'saya', 'kita', 'untuk', 'dengan', 'dari', 'ke', 'di', 'pada', 'juga', 'aja',
    'saja', 'sih', 'dong', 'deh', 'ya', 'yah', 'kan', 'lagi', 'mau', 'bisa',
    'tolong', 'coba', 'nanti', 'besok', 'hari', 'jam', 'the', 'and', 'for',
    'apa', 'kalo', 'kalau', 'udah', 'sudah', 'buat', 'sama', 'atau', 'tapi',
    'sana', 'sini', 'tau', 'tahu', 'gas', 'yuk', 'iya', 'oke', 'sip', 'nya',
    'gak', 'engga', 'ngga', 'tidak', 'bukan', 'belum', 'baru', 'cuma', 'cuman',
    'banget', 'bgt', 'nih', 'tuh', 'kok',
})


def extract_topic_hints(text, limit=10):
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
