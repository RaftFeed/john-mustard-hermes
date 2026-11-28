"""Manifest contract for the manifest-first plugin catalogue in plugins/."""

import sys
from pathlib import Path
import unittest

REPO = Path(__file__).parents[2]
PLUGINS = REPO / 'plugins'
REQUIRED = ('name', 'version', 'description', 'author', 'frozen')


def parse_manifest(text):
    """Minimal stdlib parser for the flat plugin.yaml shape (no PyYAML)."""
    data = {'tools': [], 'permissions': []}
    section = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith('#'):
            continue
        if not line.startswith((' ', '\t')):
            key, _, value = line.partition(':')
            key, value = key.strip(), value.strip()
            section = key
            if key in ('tools', 'permissions'):
                data[key] = []
            else:
                data[key] = value
            continue
        stripped = line.strip()
        if section == 'tools':
            if stripped.startswith('- '):
                key, _, value = stripped[2:].partition(':')
                data['tools'].append({key.strip(): value.strip()})
            elif ':' in stripped and data['tools']:
                key, _, value = stripped.partition(':')
                data['tools'][-1][key.strip()] = value.strip()
        elif section == 'permissions' and stripped.startswith('- '):
            data['permissions'].append(stripped[2:].strip())
    return data


def plugin_dirs():
    return sorted(path for path in PLUGINS.iterdir()
                  if path.is_dir() and not path.name.startswith('_'))


class PluginManifestTests(unittest.TestCase):
    def test_catalogue_is_not_empty(self):
        self.assertTrue(plugin_dirs(), 'expected official plugin manifests under plugins/')

    def test_every_plugin_has_manifest_and_readme(self):
        for directory in plugin_dirs():
            with self.subTest(plugin=directory.name):
                self.assertTrue((directory / 'plugin.yaml').is_file())
                self.assertTrue((directory / 'README.md').is_file())

    def test_required_keys_are_present(self):
        for directory in plugin_dirs():
            manifest = parse_manifest((directory / 'plugin.yaml').read_text(encoding='utf-8'))
            for key in REQUIRED:
                with self.subTest(plugin=directory.name, key=key):
                    self.assertTrue(manifest.get(key), f'{key} missing in {directory.name}')

    def test_official_plugins_are_frozen(self):
        for directory in plugin_dirs():
            manifest = parse_manifest((directory / 'plugin.yaml').read_text(encoding='utf-8'))
            with self.subTest(plugin=directory.name):
                self.assertEqual(manifest['frozen'], 'true')

    def test_native_tools_are_declared_by_the_runtime(self):
        runtime = (REPO / 'native/plugins/john/plugin.yaml').read_text(encoding='utf-8')
        commands = (REPO / 'src/commands.js').read_text(encoding='utf-8')
        for directory in plugin_dirs():
            manifest = parse_manifest((directory / 'plugin.yaml').read_text(encoding='utf-8'))
            for tool in manifest['tools']:
                if tool.get('type') != 'native':
                    continue
                name = tool.get('name', '')
                with self.subTest(plugin=directory.name, tool=name):
                    self.assertTrue(name in runtime or name in commands,
                                    f'{name} is not registered by the native runtime')

    def test_playground_inventory_exists(self):
        playground = PLUGINS / '_playground'
        self.assertTrue((playground / '_inventory.md').is_file())


if __name__ == '__main__':
    unittest.main()
