"""Disposable FTS5 recall derived from the human-owned Markdown knowledge tree."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import tempfile
from posixpath import normpath

from . import frozen
from .knowledge import STOP_WORDS, _safe_stem, default_knowledge_root, safe_chat_key
from .locks import exclusive_lock

INDEX_FILENAME = '.memory_index.sqlite'
LOCK_FILENAME = '.memory_index.lock'
INDEXABLE_FOLDERS = frozenset({
    'people', 'facts', 'world', 'learned', 'episodes', 'chats', 'personal_chats', 'tools', 'group_notes', 'vault',
    'reels', 'omaigoto',
})
# Read-only copies of the owner's Git repositories (john-reference-sync). Searched only by name:
# they would crowd personal memory in unscoped results, the capped graph and the lint report.
REFERENCE_FOLDERS = frozenset({'reels', 'omaigoto'})
VALID_STATUSES = frozenset({'active', 'superseded', 'archived'})
EDITABLE_FOLDERS = frozenset({'people', 'facts', 'world', 'learned', 'preferences', 'episodes'})
MAX_NOTE_BYTES = 50000
WIB = timezone(timedelta(hours=7))
_SUFFIX = re.compile(r'^([a-z0-9_]{3,})-?(?:nya|ku|mu)$')
_KEY = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')
_SCHEMA = '''
CREATE TABLE IF NOT EXISTS docs (
    path TEXT PRIMARY KEY, folder TEXT NOT NULL, chat_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', updated_at TEXT NOT NULL DEFAULT '',
    superseded_by TEXT NOT NULL DEFAULT '', mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,
    preview TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    path UNINDEXED, folder UNINDEXED, title, body, stems,
    tokenize='unicode61 remove_diacritics 2'
);
'''


def _uncomment(value):
    quote = ''
    escaped = False
    for index, char in enumerate(value):
        if escaped:
            escaped = False
        elif char == '\\' and quote == '"':
            escaped = True
        elif char in {'"', "'"}:
            if not quote:
                quote = char
            elif char == quote:
                quote = ''
        elif char == '#' and not quote and (index == 0 or value[index - 1].isspace()):
            return value[:index].rstrip()
    return value.strip()


def parse_frontmatter(text):
    """Parse only flat leading metadata; never execute YAML tags or constructors."""
    text = str(text or '')
    lines = text.splitlines(keepends=True)
    meta, body = {}, text
    if lines and lines[0].rstrip('\r\n') == '---':
        end = next((i for i in range(1, len(lines)) if lines[i].rstrip('\r\n') == '---'), None)
        if end is not None:
            for line in lines[1:end]:
                if ':' not in line or line.lstrip().startswith('#'):
                    continue
                key, value = line.split(':', 1)
                key, value = key.strip(), _uncomment(value.strip())
                if not _KEY.fullmatch(key):
                    continue
                if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                    if value[0] == '"':
                        try:
                            decoded = json.loads(value)
                            value = decoded if isinstance(decoded, str) else value[1:-1]
                        except ValueError:
                            value = value[1:-1]
                    else:
                        value = value[1:-1].replace("''", "'")
                meta[key] = value
            body = ''.join(lines[end + 1:])
    status = str(meta.get('status', 'active')).strip().casefold()
    meta['status'] = status if status in VALID_STATUSES else 'active'
    if not meta.get('title'):
        heading = re.search(r'^#\s+(.+)$', body, re.MULTILINE)
        if heading:
            meta['title'] = heading[1].strip()
    return meta, body


def render_frontmatter(meta, body):
    """Quote every flat scalar so data cannot inject another metadata key."""
    fields = dict(meta)
    fields.setdefault('status', 'active')
    lines = ['---']
    for key, value in fields.items():
        if _KEY.fullmatch(str(key)):
            lines.append(f'{key}: {json.dumps(str(value or ""), ensure_ascii=False)}')
    return '\n'.join([*lines, '---', '']) + str(body)


def normalize_stem_tokens(text):
    tokens = []
    seen = set()
    for token in re.findall(r'[A-Za-z0-9_]{2,}', str(text or '').casefold()):
        stem = _SUFFIX.fullmatch(token)
        for value in (token, stem[1]) if stem else (token,):
            if value not in seen:
                seen.add(value)
                tokens.append(value)
                if len(tokens) >= 500:
                    return ' '.join(tokens)
    return ' '.join(tokens)


def _build_fts_query(query):
    clauses = []
    for token in dict.fromkeys(re.findall(r'[A-Za-z0-9_]+', str(query or '').casefold())):
        stem = _SUFFIX.fullmatch(token)
        clauses.append(f'("{token}" OR "{stem[1]}")' if stem else f'"{token}"')
        if len(clauses) >= 30:
            break
    return ' OR '.join(clauses)


def _safe_rel_path(knowledge_root, rel_path):
    root = Path(knowledge_root).resolve()
    raw = str(rel_path or '').replace('\\', '/')
    parts = PurePosixPath(raw).parts
    if (not raw or not parts or raw.startswith('/') or re.match(r'^[A-Za-z]:', raw)
            or any(ord(char) < 32 for char in raw)
            or any(part.startswith('.') or ':' in part for part in raw.split('/'))
            or PurePosixPath(raw).suffix.casefold() != '.md'):
        raise ValueError('Path memori harus berupa Markdown relatif yang aman.')
    target = root.joinpath(*parts)
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise PermissionError('Symlink tidak diizinkan untuk memori.')
    resolved = target.resolve()
    if not resolved.is_relative_to(root):
        raise PermissionError('Path memori keluar dari knowledge.')
    return root, resolved, PurePosixPath(*parts).as_posix()


def _private_file(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink > 1)):
        raise PermissionError('Berkas indeks harus berupa berkas privat biasa.')


def _cache_paths(root):
    return tuple(root / (INDEX_FILENAME + suffix) for suffix in ('', '-wal', '-shm'))


def _walk_markdown(root, folders=INDEXABLE_FOLDERS):
    # DirEntry caches stat metadata; validate ancestors once per directory, not per note.
    for folder in sorted(folders):
        directory = root / folder
        try:
            metadata = directory.lstat()
        except OSError:
            continue
        if (not stat.S_ISDIR(metadata.st_mode) or directory.is_symlink()
                or getattr(metadata, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)):
            continue
        pending = [(directory, (folder,))]
        while pending:
            base, parts = pending.pop()
            try:
                if not base.resolve().is_relative_to(root):
                    continue
                with os.scandir(base) as entries:
                    children = sorted(entries, key=lambda item: item.name)
                for entry in children:
                    name = entry.name
                    if name.startswith('.') or ':' in name or any(ord(c) < 32 for c in name) or entry.is_symlink():
                        continue
                    try:
                        metadata = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if getattr(metadata, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
                        continue
                    if stat.S_ISDIR(metadata.st_mode):
                        pending.append((Path(entry.path), (*parts, name)))
                    elif stat.S_ISREG(metadata.st_mode) and name.casefold().endswith('.md'):
                        yield '/'.join((*parts, name)), Path(entry.path), metadata
            except OSError:
                continue


def _metadata(path, text):
    meta, body = parse_frontmatter(text)
    meta['title'] = meta.get('title') or path.stem
    return meta, body


def _sync(conn, root, force):
    existing = {row['path']: (row['mtime_ns'], row['size']) for row in conn.execute('SELECT path,mtime_ns,size FROM docs')}
    present = set()
    indexed = updated = 0
    with conn:
        for rel, path, stamp in _walk_markdown(root):
            try:
                present.add(rel)
                if not force and existing.get(rel) == (stamp.st_mtime_ns, stamp.st_size):
                    continue
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError):
                # An unreadable changed source must not keep a stale searchable copy.
                present.discard(rel)
                continue
            meta, body = _metadata(path, text)
            parts = PurePosixPath(rel).parts
            chat_key = parts[1] if parts[0] in {'chats', 'personal_chats'} and len(parts) == 3 else ''
            conn.execute('DELETE FROM docs_fts WHERE path=?', (rel,))
            conn.execute('''INSERT OR REPLACE INTO docs
                (path,folder,chat_key,title,status,updated_at,superseded_by,mtime_ns,size,preview)
                VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (rel, parts[0], chat_key, meta['title'], meta['status'], meta.get('updated_at', ''),
                 meta.get('superseded_by', ''), stamp.st_mtime_ns, stamp.st_size, body[:180]))
            conn.execute('INSERT INTO docs_fts(path,folder,title,body,stems) VALUES (?,?,?,?,?)',
                         (rel, parts[0], meta['title'], body,
                          normalize_stem_tokens(path.stem + ' ' + meta['title'] + ' ' + body)))
            if rel in existing:
                updated += 1
            else:
                indexed += 1
        removed = existing.keys() - present
        conn.executemany('DELETE FROM docs WHERE path=?', [(rel,) for rel in removed])
        conn.executemany('DELETE FROM docs_fts WHERE path=?', [(rel,) for rel in removed])
    return {'indexed': indexed, 'updated': updated, 'removed': len(removed), 'total': len(present)}


def _recoverable(exc):
    code = getattr(exc, 'sqlite_errorcode', None)
    if code is not None and code & 255 in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return True
    return str(exc) in {'no such table: docs', 'no such table: docs_fts', 'Incomplete memory index schema'}


def _validate_schema(conn):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {'docs', 'docs_fts'}
    if not tables:
        return
    expected = {
        'docs': {'path', 'folder', 'chat_key', 'title', 'status', 'updated_at', 'superseded_by', 'mtime_ns', 'size', 'preview'},
        'docs_fts': {'path', 'folder', 'title', 'body', 'stems'},
    }
    if not required <= tables or any(
            {row[1] for row in conn.execute(f'PRAGMA table_info({table})')} != names
            for table, names in expected.items()):
        raise sqlite3.DatabaseError('Incomplete memory index schema')


def _index_operation(knowledge_root, *, refresh, force=False, query_fn=None):
    root = Path(knowledge_root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = root / LOCK_FILENAME
    _private_file(lock)
    # The dashboard asks for the graph and a note at the same moment; both rebuild from here.
    with exclusive_lock(lock, wait=5):
        for attempt in range(2):
            for path in _cache_paths(root):
                _private_file(path)
            index = root / INDEX_FILENAME
            if not index.exists():
                descriptor = os.open(index, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(descriptor)
            for path in _cache_paths(root):
                if path.exists():
                    path.chmod(0o600)
            try:
                with closing(sqlite3.connect(index, timeout=5)) as conn:
                    conn.row_factory = sqlite3.Row
                    conn.execute('PRAGMA busy_timeout=5000')
                    conn.execute('PRAGMA journal_mode=WAL')
                    _validate_schema(conn)
                    if refresh:
                        conn.executescript(_SCHEMA)
                        stats = _sync(conn, root, force)
                    else:
                        stats = None
                    for path in _cache_paths(root):
                        if path.exists():
                            path.chmod(0o600)
                    return query_fn(conn) if query_fn else stats
            except sqlite3.DatabaseError as exc:
                if attempt or not _recoverable(exc):
                    raise
                # Only this module's three disposable cache files may be removed.
                for path in _cache_paths(root):
                    _private_file(path)
                    path.unlink(missing_ok=True)
                refresh, force = True, True


def ensure_index_fresh(knowledge_root, *, force=False):
    return _index_operation(knowledge_root, refresh=True, force=force)


def _source_marker(path):
    return {'source_kind': 'summary'} if path.startswith(('chats/', 'personal_chats/')) else {}


def _search(knowledge_root, query, *, folders=None, chat_key=None, limit=8,
            include_superseded=False, refresh=True):
    if folders is not None:
        if isinstance(folders, str) or not all(isinstance(f, str) and f in INDEXABLE_FOLDERS for f in folders):
            raise ValueError('Folder memori tidak valid.')
        folders = tuple(dict.fromkeys(folders))
        if not folders:
            return []
    if type(limit) is not int:
        raise ValueError('Limit memori harus bilangan bulat.')
    limit = max(1, min(20, limit))
    expression = _build_fts_query(query)
    if not expression:
        return []
    clauses = ['docs_fts MATCH ?']
    params = [expression]
    if not include_superseded:
        clauses.append("d.status='active'")
    if folders is not None:
        clauses.append(f'd.folder IN ({",".join("?" for _ in folders)})')
        params.extend(folders)
    else:
        clauses.append(f'd.folder NOT IN ({",".join("?" for _ in REFERENCE_FOLDERS)})')
        params.extend(sorted(REFERENCE_FOLDERS))
    if chat_key is not None:
        if not isinstance(chat_key, str):
            raise ValueError('Scope chat memori tidak valid.')
        clauses.append('d.chat_key=?')
        params.append(chat_key)
    params.append(limit)

    def query_index(conn):
        rows = conn.execute('''SELECT d.path,d.folder,d.title,d.status,d.updated_at,d.preview,
            bm25(docs_fts,0.0,0.0,2.0,1.0,0.8) AS score,
            snippet(docs_fts,3,'[',']','...',24) AS snippet
            FROM docs_fts JOIN docs d ON d.path=docs_fts.path WHERE ''' + ' AND '.join(clauses)
            + ' ORDER BY score ASC,d.path ASC LIMIT ?', params).fetchall()
        matches = []
        for row in rows:
            try:
                _, target, _ = _safe_rel_path(knowledge_root, row['path'])
                if not target.is_file():
                    continue
            except (OSError, ValueError, PermissionError):
                continue
            matches.append({key: row[key] for key in ('path', 'folder', 'title', 'status', 'updated_at', 'score')}
                           | _source_marker(row['path']) | {'snippet': (row['snippet'] or row['preview'])[:180]})
        return matches

    return _index_operation(knowledge_root, refresh=refresh, query_fn=query_index)


def search_memory(knowledge_root, query, *, folders=None, chat_key=None, limit=8, include_superseded=False):
    return _search(knowledge_root, query, folders=folders, chat_key=chat_key, limit=limit,
                   include_superseded=include_superseded)


def _search_index_fresh(knowledge_root, query, *, folders=None, chat_key=None, limit=8, include_superseded=False):
    """Internal batched-retrieval path; caller has already refreshed this tree."""
    return _search(knowledge_root, query, folders=folders, chat_key=chat_key, limit=limit,
                   include_superseded=include_superseded, refresh=False)


def peek_memory(knowledge_root, rel_path, *, query='', max_chars=1200):
    _, target, rel = _safe_rel_path(knowledge_root, rel_path)
    if not target.is_file():
        raise LookupError('Catatan memori tidak ditemukan.')
    if type(max_chars) is not int:
        raise ValueError('Batas karakter harus bilangan bulat.')
    max_chars = max(200, min(3000, max_chars))
    with target.open(encoding='utf-8', newline='') as handle:
        text = handle.read()
    meta, body = _metadata(target, text)
    from .knowledge import _topic_excerpt
    hints = re.findall(r'[A-Za-z0-9_]+', str(query or ''))
    content = _topic_excerpt(body, hints, max_chars)
    return {**_source_marker(rel), 'path': rel, 'title': meta['title'], 'status': meta['status'],
            'updated_at': meta.get('updated_at', ''), 'superseded_by': meta.get('superseded_by', ''),
            'truncated': len(content) < len(body), 'total_chars': len(body), 'content': content}


def _atomic_write_note(root, rel, content_bytes):
    _, target, _ = _safe_rel_path(root, rel)
    frozen.check_write_allowed(str(target))
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.new', dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(content_bytes)
        temporary.chmod(0o600)
        frozen.check_write_allowed(str(temporary))
        _, checked, _ = _safe_rel_path(root, rel)
        if checked != target:
            raise PermissionError('Path catatan berubah saat disimpan.')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _update_note_status(knowledge_root, rel_path, *, status, superseded_by=''):
    root, target, rel = _safe_rel_path(knowledge_root, rel_path)
    frozen.check_write_allowed(str(target))
    if not target.is_file():
        raise LookupError('Catatan memori tidak ditemukan.')
    if superseded_by:
        _, _, superseded_by = _safe_rel_path(root, superseded_by)
    lock = target.with_name(f'.{target.name}.lock')
    _private_file(lock)
    with exclusive_lock(lock):
        with target.open(encoding='utf-8', newline='') as handle:
            meta, body = _metadata(target, handle.read())
        meta.update(status=status, updated_at=datetime.now(WIB).strftime('%Y-%m-%d %H:%M WIB'))
        if status == 'active':
            meta.pop('superseded_by', None)
        elif superseded_by:
            meta['superseded_by'] = superseded_by
        _atomic_write_note(root, rel, render_frontmatter(meta, body).encode('utf-8'))
    ensure_index_fresh(root)
    return {'path': rel, 'status': status, 'updated_at': meta['updated_at'],
            'superseded_by': meta.get('superseded_by', '')}


def mark_superseded(knowledge_root, rel_path, *, superseded_by=''):
    return _update_note_status(knowledge_root, rel_path, status='superseded', superseded_by=superseded_by)


def restore_note_active(knowledge_root, rel_path):
    root, target, rel = _safe_rel_path(knowledge_root, rel_path)
    if PurePosixPath(rel).parts[0] not in EDITABLE_FOLDERS:
        raise PermissionError('Folder catatan ini hanya dapat dibaca.')
    _update_note_status(root, rel, status='active')
    return read_note_with_backlinks(root, rel)


def lint_memory(knowledge_root):
    root = Path(knowledge_root).resolve()
    documents = []
    for rel, path, _ in _walk_markdown(root, (INDEXABLE_FOLDERS - REFERENCE_FOLDERS) | {'preferences'}):
        try:
            meta, body = _metadata(path, path.read_text(encoding='utf-8'))
            documents.append((rel, path, meta, body))
        except (OSError, UnicodeError):
            continue
    known = set()
    for rel, path, _, _ in documents:
        known.update((rel.casefold(), rel.removesuffix('.md').casefold(), path.stem.casefold()))
    broken, oversized, duplicate = [], [], []
    broken_count = oversized_count = 0
    groups = {}
    statuses = {status: 0 for status in sorted(VALID_STATUSES)}
    missing_updated = 0
    for rel, path, meta, body in documents:
        if PurePosixPath(rel).parts[0] != 'preferences':
            statuses[meta['status']] += 1
        folder = PurePosixPath(rel).parts[0]
        if folder in {'facts', 'people', 'world'} and not meta.get('updated_at'):
            missing_updated += 1
        if folder in {'facts', 'people'}:
            for value in {path.stem.casefold().replace('_', ' '), meta['title'].strip().casefold()}:
                groups.setdefault(value, set()).add(rel)
        bullets = sum(line.startswith('- [') for line in body.splitlines())
        if folder in {'learned', 'preferences', 'world'} and bullets > 25:
            oversized_count += 1
            if len(oversized) < 15:
                oversized.append({'path': rel, 'bullets': bullets})
        fence = None
        visible = []
        for line in body.splitlines():
            marker = re.match(r'^\s*(`{3,}|~{3,})', line)
            if marker:
                if fence is None:
                    fence = marker[1]
                elif (marker[1][0] == fence[0] and len(marker[1]) >= len(fence)
                      and not line[marker.end():].strip()):
                    fence = None
                continue
            if fence is None:
                visible.append(line)
        for match in re.finditer(r'\[\[([^\[\]\n]+)\]\]', '\n'.join(visible)):
            target = match[1].split('|', 1)[0].split('#', 1)[0].strip().replace('\\', '/')
            if not target:
                continue
            relative = (PurePosixPath(rel).parent / target).as_posix().casefold()
            if target.casefold() not in known and relative not in known:
                broken_count += 1
                if len(broken) < 15:
                    broken.append({'path': rel, 'target': target[:120]})
    seen_groups = set()
    for value, paths in sorted(groups.items()):
        group = tuple(sorted(paths))
        if len(group) > 1 and group not in seen_groups:
            seen_groups.add(group)
            if len(duplicate) < 15:
                duplicate.append({'name': value[:120], 'paths': list(group)[:15]})
    return {'broken_links_count': broken_count, 'duplicate_stems_count': len(seen_groups),
            'oversized_count': oversized_count, 'superseded_count': statuses['superseded'],
            'broken_links': broken, 'duplicate_stems': duplicate, 'oversized_files': oversized,
            'status_counts': statuses, 'missing_updated_at_count': missing_updated}


def execute_memory(name, args, *, caller, read_config):
    caller.require_owner()
    if caller.chat_id.endswith('@g.us'):
        raise PermissionError('john_memory hanya tersedia di DM owner.')
    configured = read_config('JOHN_KNOWLEDGE_ROOT', '') or ''
    root = Path(configured) if configured else default_knowledge_root(__file__)
    action = args.get('action')
    if action == 'search':
        query = args.get('query')
        if not isinstance(query, str) or not query.strip():
            raise ValueError('Pencarian memori memerlukan query.')
        return {'matches': search_memory(root, query, folders=args.get('folders'),
                    limit=args.get('limit', 8), include_superseded=args.get('include_superseded', False))}
    if action == 'peek':
        return peek_memory(root, args.get('path'), query=args.get('query', ''), max_chars=args.get('max_chars', 1200))
    if action == 'reindex':
        return ensure_index_fresh(root, force=True)
    if action == 'lint':
        return lint_memory(root)
    raise ValueError('Aksi john_memory tidak valid.')


def _visible_markdown(body):
    """Blank code while preserving offsets for backlink excerpts."""
    visible = []
    fence = None
    for line in body.splitlines(keepends=True):
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif (marker[1][0] == fence[0] and len(marker[1]) >= len(fence)
                  and not line[marker.end():].strip()):
                fence = None
            visible.append(re.sub(r'[^\r\n]', ' ', line))
        else:
            visible.append(re.sub(r'[^\r\n]', ' ', line) if fence else line)
    text = ''.join(visible)
    result, cursor = [], 0
    for opening in re.finditer(r'(?<!`)(`+)(?!`)', text):
        if opening.start() < cursor:
            continue
        closing = re.search(r'(?<!`)' + re.escape(opening[1]) + r'(?!`)', text[opening.end():])
        if closing is None:
            continue
        end = opening.end() + closing.end()
        result.extend((text[cursor:opening.start()], re.sub(r'[^\r\n]', ' ', text[opening.start():end])))
        cursor = end
    result.append(text[cursor:])
    return ''.join(result)


def _wikilinks(body):
    visible = _visible_markdown(body)
    for match in re.finditer(r'\[\[([^\[\]\r\n]+)\]\]', visible):
        target, separator, alias = match[1].partition('|')
        target = target.strip()
        if target:
            yield {'target': target, 'label': alias.strip() if separator else target,
                   'position': match.start(), 'visible': visible}


def _graph_catalog(root, *, include_preferences=False):
    rows = _index_operation(root, refresh=True, query_fn=lambda conn: [dict(row) for row in conn.execute(
        'SELECT path,folder,chat_key,title,status,updated_at,superseded_by FROM docs '
        'ORDER BY updated_at DESC,mtime_ns DESC,path ASC') if row['folder'] not in REFERENCE_FOLDERS])
    if not include_preferences:
        return rows
    seen = {row['path'] for row in rows}
    extra = []
    for pref_rel, path, stamp in _walk_markdown(root, {'preferences'}):
        if pref_rel in seen:
            continue
        try:
            _, text = _read_markdown(path)
            meta, _ = _metadata(path, text)
        except (OSError, ValueError, PermissionError):
            continue
        extra.append({'path': pref_rel, 'folder': 'preferences', 'chat_key': '',
                      'title': meta['title'], 'status': meta['status'],
                      'updated_at': meta.get('updated_at', ''),
                      'superseded_by': meta.get('superseded_by', ''),
                      '_sort_ns': stamp.st_mtime_ns})
    extra.sort(key=lambda item: (item.get('updated_at', ''), item.pop('_sort_ns', 0), item['path']), reverse=True)
    return rows + extra


def _link_resolver(rows):
    paths, names = {}, {}
    for row in rows:
        rel = row['path']
        paths[rel.casefold()] = rel
        paths[rel.removesuffix('.md').casefold()] = rel
        for name in {PurePosixPath(rel).stem.casefold(), row['title'].strip().casefold()}:
            names.setdefault(name, set()).add(rel)

    def resolve(source, raw_target):
        target = raw_target.split('#', 1)[0].strip().replace('\\', '/')
        if not target:
            return source if raw_target.startswith('#') else ''
        if target.startswith('/') or ':' in target or any(ord(c) < 32 for c in target):
            return ''
        # Qualified paths are root-relative; bare names prefer the current folder.
        direct = paths.get(target.casefold()) if '/' in target else None
        relative = normpath((PurePosixPath(source).parent / target).as_posix()).casefold()
        if direct or relative in paths:
            return direct or paths[relative]
        matches = names.get(target.removesuffix('.md').casefold(), set())
        return next(iter(matches)) if len(matches) == 1 else ''
    return resolve


def _read_markdown(path):
    data = path.read_bytes()
    try:
        return data, data.decode('utf-8')
    except UnicodeError as exc:
        raise ValueError('Catatan harus berupa UTF-8 yang valid.') from exc


_TOPIC_NOISE = STOP_WORDS | frozenset({
    'wib', 'kategori', 'pemilik', 'documents', 'media', 'receipts', 'id_cards',
    'belum', 'ringkasan', 'catatan', 'grup', 'chat', 'http', 'https', 'www', 'com',
})


def _add_inferred_edges(visible_rows, bodies, by_id, add_edge):
    # 1. Mention edges: body mentions a unique entity/fact/group-note name (>=4 chars).
    term_targets = {}
    for row in visible_rows:
        if row['folder'] not in {'people', 'facts', 'group_notes'}:
            continue
        stem = PurePosixPath(row['path']).stem
        candidates = {
            re.sub(r'[_-]+', ' ', stem).strip().casefold(),
            re.sub(r'\s+', ' ', row['title'].split('(', 1)[0]).strip().casefold(),
        }
        if row['folder'] == 'group_notes' and '__' in stem:
            candidates.add(re.sub(r'[_-]+', ' ', stem.split('__', 1)[1]).strip().casefold())
        for term in candidates:
            if len(term) >= 4 and not term.isdigit() and term not in _TOPIC_NOISE:
                term_targets.setdefault(term, set()).add(row['path'])
    unique_terms = {t: next(iter(paths)) for t, paths in term_targets.items() if len(paths) == 1}
    if unique_terms:
        pattern = re.compile(
            r'\b(?:' + '|'.join(re.escape(t) for t in sorted(unique_terms, key=len, reverse=True)) + r')\b'
        )
        for src_path, body in bodies.items():
            matched = []
            for m in pattern.finditer(_visible_markdown(body).casefold()):
                tgt = unique_terms.get(m[0])
                if tgt and tgt != src_path and tgt not in matched:
                    matched.append(tgt)
                    if len(matched) >= 5:
                        break
            for tgt in matched:
                add_edge(src_path, tgt, 'mention')

    # 2. Same-chat continuity edges across chats, personal_chats, and group_notes.
    by_chat = {}
    for row in visible_rows:
        chat_id = row['chat_key']
        if not chat_id and row['folder'] == 'group_notes' and '__' in PurePosixPath(row['path']).stem:
            chat_id = PurePosixPath(row['path']).stem.split('__', 1)[0]
        if chat_id:
            by_chat.setdefault(chat_id, []).append(row)
    for items in by_chat.values():
        items.sort(key=lambda r: (r['folder'], r['path']))
        for idx in range(len(items) - 1):
            add_edge(items[idx]['path'], items[idx + 1]['path'], 'same_chat')

    # 3. Rare shared-topic edges for remaining low-degree/isolated notes.
    node_terms = {}
    postings = {}
    for row in visible_rows:
        path = row['path']
        text = f"{row['title']} {bodies.get(path, '')[:2000]}".casefold()
        seen_terms = []
        for tok in re.findall(r'[a-z][a-z0-9_]{3,}', text):
            if tok in _TOPIC_NOISE or tok in seen_terms:
                continue
            seen_terms.append(tok)
            if len(seen_terms) >= 25:
                break
        node_terms[path] = set(seen_terms)
        for tok in seen_terms:
            postings.setdefault(tok, []).append(path)
    max_df = max(8, len(visible_rows) // 4)
    rare_postings = {t: ps for t, ps in postings.items() if 2 <= len(ps) <= max_df}
    for row in visible_rows:
        path = row['path']
        if by_id[path]['degree'] >= 2:
            continue
        overlaps = {}
        for tok in node_terms.get(path, ()):
            for peer in rare_postings.get(tok, ()):
                if peer != path:
                    overlaps[peer] = overlaps.get(peer, 0) + 1
        ranked = sorted(((-cnt, peer) for peer, cnt in overlaps.items() if cnt >= 2))
        for _, peer in ranked[:2]:
            add_edge(path, peer, 'topic')


def build_memory_graph(knowledge_root, *, include_superseded=False, max_nodes=400, include_inferred=False):
    if type(max_nodes) is not int:
        raise ValueError('Batas simpul harus bilangan bulat.')
    max_nodes = max(1, min(400, max_nodes))
    root = Path(knowledge_root).resolve()
    rows = _graph_catalog(root, include_preferences=True)
    resolve = _link_resolver(rows)
    folders = {}
    eligible = [row for row in rows if include_superseded or row['status'] == 'active']
    for row in rows:
        folders[row['folder']] = folders.get(row['folder'], 0) + 1
    nodes, node_bytes = [], 0
    for row in eligible[:max_nodes]:
        node = {'id': row['path'], 'folder': row['folder'], 'chat_key': row['chat_key'],
                'title': row['title'][:200], 'status': row['status'],
                'updated_at': row['updated_at'][:80], 'degree': 0}
        cost = len(json.dumps(node, ensure_ascii=False).encode('utf-8')) + 1
        if node_bytes + cost > 500000:
            break
        nodes.append(node)
        node_bytes += cost
    by_id = {node['id']: node for node in nodes}
    edges, seen, edge_bytes = [], set(), 0
    clipped = False

    def add_edge(source, target, kind):
        nonlocal edge_bytes, clipped
        key = source, target, kind
        if source == target or source not in by_id or target not in by_id or key in seen:
            return
        edge = {'source': source, 'target': target, 'kind': kind}
        cost = len(json.dumps(edge, ensure_ascii=False).encode('utf-8')) + 1
        if len(edges) >= 4000 or node_bytes + edge_bytes + cost > 1000000:
            clipped = True
            return
        seen.add(key)
        edges.append(edge)
        edge_bytes += cost
        by_id[source]['degree'] += 1
        by_id[target]['degree'] += 1

    visible_rows = eligible[:len(nodes)]
    bodies = {}
    for row in visible_rows:
        try:
            _, path, _ = _safe_rel_path(root, row['path'])
            _, text = _read_markdown(path)
            _, body = parse_frontmatter(text)
            bodies[row['path']] = body
            for link in _wikilinks(body):
                add_edge(row['path'], resolve(row['path'], link['target']), 'wikilink')
        except (OSError, ValueError, PermissionError):
            continue
        if row['superseded_by']:
            # Replacement points to the old note: new supersedes old.
            add_edge(resolve(row['path'], row['superseded_by']), row['path'], 'supersedes')
    if include_inferred:
        _add_inferred_edges(visible_rows, bodies, by_id, add_edge)
    lint = lint_memory(root)
    return {'nodes': nodes, 'edges': edges, 'folders': folders,
            'lint': {key: lint[key] for key in ('broken_links_count', 'duplicate_stems_count',
                                                'oversized_count', 'superseded_count')},
            'total_docs': len(eligible), 'edges_truncated': clipped,
            'nodes_truncated': len(nodes) < len(eligible)}


def read_note_with_backlinks(knowledge_root, rel_path):
    root, target, rel = _safe_rel_path(knowledge_root, rel_path)
    if not target.is_file():
        raise LookupError('Catatan memori tidak ditemukan.')
    data, raw = _read_markdown(target)
    meta, body = _metadata(target, raw)
    rows = _graph_catalog(root)
    if not any(row['path'] == rel for row in rows):
        rows.append({'path': rel, 'title': meta['title']})
    # Preferences are intentionally absent from FTS; their explicit links can still resolve.
    for pref_rel, path, _ in _walk_markdown(root, {'preferences'}):
        try:
            _, text = _read_markdown(path)
            pref_meta, _ = _metadata(path, text)
        except (OSError, ValueError, PermissionError):
            continue
        if not any(row['path'] == pref_rel for row in rows):
            rows.append({'path': pref_rel, 'title': pref_meta['title'],
                         'folder': 'preferences', 'status': pref_meta['status']})
    resolve = _link_resolver(rows)
    outgoing, outgoing_bytes, outgoing_count = [], 0, 0
    for link in _wikilinks(body):
        destination = resolve(rel, link['target'])
        item = {'label': link['label'], 'target': link['target'],
                'target_path': destination, 'exists': bool(destination)}
        outgoing_count += 1
        cost = len(json.dumps(item, ensure_ascii=False).encode('utf-8')) + 1
        if len(outgoing) < 500 and outgoing_bytes + cost <= 200000:
            outgoing.append(item)
            outgoing_bytes += cost
    backlinks, backlink_bytes, backlink_count = [], 0, 0
    for row in rows:
        if row['path'] == rel or row.get('status') != 'active':
            continue
        try:
            _, source, _ = _safe_rel_path(root, row['path'])
            _, source_text = _read_markdown(source)
            _, source_body = parse_frontmatter(source_text)
            link = next((item for item in _wikilinks(source_body) if resolve(row['path'], item['target']) == rel), None)
            if link is None:
                continue
            start = max(0, link['position'] - 60)
            snippet = re.sub(r'\s+', ' ', link['visible'][start:start + 220]).strip()[:180]
            item = {'path': row['path'], 'title': row['title'][:200],
                    'folder': row['folder'], 'snippet': snippet}
            backlink_count += 1
            cost = len(json.dumps(item, ensure_ascii=False).encode('utf-8')) + 1
            if backlink_bytes + cost <= 650000:
                backlinks.append(item)
                backlink_bytes += cost
        except (OSError, ValueError, PermissionError):
            continue
    editable = PurePosixPath(rel).parts[0] in EDITABLE_FOLDERS and len(data) <= MAX_NOTE_BYTES
    if frozen.is_frozen(str(target)):
        editable = False
    return {'path': rel, 'title': meta['title'][:200], 'folder': PurePosixPath(rel).parts[0],
            'status': meta['status'], 'updated_at': meta.get('updated_at', '')[:80],
            'superseded_by': meta.get('superseded_by', '')[:4096], 'content': raw[:50000],
            'revision': hashlib.sha256(data).hexdigest(), 'truncated': len(raw) > 50000,
            'editable': editable, 'outgoing_links': outgoing, 'backlinks': backlinks,
            'outgoing_links_total': outgoing_count, 'outgoing_links_truncated': outgoing_count > len(outgoing),
            'backlinks_total': backlink_count, 'backlinks_truncated': backlink_count > len(backlinks)}


def save_note_content(knowledge_root, rel_path, content, *, expected_revision=''):
    root, target, rel = _safe_rel_path(knowledge_root, rel_path)
    frozen.check_write_allowed(str(target))
    if PurePosixPath(rel).parts[0] not in EDITABLE_FOLDERS:
        raise PermissionError('Folder catatan ini hanya dapat dibaca.')
    if not isinstance(content, str) or len(content.encode('utf-8')) > MAX_NOTE_BYTES:
        raise ValueError('Catatan harus berupa teks UTF-8 maksimal 50000 byte.')
    if not isinstance(expected_revision, str):
        raise ValueError('Revisi catatan tidak valid.')
    if not target.is_file():
        raise LookupError('Catatan memori tidak ditemukan.')
    lock = target.with_name(f'.{target.name}.lock')
    _private_file(lock)
    with exclusive_lock(lock):
        _, target, _ = _safe_rel_path(root, rel)
        _private_file(target)
        data, _ = _read_markdown(target)
        if len(data) > MAX_NOTE_BYTES:
            raise PermissionError('Catatan terlalu besar untuk diedit di dashboard.')
        if expected_revision and hashlib.sha256(data).hexdigest() != expected_revision:
            raise ValueError('REVISION_CONFLICT')
        _atomic_write_note(root, rel, content.encode('utf-8'))
    ensure_index_fresh(root)
    return read_note_with_backlinks(root, rel)


def create_note_content(knowledge_root, folder, slug, content='', *, title=''):
    folder_name = str(folder or '').strip()
    if folder_name not in EDITABLE_FOLDERS:
        raise PermissionError('Folder catatan tidak dapat dibuat dari dashboard.')
    clean_slug = re.sub(r'[^a-z0-9_-]+', '-', str(slug or '').strip().casefold()).strip('-_')[:80]
    if not clean_slug:
        raise ValueError('Nama berkas catatan tidak valid.')
    rel = f'{folder_name}/{clean_slug}.md'
    root, target, rel = _safe_rel_path(knowledge_root, rel)
    frozen.check_write_allowed(str(target))
    if not isinstance(content, str):
        raise ValueError('Isi catatan harus berupa teks.')
    body_text = content if content.strip() else (f'# {str(title or clean_slug).strip()[:120]}\n\n' if title else f'# {clean_slug}\n\n')
    raw_bytes = body_text.encode('utf-8')
    if len(raw_bytes) > MAX_NOTE_BYTES:
        raise ValueError('Catatan maksimal 50000 byte.')
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = target.with_name(f'.{target.name}.lock')
    _private_file(lock)
    with exclusive_lock(lock):
        _, target, _ = _safe_rel_path(root, rel)
        if target.exists():
            raise ValueError('NOTE_EXISTS')
        _atomic_write_note(root, rel, raw_bytes)
    ensure_index_fresh(root)
    return read_note_with_backlinks(root, rel)


def delete_note_content(knowledge_root, rel_path, *, expected_revision=''):
    root, target, rel = _safe_rel_path(knowledge_root, rel_path)
    frozen.check_write_allowed(str(target))
    if PurePosixPath(rel).parts[0] not in EDITABLE_FOLDERS:
        raise PermissionError('Folder catatan ini hanya dapat dibaca.')
    if not isinstance(expected_revision, str):
        raise ValueError('Revisi catatan tidak valid.')
    if not target.is_file():
        raise LookupError('Catatan memori tidak ditemukan.')
    lock = target.with_name(f'.{target.name}.lock')
    _private_file(lock)
    with exclusive_lock(lock):
        _, target, _ = _safe_rel_path(root, rel)
        _private_file(target)
        data, _ = _read_markdown(target)
        if expected_revision and hashlib.sha256(data).hexdigest() != expected_revision:
            raise ValueError('REVISION_CONFLICT')
        target.unlink()
    ensure_index_fresh(root)
    return {'deleted': rel}


def _sync_extra_mirror(store, root, folder, filename, content):
    directory = (root / folder).resolve()
    if folder not in {'group_notes', 'vault'} or directory.parent != root:
        raise PermissionError('Mirror keluar dari direktori knowledge.')
    target = directory / filename
    if target.parent != directory or target.is_symlink():
        return ''
    frozen.check_write_allowed(str(target))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = f'john_reflection_mirror:{folder}/{filename}'
    lock = target.with_name(f'.{target.name}.lock')
    with exclusive_lock(lock):
        existing = target.read_text(encoding='utf-8') if target.is_file() else None
        digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
        if existing == content:
            if store.get_setting(key, '') != digest:
                store.set_setting(key, digest)
            return ''
        if existing is not None:
            previous = hashlib.sha256(existing.encode('utf-8')).hexdigest()
            if store.get_setting(key, '') != previous:
                return ''
        _atomic_write_note(root, f'{folder}/{filename}', content.encode('utf-8'))
        store.set_setting(key, digest)
        return 'seeded' if existing is None else 'refreshed'


def _group_note_filename(chat_id, key):
    chat_key, stem = safe_chat_key(chat_id), _safe_stem(key)
    if not chat_key or not stem:
        return ''
    filename = f'{chat_key}__{stem}.md'[:120]
    return filename if filename.endswith('.md') else filename[:117] + '.md'


def _current_note_mirrors(store, aliases, folder):
    if folder == 'facts':
        placeholders = ','.join('?' for _ in aliases)
        rows = store.db.execute(
            f'SELECT key FROM notes WHERE chat_id IN ({placeholders}) '
            "AND key != 'preferensi_komunikasi_john' AND TRIM(COALESCE(content, '')) != ''", aliases,
        )
        return {f'{_safe_stem(row[0])}.md' for row in rows if _safe_stem(row[0])}
    rows = store.db.execute(
        "SELECT chat_id, key FROM notes WHERE chat_id LIKE '%@g.us' "
        "AND TRIM(COALESCE(content, '')) != ''")
    return {_group_note_filename(str(row[0] or '').strip(), str(row[1] or '').strip()) for row in rows}


def _prune_deleted_note_mirrors(store, root, owner_aliases_set):
    """Delete only unchanged managed note mirrors whose business source is gone."""
    aliases = tuple(sorted({str(a) for a in owner_aliases_set or () if a}))
    removed = 0
    prefix = 'john_reflection_mirror:'
    try:
        managed = store.db.execute(
            'SELECT key, value FROM bot_settings WHERE key LIKE ? OR key LIKE ?',
            (prefix + 'facts/%', prefix + 'group_notes/%'),
        ).fetchall()
        for row in managed:
            key, digest = str(row[0]), str(row[1])
            if not key.startswith(prefix) or not re.fullmatch(r'[a-f0-9]{64}', digest):
                continue
            rel = key[len(prefix):]
            parts = PurePosixPath(rel).parts
            if len(parts) != 2 or parts[0] not in {'facts', 'group_notes'} or (parts[0] == 'facts' and not aliases):
                continue
            try:
                _, path, _ = _safe_rel_path(root, rel)
                if not path.is_file():
                    continue
                lock = path.with_name(f'.{path.name}.lock')
                _private_file(lock)
                with exclusive_lock(lock):
                    # Re-read SQLite after the file lock so an intervening save wins.
                    current = _current_note_mirrors(store, aliases, parts[0])
                    if parts[1] in current:
                        continue
                    _, path, _ = _safe_rel_path(root, rel)
                    _private_file(path)
                    if not path.is_file() or path.stat().st_size > MAX_NOTE_BYTES:
                        continue
                    if hashlib.sha256(path.read_text(encoding='utf-8').encode('utf-8')).hexdigest() != digest:
                        continue
                    frozen.check_write_allowed(str(path))
                    path.unlink()
                    with store.db:
                        store.db.execute('DELETE FROM bot_settings WHERE key=? AND value=?', (key, digest))
                    removed += 1
            except (OSError, UnicodeError, ValueError):
                continue
    except sqlite3.Error:
        pass  # Missing/older schemas cannot establish that a source was deleted.
    return removed


def sync_business_knowledge(store, knowledge_root, *, owner_aliases_set=None):
    from .reflection import run_deterministic_hygiene
    root = Path(knowledge_root).resolve()
    hygiene = run_deterministic_hygiene(store, root, owner_aliases_set=owner_aliases_set)
    synced_group_notes = 0
    synced_vault = 0
    try:
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'notes' in tables:
            seen_group = set()
            for row in store.db.execute(
                "SELECT chat_id, key, content, updated_at FROM notes "
                "WHERE chat_id LIKE '%@g.us' AND TRIM(COALESCE(content, '')) != '' ORDER BY updated_at DESC, id DESC"
            ):
                chat_id = str(row['chat_id'] or '').strip()
                key = str(row['key'] or '').strip()
                content = str(row['content'] or '').strip()
                filename = _group_note_filename(chat_id, key)
                if not filename:
                    continue
                if filename in seen_group:
                    continue
                seen_group.add(filename)
                updated_ms = int(row['updated_at'] or 0)
                stamp_line = ''
                if updated_ms > 0:
                    stamp = datetime.fromtimestamp(updated_ms / 1000.0, WIB).strftime('%Y-%m-%d %H:%M WIB')
                    stamp_line = f'---\nupdated_at: "{stamp}"\n---\n'
                body = f'{stamp_line}# {key} ({chat_id})\n\n{content}\n'
                res = _sync_extra_mirror(store, root, 'group_notes', filename, body)
                if res in {'seeded', 'refreshed'}:
                    synced_group_notes += 1
        if 'vault_files' in tables:
            for row in store.db.execute(
                'SELECT id, filename, category, summary, owner_id, created_at FROM vault_files '
                'WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 300'
            ):
                ident = int(row['id'])
                raw_name = str(row['filename'] or '').strip() or f'item-{ident}'
                stem = _safe_stem(Path(raw_name).stem or raw_name)[:60] or 'item'
                filename = f'{ident}_{stem}.md'
                created_ms = int(row['created_at'] or 0)
                stamp_line = ''
                if created_ms > 0:
                    stamp = datetime.fromtimestamp(created_ms / 1000.0, WIB).strftime('%Y-%m-%d %H:%M WIB')
                    stamp_line = f'---\nupdated_at: "{stamp}"\n---\n'
                summary = str(row['summary'] or '').strip() or 'Belum ada ringkasan.'
                category = str(row['category'] or 'documents').strip()
                owner_id = str(row['owner_id'] or '').strip()
                body = (
                    f'{stamp_line}# {raw_name}\n\n'
                    f'- Kategori: {category}\n'
                    f'- Pemilik: {owner_id}\n\n'
                    f'{summary}\n'
                )
                res = _sync_extra_mirror(store, root, 'vault', filename, body)
                if res in {'seeded', 'refreshed'}:
                    synced_vault += 1
    except (OSError, sqlite3.Error):
        pass
    pruned_notes = _prune_deleted_note_mirrors(store, root, owner_aliases_set)
    idx_res = ensure_index_fresh(root, force=True)
    return {
        'synced_contacts': hygiene.get('seeded_contacts', 0) + hygiene.get('refreshed_contacts', 0),
        'synced_owner_notes': hygiene.get('seeded_notes', 0) + hygiene.get('refreshed_notes', 0),
        'synced_group_notes': synced_group_notes,
        'synced_vault': synced_vault,
        'pruned_notes': pruned_notes,
        'index': idx_res,
        'total': idx_res['total'],
    }
