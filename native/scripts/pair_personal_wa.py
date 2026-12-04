"""One-time interactive SSH helper to pair personal WA (#1) in read-only mode."""

import argparse
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys


def prepare_personal_wa_dirs(root, *, install_unit=False, home_dir=None, repo_root=None):
    """Create isolated personal-wa directories, 0o600 API token, and optional unit file."""
    root_path = Path(root).expanduser().resolve()
    data_dir = root_path / 'personal-wa'
    session_dir = data_dir / 'session'
    tmp_dir = data_dir / 'tmp'
    for directory in (data_dir, session_dir, tmp_dir):
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        if os.name != 'nt':
            os.chmod(directory, 0o700)

    token_path = data_dir / 'api.token'
    if token_path.is_file():
        token = token_path.read_text(encoding='utf-8').strip()
    else:
        token = ''
    if not token:
        token = secrets.token_hex(32)
        tmp_token = token_path.with_suffix('.token.tmp')
        tmp_token.write_text(f'{token}\n', encoding='utf-8')
        if os.name != 'nt':
            os.chmod(tmp_token, 0o600)
        tmp_token.replace(token_path)
    elif os.name != 'nt':
        os.chmod(token_path, 0o600)

    unit_dest = None
    if install_unit:
        base_repo = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
        unit_src = base_repo / 'native' / 'host' / 'john-personal-wa.service'
        if not unit_src.is_file():
            raise FileNotFoundError(f'Service unit template not found: {unit_src}')
        user_home = Path(home_dir) if home_dir else Path.home()
        unit_dest = user_home / '.config' / 'systemd' / 'user' / 'john-personal-wa.service'
        unit_dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(unit_src, unit_dest)
        if os.name != 'nt':
            os.chmod(unit_dest, 0o644)

    return {
        'root': root_path,
        'data_dir': data_dir,
        'session_dir': session_dir,
        'tmp_dir': tmp_dir,
        'token_path': token_path,
        'token': token,
        'unit_path': unit_dest,
    }


def resolve_listener_script(root, repo_root=None):
    root_path = Path(root).expanduser().resolve()
    active = root_path / 'code' / 'native' / 'personal_wa' / 'listener.mjs'
    if active.is_file():
        return active
    base_repo = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
    local = base_repo / 'native' / 'personal_wa' / 'listener.mjs'
    if local.is_file():
        return local
    raise FileNotFoundError('listener.mjs tidak ditemukan di active release maupun repo.')


def build_pair_command(listener_path, data_dir, *, mode='qr', phone='', node_bin='node'):
    cmd = [node_bin, str(listener_path), '--pair', '--data-dir', str(data_dir)]
    if mode == 'pairing-code':
        digits = re.sub(r'\D', '', str(phone or ''))
        if not re.fullmatch(r'\d{6,20}', digits):
            raise ValueError('Nomor telepon wajib diisi (format internasional, mis. 62812...) untuk mode pairing-code.')
        cmd.extend(['--phone', digits])
    return cmd


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=str(Path.home() / '.local' / 'share' / 'john-native'))
    parser.add_argument('--mode', choices=('qr', 'pairing-code'), default='qr')
    parser.add_argument('--phone', default='')
    parser.add_argument('--install-unit', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)

    prepared = prepare_personal_wa_dirs(args.root, install_unit=args.install_unit)
    listener_path = resolve_listener_script(prepared['root'])
    bundled_node = prepared['root'] / 'bin' / 'node'
    node_bin = str(bundled_node) if bundled_node.is_file() else 'node'
    cmd = build_pair_command(listener_path, prepared['data_dir'], mode=args.mode, phone=args.phone, node_bin=node_bin)

    env = dict(os.environ)
    hermes_source = prepared['root'] / 'hermes-source'
    if hermes_source.is_dir():
        env.setdefault('JOHN_HERMES_SOURCE', str(hermes_source))
    env['JOHN_PERSONAL_WA_DIR'] = str(prepared['data_dir'])

    if args.dry_run:
        print('Prepared personal-wa directory:', prepared['data_dir'])
        print('API token path:', prepared['token_path'])
        if prepared['unit_path']:
            print('Installed unit:', prepared['unit_path'])
        print('Command:', ' '.join(cmd))
        return 0

    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        return proc.returncode

    print('\nPairing selesai. Jalankan langkah berikut untuk mengaktifkan listener read-only:')
    print('  systemctl --user daemon-reload')
    print('  systemctl --user enable --now john-personal-wa')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
