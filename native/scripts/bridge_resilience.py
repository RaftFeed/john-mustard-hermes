"""Harden upstream WhatsApp bridge.js against 405 stale WA version and transient media fetch failures."""

from pathlib import Path
import re

_OLD_VERSION_LINE = 'const getWAVersion = createVersionResolver(fetchLatestBaileysVersion);'
_NEW_VERSION_BLOCK = (
    'const getWAVersion = createVersionResolver(async () => {\n'
    '  try {\n'
    '    const live = await fetchLatestWaWebVersion();\n'
    '    if (live?.version) return live;\n'
    '  } catch {}\n'
    '  return fetchLatestBaileysVersion();\n'
    '});'
)

_OLD_DOWNLOAD_LINE = (
    "downloadMedia: async (mediaMsg) => downloadMediaMessage(mediaMsg, 'buffer', {}, "
    "{ logger, reuploadRequest: sock.updateMediaMessage }),"
)
_NEW_DOWNLOAD_BLOCK = (
    'downloadMedia: async (mediaMsg) => {\n'
    '          let lastErr;\n'
    '          for (let attempt = 0; attempt < 3; attempt++) {\n'
    '            try {\n'
    "              return await downloadMediaMessage(mediaMsg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });\n"
    '            } catch (err) {\n'
    '              lastErr = err;\n'
    '              if (attempt < 2) await new Promise((r) => setTimeout(r, attempt === 0 ? 400 : 1000));\n'
    '            }\n'
    '          }\n'
    '          throw lastErr;\n'
    '        },'
)

_IMPORT_RE = re.compile(r'(import\s*\{[^}]*\bfetchLatestBaileysVersion\b)([^}]*\}\s*from\s*[\'"]@whiskeysockets/baileys[\'"])')


def patch_bridge_source(text):
    """Return patched bridge.js text; idempotent when already patched."""
    updated = text
    if 'fetchLatestWaWebVersion' not in updated:
        updated = _IMPORT_RE.sub(r'\1, fetchLatestWaWebVersion\2', updated, count=1)
    if _OLD_VERSION_LINE in updated:
        updated = updated.replace(_OLD_VERSION_LINE, _NEW_VERSION_BLOCK, 1)
    if _OLD_DOWNLOAD_LINE in updated:
        updated = updated.replace(_OLD_DOWNLOAD_LINE, _NEW_DOWNLOAD_BLOCK, 1)
    return updated


def apply(source, backups):
    """Back up bridge.js bytes and apply WA version + media retry resilience."""
    bridge = Path(source) / 'scripts/whatsapp-bridge/bridge.js'
    if not bridge.is_file():
        return False
    original_bytes = bridge.read_bytes()
    original_text = original_bytes.decode('utf-8')
    patched_text = patch_bridge_source(original_text)
    if patched_text == original_text:
        return False
    backups.append((bridge, original_bytes))
    bridge.write_bytes(patched_text.encode('utf-8'))
    return True
