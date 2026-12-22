"""Pluggable read-only email adapters (Python stdlib only).

Primary: GmailApiAdapter using strictly gmail.readonly OAuth2 scope.
Fallback: ImapAdapter using strictly EXAMINE (read-only) and BODY.PEEK[].
Includes deterministic parse_ics_attachment() helper (zero LLM cost).
"""

import base64
from datetime import datetime, timedelta, timezone
import email
from email.header import decode_header
from email.utils import parseaddr, parsedate_to_datetime
import imaplib
import json
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

from .email_privacy import clean_text, is_bulk_or_automated

WIB = timezone(timedelta(hours=7))

GMAIL_READONLY_SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'
GMAIL_API_BASE = 'https://gmail.googleapis.com/gmail/v1/users/me'
GOOGLE_TOKEN_URL = 'https://oauth2.googleapis.com/token'
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
HTTP_TIMEOUT_SECONDS = 15


def _decode_mime_header(value):
    if not value:
        return ''
    parts = []
    for chunk, charset in decode_header(str(value)):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(charset or 'utf-8', errors='replace'))
            except (LookupError, UnicodeError):
                parts.append(chunk.decode('utf-8', errors='replace'))
        else:
            parts.append(str(chunk))
    return ''.join(parts).strip()


def _parse_email_timestamp_ms(date_header, fallback_internal_ms=None):
    if fallback_internal_ms:
        try:
            return int(fallback_internal_ms)
        except (TypeError, ValueError):
            pass
    if date_header:
        try:
            dt = parsedate_to_datetime(str(date_header))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)
        except (TypeError, ValueError):
            pass
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _strip_html(html):
    text = re.sub(r'(?is)<(script|style)[^>]*>.*?</\1>', ' ', str(html or ''))
    text = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</li>|</tr>', '\n', text)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    return re.sub(r'[ \t]+', ' ', text).strip()


def _parse_ics_dt(raw_value, params=''):
    """Parse iCalendar DTSTART/DTEND into ISO 8601 +07:00 WIB string."""
    val = str(raw_value or '').strip()
    if not val:
        return None
    if re.fullmatch(r'\d{8}', val):
        dt = datetime.strptime(val, '%Y%m%d').replace(tzinfo=WIB)
        return dt.isoformat(timespec='seconds')
    m = re.fullmatch(r'(\d{8}T\d{6})(Z)?', val)
    if m:
        dt = datetime.strptime(m.group(1), '%Y%m%dT%H%M%S')
        if m.group(2) == 'Z':
            dt = dt.replace(tzinfo=timezone.utc).astimezone(WIB)
        else:
            p_upper = str(params or '').upper()
            if 'UTC' in p_upper or 'GMT' in p_upper:
                dt = dt.replace(tzinfo=timezone.utc).astimezone(WIB)
            else:
                # Default to WIB for Asia/Jakarta or floating local calendar invites
                dt = dt.replace(tzinfo=WIB)
        return dt.isoformat(timespec='seconds')
    return None


def _unescape_ics(value):
    return (
        str(value or '')
        .replace('\\n', '\n')
        .replace('\\N', '\n')
        .replace('\\,', ',')
        .replace('\\;', ';')
        .replace('\\\\', '\\')
    )


def parse_ics_attachment(raw_ics):
    """Deterministically parse .ics VEVENT blocks into structured dicts (zero LLM cost)."""
    text = raw_ics.decode('utf-8', errors='replace') if isinstance(raw_ics, (bytes, bytearray)) else str(raw_ics or '')
    # Unfold RFC 5545 folded lines (CRLF/LF followed by space or tab)
    text = re.sub(r'\r?\n[ \t]', '', text)
    lines = re.split(r'\r?\n', text)

    events = []
    current = None
    for line in lines:
        upper = line.upper()
        if upper == 'BEGIN:VEVENT':
            current = {}
            continue
        if upper == 'END:VEVENT':
            if current is not None:
                events.append({
                    'uid': current.get('uid', ''),
                    'summary': clean_text(current.get('summary', ''), 200),
                    'start_wib': current.get('start_wib'),
                    'end_wib': current.get('end_wib'),
                    'location': clean_text(current.get('location', ''), 200),
                    'url': current.get('url', ''),
                    'organizer': clean_text(current.get('organizer', ''), 160),
                    'description': clean_text(current.get('description', ''), 500),
                    'status': current.get('status', 'CONFIRMED').upper(),
                    'cancelled': current.get('status', '').upper() == 'CANCELLED',
                })
            current = None
            continue
        if current is None or ':' not in line:
            continue

        left, value = line.split(':', 1)
        if ';' in left:
            prop, params = left.split(';', 1)
        else:
            prop, params = left, ''
        prop = prop.upper().strip()
        value = _unescape_ics(value.strip())

        if prop == 'UID':
            current['uid'] = value
        elif prop == 'SUMMARY':
            current['summary'] = value
        elif prop == 'DTSTART':
            current['start_wib'] = _parse_ics_dt(value, params)
        elif prop == 'DTEND':
            current['end_wib'] = _parse_ics_dt(value, params)
        elif prop == 'LOCATION':
            current['location'] = value
        elif prop == 'URL':
            current['url'] = value
        elif prop == 'ORGANIZER':
            current['organizer'] = value.replace('mailto:', '').replace('MAILTO:', '').strip()
        elif prop == 'DESCRIPTION':
            current['description'] = value
        elif prop == 'STATUS':
            current['status'] = value.upper()

    return events


class EmailAdapter:
    """Base read-only interface for email providers."""

    provider = 'base'

    def fetch_new(self, cursor='', *, max_results=20):
        raise NotImplementedError

    def search_live(self, query, *, max_results=10):
        raise NotImplementedError

    def fetch_thread(self, thread_id):
        raise NotImplementedError

    def download_attachment(self, message_id, attachment_id):
        raise NotImplementedError

    def health_check(self):
        raise NotImplementedError


def _default_http_request(url, *, method='GET', headers=None, data=None, timeout=HTTP_TIMEOUT_SECONDS):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_ATTACHMENT_BYTES + 1024 * 1024)
        return resp.status, json.loads(raw.decode('utf-8'))


def _extract_gmail_body_and_attachments(payload):
    body_plain = []
    body_html = []
    attachments = []

    def _walk(part):
        mime = str(part.get('mimeType') or '').casefold()
        filename = str(part.get('filename') or '').strip()
        body = part.get('body') or {}
        data_b64 = body.get('data') or ''
        att_id = body.get('attachmentId') or ''
        size = int(body.get('size') or 0)

        if filename or mime in {'text/calendar', 'application/ics'} or att_id:
            att_entry = {
                'attachment_id': att_id,
                'filename': filename or ('invite.ics' if 'calendar' in mime or mime == 'application/ics' else 'attachment'),
                'mime_type': mime,
                'file_size': size,
            }
            if data_b64 and ('calendar' in mime or filename.casefold().endswith('.ics')):
                try:
                    att_entry['inline_bytes'] = base64.urlsafe_b64decode(data_b64 + '==')
                except Exception:
                    pass
            attachments.append(att_entry)
            return

        if data_b64:
            try:
                decoded = base64.urlsafe_b64decode(data_b64 + '==').decode('utf-8', errors='replace')
            except Exception:
                decoded = ''
            if mime == 'text/plain':
                body_plain.append(decoded)
            elif mime == 'text/html':
                body_html.append(decoded)

        for child in part.get('parts') or []:
            _walk(child)

    _walk(payload or {})
    text = '\n'.join(body_plain).strip()
    if not text and body_html:
        text = _strip_html('\n'.join(body_html))
    return text, attachments


def _headers_list_to_dict(headers_list):
    out = {}
    for h in headers_list or []:
        name = str(h.get('name') or '').strip()
        val = str(h.get('value') or '').strip()
        if name:
            out[name] = val
    return out


class GmailApiAdapter(EmailAdapter):
    """Read-only Gmail API adapter (enforces gmail.readonly OAuth2 scope)."""

    provider = 'gmail_api'

    def __init__(self, *, client_id, client_secret, refresh_token, email_address='',
                 access_token='', http_fn=None, token_url=GOOGLE_TOKEN_URL):
        self.client_id = str(client_id or '').strip()
        self.client_secret = str(client_secret or '').strip()
        self.refresh_token = str(refresh_token or '').strip()
        self.email_address = str(email_address or '').strip()
        self._access_token = str(access_token or '').strip()
        self._http = http_fn or _default_http_request
        self._token_url = token_url

    def _ensure_token(self):
        if self._access_token:
            return self._access_token
        if not (self.client_id and self.client_secret and self.refresh_token):
            raise ValueError('Kredensial OAuth2 Gmail tidak lengkap.')
        form = urllib.parse.urlencode({
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'refresh_token': self.refresh_token,
            'grant_type': 'refresh_token',
        }).encode('utf-8')
        status, payload = self._http(
            self._token_url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            data=form,
        )
        if status >= 400 or not isinstance(payload, dict) or not payload.get('access_token'):
            raise RuntimeError(f'Gagal refresh token Gmail API (HTTP {status}).')
        self._access_token = str(payload['access_token'])
        return self._access_token

    def _api_get(self, path, params=None):
        token = self._ensure_token()
        url = f'{GMAIL_API_BASE}/{path.lstrip("/")}'
        if params:
            url += '?' + urllib.parse.urlencode(params, doseq=True)
        status, payload = self._http(url, method='GET', headers={'Authorization': f'Bearer {token}'})
        if status == 401 and self.refresh_token:
            self._access_token = ''
            token = self._ensure_token()
            status, payload = self._http(url, method='GET', headers={'Authorization': f'Bearer {token}'})
        if status >= 400:
            raise RuntimeError(f'Gmail API error HTTP {status} pada {path}.')
        return payload if isinstance(payload, dict) else {}

    def _normalize_message(self, raw_msg):
        payload = raw_msg.get('payload') or {}
        headers = _headers_list_to_dict(payload.get('headers'))
        norm_h = {k.casefold(): v for k, v in headers.items()}
        sender_name, sender_email = parseaddr(norm_h.get('from', ''))
        subject = _decode_mime_header(norm_h.get('subject', ''))
        body_text, attachments = _extract_gmail_body_and_attachments(payload)
        labels = [str(x).upper() for x in (raw_msg.get('labelIds') or [])]
        if any(lbl in {'SPAM', 'TRASH', 'CATEGORY_PROMOTIONS', 'CATEGORY_SOCIAL'} for lbl in labels):
            category = 'skipped'
        else:
            category = 'primary'
        return {
            'message_id': str(raw_msg.get('id') or '').strip(),
            'thread_id': str(raw_msg.get('threadId') or '').strip(),
            'sender_name': _decode_mime_header(sender_name),
            'sender_email': sender_email.strip().casefold(),
            'subject': subject,
            'received_at': _parse_email_timestamp_ms(norm_h.get('date', ''), raw_msg.get('internalDate')),
            'body_text': body_text,
            'snippet': clean_text(raw_msg.get('snippet') or body_text, 280),
            'headers': headers,
            'category': category,
            'is_bulk': is_bulk_or_automated(headers),
            'attachments': attachments,
            'has_attachments': bool(attachments),
            'history_id': str(raw_msg.get('historyId') or ''),
        }

    def fetch_new(self, cursor='', *, max_results=20):
        safe_max = max(1, min(50, int(max_results or 20)))
        msg_ids = []
        new_cursor = str(cursor or '').strip()

        if new_cursor:
            try:
                hist = self._api_get('history', {
                    'startHistoryId': new_cursor,
                    'historyTypes': ['messageAdded'],
                    'labelId': 'INBOX',
                })
                for rec in hist.get('history') or []:
                    for added in rec.get('messagesAdded') or []:
                        mid = str((added.get('message') or {}).get('id') or '').strip()
                        if mid and mid not in msg_ids:
                            msg_ids.append(mid)
                if hist.get('historyId'):
                    new_cursor = str(hist['historyId'])
            except RuntimeError:
                # historyId expired (404) -> fall back to fresh primary list
                msg_ids = []
                new_cursor = ''

        if not cursor or not new_cursor:
            listing = self._api_get('messages', {
                'q': 'category:primary -in:spam -in:trash',
                'maxResults': safe_max,
            })
            for item in listing.get('messages') or []:
                mid = str(item.get('id') or '').strip()
                if mid and mid not in msg_ids:
                    msg_ids.append(mid)
            profile = self._api_get('profile')
            if profile.get('historyId'):
                new_cursor = str(profile['historyId'])

        messages = []
        for mid in msg_ids[:safe_max]:
            raw = self._api_get(f'messages/{urllib.parse.quote(mid)}', {'format': 'full'})
            norm = self._normalize_message(raw)
            if norm['category'] == 'skipped' or norm['is_bulk']:
                continue
            messages.append(norm)
        return {'messages': messages, 'next_cursor': new_cursor}

    def search_live(self, query, *, max_results=10):
        safe_max = max(1, min(25, int(max_results or 10)))
        q = f'{str(query or "").strip()} -in:spam -in:trash'.strip()
        listing = self._api_get('messages', {'q': q, 'maxResults': safe_max})
        out = []
        for item in listing.get('messages') or []:
            mid = str(item.get('id') or '').strip()
            if not mid:
                continue
            raw = self._api_get(f'messages/{urllib.parse.quote(mid)}', {'format': 'full'})
            out.append(self._normalize_message(raw))
        return out

    def fetch_thread(self, thread_id):
        tid = str(thread_id or '').strip()
        if not tid:
            return []
        raw = self._api_get(f'threads/{urllib.parse.quote(tid)}', {'format': 'full'})
        return [self._normalize_message(m) for m in (raw.get('messages') or [])]

    def download_attachment(self, message_id, attachment_id):
        mid = str(message_id or '').strip()
        aid = str(attachment_id or '').strip()
        if not mid or not aid:
            raise ValueError('message_id dan attachment_id wajib diisi.')
        payload = self._api_get(
            f'messages/{urllib.parse.quote(mid)}/attachments/{urllib.parse.quote(aid)}'
        )
        size = int(payload.get('size') or 0)
        if size > MAX_ATTACHMENT_BYTES:
            raise ValueError(f'Lampiran melebihi batas {MAX_ATTACHMENT_BYTES} byte.')
        data_b64 = payload.get('data') or ''
        if not data_b64:
            return b''
        raw = base64.urlsafe_b64decode(data_b64 + '==')
        if len(raw) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f'Lampiran melebihi batas {MAX_ATTACHMENT_BYTES} byte.')
        return raw

    def health_check(self):
        profile = self._api_get('profile')
        return {
            'ok': True,
            'provider': self.provider,
            'read_only': True,
            'scope': GMAIL_READONLY_SCOPE,
            'email_address': profile.get('emailAddress') or self.email_address,
            'history_id': str(profile.get('historyId') or ''),
        }


def _parse_rfc822_message(raw_bytes, *, fallback_id=''):
    msg = email.message_from_bytes(raw_bytes)
    headers = {k: str(v) for k, v in msg.items()}
    norm_h = {k.casefold(): v for k, v in headers.items()}
    sender_name, sender_email = parseaddr(norm_h.get('from', ''))
    subject = _decode_mime_header(norm_h.get('subject', ''))
    message_id = (norm_h.get('message-id', '') or fallback_id).strip().strip('<>')
    thread_id = (norm_h.get('references', '') or norm_h.get('in-reply-to', '') or message_id).split()[0].strip('<>')

    body_plain = []
    body_html = []
    attachments = []
    part_index = 0
    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            part_index += 1
            mime = str(part.get_content_type() or '').casefold()
            disp = str(part.get('Content-Disposition') or '').casefold()
            filename = _decode_mime_header(part.get_filename() or '')
            payload = part.get_payload(decode=True) or b''
            if 'attachment' in disp or filename or mime in {'text/calendar', 'application/ics'}:
                att = {
                    'attachment_id': str(part_index),
                    'filename': filename or ('invite.ics' if 'calendar' in mime or mime == 'application/ics' else f'part-{part_index}'),
                    'mime_type': mime,
                    'file_size': len(payload),
                }
                if payload and ('calendar' in mime or filename.casefold().endswith('.ics')):
                    att['inline_bytes'] = payload
                attachments.append(att)
            elif mime == 'text/plain':
                charset = part.get_content_charset() or 'utf-8'
                body_plain.append(payload.decode(charset, errors='replace'))
            elif mime == 'text/html':
                charset = part.get_content_charset() or 'utf-8'
                body_html.append(payload.decode(charset, errors='replace'))
    else:
        payload = msg.get_payload(decode=True) or b''
        charset = msg.get_content_charset() or 'utf-8'
        decoded = payload.decode(charset, errors='replace')
        if str(msg.get_content_type() or '').casefold() == 'text/html':
            body_html.append(decoded)
        else:
            body_plain.append(decoded)

    body_text = '\n'.join(body_plain).strip()
    if not body_text and body_html:
        body_text = _strip_html('\n'.join(body_html))

    return {
        'message_id': message_id,
        'thread_id': thread_id,
        'sender_name': _decode_mime_header(sender_name),
        'sender_email': sender_email.strip().casefold(),
        'subject': subject,
        'received_at': _parse_email_timestamp_ms(norm_h.get('date', '')),
        'body_text': body_text,
        'snippet': clean_text(body_text, 280),
        'headers': headers,
        'category': 'primary',
        'is_bulk': is_bulk_or_automated(headers),
        'attachments': attachments,
        'has_attachments': bool(attachments),
    }


class ImapAdapter(EmailAdapter):
    """Strict read-only IMAP adapter: EXAMINE + BODY.PEEK[] only."""

    provider = 'imap'

    def __init__(self, *, host, port=993, username='', password='', mailbox='INBOX',
                 imap_factory=None):
        self.host = str(host or 'imap.gmail.com').strip()
        self.port = int(port or 993)
        self.username = str(username or '').strip()
        self.password = str(password or '')
        self.mailbox = str(mailbox or 'INBOX').strip()
        self._imap_factory = imap_factory or imaplib.IMAP4_SSL

    def _connect_readonly(self):
        conn = self._imap_factory(self.host, self.port)
        conn.login(self.username, self.password)
        # Strict read-only: select(..., readonly=True) issues IMAP EXAMINE.
        status, _ = conn.select(self.mailbox, readonly=True)
        if status != 'OK':
            try:
                conn.logout()
            except Exception:
                pass
            raise RuntimeError(f'Gagal membuka mailbox {self.mailbox} dalam mode read-only (EXAMINE).')
        return conn

    def _uid_search(self, conn, criteria):
        try:
            status, data = conn.uid('SEARCH', None, criteria)
            if status == 'OK' and data and data[0]:
                return [x.decode('ascii', errors='ignore') for x in data[0].split() if x]
        except Exception:
            pass
        return []

    def _fetch_peek(self, conn, uid):
        # Strict read-only fetch: BODY.PEEK[] never sets \Seen flag.
        status, data = conn.uid('FETCH', str(uid), '(BODY.PEEK[])')
        if status != 'OK' or not data:
            return b''
        for item in data:
            if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                return bytes(item[1])
        return b''

    def fetch_new(self, cursor='', *, max_results=20):
        safe_max = max(1, min(50, int(max_results or 20)))
        conn = self._connect_readonly()
        try:
            uids = self._uid_search(conn, 'X-GM-RAW "category:primary"')
            if not uids:
                uids = self._uid_search(conn, 'ALL')
            last_uid = int(cursor) if str(cursor or '').isdigit() else 0
            if last_uid > 0:
                uids = [u for u in uids if u.isdigit() and int(u) > last_uid]
            selected = uids[-safe_max:]
            messages = []
            max_seen = last_uid
            for uid in selected:
                if uid.isdigit():
                    max_seen = max(max_seen, int(uid))
                raw = self._fetch_peek(conn, uid)
                if not raw:
                    continue
                norm = _parse_rfc822_message(raw, fallback_id=f'imap-{self.username}-{uid}')
                norm['imap_uid'] = uid
                if norm['is_bulk']:
                    continue
                messages.append(norm)
            return {'messages': messages, 'next_cursor': str(max_seen) if max_seen > 0 else ''}
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def search_live(self, query, *, max_results=10):
        safe_max = max(1, min(25, int(max_results or 10)))
        q = str(query or '').replace('"', '').strip()
        if not q:
            return []
        conn = self._connect_readonly()
        try:
            uids = self._uid_search(conn, f'X-GM-RAW "{q}"')
            if not uids:
                uids = self._uid_search(conn, f'(TEXT "{q}")')
            out = []
            for uid in uids[-safe_max:]:
                raw = self._fetch_peek(conn, uid)
                if not raw:
                    continue
                norm = _parse_rfc822_message(raw, fallback_id=f'imap-{self.username}-{uid}')
                norm['imap_uid'] = uid
                out.append(norm)
            return out
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def fetch_thread(self, thread_id):
        tid = str(thread_id or '').replace('"', '').strip()
        if not tid:
            return []
        conn = self._connect_readonly()
        try:
            uids = self._uid_search(conn, f'(HEADER References "{tid}")')
            if not uids:
                uids = self._uid_search(conn, f'(HEADER Message-ID "{tid}")')
            out = []
            for uid in uids[:20]:
                raw = self._fetch_peek(conn, uid)
                if raw:
                    out.append(_parse_rfc822_message(raw, fallback_id=f'imap-{self.username}-{uid}'))
            return out
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def download_attachment(self, message_id, attachment_id):
        conn = self._connect_readonly()
        try:
            uid = str(message_id or '').strip()
            if not uid.isdigit():
                found = self._uid_search(conn, f'(HEADER Message-ID "{uid}")')
                uid = found[0] if found else ''
            if not uid:
                return b''
            raw = self._fetch_peek(conn, uid)
            if not raw:
                return b''
            msg = email.message_from_bytes(raw)
            part_index = 0
            target_idx = int(attachment_id) if str(attachment_id).isdigit() else -1
            for part in msg.walk():
                if part.is_multipart():
                    continue
                part_index += 1
                if part_index == target_idx:
                    payload = part.get_payload(decode=True) or b''
                    if len(payload) > MAX_ATTACHMENT_BYTES:
                        raise ValueError(f'Lampiran melebihi batas {MAX_ATTACHMENT_BYTES} byte.')
                    return payload
            return b''
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def health_check(self):
        conn = self._connect_readonly()
        try:
            status, _ = conn.noop()
            return {
                'ok': status == 'OK',
                'provider': self.provider,
                'read_only': True,
                'host': self.host,
                'email_address': self.username,
            }
        finally:
            try:
                conn.logout()
            except Exception:
                pass


def load_account_secret(secrets_dir, label):
    """Load private account credential JSON from secrets_dir/<label>.json."""
    safe_label = re.sub(r'[^a-zA-Z0-9_-]+', '_', str(label or '').strip()).casefold()
    path = Path(secrets_dir) / f'{safe_label}.json'
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def build_adapter(secret_data, *, http_fn=None, imap_factory=None):
    """Construct the matching read-only adapter from stored account secret JSON."""
    if not isinstance(secret_data, dict):
        raise ValueError('Konfigurasi akun email tidak valid.')
    provider = str(secret_data.get('provider') or '').strip().casefold()
    if provider == 'gmail_api':
        return GmailApiAdapter(
            client_id=secret_data.get('client_id', ''),
            client_secret=secret_data.get('client_secret', ''),
            refresh_token=secret_data.get('refresh_token', ''),
            email_address=secret_data.get('email_address', ''),
            access_token=secret_data.get('access_token', ''),
            http_fn=http_fn,
        )
    if provider == 'imap':
        return ImapAdapter(
            host=secret_data.get('host', 'imap.gmail.com'),
            port=int(secret_data.get('port', 993)),
            username=secret_data.get('username') or secret_data.get('email_address', ''),
            password=secret_data.get('password', ''),
            mailbox=secret_data.get('mailbox', 'INBOX'),
            imap_factory=imap_factory,
        )
    raise ValueError(f'Provider email tidak dikenal: {provider}')
