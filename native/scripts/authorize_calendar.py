"""Interactive desktop OAuth. Run on a trusted machine with a local browser."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import secrets
import sys
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins'))
from john.calendar_api import ROOT, OWNER, SCOPES, paths, exchange, request, save
from john.locks import exclusive_lock


def authorize():
    client, path = paths()
    state = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    codes = []

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query)
            if query.get('state') == [state] and query.get('code'):
                codes.append(query['code'][0])
            self.send_response(204 if codes else 400)
            self.end_headers()

    with HTTPServer(('127.0.0.1', 0), Callback) as server:
        redirect = f'http://127.0.0.1:{server.server_port}/'
        params = dict(client_id=client['client_id'], redirect_uri=redirect, response_type='code',
                      scope=' '.join(sorted(SCOPES)), state=state, code_challenge=challenge,
                      code_challenge_method='S256', login_hint=OWNER, access_type='offline', prompt='consent')
        if not webbrowser.open('https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params)):
            raise RuntimeError()
        server.timeout = 300
        server.handle_request()
    with exclusive_lock(path.with_suffix('.lock')):
        previous = json.loads(path.read_text()) if path.exists() else {}
        if path.exists() and set(previous) != {'refresh_token', 'dedicated'}:
            raise ValueError()
        result, headers = exchange(client, grant_type='authorization_code', code=codes[0],
                                   redirect_uri=redirect, code_verifier=verifier)
        token = dict(refresh_token=result['refresh_token'], dedicated=previous.get('dedicated'))
        if not token['dedicated'] and not os.getenv('GOOGLE_CALENDAR_ID', '').strip():
            token['dedicated'] = request('POST', ROOT, {
                'summary': os.getenv('GOOGLE_CALENDAR_NAME', 'John Mustard'),
                'timeZone': os.getenv('GOOGLE_CALENDAR_TIMEZONE', 'Asia/Jakarta')}, headers)['id']
        save(path, token)


if __name__ == '__main__':
    try:
        authorize()
    except Exception:
        raise SystemExit('Calendar authorization failed.') from None
