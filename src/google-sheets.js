import fs from "node:fs";
import { createSign } from "node:crypto";

// Fixed Google endpoints: neither credentials nor model arguments can redirect requests.
export async function sheetsToken(fetcher = fetch) {
  const filename = process.env.LOGBOOK_GOOGLE_CREDENTIALS;
  if (!filename) throw new Error("LOGBOOK_GOOGLE_CREDENTIALS belum diatur.");
  const credentials = JSON.parse(fs.readFileSync(filename, "utf8"));
  if (credentials.type === "authorized_user") {
    const response = await fetcher("https://oauth2.googleapis.com/token", {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(15000),
      body: new URLSearchParams({ grant_type: "refresh_token", client_id: credentials.client_id,
        client_secret: credentials.client_secret, refresh_token: credentials.refresh_token })
    });
    if (!response.ok) throw new Error(`Google auth HTTP ${response.status}`);
    const result = await response.json();
    if (!result.access_token) throw new Error("Google tidak mengembalikan access token.");
    return result.access_token;
  }
  const now = Math.floor(Date.now() / 1000);
  const encode = value => Buffer.from(JSON.stringify(value)).toString("base64url");
  const unsigned = `${encode({ alg: "RS256", typ: "JWT" })}.${encode({
    iss: credentials.client_email,
    scope: "https://www.googleapis.com/auth/spreadsheets",
    aud: "https://oauth2.googleapis.com/token", iat: now, exp: now + 3600
  })}`;
  const signer = createSign("RSA-SHA256");
  signer.update(unsigned);
  const assertion = `${unsigned}.${signer.sign(credentials.private_key, "base64url")}`;
  const response = await fetcher("https://oauth2.googleapis.com/token", {
    method: "POST", redirect: "error", signal: AbortSignal.timeout(15000),
    body: new URLSearchParams({ grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer", assertion })
  });
  if (!response.ok) throw new Error(`Google auth HTTP ${response.status}`);
  const data = await response.json();
  if (!data.access_token) throw new Error("Google tidak mengembalikan access token.");
  return data.access_token;
}

export async function writeSheet(values, { fetcher = fetch, tokenProvider = sheetsToken, tab = "Logbook", spreadsheetId } = {}) {
  const id = spreadsheetId || process.env.LOGBOOK_SHEET_ID || "";
  if (!/^[a-zA-Z0-9_-]+$/.test(id)) throw new Error("LOGBOOK_SHEET_ID belum valid.");
  const token = await tokenProvider(fetcher);
  const base = `https://sheets.googleapis.com/v4/spreadsheets/${id}`;
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const metadata = await fetcher(`${base}?fields=sheets.properties(title,sheetId,gridProperties)`, {
    headers, redirect: "error", signal: AbortSignal.timeout(15000)
  });
  if (!metadata.ok) throw new Error(`Google Sheets HTTP ${metadata.status}`);
  const existing = await metadata.json();
  if (tab === null) tab = existing.sheets?.[0]?.properties?.title || "Logbook";
  const range = `'${tab.replace(/'/g, "''")}'!A1:J${values.length}`;
  const sheet = existing.sheets?.find(sheet => sheet.properties.title === tab)?.properties;
  const requests = [];
  if (!sheet) {
    requests.push({ addSheet: { properties: { title: tab, gridProperties: { rowCount: Math.max(1000, values.length), columnCount: 10 } } } });
  } else {
    for (const [dimension, current, needed] of [["ROWS", sheet.gridProperties?.rowCount || 0, values.length], ["COLUMNS", sheet.gridProperties?.columnCount || 0, 10]]) {
      if (needed > current) requests.push({ appendDimension: { sheetId: sheet.sheetId, dimension, length: needed - current } });
    }
  }
  if (requests.length) {
    const added = await fetcher(`${base}:batchUpdate`, {
      method: "POST", headers, redirect: "error", signal: AbortSignal.timeout(15000),
      body: JSON.stringify({ requests })
    });
    if (!added.ok) throw new Error(`Google Sheets add tab HTTP ${added.status}`);
  }
  const response = await fetcher(`https://sheets.googleapis.com/v4/spreadsheets/${id}/values/${encodeURIComponent(range)}?valueInputOption=RAW`, {
    method: "PUT", redirect: "error", signal: AbortSignal.timeout(20000),
    headers,
    body: JSON.stringify({ majorDimension: "ROWS", values })
  });
  if (!response.ok) throw new Error(`Google Sheets HTTP ${response.status}`);
  return `https://docs.google.com/spreadsheets/d/${id}/edit`;
}

export async function ensureBookSpreadsheet(book, { folderId, bookKey, fetcher = fetch, tokenProvider = sheetsToken } = {}) {
  if (book.spreadsheet_id) return book.spreadsheet_id;
  if (!/^[a-zA-Z0-9_-]+$/.test(folderId || "") || !/^[a-zA-Z0-9:_-]+$/.test(bookKey || "")) throw new Error("Konfigurasi folder logbook tidak valid.");
  const token = await tokenProvider(fetcher);
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const query = `'${folderId}' in parents and trashed = false and appProperties has { key='johnLogbook' and value='${bookKey}' }`;
  const params = new URLSearchParams({ q: query, fields: "files(id)", pageSize: "2" });
  const listed = await fetcher(`https://www.googleapis.com/drive/v3/files?${params}`, {
    headers, redirect: "error", signal: AbortSignal.timeout(15000)
  });
  if (!listed.ok) throw new Error(`Google Drive HTTP ${listed.status}`);
  const matches = await listed.json();
  if (matches.files?.length > 1) throw new Error("Ada duplikat spreadsheet logbook; perlu pemeriksaan manual.");
  if (matches.files?.[0]?.id) return matches.files[0].id;
  const created = await fetcher("https://www.googleapis.com/drive/v3/files?fields=id", {
    method: "POST", headers, redirect: "error", signal: AbortSignal.timeout(20000),
    body: JSON.stringify({ name: `Logbook - ${book.name}`, mimeType: "application/vnd.google-apps.spreadsheet",
      parents: [folderId], appProperties: { johnLogbook: bookKey } })
  });
  if (!created.ok) throw new Error(`Google Drive create HTTP ${created.status}`);
  const file = await created.json();
  if (!/^[a-zA-Z0-9_-]+$/.test(file.id || "")) throw new Error("Google tidak mengembalikan ID spreadsheet.");
  return file.id;
}
