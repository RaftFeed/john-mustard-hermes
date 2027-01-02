"""Owner OAuth and Calendar v3 transport. Never follow redirects with bearer headers."""
from functools import cached_property
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, urlencode

from .locks import exclusive_lock
from .sheets import google_request

OWNER = 'rafidharsyahh@gmail.com'
AUTH = 'https://www.googleapis.com/auth/'
SCOPES = {AUTH + name for name in ('calendar.events', 'calendar.app.created', 'userinfo.email')}
ROOT = 'https://www.googleapis.com/calendar/v3/calendars'
TOKEN_ENDPOINT = 'https://oauth2.googleapis.com/token'


class CalendarError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(f'Calendar HTTP {status}')


def request(method, url, data=None, headers=None):
    try:
        return google_request(method, url, data, headers)
    except RuntimeError as exc:
        match = re.fullmatch(r'Google HTTP (\d+)', str(exc))
        raise CalendarError(int(match[1]) if match else 0) from None
    except Exception:
        raise CalendarError(0) from None


def paths():
    client, token = (Path(os.environ['GOOGLE_CALENDAR_' + key]) for key in ('CREDENTIALS', 'TOKEN'))
    repo = Path(__file__).resolve().parents[3]
    for path in (client, token):
        if (not path.is_absolute() or path.is_symlink()
                or ((repo / 'native/plugins/john').is_dir() and path.resolve().is_relative_to(repo))
                or path.suffix != '.json'):
            raise ValueError('Use external private JSON paths')
    if client.resolve() == token.resolve() or token.parent.stat().st_mode & 0o077:
        raise ValueError('Use a separate private token directory')
    if token.exists() and token.stat().st_mode & 0o077:
        raise PermissionError('Unsafe token permissions')
    config = json.loads(client.read_text())['installed']
    return {k: config[k] for k in ('client_id', 'client_secret')}, token


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w') as stream:
        try:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def exchange(client, **grant):
    result = request('POST', TOKEN_ENDPOINT, urlencode({**client, **grant}),
                     {'Content-Type': 'application/x-www-form-urlencoded'})
    if not SCOPES.issubset(result.get('scope', '').split()):
        raise PermissionError('Calendar scopes missing')
    headers = {'Authorization': 'Bearer ' + result['access_token']}
    identity = request('GET', 'https://www.googleapis.com/oauth2/v2/userinfo', None, headers)
    if identity.get('email') != OWNER or identity.get('verified_email') is not True:
        raise PermissionError('Wrong account')
    return result, headers


def refresh():
    client, path = paths()
    with exclusive_lock(path.with_suffix('.lock')):
        token = json.loads(path.read_text())
        result, headers = exchange(client, grant_type='refresh_token', refresh_token=token['refresh_token'])
        if result.get('refresh_token'):
            save(path, {**token, 'refresh_token': result['refresh_token']})
    return headers


def connect():
    # Defer the network refresh until after pending native reminders are repaired.
    _, path = paths()
    token = json.loads(path.read_text())
    if set(token) != {'refresh_token', 'dedicated'}:
        raise ValueError('Invalid Calendar token file')
    configured = os.getenv('GOOGLE_CALENDAR_ID', '').strip()
    calendar = configured or token['dedicated']
    if not calendar or not configured and calendar in ('primary', OWNER):
        raise ValueError('Calendar missing')
    return CalendarAPI(OWNER if calendar == 'primary' else calendar, None, not configured)


class CalendarAPI:
    def __init__(self, calendar, headers, dedicated=False):
        self.calendar = calendar
        self._headers = headers
        self.dedicated = dedicated
        self.url = ROOT + '/' + quote(calendar, safe='') + '/events'

    @cached_property
    def headers(self):
        return refresh() if self._headers is None else self._headers

    def validate(self):
        page = request('GET', self.url + '?maxResults=1&fields=accessRole', None, self.headers)
        if page.get('accessRole') != 'owner':
            raise PermissionError('Owner calendar required')

    def changes(self, token):
        params = {'showDeleted': 'true', 'singleEvents': 'false', 'maxResults': 250,
                  'fields': 'accessRole,nextPageToken,nextSyncToken,items(id,status,etag,created,eventType,'
                            'recurringEventId,summary,description,start,end,recurrence,extendedProperties/private)'}
        if token:
            params['syncToken'] = token
        events = {}
        while True:
            page = request('GET', self.url + '?' + urlencode(params), None, self.headers)
            if page.get('accessRole') != 'owner':
                raise PermissionError('Owner calendar required')
            events.update((item['id'], item) for item in page.get('items', []))
            if not page.get('nextPageToken'):
                return events, page['nextSyncToken']
            params['pageToken'] = page['nextPageToken']

    def get(self, key):
        try:
            return request('GET', self.url + '/' + quote(key, safe=''), None, self.headers)
        except CalendarError as exc:
            if exc.status == 410:
                return {'id': key, 'status': 'cancelled'}
            raise

    def write(self, key, body, etag):
        if not etag:
            if not body:
                raise ValueError('Missing ETag')
            return request('POST', self.url + '?sendUpdates=none', dict(body, id=key), self.headers)
        return request('PATCH' if body else 'DELETE', self.url + '/' + quote(key, safe='') +
                       '?sendUpdates=none', body, dict(self.headers, **{'If-Match': etag}))
