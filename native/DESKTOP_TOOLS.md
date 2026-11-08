# VPS owner tools

The owner profile enables browser, computer_use and code_execution alongside
existing terminal, file, web, vision/video analysis, TTS, skills, memory, session
search, cron, delegation, todo, clarification and John business tools. Restricted
WhatsApp chats retain only john, web, clarify and delegation.

On the current Ubuntu 22.04 ARM64 host, official Hermes installers provisioned
Chromium 145.0.7632.0 (revision 1208) and the Hermes-pinned cua-driver 0.21.0.
These are Hermes-managed binaries, not npm dependencies. Browser profiles are
private persistent directories for automation; personal cookies were not copied.
The installed vps-browser-desktop skill describes input verification and guards.

`scripts/desktop_runtime.py` wraps the gateway process, discovering DISPLAY,
XAUTHORITY and the desktop D-Bus address from a same-user local desktop session.
It does not assume uid 1000 or a fixed D-Bus socket. If the desktop session is
replaced, restart the gateways to discover its new environment. With no desktop,
the wrapper preserves the inherited environment for headless operation.

The live native dependency-runtime systemd override must wrap the committed
dependency-environment interpreter, rather than replacing it with base Python.
The generic hermes-gateway has its own desktop wrapper override. Do not overwrite
live deployment trees: other WhatsApp changes may not yet be in this checkout.

Verified: computer-use doctor, window/accessibility enumeration, screenshots and
auxiliary vision; browser navigation and text insertion via CDP. The harness
fill_input helper silently failed locally; the installed skill uses observed
state and CDP Input.insertText as a fallback. A native fixture click from a
non-interactive process was blocked by Hermes approval checks. Interactive
desktop input still needs an owner-approved gateway turn to verify end to end.

Image generation through `ag/gemini-3.1-flash-image` was verified with a real
generated PNG. The provider cache embeds this slash-containing model ID in the
filename; provisioning creates `cache/generated/images/openai_ag` accordingly.
Image editing, video generation, email/calendar, external MCPs and Kiro login
still need their own provider/account support and individual verification.
Enabling a toolset does not establish those integrations.
