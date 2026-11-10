"""One-way Sheets monitoring copy; local SQLite and evidence remain authoritative."""

from datetime import datetime, timedelta, timezone
import json
import hashlib
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .logbook import COLUMNS, missing
from .locks import exclusive_lock

ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]+$')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        raise ValueError('Redirect Google tidak diizinkan.')


def google_request(method, url, body=None, headers=None):
    target = urllib.parse.urlsplit(url)
    if target.scheme != 'https' or target.hostname not in {
            'oauth2.googleapis.com', 'sheets.googleapis.com', 'www.googleapis.com'} or target.username:
        raise ValueError('Endpoint Google tidak diizinkan.')
    headers = dict(headers or {})
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    if isinstance(body, str):
        body = body.encode()
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
            data = response.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise ValueError('Respons Google terlalu besar.')
            return json.loads(data) if data else {}
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'Google HTTP {error.code}') from None


class GoogleClient:
    def __init__(self, credentials, *, request=google_request):
        self.credentials, self.request, self._token = credentials, request, None

    def token(self):
        if self._token:
            return self._token
        credentials = self.credentials
        if credentials.get('type') == 'authorized_user':
            values = {'grant_type': 'refresh_token', 'client_id': credentials['client_id'],
                      'client_secret': credentials['client_secret'], 'refresh_token': credentials['refresh_token']}
        elif credentials.get('type') == 'service_account':
            # PyJWT[crypto] is already a pinned Hermes core dependency.
            import jwt
            now = int(time.time())
            assertion = jwt.encode({'iss': credentials['client_email'],
                                    'scope': 'https://www.googleapis.com/auth/spreadsheets https://www.googleapis.com/auth/drive.file',
                                    'aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600},
                                   credentials['private_key'], algorithm='RS256')
            values = {'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion': assertion}
        else:
            raise ValueError('Jenis kredensial Google tidak didukung.')
        result = self.request('POST', 'https://oauth2.googleapis.com/token', urllib.parse.urlencode(values),
                              {'Content-Type': 'application/x-www-form-urlencoded'})
        self._token = result.get('access_token')
        if not self._token:
            raise ValueError('Google tidak mengembalikan access token.')
        return self._token

    def headers(self):
        return {'Authorization': 'Bearer ' + self.token()}

    def ensure_book(self, book, folder, key):
        if book.get('spreadsheet_id'):
            return book['spreadsheet_id']
        if not ID_PATTERN.fullmatch(folder or '') or not re.fullmatch(r'[a-zA-Z0-9:_-]+', key):
            raise ValueError('ID folder atau buku tidak valid.')
        query = f"'{folder}' in parents and trashed = false and appProperties has {{ key='johnLogbook' and value='{key}' }}"
        params = urllib.parse.urlencode({'q': query, 'fields': 'files(id)', 'pageSize': '2'})
        found = self.request('GET', 'https://www.googleapis.com/drive/v3/files?' + params, headers=self.headers()).get('files', [])
        if len(found) > 1:
            raise ValueError('Ada duplikat spreadsheet; perlu pemeriksaan manual.')
        if found:
            return found[0]['id']
        result = self.request('POST', 'https://www.googleapis.com/drive/v3/files?fields=id',
                              {'name': 'Logbook - ' + book['name'], 'mimeType': 'application/vnd.google-apps.spreadsheet',
                               'parents': [folder], 'appProperties': {'johnLogbook': key}}, self.headers())
        ident = result.get('id', '')
        if not ID_PATTERN.fullmatch(ident):
            raise ValueError('Google tidak mengembalikan ID spreadsheet.')
        return ident

    def share_anyone_viewer(self, ident):
        if not ID_PATTERN.fullmatch(ident or ''):
            raise ValueError('ID spreadsheet tidak valid.')
        base = f'https://www.googleapis.com/drive/v3/files/{ident}/permissions'
        try:
            self.request('POST', base, {'role': 'reader', 'type': 'anyone'}, self.headers())
        except Exception:
            pass

    def ensure_subfolder(self, parent_folder_id, folder_name):
        if not ID_PATTERN.fullmatch(parent_folder_id or ''):
            raise ValueError('ID parent folder tidak valid.')
        query = f"'{parent_folder_id}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false and name = '{folder_name}'"
        params = urllib.parse.urlencode({'q': query, 'fields': 'files(id)', 'pageSize': '2'})
        found = self.request('GET', 'https://www.googleapis.com/drive/v3/files?' + params, headers=self.headers()).get('files', [])
        if found:
            return found[0]['id']
        result = self.request('POST', 'https://www.googleapis.com/drive/v3/files?fields=id',
                              {'name': folder_name, 'mimeType': 'application/vnd.google-apps.folder',
                               'parents': [parent_folder_id]}, self.headers())
        ident = result.get('id', '')
        if not ID_PATTERN.fullmatch(ident):
            raise ValueError('Google tidak mengembalikan ID folder.')
        return ident

    def share_reader(self, ident, email):
        email = validate_email(email)
        if not ID_PATTERN.fullmatch(ident or ''):
            raise ValueError('ID folder tidak valid.')
        base = f'https://www.googleapis.com/drive/v3/files/{ident}/permissions'
        params = {'fields': 'nextPageToken,permissions(id,type,role,emailAddress)', 'pageSize': '100'}
        while True:
            result = self.request('GET', base + '?' + urllib.parse.urlencode(params), headers=self.headers())
            for permission in result.get('permissions', []):
                if permission.get('type') == 'user' and permission.get('emailAddress', '').casefold() == email.casefold():
                    if permission.get('role') in {'reader', 'writer', 'owner'}:
                        return permission
            if not result.get('nextPageToken'):
                break
            params['pageToken'] = result['nextPageToken']
        permission = self.request('POST', base + '?fields=id,type,role,emailAddress',
                                  {'type': 'user', 'role': 'reader', 'emailAddress': email}, self.headers())
        if (not permission.get('id') or permission.get('role') != 'reader' or
                permission.get('emailAddress', '').casefold() != email.casefold()):
            raise ValueError('Akses email belum terverifikasi.')
        return permission

    def ensure_parent(self, ident, folder):
        if not ID_PATTERN.fullmatch(ident or '') or not ID_PATTERN.fullmatch(folder or ''):
            raise ValueError('ID file atau folder tidak valid.')
        base = 'https://www.googleapis.com/drive/v3/files/' + ident
        meta = self.request('GET', base + '?fields=parents', headers=self.headers())
        parents = meta.get('parents', [])
        if folder not in parents:
            params = {'addParents': folder, 'fields': 'id,parents'}
            if parents:
                params['removeParents'] = ','.join(parents)
            result = self.request('PATCH', base + '?' + urllib.parse.urlencode(params), {}, self.headers())
            if folder not in result.get('parents', []):
                raise ValueError('Folder spreadsheet belum terverifikasi.')

    def ensure_finance_sheet(self, title, folder, key):
        if not ID_PATTERN.fullmatch(folder or '') or not re.fullmatch(r'[a-zA-Z0-9:_-]+', key):
            raise ValueError('ID folder atau key keuangan tidak valid.')
        query = f"'{folder}' in parents and trashed = false and appProperties has {{ key='johnFinance' and value='{key}' }}"
        params = urllib.parse.urlencode({'q': query, 'fields': 'files(id)', 'pageSize': '2'})
        found = self.request('GET', 'https://www.googleapis.com/drive/v3/files?' + params, headers=self.headers()).get('files', [])
        if len(found) > 1:
            raise ValueError('Ada duplikat spreadsheet keuangan.')
        if found:
            return found[0]['id']
        result = self.request('POST', 'https://www.googleapis.com/drive/v3/files?fields=id',
                              {'name': title, 'mimeType': 'application/vnd.google-apps.spreadsheet',
                               'parents': [folder], 'appProperties': {'johnFinance': key}}, self.headers())
        ident = result.get('id', '')
        if not ID_PATTERN.fullmatch(ident):
            raise ValueError('Google tidak mengembalikan ID spreadsheet.')
        return ident

    def upload_evidence(self, folder, key, evidence):
        if not ID_PATTERN.fullmatch(folder or '') or not ID_PATTERN.fullmatch(key or ''):
            raise ValueError('ID folder atau bukti tidak valid.')
        mime = evidence['mimetype']
        extension = {'image/jpeg': '.jpg', 'image/png': '.png', 'application/pdf': '.pdf'}[mime]
        path = Path(evidence['path'])  # Already resolved and contained by Vault.get.
        from .vault import LIMIT
        if path.stat().st_size > LIMIT:
            raise ValueError('Bukti terlalu besar.')
        data = path.read_bytes()
        if len(data) > LIMIT:
            raise ValueError('Bukti terlalu besar.')
        checksum = hashlib.md5(data, usedforsecurity=False).hexdigest()
        query = f"trashed=false and appProperties has {{ key='johnEvidence' and value='{key}' }}"
        params = urllib.parse.urlencode({'q': query, 'fields': 'files(id,size,md5Checksum)', 'pageSize': '2'})
        found = self.request('GET', 'https://www.googleapis.com/drive/v3/files?' + params, headers=self.headers()).get('files', [])
        if len(found) > 1:
            raise ValueError('Ada duplikat bukti Drive.')
        if found:
            item = found[0]
        else:
            item = self.request('POST', 'https://www.googleapis.com/drive/v3/files?fields=id',
                                {'name': key + extension, 'mimeType': mime, 'parents': [folder],
                                 'appProperties': {'johnEvidence': key}}, self.headers())
        ident = item.get('id', '')
        if not ID_PATTERN.fullmatch(ident):
            raise ValueError('ID bukti Drive tidak valid.')
        if item.get('md5Checksum') != checksum or str(item.get('size')) != str(len(data)):
            item = self.request('PATCH', 'https://www.googleapis.com/upload/drive/v3/files/' + ident +
                                '?uploadType=media&fields=id,size,md5Checksum', data,
                                {**self.headers(), 'Content-Type': mime})
            if item.get('md5Checksum') != checksum or str(item.get('size')) != str(len(data)):
                raise ValueError('Unggahan bukti belum terverifikasi.')
        if found:
            self.ensure_parent(ident, folder)
        return f'https://drive.google.com/file/d/{ident}/view'

    def write_finance_summary(self, ident, values):
        base = f'https://sheets.googleapis.com/v4/spreadsheets/{ident}'
        meta = self.request('GET', base + '?fields=sheets.properties(title,sheetId)', headers=self.headers())
        for item in meta.get('sheets', []):
            props = item['properties']
            if props['title'] != 'Sheet1':
                continue
            header = self.request('GET', base + '/values/Sheet1!A1:J1', headers=self.headers()).get('values', [])
            if not any(part['properties']['title'] == 'Ringkasan' for part in meta.get('sheets', [])) and (
                    not header or header[0] == list(COLUMNS) + ['id', 'status']):
                self.request('POST', base + ':batchUpdate', {'requests': [{'updateSheetProperties': {
                    'properties': {'sheetId': props['sheetId'], 'title': 'Ringkasan'}, 'fields': 'title'}}]}, self.headers())
                break
        return self.write_sheet(ident, values, tab='Ringkasan')

    def write_sheet(self, ident, values, tab='Logbook'):
        if not ID_PATTERN.fullmatch(ident or ''):
            raise ValueError('ID spreadsheet tidak valid.')
        base = f'https://sheets.googleapis.com/v4/spreadsheets/{ident}'
        metadata = self.request('GET', base + '?fields=sheets.properties(title,sheetId,gridProperties)', headers=self.headers())
        sheets = [item.get('properties', {}) for item in metadata.get('sheets', [])]
        if tab is None:
            tab = sheets[0].get('title', 'Logbook') if sheets else 'Logbook'
        existing = next((item for item in sheets if item.get('title') == tab), None)
        requests = []
        if existing is None:
            requests.append({'addSheet': {'properties': {'title': tab,
                             'gridProperties': {'rowCount': max(1000, len(values) + 1), 'columnCount': 10}}}})
        else:
            grid = existing.get('gridProperties', {})
            for dimension, current, needed in [('ROWS', grid.get('rowCount', 0), len(values) + 1),
                                                ('COLUMNS', grid.get('columnCount', 0), 10)]:
                if needed > current:
                    requests.append({'appendDimension': {'sheetId': existing['sheetId'], 'dimension': dimension,
                                                         'length': needed - current}})
        if requests:
            self.request('POST', base + ':batchUpdate', {'requests': requests}, self.headers())
        quoted = "'" + tab.replace("'", "''") + "'!"
        width = max(len(row) for row in values)
        stale = [quoted + f'A{len(values) + 1}:J']
        if width < 10:
            stale.append(quoted + chr(ord('A') + width) + ':J')
        self.request('POST', base + '/values:batchClear', {'ranges': stale}, self.headers())
        cell_range = "'" + tab.replace("'", "''") + f"'!A1:J{len(values)}"
        url = base + '/values/' + urllib.parse.quote(cell_range, safe='') + '?valueInputOption=RAW'
        self.request('PUT', url, {'majorDimension': 'ROWS', 'values': values}, self.headers())
        return f'https://docs.google.com/spreadsheets/d/{ident}/edit'


def sync_logbooks(logbook, caller, client, *, folder_id='', sheet_id='', owner_folder_id='', finance_folder_id='', finance_owner_folder_id=''):
    caller.require_owner()
    store = logbook.store
    if not folder_id and not sheet_id:
        return {'synced': False, 'reason': 'Google Sheets belum dikonfigurasi.'}
    database = store.db.execute('PRAGMA database_list').fetchone()[2]

    def snapshot():
        return [(book['id'], book['name'], [(row['id'], row['revision']) for row in logbook.entries(caller, book['id'])])
                for book in logbook.books(caller)]

    try:
        with exclusive_lock(Path(database).with_suffix('.sheets.lock')):
            initial = snapshot()
            if folder_id and not store.get_setting('logbook_instance_id'):
                store.set_setting('logbook_instance_id', str(uuid.uuid4()))
            if not owner_folder_id:
                owner_folder_id = client.ensure_subfolder(folder_id, 'Logbook Rafid') if folder_id else ''
            if owner_folder_id:
                client.ensure_subfolder(owner_folder_id, 'files')
            for book in logbook.books(caller):
                rows = logbook.entries(caller, book['id'])
                if finance_folder_id and 'keuangan' in book['name'].lower():
                    sync_user_finance(store, caller, client, rows, folder_id=finance_folder_id,
                                      book=book, owner_folder_id=finance_owner_folder_id, relocate=True, vault=logbook.vault)
                    continue
                values = [SHEET_HEADERS]
                for row in rows:
                    link = evidence_link(logbook.vault, caller, client, row, str(book['id']), owner_folder_id)
                    values.append([row.get('tanggal', ''), message_time(row), row.get('keterangan', ''),
                                   link, row.get('tipe', ''), chat_log(row)])
                if folder_id:
                    ident = client.ensure_book(book, owner_folder_id, f"{store.get_setting('logbook_instance_id')}:{book['id']}")
                    with store.db:
                        store.db.execute('UPDATE logbook_books SET spreadsheet_id=? WHERE id=?', (ident, book['id']))
                    client.write_sheet(ident, values, tab=None)
                else:
                    tab = f"Logbook {book['id']} - " + re.sub(r'[\[\]:*?/\\]', '_', book['name'])
                    client.write_sheet(sheet_id, values, tab=tab)
            with store.db:
                store.db.execute('BEGIN IMMEDIATE')
                unchanged = initial == snapshot()
                store.set_setting('logbook_dirty', '0' if unchanged else '1')
            store.set_setting('logbook_sync_error', '')
            store.set_setting('logbook_synced_at', datetime.now(timezone.utc).isoformat())
            ident = logbook.active(caller)['spreadsheet_id'] if folder_id else sheet_id
            return {'synced': unchanged, 'url': f'https://docs.google.com/spreadsheets/d/{ident}/edit'}
    except Exception:
        store.set_setting('logbook_dirty', '1')
        store.set_setting('logbook_sync_error', 'Sinkronisasi belum berhasil; data lokal aman.')
        return {'synced': False, 'reason': 'Sinkronisasi belum berhasil; data lokal aman dan akan dicoba kembali.'}


MONTH_NAMES = {
    '01': 'Januari', '02': 'Februari', '03': 'Maret', '04': 'April',
    '05': 'Mei', '06': 'Juni', '07': 'Juli', '08': 'Agustus',
    '09': 'September', '10': 'Oktober', '11': 'November', '12': 'Desember'
}
SHEET_HEADERS = ['tanggal', 'jam', 'keterangan', 'file', 'tipe', 'chatlog']
FINANCE_HEADERS = ['Tanggal', 'Jam', 'Tipe', 'Kategori', 'Nominal', 'Keterangan', 'File', 'chatlog']


def message_time(row):
    try:
        moment = datetime.fromisoformat(row.get('_message_at') or '')
        if moment.tzinfo:
            return moment.astimezone(timezone(timedelta(hours=7))).strftime('%H:%M:%S')
    except (ValueError, TypeError):
        pass
    return ''


def chat_log(row):
    if '_chat_log' in row:
        return '\n'.join(item['text'] for item in row['_chat_log'] if item.get('text'))
    legacy = row.get('berita', '')
    if re.match(r'^Nominal\s*:', legacy, re.IGNORECASE):
        parts = re.split(r'\s*\|\s*Ref:\s*', legacy, maxsplit=1, flags=re.IGNORECASE)
        return parts[1] if len(parts) == 2 else ''
    return legacy


def evidence_link(vault, caller, client, row, book_key, folder):
    # Legacy manual rows use vault_id=1 as a placeholder, never as real evidence.
    if ':manual:' in row.get('source', '') or not row.get('vault_id') or not folder:
        return ''
    if vault is None:
        raise ValueError('Vault bukti belum dikonfigurasi.')
    evidence = vault.get(caller, row['vault_id'])
    files = client.ensure_subfolder(folder, 'files')
    key = hashlib.sha256((book_key + ':' + row['source']).encode()).hexdigest()
    return client.upload_evidence(files, key, evidence)


def detect_category(keterangan='', berita='', tipe=''):
    text_content = f"{keterangan} {berita}".casefold()
    if any(k in text_content for k in [
        'makan', 'minum', 'kopi', 'ayam', 'dimsum', 'batagor', 'gc', 'nasi', 'mie', 'sate',
        'bakso', 'resto', 'kafe', 'cafe', 'snack', 'sarapan', 'lunch', 'dinner', 'roti', 'es '
    ]):
        return 'Makanan & Minuman'
    if any(k in text_content for k in [
        'bensin', 'pertalite', 'pertamax', 'gojek', 'goride', 'gocar', 'grab', 'maxim',
        'parkir', 'tol', 'kereta', 'krl', 'mrt', 'ojek', 'transport', 'verza'
    ]):
        return 'Transportasi'
    if any(k in text_content for k in [
        'listrik', 'pln', 'wifi', 'indihome', 'pulsa', 'kuota', 'air', 'pdam', 'tagihan',
        'iuran', 'kontrakan', 'kost', 'kos', 'sewa', 'langganan', 'subscription', 'icloud', 'netflix', 'spotify'
    ]):
        return 'Tagihan & Langganan'
    if any(k in text_content for k in [
        'belanja', 'indomaret', 'alfamart', 'supermarket', 'pasar', 'sabun', 'shampoo',
        'odol', 'deterjen', 'tisu', 'galon'
    ]):
        return 'Kebutuhan Harian'
    if any(k in text_content for k in [
        'obat', 'dokter', 'klinik', 'apotek', 'paracetamol', 'vitamin', 'sakit', 'rumahsakit', 'rs'
    ]):
        return 'Kesehatan'
    if any(k in text_content for k in [
        'buku', 'kuliah', 'ipb', 'semester', 'spp', 'ukt', 'kursus', 'ujian', 'print', 'fotokopi'
    ]):
        return 'Pendidikan'
    if any(k in text_content for k in [
        'nonton', 'bioskop', 'game', 'steam', 'topup', 'hiburan', 'liburan', 'jalan-jalan'
    ]):
        return 'Hiburan'
    if tipe == 'pemasukan':
        if any(k in text_content for k in ['gaji', 'honor', 'upah', 'salary']):
            return 'Gaji & Honor'
        if any(k in text_content for k in ['client', 'klien', 'proyek', 'freelance']):
            return 'Proyek & Klien'
        if any(k in text_content for k in ['cashback', 'refund', 'kembalian']):
            return 'Cashback & Refund'
        return 'Pemasukan Lain'
    return 'Lain-lain'


def extract_nominal(entry):
    if entry.get('nominal'):
        return str(entry['nominal'])
    berita = entry.get('berita') or ''
    m = re.search(r'Nominal:\s*(?:Rp\.?\s*)?([\d.,]+)', berita, re.IGNORECASE)
    if m:
        return 'Rp ' + m.group(1)
    ket = entry.get('keterangan') or ''
    m2 = re.search(r'\((?:Rp\.?\s*)?([\d.,]+)\)', ket, re.IGNORECASE)
    if m2:
        return 'Rp ' + m2.group(1)
    return str(ket)


def validate_email(email):
    if not isinstance(email, str) or len(email) > 254 or not re.fullmatch(
            r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?\.[a-zA-Z]{2,63}", email):
        raise ValueError('Alamat email tidak valid.')
    return email


def finance_target_folder(caller, client, book, folder_id, owner_folder_id=''):
    scope = (book or {}).get('name', '')
    scope = scope.removeprefix('Keuangan - ') if scope.startswith('Keuangan - ') else caller.chat_id
    if scope.endswith('@g.us'):
        return folder_id
    if caller.owner and scope == caller.chat_id and owner_folder_id:
        return owner_folder_id
    safe_scope = re.sub(r'[^a-zA-Z0-9_-]', '_', scope)
    return client.ensure_subfolder(folder_id, f"Keuangan - {safe_scope}")


def sync_user_finance(store, caller, client, entries, *, folder_id='', book=None, owner_folder_id='', relocate=False, vault=None):
    if not folder_id:
        raise ValueError('Folder Google Drive belum dikonfigurasi.')
    if not caller.chat_id:
        raise PermissionError('Scope user tidak valid.')
    now_year = datetime.now(timezone(timedelta(hours=7))).strftime('%Y')
    scope = (book or {}).get('name', '')
    scope = scope.removeprefix('Keuangan - ') if scope.startswith('Keuangan - ') else caller.chat_id
    safe_chat = re.sub(r'[^a-zA-Z0-9_-]', '_', scope)
    title = f"Keuangan {now_year} - {caller.chat_id.split('@')[0]}"
    spreadsheet_key = f"fin_{safe_chat}_{now_year}"
    target_folder_id = folder_id
    spreadsheet_id = (book or {}).get('spreadsheet_id', '')
    target_folder_id = finance_target_folder(caller, client, book, folder_id, owner_folder_id)
    if vault is not None and not scope.endswith('@g.us'):
        client.ensure_subfolder(target_folder_id, 'files')
    if spreadsheet_id and relocate:
        client.ensure_parent(spreadsheet_id, target_folder_id)

    if not spreadsheet_id:
        if book:
            spreadsheet_key += f"_book_{book['id']}"
            title = book['name']
        spreadsheet_id = client.ensure_finance_sheet(title, target_folder_id, spreadsheet_key)
        if book:
            with store.db:
                store.db.execute('UPDATE logbook_books SET spreadsheet_id=? WHERE id=?',
                                 (spreadsheet_id, book['id']))

    by_month = {}
    for entry in entries:
        tgl = (entry.get('tanggal') or '').strip()
        if len(tgl) >= 7 and tgl[4] == '-':
            month_key = tgl[5:7]
        elif len(tgl) >= 5 and '/' in tgl:
            parts = tgl.split('/')
            month_key = parts[1].zfill(2) if len(parts) >= 2 else datetime.now(timezone(timedelta(hours=7))).strftime('%m')
        else:
            month_key = datetime.now(timezone(timedelta(hours=7))).strftime('%m')
        tab_name = MONTH_NAMES.get(month_key, f"Bulan {month_key}")
        by_month.setdefault(tab_name, []).append(entry)

    if not by_month:
        cur_month = datetime.now(timezone(timedelta(hours=7))).strftime('%m')
        by_month[MONTH_NAMES.get(cur_month, f"Bulan {cur_month}")] = []

    all_rows = []
    for tab_name, items in by_month.items():
        rows = [FINANCE_HEADERS]
        for it in items:
            nominal_val = extract_nominal(it)
            cat_val = (it.get('kategori') or '').strip() or detect_category(it.get('keterangan', ''), it.get('berita', ''), it.get('tipe', ''))
            rows.append([
                it.get('tanggal', ''),
                message_time(it),
                it.get('tipe', ''),
                cat_val,
                nominal_val,
                it.get('keterangan', ''),
                evidence_link(vault, caller, client, it, spreadsheet_id, target_folder_id),
                chat_log(it)
            ])
        client.write_sheet(spreadsheet_id, rows, tab=tab_name)
        all_rows.extend(rows[1:])

    if book is not None:
        client.write_finance_summary(spreadsheet_id, [FINANCE_HEADERS] + all_rows)
    return f'https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit'
