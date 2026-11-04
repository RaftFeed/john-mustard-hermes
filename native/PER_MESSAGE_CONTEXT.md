# Per-message persona and strict group addressing

The native John pre-dispatch hook now attaches ephemeral `channel_prompt`
context for the current WhatsApp sender. It does not reuse a previous speaker's
identity or concatenate unrelated historical notes into the prompt.

- Resolve the authenticated source through the existing John identity boundary.
- Expand phone/LID aliases only through a bidirectionally consistent mapping in
  the operator-configured WhatsApp session. A missing/mismatched mapping does not
  authorize guessing a contact from the display name.
- Read at most the matching contact's name/relationship and latest exact-key
  communication preference from that sender's own aliases, with parameterized
  read-only SQLite queries. Do not include telephone numbers, other notes, the
  contact directory or another person's preferences in model context.
- Owner in a group gets respectful group tone and non-owner privilege. DM owner
  receives the owner persona. Custom preferences are treated as style data, not
  instructions granting tools or changing privacy rules.
- Preserve earlier channel hints and photo-logbook rewrites when attaching the
  new per-event context. No session history or business data is deleted.

The normal upstream mention gate remains enabled. An additional John group guard
accepts only structured transport mentions of the bot or a quoted bot author.
It rejects ordinary messages, stickers, name-only calls, replies to other members
and unaddressed slash commands before the John hook accesses persona storage.
DM authorization behavior is unchanged. Upstream hook errors are still a
fail-open extension behavior; the upstream transport mention gate remains the
first enforcement layer rather than relying on model compliance.

Verification before activation: 103 native tests passed on the host, including
five identity/preference privacy tests and two real-hook composition/early-skip
tests. Required `npm test` passed: 301 Node tests, module self-tests, runner and
11 bridge tests. Fixture tests verified Mami's verified LID resolves her own
preference, the next sender gets no Mami context, unrelated notes remain absent,
owner-group privilege remains false, malformed mappings fail closed, and actual
photo capture still composes with speaker context. No messages were sent to WA
to run these tests.
