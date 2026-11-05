"""Share verified owner alias mappings across a shared bot's routed profile."""
import json
from pathlib import Path
import re


def link_owner_mapping(home, phone):
    home = Path(home).resolve()
    if not re.fullmatch(r'\d{5,20}', phone):
        raise ValueError('Owner phone is invalid.')
    source = home / 'platforms/whatsapp/session'
    forward = source / f'lid-mapping-{phone}.json'
    lid = str(json.loads(forward.read_text())).split('@')[0]
    if not re.fullmatch(r'\d{5,20}', lid):
        raise ValueError('Transport LID is invalid.')
    reverse = source / f'lid-mapping-{lid}_reverse.json'
    if str(json.loads(reverse.read_text())).split('@')[0] != phone:
        raise ValueError('Owner transport mapping is not bidirectionally verified.')
    target = home / 'profiles/owner/platforms/whatsapp/session'
    target.mkdir(parents=True, mode=0o700, exist_ok=True)
    for original in (forward, reverse):
        destination = target / original.name
        if destination.is_symlink():
            if destination.resolve() != original.resolve():
                raise ValueError('Owner mapping link points to an unexpected source.')
        elif destination.exists():
            if json.loads(destination.read_text()) != json.loads(original.read_text()):
                raise ValueError('Owner profile has a conflicting transport mapping.')
        else:
            destination.symlink_to(original)
    return {'verified_mapping_links': 2}
