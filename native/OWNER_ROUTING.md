# Unique owner DM routing

The migration initially provisioned one owner profile route per configured alias
(bare phone, phone JIDs, bare LID and LID JID). Native `ProfileRoute.matches`
already expands those through the verified WhatsApp transport mapping. Five
equally specific routes matched the same owner DM.

The routing picker returned the first match, so matching-only tests passed.
The authoritative ingress binding rejects equal-specificity ties with
`RuntimeStoreError: admission_conflict` before calling the model. Restarting or
resetting conversation history does not fix this configuration error.

Provision exactly one `owner-dm` route using the configured international phone
JID. Native matching handles verified aliases. Keep all explicit aliases in
`JOHN_OWNER_IDS` for business-tool authorization and historical SQLite scope.
Groups and unknown LIDs must not gain owner access.

`test_owner_admission.py` reproduces the old failure in actual upstream
`session_ingress_context._binding`, then proves phone/JID/verified-LID admission
works with one route. It also checks groups and unknown LIDs keep the restricted
home and rejects a fabricated owner profile on a group.

Live repair privately backed up the existing config, used native `config set
gateway.profile_routes` and restarted only `john-native`. No session database,
history, business data or paired WhatsApp credentials were reset. Live preflight
found five matches for both phone and LID before repair and verified one match
for every owner alias afterward. Gateway/dashboard remained active and WhatsApp
health returned connected. A fresh incoming owner message is still needed to
confirm a completed WhatsApp response; transport health is not model completion.
