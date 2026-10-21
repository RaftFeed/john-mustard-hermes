import { randomBytes, scryptSync, timingSafeEqual } from "node:crypto";

export function createDashboardAuth(password, { secure = false, origin = "", ttlMs = 8 * 3600_000 } = {}) {
  if (typeof password !== "string" || password.length < 16) throw new Error("DASHBOARD_PASSWORD minimal 16 karakter.");
  const salt = randomBytes(32);
  const expected = scryptSync(password, salt, 32);
  const sessions = new Map(), attempts = new Map();
  const cookie = (token, age) => `john_dashboard=${token}; HttpOnly; SameSite=Strict; Path=/dashboard; Max-Age=${age}${secure ? "; Secure" : ""}`;
  function session(req) {
    const token = /(?:^|;\s*)john_dashboard=([a-f0-9]{64})(?:;|$)/.exec(req.headers.cookie || "")?.[1];
    const entry = sessions.get(token);
    if (!entry || entry.expires <= Date.now()) { sessions.delete(token); return null; }
    return { ...entry, token };
  }
  function sameOrigin(req) {
    const expectedOrigin = origin || `${secure ? "https" : "http"}://${req.headers.host}`;
    return req.headers.origin === expectedOrigin;
  }
  function login(req, candidate) {
    const ip = req.socket.remoteAddress;
    const now = Date.now();
    for (const [key, value] of attempts) if (value.until <= now) attempts.delete(key);
    const attempt = attempts.get(ip) || { count: 0, until: now + 15 * 60_000 };
    if (attempt.count >= 5 || attempts.size >= 1000) return { status: 429, error: "Terlalu banyak percobaan. Tunggu 15 menit." };
    attempt.count++; attempts.set(ip, attempt);
    if (typeof candidate !== "string" || candidate.length > 512 || !timingSafeEqual(scryptSync(candidate, salt, 32), expected)) {
      return { status: 401, error: "Password tidak cocok." };
    }
    attempts.delete(ip);
    for (const [token, value] of sessions) if (value.expires <= now) sessions.delete(token);
    if (sessions.size >= 100) sessions.delete(sessions.keys().next().value);
    const token = randomBytes(32).toString("hex"), csrf = randomBytes(24).toString("hex");
    sessions.set(token, { csrf, expires: now + ttlMs });
    return { status: 200, csrf, cookie: cookie(token, Math.floor(ttlMs / 1000)) };
  }
  return { session, sameOrigin, login,
    logout(req) { const entry = session(req); if (entry) sessions.delete(entry.token); return cookie("", 0); },
    authorizeWrite(req, entry) { return Boolean(entry && sameOrigin(req) && req.headers["x-csrf-token"] === entry.csrf); }
  };
}
