"""Load the exact upstream contract under test, without downloading or changing it."""

import hashlib
import json
import os
from pathlib import Path
import sys
import unittest

LOCK = json.loads((Path(__file__).parents[1] / "upstream.lock.json").read_text())
# GitHub CI has no Hermes source: skip explicitly there, but still fail everywhere else.
if os.environ.get("JOHN_SKIP_HERMES_TESTS") == "1" and "HERMES_SOURCE" not in os.environ:
    raise unittest.SkipTest("needs the pinned Hermes source")
SOURCE = Path(os.environ["HERMES_SOURCE"]).resolve(strict=True)
for relative, expected in LOCK["contract_sha256"].items():
    actual = hashlib.sha256((SOURCE / relative).read_bytes()).hexdigest()
    if actual != expected:
        raise RuntimeError(f"Upstream contract differs from lock: {relative}")
sys.path.insert(0, str(SOURCE))
