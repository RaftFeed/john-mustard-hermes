# Firecrawl service

Installed in Coolify on 2026-11-10 WIB as `firecrawl-private`, service UUID
`a4xz5djllasxatkqqvbrkb0y`, separately from the native Hermes runtime.
The reproducible, secret-free configuration is [firecrawl.compose.yaml](firecrawl.compose.yaml).

## Access and capacity

- Public API: `https://firecrawl.raftfeed.dev`, protected by HTTP Basic Auth.
- Host API: `http://127.0.0.1:3002`, retained for trusted local processes.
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

The API itself is unauthenticated; its host port remains loopback-only. Coolify
generates HTTPS routing to container port 3002, with `firecrawl-auth` required on
the HTTPS router. That Traefik middleware reads a bcrypt password hash from
`/traefik/firecrawl.htpasswd` (host `/data/coolify/proxy/firecrawl.htpasswd`, mode
0600). Never remove the middleware from the public route. HTTP redirects to HTTPS.
Only the API receives a domain; browser, database and queue ports stay private.

The DNS-only Cloudflare A record points `firecrawl.raftfeed.dev` to the same
server as Coolify. Credentials are kept privately outside the repository; no
plaintext password or password hash is tracked. Back up the private access file
and proxy password file separately from the service's persistent volumes.

AI extraction providers, advanced anti-bot services and cloud-only capabilities
are not configured. Scraping still depends on each target website allowing access.

## Coolify operations

Manage the existing `firecrawl-private` service in Coolify rather than installing
a second stack. The API application's domain is `https://firecrawl.raftfeed.dev`,
with backend port override 3002. Raw Compose contains the authentication middleware
declaration; Coolify generates the router, TLS and network labels on deployment.

The Firecrawl images are pinned by digest for repeatable deployments. To upgrade,
update the intended image digests in Coolify's Compose editor and this tracked
configuration, review upstream compatibility, then deploy and repeat content/crawl
checks. Pulling an unchanged digest does not upgrade it. Retain volumes, resource
ceilings, the localhost binding and the authentication labels during updates.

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

Public-domain activation additionally verified a valid HTTPS certificate, HTTP
redirect to HTTPS, HTTP 401 without credentials, authenticated readiness and an
authenticated HTTP-200 catalog scrape with expected content. Coolify retains the
domain, backend-port override and auth middleware across service redeployments.

References: [upstream self-hosting](https://docs.firecrawl.dev/contributing/self-host),
[feature comparison](https://docs.firecrawl.dev/contributing/open-source-or-cloud),
[Hermes web configuration](https://hermes-agent.nousresearch.com/docs/user-guide/features/web-search).
