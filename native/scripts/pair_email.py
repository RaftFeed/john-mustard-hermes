"""One-time interactive SSH pairing helper for read-only multi-account email.

Stores OAuth2 tokens / IMAP App Passwords outside Git with mode 0o600 in
~/.local/share/john-native/email/accounts/<label>.json and registers the
account in isolated email.db.
"""

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import sys

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / 'plugins'
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from john.email_adapters import GMAIL_READONLY_SCOPE, build_adapter  # noqa: E402
from john.email_store import EmailStore, _chmod_private, resolve_email_config  # noqa: E402


def _default_email_dir():
    return Path.home() / '.local' / 'share' / 'john-native' / 'email'


def save_account_secret(secrets_dir, label, payload):
    safe_label = re.sub(r'[^a-zA-Z0-9_-]+', '_', str(label or '').strip()).casefold()
    if not safe_label:
        raise ValueError('Label akun tidak valid.')
    target_dir = Path(secrets_dir)
    target_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    _chmod_private(target_dir, 0o700)
    target = target_dir / f'{safe_label}.json'
    tmp = target.with_suffix('.json.new')
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    _chmod_private(tmp, 0o600)
    tmp.replace(target)
    _chmod_private(target, 0o600)
    return target


def pair_account(label, provider, email_address, *, email_dir=None, secret_payload=None,
                 verify=True, http_fn=None, imap_factory=None):
    cfg = resolve_email_config(email_dir=email_dir or _default_email_dir())
    if secret_payload is None:
        if provider == 'gmail_api':
            print(f'Authorize OAuth2 with read-only scope: {GMAIL_READONLY_SCOPE}')
            print('Switch OAuth consent screen to "In Production" so refresh tokens do not expire after 7 days.')
            client_id = input('Client ID: ').strip()
            client_secret = getpass.getpass('Client Secret: ').strip()
            refresh_token = getpass.getpass('Refresh Token: ').strip()
            secret_payload = {
                'provider': 'gmail_api',
                'email_address': email_address,
                'scope': GMAIL_READONLY_SCOPE,
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
            }
        elif provider == 'imap':
            host = input('IMAP Host [imap.gmail.com]: ').strip() or 'imap.gmail.com'
            port_raw = input('IMAP Port [993]: ').strip() or '993'
            password = getpass.getpass('App Password: ').strip()
            secret_payload = {
                'provider': 'imap',
                'email_address': email_address,
                'username': email_address,
                'host': host,
                'port': int(port_raw),
                'password': password,
                'mailbox': 'INBOX',
            }
        else:
            raise ValueError(f'Provider tidak dikenal: {provider}')

    health = None
    if verify:
        adapter = build_adapter(secret_payload, http_fn=http_fn, imap_factory=imap_factory)
        health = adapter.health_check()
        if not health.get('ok'):
            raise RuntimeError(f'Health check gagal untuk {label}: {health}')

    secret_path = save_account_secret(cfg['secrets_dir'], label, secret_payload)
    store = EmailStore(cfg['db_path'])
    try:
        account = store.upsert_account(
            label=label,
            provider=provider,
            email_address=email_address,
            enabled=True,
        )
    finally:
        store.close()
    return {
        'account': account,
        'secret_path': str(secret_path),
        'health': health,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Pair read-only email account for John Mustard.')
    parser.add_argument('--label', required=True, help='Account label, e.g. gmail_personal or ipb_campus')
    parser.add_argument('--provider', required=True, choices=['gmail_api', 'imap'])
    parser.add_argument('--email', required=True, help='Email address')
    parser.add_argument('--email-dir', default='', help='Override email storage dir')
    parser.add_argument('--skip-verify', action='store_true', help='Skip live health check')
    args = parser.parse_args(argv)

    result = pair_account(
        args.label,
        args.provider,
        args.email,
        email_dir=args.email_dir or None,
        verify=not args.skip_verify,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
