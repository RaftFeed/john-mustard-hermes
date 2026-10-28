import fs from "node:fs";
import { sheetsToken } from "../src/google-sheets.js";

const credentials = JSON.parse(fs.readFileSync(process.env.LOGBOOK_GOOGLE_CREDENTIALS, "utf8"));
if (credentials.type !== "authorized_user") throw new Error("Pembuatan file di My Drive memerlukan OAuth pengguna, bukan service account.");
const headers = { Authorization: `Bearer ${await sheetsToken()}`, "Content-Type": "application/json" };
const request = async (url, options = {}) => fetch(url, { ...options, headers, redirect: "error", signal: AbortSignal.timeout(20000) });
const oldFolder = process.argv[2];
let folder;
if (oldFolder && /^[a-zA-Z0-9_-]+$/.test(oldFolder)) {
  const existing = await request(`https://www.googleapis.com/drive/v3/files/${oldFolder}?fields=id,name`);
  if (existing.ok) folder = await existing.json();
  else if (existing.status !== 404) throw new Error(`Google Drive HTTP ${existing.status}`);
}
if (!folder) {
  const query = "trashed = false and mimeType = 'application/vnd.google-apps.folder' and appProperties has { key='johnLogbookFolder' and value='v1' }";
  const listed = await request(`https://www.googleapis.com/drive/v3/files?${new URLSearchParams({ q: query, fields: "files(id,name)", pageSize: "2" })}`);
  if (!listed.ok) throw new Error(`Google Drive HTTP ${listed.status}`);
  const data = await listed.json();
  if (data.files?.length > 1) throw new Error("Ada beberapa folder aplikasi; pilih satu secara manual.");
  folder = data.files?.[0];
}
if (!folder) {
  const created = await request("https://www.googleapis.com/drive/v3/files?fields=id,name", {
    method: "POST", body: JSON.stringify({ name: "John Mustard – Logbook", mimeType: "application/vnd.google-apps.folder", appProperties: { johnLogbookFolder: "v1" } })
  });
  if (!created.ok) throw new Error(`Google Drive create folder HTTP ${created.status}`);
  folder = await created.json();
}
fs.writeFileSync("data/logbook-folder.json", JSON.stringify({ id: folder.id, url: `https://drive.google.com/drive/folders/${folder.id}` }, null, 2));
console.log(JSON.stringify({ folderId: folder.id, folderName: folder.name }));
