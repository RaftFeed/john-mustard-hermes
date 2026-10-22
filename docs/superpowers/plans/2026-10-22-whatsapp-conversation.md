# Two-way WhatsApp Conversation Implementation Plan

> **For agentic workers:** Use `superpowers:executing-plans` for native execution or `superpowers:subagent-driven-development` when selected by the user. Track steps with checkboxes. Read this plan and its spec before editing.

**Goal:** Rafid can exchange at least two contextual spoken turns with John over one WhatsApp call using Fish Putra.
**Architecture:** A separate Go MeowCaller container segments received PCM and exchanges complete WAV/MP3 turns with John's authenticated internal Node endpoints. John uses its existing queue, store, key rotation, audio model route, tools and guards. Go handles call media; Node handles identity and reasoning.
**Tech Stack:** Node.js 22+ built-ins; Go 1.25, pinned MeowCaller fork; existing Gemini audio route; Fish `s2.1-pro-free`; Docker ARM64.
**Spec:** `docs/superpowers/specs/2026-10-22-whatsapp-conversation-design.md` (approved 2026-10-22).

## Global constraints

- Zero new npm dependencies; preserve existing tests and database schema.
- Library commit `cc50ab02964963d44925c1434528eedf501e848a`; use existing private paired session, never commit it.
- Only outbound calls to verified owner Rafid for this rollout; one active call; disabled by default.
- Answer timeout 30 seconds; connected duration 180 seconds; turn deadline 60 seconds; Fish deadline 25 seconds including response body.
- PCM mono 16 kHz; 960 samples/60 ms; WAV PCM16 up to 20 seconds; request body maximum 700 KiB; MP3 maximum 5 MiB.
- Pre-roll 300 ms; voiced minimum 240 ms; end silence 900 ms; post-playback suppression 500 ms. Energy threshold configurable.
- Idle reminder at 30 seconds; end at 60 seconds; end after two consecutive provider failures. No automatic redial or mutation retries.
- API keys stay on Node; credentials, audio and conversation contents do not enter logs. Raw audio remains in memory.

## Review focus

- Quiet voices, background noise and clipped opening syllables: segmentation tests include pre-roll and minimum speech (task 3).
- Chat and call arriving together: voice stays atomic and ordinary mailbox behavior survives (task 2).
- Remote hangs up during a mutation: no subsequent tool starts, finished mutation is not replayed (tasks 1–2).
- Slow/chunked responses exceed size or time limits: stop reading and release buffers (tasks 1, 4).
- Invalid codec/receive failure: terminate cleanly rather than claiming the user was heard (tasks 3, 5).

## Files and responsibilities

- `src/voice-calls.js`: session identity, authentication, turn sequencing, deadlines, WAV validation and internal HTTP handler.
- `src/voice-tts.js`: bounded Fish MP3 fetch; no arbitrary destination URLs.
- `src/server.js`: register voice routes and expose the same queue used by intake; no business logic.
- `src/index.js`: dispatch queued call turns without typing indicators or WhatsApp text/VN output.
- `src/queue.js`: preserve atomic voice items alongside current chat behavior.
- `src/llm/engine.js`, `src/llm/tools.js`: optional cancellation propagation and pre-tool active-session check at actual dispatch.
- `tests/voice-calls.test.js`, `tests/voice-tts.test.js`, `tests/voice-queue.test.js`: regression and integration tests with injected providers/clock.
- `voice_bridge/`: production source for Go call command, detector, WAV encoder, HTTP client, tests and Dockerfile; spike remains labelled experimental.
- `compose.voice-calls.yml`, `.env.example`, `VOICE_CALLS.md`: isolated runtime and operational instructions, no secrets.

## Task 1: Authenticated session and turn boundary

**Files:** create `src/voice-calls.js`, `tests/voice-calls.test.js`; modify `src/server.js` and `.env.example`.
**Interfaces:** `createVoiceCalls({ownerPhone,isWhitelisted,enqueue,synthesize,clock,enabled,key})` returns `{handle(req,res,url),close()}`. Queue adapter `enqueue(item): void`; TTS adapter `synthesize(text,{signal}): Promise<Buffer>`.

- [ ] Write tests for disabled mode 404, invalid bearer 401, non-owner 403, second active call 409, malformed/oversize WAV 400/413, wrong sequence 409, timeout and late completion discard. Assert duplicate turns never call `enqueue` twice.
- [ ] Run `node --test tests/voice-calls.test.js`; confirm new behavior fails before implementation.
- [ ] Implement `POST /internal/voice/sessions` (server selects owner; client supplies no destination) returning `{callId,targetPhone}`; `POST /internal/voice/sessions/:id/connected`; `POST /internal/voice/sessions/:id/turn` with binary WAV and integer `X-Voice-Sequence`; `DELETE /internal/voice/sessions/:id`; `GET /internal/voice/sessions/:id` returning state without content. All require dedicated timing-safe bearer auth. Connected notification is idempotent and starts the 180-second deadline; dialing expires after 30 seconds.
- [ ] Mint a random call ID and server-bound identity. Mark a sequence consumed before enqueue, reject concurrent/duplicate turns, and return MP3 on success. Use session/turn abort controllers; reject oversized streamed bodies immediately; return generic error codes without provider bodies. End session on DELETE, server close or deadline.
- [ ] Run boundary tests, review request cancellation and memory limits, then commit only task files.

## Task 2: Reuse John's reasoning and queue

**Files:** modify `src/index.js`, `src/queue.js`, `src/llm/engine.js`, `src/llm/tools.js`; create `tests/voice-queue.test.js` and add cancellation integration tests.
**Interfaces:** queued `voiceCall` item carries `{callId,sequence,audioBuffer,signal,isActive,resolve,reject}` plus verified `from,senderNumber,senderName`. Resolve with reply text; reject on error. `processChat` gains optional `signal` and `isActive` options, defaulting to current behavior.

- [ ] Test voice items never merge with texts or enter the active mailbox, preserve FIFO, and cannot resolve twice. Assert existing ordinary-text coalescing and mailbox tests still pass. Cover ordinary messages arriving during a call turn and cancellation while queued.
- [ ] Run `node --test tests/voice-queue.test.js` to demonstrate failures.
- [ ] Implement an atomic voice batch boundary in the same ChatQueue. Preserve the 1-second text debounce and existing media behavior; do not create a separate queue or database writer. Check queued session validity before invoking the handler.
- [ ] Dispatch voice items early in the existing intake handler, using verified identity, existing store/rotator and `processChat` audio. Add call-specific short-answer instruction while preserving uncertainty and mutation guardrails. Persist user voice marker and reply exactly once; keep normal chat typing/progress/output unchanged.
- [ ] Propagate abort to supported provider calls. Check `signal.aborted`/`isActive()` immediately before each actual tool dispatch, including Hermes callback execution if reachable. Tool work already committed is not rolled back. Add tests that close during one tool and assert the next tool never starts; existing call sites without cancellation must behave identically.
- [ ] Run targeted tests and `npm test`, inspect all modified dispatch callers, and commit task files.

## Task 3: Receive and segment audio in Go

**Files:** create `voice_bridge/{main.go,session.go,detector.go,wav.go,client.go,detector_test.go,wav_test.go,client_test.go,Dockerfile}`. Reuse audited private-session and protocol-version refresh behavior from the spike without importing its notify-only lifecycle.
**Interfaces:** detector `Push(frame []float32) []int16`, `Reset()`; WAV `EncodeWAV(samples []int16) []byte`; client `Start(ctx) (Session,error)`, `Connected(ctx,id) error`, `Turn(ctx,id,sequence,wav) ([]byte,error)`, `End(ctx,id) error`. Session exposes ID and verified target from Node.

- [ ] Write synthetic-frame tests: silence produces no turn; four voiced frames plus fifteen silent frames emit once; five pre-roll frames retained; short noise rejected; 20-second ceiling enforced; disabled listening resets/discards frames. Use fixed timestamps/frame counts, not real sleeps.
- [ ] Test WAV sample rate/channels/PCM16 header and byte count, clipping at float range boundaries and incomplete input. Test HTTP 401/409, body overflow and cancellation without logging payloads or retrying turns.
- [ ] Run Go tests in the ARM64 builder and confirm failures before implementing missing behavior.
- [ ] Implement detector and WAV encoder using Go standard library. Attach a nonblocking sink that copies into a bounded frame channel. If the decoder fails or the channel overruns, end the call with a generic error; never feed partial or stale audio as a valid turn.
- [ ] Implement HTTP client with fixed configured internal base URL, no redirects, bounded streamed response reads, bearer from a mounted secret file and deadlines inherited from the call. No automatic retry of turn requests.
- [ ] Run Go tests and compile the ARM64 image; commit task files.

## Task 4: Putra playback and call lifecycle

**Files:** create `src/voice-tts.js`, `tests/voice-tts.test.js`; extend `voice_bridge/main.go` and lifecycle tests.
**Interfaces:** `synthesizeSpeech(text,{signal}): Promise<Buffer>` uses `FISH_API_KEY`, voice `a7fe8190d9f042298c8d585418c09f2d`, model `s2.1-pro-free`. Go call runner serially transitions dialing/greeting/listening/thinking/speaking/ended.

- [ ] Test Fish non-2xx, nonaudio content type, timeout during body read, 5 MiB overflow, cancellation and valid MP3. Test no arbitrary URLs and no unbounded provider response in errors.
- [ ] Test fake call/player lifecycle: greeting before listening, one pending turn, frames discarded during thinking/speaking, 500 ms post-playback suppression, reminder once at 30 idle seconds, end at 60 idle seconds, 180-second call cap, hangup during generation, and stop after two consecutive failures.
- [ ] Implement bounded Fish fetch and short speech cleanup. Prepare greeting, idle reminder and provider-error MP3 buffers at startup; startup fails if those cannot be prepared. Exact greeting: “Halo Rafid, ini John. Kita ngobrol bergantian ya. Tunggu saya selesai menjawab, lalu silakan bicara.”
- [ ] Connect the Go player with finish callbacks and cancellation; reset receive buffers before listening. Use existing call-ready callback, report connected to Node once, hang up on limits and close the Node session even after failures. Never record incoming audio to disk.
- [ ] Run Node and Go targeted tests plus an integration test with fake reasoning/TTS: two WAV turns produce contextual MP3 responses; disconnect drops late results. Commit task files.

## Task 5: Deploy and verify one bounded live conversation

**Files:** create `compose.voice-calls.yml`, `VOICE_CALLS.md`; finalize `.env.example` and test evidence in documentation.

- [ ] Configure sidecar with no public ports, non-root UID 10001, dropped capabilities and private session mount. Share only the dedicated bearer with Go; keep Fish/provider keys in the bot. Use `VOICE_CALLS_ENABLED=false` by default and a Compose profile for the call command. Avoid recreating WhatsApp chat bridge/session.
- [ ] Run `npm test`, all Go tests and container build. Run internal preflight with a deterministic synthetic WAV, real native audio provider and Fish to establish the deployed audio route works and measure elapsed time before dialing. This preflight must not execute user-mutating tools.
- [ ] Verify disabled endpoints/auth checks, bot health, session file modes and lack of public voice ports. Deploy only changed bot code and the new sidecar runtime after preflight passes; preserve existing unrelated workspace changes.
- [ ] Announce one test call to Rafid; use the already paired session. Verify two spoken turns, follow-up context, silence handling and user hangup; collect the user's audible confirmation and measure response latency without logging content. Do not claim full-duplex/barge-in support.
- [ ] If receive decoding or native audio provider fails, stop and report the exact failed stage; do not redial repeatedly or switch paid services silently. Roll back by disabling voice routes and stopping the sidecar; notification calls stay available.
- [ ] Record validated behavior and remaining limitations, commit only feature files and report tests and live-call results. No push unless requested.

## Execution choice

Recommended: native implementation in this chat, following tasks sequentially, then one independent review. The Node queue/cancellation contract and Go call lifecycle are tightly coupled, so one implementer can keep those interfaces consistent. A task-by-task subagent approach is also available if the user prefers it. Implementation starts after plan review and execution-method selection.
