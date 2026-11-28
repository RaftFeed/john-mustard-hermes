# WhatsApp voice conversations

The Go caller places one call to the owner selected by John. It uses the previously
paired MeowCaller device; the ordinary WhatsApp bridge stays connected separately.
The first release uses turn-taking. Wait until Putra finishes before speaking.
No interruption, group call, general incoming-call answering or automatic redial.

## Verified live result

The `compat-1` binary completed three spoken turns in one live call. Rafid
confirmed audible, relevant answers and a contextual follow-up. Server-side
turn processing (model plus Fish, excluding playback) took 17.612, 13.081 and
11.582 seconds. This is turn-taking, not low-latency interruption-capable speech.

Earlier calls reached the phone but failed before incoming RTP. The compatibility
image includes payload-free signal traces and a per-device outgoing unmuted
preparation stanza, with regression tests. The successful trial received its
first RTP before the later preparation log, so that patch is not established as
the cause of recovery. Initial call establishment remains an observed intermittent
limitation; do not claim reliable reconnection or redial automatically.

## Configuration

Set `VOICE_CALLS_ENABLED=true`, a random `VOICE_CALLS_KEY` of at least 32 characters,
and `FISH_API_KEY` in the bot environment. Bot startup loads `.env`; restart the bot
after changing it. Copy the same voice bearer into `voice.key` inside the private
MeowCaller session directory. Directory mode 0700, database mode 0600, key file
mode 0400, owned by UID 10001. Do not commit, print or send these credentials.

The bot listens on **container-only port 4501**. Do not publish this port or route
dashboard tunnels to it. Normal HTTP port 4500 does not serve the voice endpoints.
All internal requests require the voice bearer; the server selects and validates
the owner against John's whitelist. Only one active call is permitted.

On the VPS, combine existing Compose files with `deploy/compose.voice-calls.yml`, build
`voice-caller`, and run its one-shot command with `docker compose run --rm
voice-caller`. The caller must share the bot's Docker network. The default
`VOICE_SESSION_DIR` is `/home/ubuntu/john-call-session`; it is outside the checkout.
Do not run notification and conversation commands against the same session at once.

## Behavior and limits

Calls ring for up to 30 seconds, and last up to 180 seconds after the media connects.
Input is mono 16 kHz PCM; utterances end after 900 ms of silence and stop at 20
seconds. An energy threshold of 0.012 is a starting point; adjust
`VOICE_ENERGY_THRESHOLD` for quiet microphones or background noise. Received audio
is discarded while John thinks/speaks and for 500 ms afterward to reduce echo.

One utterance goes through John's existing FIFO queue and audio reasoning route.
No separate paid ASR service is used. Gemini usage still follows its existing
provider quota. TTS uses Fish `s2.1-pro-free` and Putra voice
`a7fe8190d9f042298c8d585418c09f2d`; free-provider availability is not guaranteed.
John keeps normal tool permissions, key rotation and verified mutation behavior.

On hangup, queued work is invalidated, supported network requests are aborted and
no later tool is dispatched. Already completed actions remain completed; do not
repeat a request assuming they were rolled back. Raw incoming audio is held only
in memory. Chat history stores a voice-turn marker and John's response, not an
invented transcript. Logs contain state/error codes and timing, not audio or keys.

An idle reminder plays once after 30 seconds of silence; 60 seconds of silence
ends the call. Two consecutive provider failures end it. Media errors propagate
to call termination. Notification playback remains available independently.

## Verification and rollback

Run `npm test`. The voice Docker build runs detector, WAV, HTTP client, lifecycle
and media-failure propagation tests before compiling the ARM64 binary. Verify the
deployed native Gemini audio route with a tool-free WAV request before live calls.
For acceptance, exchange two spoken questions and a contextual follow-up, then
hang up during processing; confirm audible responses with the user.

To roll back, stop the conversation container and set `VOICE_CALLS_ENABLED=false`,
then restart only the bot. Leave WhatsApp session files and ordinary chat bridge
intact. No schema migration is used.
