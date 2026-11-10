# Private Firecrawl service

Installed in Coolify on 2026-11-10 WIB as `firecrawl-private`, service UUID
`a4xz5djllasxatkqqvbrkb0y`, separately from the native Hermes runtime.
The reproducible, secret-free configuration is [firecrawl.compose.yaml](firecrawl.compose.yaml).

## Access and capacity

- Host API: `http://127.0.0.1:3002`. No public domain or public listener.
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

This unauthenticated API is intended only for trusted local processes. Do not
add a public domain or broaden the loopback port binding without authentication.
AI extraction providers, advanced anti-bot services and cloud-only capabilities
are not configured. Scraping still depends on each target website allowing access.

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

References: [upstream self-hosting](https://docs.firecrawl.dev/contributing/self-host),
[feature comparison](https://docs.firecrawl.dev/contributing/open-source-or-cloud),
[Hermes web configuration](https://hermes-agent.nousresearch.com/docs/user-guide/features/web-search).
