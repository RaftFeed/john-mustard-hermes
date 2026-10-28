import fs from "node:fs";
import path from "node:path";
import http from "node:http";
import { randomBytes, createHash, timingSafeEqual } from "node:crypto";

// Run once on a trusted workstation; only the refresh credential is needed by the bot.
const clientFile = process.argv[2] || "data/logbook-oauth-client.json";
const output = path.resolve(process.argv[3] || "data/logbook-google-oauth.json");
const raw = JSON.parse(fs.readFileSync(clientFile, "utf8"));
const client = raw.installed || raw;
if (!client.client_id || !client.client_secret) throw new Error("OAuth desktop client belum dikonfigurasi.");
const state = randomBytes(32).toString("base64url");
const verifier = randomBytes(32).toString("base64url");
const redirect = "http://127.0.0.1:8767/oauth2/callback";
const server = http.createServer(async (req, res) => {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("Content-Type", "text/plain; charset=utf-8");
  const url = new URL(req.url, redirect);
  const received = url.searchParams.get("state") || "";
  const receivedState = Buffer.from(received);
  const expectedState = Buffer.from(state);
  if (req.method !== "GET" || url.pathname !== "/oauth2/callback") { res.writeHead(404); res.end(); return; }
  if (receivedState.length !== expectedState.length || !timingSafeEqual(receivedState, expectedState)) {
    res.writeHead(400); res.end("State OAuth tidak valid."); return;
  }
  const code = url.searchParams.get("code");
  if (!code) { res.writeHead(400); res.end("Izin Google tidak diberikan."); return; }
  try {
    const result = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(20000),
      body: new URLSearchParams({ grant_type: "authorization_code", client_id: client.client_id,
        client_secret: client.client_secret, code, redirect_uri: redirect, code_verifier: verifier })
    });
    if (!result.ok) throw new Error(`Google auth HTTP ${result.status}`);
    const data = await result.json();
    if (!data.refresh_token) throw new Error("Refresh token tidak diterima; ulangi persetujuan Google.");
    fs.mkdirSync(path.dirname(output), { recursive: true });
    fs.writeFileSync(output, JSON.stringify({ type: "authorized_user", client_id: client.client_id,
      client_secret: client.client_secret, refresh_token: data.refresh_token, scope: data.scope }, null, 2), { mode: 0o600 });
    res.end("Google sudah tersambung. Tab ini boleh ditutup.");
    console.log("GOOGLE_AUTH_CONNECTED");
    server.close();
    clearTimeout(expiry);
  } catch (error) {
    res.writeHead(502); res.end("Koneksi Google belum berhasil; periksa terminal setup.");
    console.error(error.message);
  }
});
const expiry = setTimeout(() => { console.error("Setup OAuth kedaluwarsa."); server.close(); }, 10 * 60 * 1000);
server.listen(8767, "127.0.0.1", () => {
  const url = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  url.search = new URLSearchParams({ client_id: client.client_id, redirect_uri: redirect,
    response_type: "code", scope: "https://www.googleapis.com/auth/drive.file", access_type: "offline",
    prompt: "consent", state, code_challenge: createHash("sha256").update(verifier).digest("base64url"),
    code_challenge_method: "S256" }).toString();
  console.log(url.href);
});
