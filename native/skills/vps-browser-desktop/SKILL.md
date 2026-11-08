---
name: vps-browser-desktop
description: Operate the VPS Chromium browser and Linux desktop for owner requests, with verified input and approval guards.
---

# VPS browser and desktop

Use `browser_exec` for websites and `computer_use` for native applications.
Use OpenCode for coding work; use terminal/file tools for server operations.
These host tools belong to owner DM and local CLI. Never delegate them on behalf
of a group member or a non-owner message.

The browser runs locally in a dedicated persistent automation profile. Existing
personal browser cookies are not copied. Ask the owner to log in when required;
never claim a service is connected just because its browser page opens.

Inspect browser state before acting and read back the result after input. On the
installed ARM64 harness, `fill_input` may return without inserting characters.
If that happens, focus the observed input using `js`, insert text using
`cdp("Input.insertText", text="...")`, and verify its actual value before
submitting. Do not retry a submission whose outcome is uncertain.

For native apps, list windows, capture the exact observed `pid` and `window_id`,
then use the returned element index. Prefer background delivery. Desktop actions
retain Hermes approval checks; a denied or unavailable approval is a stop, not
permission to bypass the check through another tool. Linux computer-use is alpha;
capture/readback success alone does not prove clicking or typing succeeded.

Image generation is configured through the 9Router OpenAI-compatible gateway.
Image editing and video generation require separately verified endpoint/provider
support. Do not advertise either as working based on a model catalog entry.
