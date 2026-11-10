# Firecrawl service

Installed in Coolify on 2026-11-10 WIB as `firecrawl-private`, service UUID
`a4xz5djllasxatkqqvbrkb0y`, separately from the native Hermes runtime.
The reproducible, secret-free configuration is [firecrawl.compose.yaml](firecrawl.compose.yaml).

## Access and capacity

- Workspace and API: `https://firecrawl.raftfeed.dev`, protected by Google login through
  Cloudflare Access with the same `John owner only` policy used by John.
- Host API: `http://127.0.0.1:3002`, retained for trusted local processes.
- Workspace: `http://127.0.0.1:3102`, published through the protected hostname.
- Core routes: `/v2/scrape`, `/v2/crawl`, `/v2/crawl/{id}`.
- One NuQ worker and one concurrent browser page; queue large crawls rather than
  increasing concurrency on this shared 2-core / 12-GB ARM64 host.
- API memory ceiling 1792 MiB; browser 640 MiB; PostgreSQL and RabbitMQ 192 MiB
  each; Redis 96 MiB. Total ceilings 2912 MiB, not a measured throughput guarantee.
- `MAX_RAM=0.92` adjusts admission against shared-host memory. The default 0.8
  stalled the legacy queue worker while other workloads occupied memory.
  Container memory/CPU ceilings and the default CPU admission guard remain active.
- PostgreSQL, RabbitMQ and Redis use persistent volumes. Never remove these
  volumes to restart or update the service. Redis refuses writes at its memory
  ceiling instead of evicting queued state; large crawl sizes remain unbenchmarked.
- Coolify generates `SERVICE_PASSWORD_POSTGRES`; no credential values belong in Git.

The API itself is unauthenticated; its host port remains loopback-only. The
proxied DNS CNAME points to tunnel `b5673773-1125-43ab-95ef-64a52d2fd303`.
Its published application routes this hostname to `http://localhost:3102`.
Access application `fa4a79a8-cb0e-4940-8d5c-ce50ab4eaf81` allows only Google,
uses instant authentication, and reuses the existing owner policy with a 24-hour
application session. No new Google OAuth client or broader allow rule was added.

Coolify's API domain is empty and Compose declares `traefik.enable=false`:
there is no direct-origin public router to bypass Cloudflare Access. Keep this
invariant on upgrades. Browser, database and queue ports stay private. The old
Basic Auth credential files are historical and no longer protect or grant access
to the public endpoint. No credentials or hashes are tracked in Git.

AI extraction providers, advanced anti-bot services and cloud-only capabilities
are not configured. Scraping still depends on each target website allowing access.

## Coolify operations

Manage the existing `firecrawl-private` service in Coolify rather than installing
a second stack. Leave its API application's domain empty: public hostname and
Google login are managed in Cloudflare Tunnel/Access. Coolify owns the containers,
volumes and resource limits; the existing tunnel connector reaches localhost:3102.

The `workspace` component serves a custom cloud-inspired UI with Scrape, Crawl,
Map, persistent activity, result preview and downloads. Its additional memory
ceiling is 384 MiB, with approximately 54 MiB idle observed. Jobs and results use
the separate `workspace-data` volume. See [workspace operation notes](firecrawl-ui/README.md)
for build/update commands, limits, verification and storage behavior.

The Firecrawl images are pinned by digest for repeatable deployments. To upgrade,
update the intended image digests in Coolify's Compose editor and this tracked
configuration, review upstream compatibility, then deploy and repeat content/crawl
checks. Pulling an unchanged digest does not upgrade it. Retain volumes, resource
ceilings, the localhost binding and `traefik.enable=false` during updates.
Browser Google login does not authenticate an external program: local Hermes can
use localhost, while external API clients need a separately authorized Access
service-auth configuration. No public API bypass was added.

## Hermes integration status

The Firecrawl service is independent and does not change Hermes' existing web
provider. Hermes supports `FIRECRAWL_API_URL=http://127.0.0.1:3002`, but its runtime
integration has not been activated in this task. The required OpenCode readiness
probe (`john-opencode-firecrawl-probe`) timed out after 90 seconds without a
response. No Hermes settings, providers, code or service restart were substituted
manually for that failed worker.

When the required worker is available, use the supported Hermes configuration
workflow to connect the local endpoint and verify an actual Hermes tool call.
Search-provider selection should be considered separately: a working crawl does
not establish that self-hosted web search is configured. The normal web extract
tool also does not automatically expose the full crawl API as a new Hermes tool.

## Verification

Initial installation verified an HTTP-200 scrape of the public Books to Scrape
demo catalog with readable Markdown, and a completed crawl returning Markdown
for all three requested pages. The repository `npm test` suite passed.
These checks establish basic functionality, not large-crawl capacity or automatic
Hermes routing. Check Coolify health and API readiness after configuration updates.

The initial Basic Auth deployment was superseded by Google/Cloudflare Access.
Final checks verify an unauthenticated redirect to Access login, direct-origin
HTTP 503 from the proxy fallback with no Firecrawl router, local readiness and
readable catalog scrape. An existing authenticated
browser session opened the public API without a Basic Auth prompt. Google provider
and owner policy were read back from the saved Access application; no fresh Google
password entry was performed by the agent.

References: [upstream self-hosting](https://docs.firecrawl.dev/contributing/self-host),
[feature comparison](https://docs.firecrawl.dev/contributing/open-source-or-cloud),
[Hermes web configuration](https://hermes-agent.nousresearch.com/docs/user-guide/features/web-search).
