# Public dashboard deployment

Target: https://john.raftfeed.web.id/dashboard

Configured on 21 October 2026:

- Dedicated Google Cloud project John Mustard Access, with basic OpenID/email/profile
  login only. OAuth remains Testing with the owner's account as its sole test user.
- Cloudflare Access application John Mustard Dashboard, Google as its only identity
  provider, and a single Allow policy for the owner email. No bypass policy.
- Access cookies use HttpOnly and binding-cookie protection. The existing John
  dashboard password, CSRF checks and login throttling remain required.
- A dedicated Cloudflare Tunnel forwards only `^/dashboard(?:/.*)?$` to
  `http://127.0.0.1:4600`; every other path gets HTTP 404 from the catch-all.
  The tunnel requires a valid Access JWT for this application's audience. It opens
  no inbound host port. Existing Traefik configuration was not changed.
- The bot uses DASHBOARD_ORIGIN=https://john.raftfeed.web.id and
  DASHBOARD_SECURE_COOKIE=true. HTTP SSH-tunnel login will therefore no longer
  match the configured origin or support its Secure cookie.
- The connector runs as an unprivileged user with read-only filesystem, dropped
  capabilities, no-new-privileges, and resource limits. Its credential is mounted
  from `.cloudflare-tunnel.token` (mode 600), excluded from Git and Docker builds.

## Verified and blocked

Google identity-provider test completed successfully and returned the owner's
expected identity. The connector is Healthy and its logs confirm the precise
path rule, mandatory JWT validation, and HTTP-404 catch-all. Bot health remains
healthy after its environment update.

Public end-to-end dashboard verification is blocked: Cloudflare DNS and Google
DNS resolvers return NXDOMAIN for the domain, and the authoritative web.id server
b.dns.id also returns NXDOMAIN for raftfeed.web.id. The parent registry currently
has no delegation for the domain. The Cloudflare zone and proxied CNAME exist,
but do not establish registration/delegation at the registry. Check the registrar
for activation, expiration, hold status, and nameserver delegation. Do not claim
that the public dashboard is live until DNS, TLS, Access, and dashboard login are
verified together. The root URL currently has no redirect; use /dashboard.

## Operate

The initial connector was started with equivalent Docker options. To adopt the
saved Compose model, stop/remove that connector (preserving the credential), then:

```sh
cd /home/ubuntu/john-mustard-hermes
docker compose --project-directory . -f deploy/compose.dashboard-public.yml up -d
```

Do not alter Google's client secret or rotate the tunnel token unless replacing
it in the corresponding service too. Keep secrets out of documentation and logs.
Disable the public connector with `docker stop john-hermes-dashboard-tunnel`.
This does not stop John or modify the pre-migration rollback stack.

When DNS works, verify an anonymous browser reaches Google Access, only the allowed
account passes policy, password login sets Secure/HttpOnly/SameSite cookies,
requests with a foreign Origin or missing CSRF fail, and /mcp, /api/scheduler/tick,
/webhook, /health and encoded path variants cannot reach bot endpoints publicly.

## Root URL enabled

Dashboard HTML is also served directly for GET /, keeping the root URL in the
address bar. API/assets retain /dashboard internally and the existing cookie scope.
The tunnel route is now `^/(?:dashboard(?:/.*)?)?$`; other bot endpoints still
match the 404 catch-all. DNS delegation recovered after the owner verified their
registrant email; HTTPS and authenticated dashboard access were verified in-browser.

## Google-only authentication

Production now sets DASHBOARD_AUTH=cloudflare plus DASHBOARD_ACCESS_TEAM,
DASHBOARD_ACCESS_AUD and DASHBOARD_ACCESS_EMAIL. The bot verifies Access RS256
signatures using the fixed team's public JWKS (five-minute cache), exact issuer,
application audience/type, expiry/not-before/issued-at and the owner email.
No password session is accepted in this mode. CSRF tokens are HMAC-bound to the
validated Access token and process secret; origin checks still protect mutations.
Logout directs the browser to Cloudflare Access logout. Existing password mode is
retained for standalone/demo deployments only. Google-only mode does not depend
on the old john_dashboard cookie. A valid Access session opens the dashboard
automatically; missing authentication offers Google login, never the owner password.

Verified: full npm test (including signed-token rejection tests), public browser
loads authenticated data without entering a password, direct origin /api/session
returns 401 without an Access assertion, and the bot health remains healthy.

## Public sign-in landing page

The root URL now serves a static John welcome page in Cloudflare auth mode. Its
Google button opens /dashboard, which remains protected by the owner-only Google
Access application and origin JWT verification. Only exact / and /welcome asset
routes are public; the landing handler has no API, session or user-data access.
The tunnel must place a public ^/(?:welcome/(?:style\.css|JohnNarrow\.ttf|DMSans\.ttf|icon\.png))?$
route before a protected ^/dashboard(?:/.*)?$ route with mandatory Access JWT
validation. All other origin paths retain the HTTP-404 catch-all. The Access
application destination is john.raftfeed.web.id/dashboard (including its subpaths).

Verified on 22 October 2026: anonymous root and welcome CSS return 200;
/dashboard and /dashboard/api/overview return Access redirects (302); /health,
/mcp, /api/scheduler/tick and /welcome/api/overview return 404. An existing
owner Google session opens the dashboard after selecting the landing button.
The static and protected tunnel path patterns do not overlap; route order does
not affect their separation. Full npm test passed, including the public-route
allowlist regression test. Dashboard owner identity and JWT verification remain
unchanged.
