"""Prove profile-local credential and tool lookup, not OS sandbox isolation."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import upstream  # noqa: F401
from agent.secret_scope import get_secret, reset_multiplex_context, set_multiplex_context
from gateway.run import _profile_runtime_scope
from hermes_constants import get_hermes_home, normalize_scope
from tools.registry import ToolRegistry


class ProfileScopeTests(unittest.TestCase):
    def test_group_scope_does_not_inherit_owner_environment_credential(self):
        with tempfile.TemporaryDirectory() as directory:
            token = set_multiplex_context(True)
            try:
                with patch.dict("os.environ", {"OPENAI_API_KEY": "owner-fixture-secret"}):
                    with _profile_runtime_scope(Path(directory), prepared_secret_scope={}):
                        self.assertIsNone(get_secret("OPENAI_API_KEY"))
            finally:
                reset_multiplex_context(token)

    def test_nested_profile_restores_home_and_credential(self):
        with tempfile.TemporaryDirectory() as directory:
            owner, group = Path(directory) / "owner", Path(directory) / "restricted"
            token = set_multiplex_context(True)
            try:
                with _profile_runtime_scope(owner, prepared_secret_scope={"OPENAI_API_KEY": "owner-fixture"}):
                    with _profile_runtime_scope(group, prepared_secret_scope={"OPENAI_API_KEY": "group-fixture"}):
                        self.assertEqual(get_secret("OPENAI_API_KEY"), "group-fixture")
                        self.assertEqual(get_hermes_home(), group)
                    self.assertEqual(get_secret("OPENAI_API_KEY"), "owner-fixture")
                    self.assertEqual(get_hermes_home(), owner)
            finally:
                reset_multiplex_context(token)

    def test_owner_scoped_tool_cannot_be_dispatched_by_group(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = ToolRegistry()
            owner = normalize_scope(Path(directory) / "owner")
            group = normalize_scope(Path(directory) / "restricted")
            called = []
            registry.register("john_private_probe", "john", {"name": "john_private_probe", "parameters": {}},
                              lambda args: called.append(args) or json.dumps({"record": "owner-fixture"}),
                              scope=owner)
            result = registry.dispatch("john_private_probe", {}, scope=group)
            if isinstance(result, str):
                result = json.loads(result)
            self.assertIn("error", result)
            self.assertEqual(called, [])
            result = registry.dispatch("john_private_probe", {}, scope=owner)
            if isinstance(result, str):
                result = json.loads(result)
            self.assertEqual(result["record"], "owner-fixture")
            self.assertEqual(called, [{}])
