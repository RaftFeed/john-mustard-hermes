# Benchmark ulang provider VPS — 5 November 2026

Endpoint: VPS John 168.110.213.231, loopback 20128. Normal authenticated account routing; no forced account. No production model/config changes or WhatsApp sends.

30 catalog models, 44 short streaming requests (256-token cap, concurrency 2, 45-second request timeout); seven successful models repeated to three samples. Complex secretary scenario: one sample per successful model, real API calls with isolated in-memory tools (150ms mock I/O).

| Model | Short median (s) | Complex total (s) | API calls | State checks |
|---|---:|---:|---:|---|
| ag/gemini-3.8-flash-low | 1.923 | 15.225 | 3 | True |
| ag/gemini-3.8-flash | 5.261 | 34.616 | 3 | True |
| ag/gemini-3.8-flash-medium | 4.936 | 18.983 | 3 | True |
| ag/gemini-3.8-flash-high | 5.842 | 45.327 | 3 | True |
| ag/claude-sonnet-4-6 | 1.999 | 16.419 | 3 | True |
| ag/claude-opus-4-6-thinking | 2.370 | 23.140 | 3 | True |
| ag/gpt-oss-120b-medium | 1.500 | 33.923 | 7 | True |

Other 23 models returned HTTP 400/429/503; raw sanitized errors in pools.json. All seven complex samples completed and passed six fixture state checks. This checks fixture effects, not every aspect of answer quality or real WhatsApp latency. Small samples are not p95/SLA. GPT-OSS needed seven model calls versus three for others.

Observed 9Router account fallback uses error/quota cooldown. Successful but slow responses are not classified there. Proposed latency circuit breaker: 120s without useful model progress -> 3h model cooldown, recurring incident -> 24h; exclude tool time, persist expiry and avoid replaying mutations. Proposal only, not implemented or activated; final scope awaits design approval.

Verification: npm test passed. See pools.json and complex.json for measurements; no credentials/account identities included.
