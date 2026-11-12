"""Explicit activation helper: change only model.default using native setter."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


def apply(root):
    root = Path(root).resolve(strict=True)
    source = root / 'hermes-source'
    program = ('import sys;sys.path.insert(0,sys.argv[1]);import hermes_bootstrap;'
               'from hermes_cli.config import set_config_value;'
               'set_config_value("model.default","ag/gemini-3.8-flash-low")')
    for home in [root / 'home', root / 'home/profiles/owner']:
        if not (home / 'config.yaml').is_file():
            raise ValueError('Both existing profiles required')
    for home in [root / 'home', root / 'home/profiles/owner']:
        subprocess.run([sys.executable, '-c', program, str(source)], check=True,
                       env={**os.environ, 'HERMES_HOME': str(home)}, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    apply(parser.parse_args().root)
