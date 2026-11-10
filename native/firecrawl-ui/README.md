# Firecrawl workspace

Dependency-free Node.js 22 UI for the local Firecrawl service. This is a custom
workspace inspired by Firecrawl's public playground, not the proprietary cloud
dashboard. Fonts are covered by the included OFL license.

## Features

- Scrape Markdown/HTML, crawl with limit/depth/include/exclude controls, and map URLs.
- Server-side SQLite activity and durable JSON results on the `workspace-data` volume.
- Crawl progress polling, cancellation, page navigation, safe text previews,
  copy, Markdown/JSON downloads, URL search and status filters.
- Local cURL examples and API reference. No credit meter or unconfigured cloud features.
- Existing `/v2/scrape`, `/v2/map`, `/v2/crawl` and crawl status/cancel paths proxy
  to the same local engine. They do not create dashboard history records.

## Run and build

```sh
PUBLIC_ORIGIN=http://127.0.0.1:3102 node native/firecrawl-ui/server.mjs
node --test tests/firecrawl-ui.test.js
docker build -t local/firecrawl-workspace:20261110-4 native/firecrawl-ui
```

Environment: `HOST` (loopback by default), `PORT` (3102), `FIRECRAWL_URL`
(local engine 3002), `PUBLIC_ORIGIN` (exact browser origin), `DATA_DIR`.
The existing Coolify Compose definition starts this image as `workspace`, with
384 MiB memory ceiling, 0.25 CPU and loopback port 3102. Idle memory observed
around 54 MiB. Build the image on the destination host before using its tag in
Coolify; `pull_policy: never` intentionally avoids an unrelated registry image.
Update the source, build a new versioned tag, set that tag in Coolify Compose,
save and deploy only `workspace`. Retain the `workspace-data` volume.

The tunnel hostname targets 3102; the original engine remains available at 3002
for local Hermes. Neither component gets a direct public Traefik route.
Cloudflare Access provides Google owner-only authentication. Do not expose the
workspace port publicly: the process trusts that network boundary. It does not
implement a separate Google OAuth client or allow additional users.

## Storage and failure behavior

Jobs submitted here are durable; raw API requests made elsewhere are not imported.
Crawls with known remote IDs resume polling after restart. Scrape/Map requests
interrupted before saving are marked interrupted and never automatically replayed.
Transient engine errors remain visible while crawl polling retries. An expired
remote job or invalid/oversized result ends with an explicit failure.

Maximum 500 pages per request, five active jobs, 16 MiB per engine response,
32 MiB saved result per job, and a 1 GiB soft stop for new work. These protect the
shared host; they are not a throughput benchmark. Results are not automatically
deleted. Back up the SQLite database and result files together; older jobs beyond
the 200-item activity window remain on disk. For large-volume retention, archive
completed results through an operator before the storage stop is reached.

The Map route is available, but sites without discoverable sitemap/index results
may return zero URLs. The UI explains this and suggests Crawl. Partial cancelled
crawl results are not collected automatically. HTML is shown as text, never executed.
Changing format tabs does not run AI extraction; JSON is the original response.

## Verification

The integration test uses a mock engine to cover CSRF/origin rejection, input
validation, pagination without following an arbitrary host, cancellation, exports
and persistence across process recreation. Live browser checks verified a scrape
with HTML/Markdown, three-page crawl, next-page navigation, JSON download,
cancellation, Map's empty result, history and desktop/mobile layout without overflow.
The UI was recreated with a new image and existing history/results remained.
Anonymous public requests still redirect to Access; the engine and John stay separate.
