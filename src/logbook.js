import fs from "node:fs";
import path from "node:path";
import { createHash, randomUUID } from "node:crypto";
import { gzipSync } from "node:zlib";
import { writeSheet, ensureBookSpreadsheet } from "./google-sheets.js";

export const CSV_COLUMNS = ["tanggal", "mulai", "selesai", "keterangan", "file", "tipe", "lokasi", "berita"];
const fields = CSV_COLUMNS.filter(key => key !== "file");
const syncing = new WeakMap();

export const LOGBOOK_HELP = `*Panduan logbook*
• Buat: #logbook new <nama>
• Daftar buku: #logbook books
• Pilih buku: #logbook use <ID>
• Kirim foto JPG/PNG dengan caption yang menyebut logbook dan informasi kegiatannya.
• #logbook on mencatat semua foto ke buku aktif; #logbook off hanya mencatat foto dengan caption logbook. Membuat atau memilih buku tidak mengubah pengaturan ini.
• Lengkapi tanggal, jam mulai–selesai, deskripsi, tipe, lokasi, dan kategori lewat chat. Informasi yang kurang tetap draft dan akan ditanyakan.
• #logbook menampilkan status dan tautan Sheets. Koreksi lewat chat dengan ID entri.
• #logbook sync mencoba sinkronisasi ulang; #logbook export mengirim CSV dan bukti untuk buku aktif. Ekstrak arsip sebelum digunakan di IPB Auto Logbook.
• Sheets adalah salinan pemantauan; edit langsung di sana akan tertimpa sinkronisasi.`;

export function isLogbookOwner(chatId, ownerPhone) {
  if (!chatId || String(chatId).endsWith("@g.us")) return false;
  // Do not use legacy phone normalization here: it aliases suffix 7838 to owner.
  let caller = String(chatId).split("@")[0].split(":")[0];
  if (!/^\d+$/.test(caller)) return false;
  if (String(chatId).endsWith("@lid")) return caller === (process.env.OWNER_LID || "228140156772422");
  if (caller.startsWith("0")) caller = "62" + caller.slice(1);
  return caller === ownerPhone;
}

export function initLogbook(db) {
  db.exec(`CREATE TABLE IF NOT EXISTS logbook_books (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, spreadsheet_id TEXT NOT NULL DEFAULT ''
  )`);
  if (!db.prepare("PRAGMA table_info(logbook_books)").all().some(column => column.name === "spreadsheet_id")) {
    db.exec("ALTER TABLE logbook_books ADD COLUMN spreadsheet_id TEXT NOT NULL DEFAULT ''");
  }
  db.prepare("INSERT OR IGNORE INTO logbook_books(id, name) VALUES (1, ?)").run("Logbook utama");
  db.exec(`CREATE TABLE IF NOT EXISTS logbook_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL UNIQUE,
    book_id INTEGER NOT NULL DEFAULT 1,
    vault_id INTEGER NOT NULL, data TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
  )`);
  if (!db.prepare("PRAGMA table_info(logbook_entries)").all().some(column => column.name === "book_id")) {
    db.exec("ALTER TABLE logbook_entries ADD COLUMN book_id INTEGER NOT NULL DEFAULT 1");
  }
}

export function listLogbooks(store) {
  return store.db.prepare("SELECT * FROM logbook_books ORDER BY id").all();
}

export function activeLogbook(store) {
  const id = Number(store.getSetting("logbook_active") || 1);
  return store.db.prepare("SELECT * FROM logbook_books WHERE id = ?").get(id) || { id: 1, name: "Logbook utama" };
}

export function selectLogbook(store, id) {
  if (!Number.isSafeInteger(id) || !store.db.prepare("SELECT id FROM logbook_books WHERE id = ?").get(id)) throw new Error("ID logbook tidak ditemukan.");
  store.setSetting("logbook_active", String(id));
  return activeLogbook(store);
}

export function createLogbook(store, name) {
  if (typeof name !== "string" || !name.trim() || name.trim().length > 80) throw new Error("Nama logbook wajib diisi, maksimal 80 karakter.");
  const clean = name.trim();
  const existing = store.db.prepare("SELECT id FROM logbook_books WHERE name = ?").get(clean);
  const id = existing?.id || Number(store.db.prepare("INSERT INTO logbook_books(name) VALUES (?)").run(clean).lastInsertRowid);
  store.setSetting("logbook_dirty", "1");
  return selectLogbook(store, id);
}

export function logbookRows(store, bookId = activeLogbook(store).id) {
  return store.db.prepare("SELECT * FROM logbook_entries WHERE book_id = ? ORDER BY id").all(bookId).map(row => ({
    ...row, ...JSON.parse(row.data)
  }));
}

export function missingFields(row) {
  return fields.filter(key => !String(row[key] || "").trim());
}

export function validateLogbook(data) {
  for (const key of fields) {
    if (data[key] !== undefined && (typeof data[key] !== "string" || data[key].length > 4000)) {
      throw new Error(`Kolom ${key} harus teks, maksimal 4000 karakter.`);
    }
  }
  if (data.tanggal) {
    const match = data.tanggal.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
    const date = match && new Date(`${match[3]}-${match[2]}-${match[1]}T00:00:00Z`);
    if (!match || !Number.isFinite(date.getTime()) || date.getUTCDate() !== +match[1] || date.getUTCMonth() + 1 !== +match[2]) {
      throw new Error("Tanggal harus valid dalam format DD/MM/YYYY.");
    }
  }
  for (const key of ["mulai", "selesai"]) {
    if (data[key] && !/^([01]\d|2[0-3]):[0-5]\d$/.test(data[key])) throw new Error(`${key} harus HH:MM.`);
  }
  if (data.mulai && data.selesai && data.selesai <= data.mulai) throw new Error("Jam selesai harus setelah mulai pada hari yang sama.");
  if (data.tipe && !["online", "offline", "hybrid"].includes(data.tipe)) throw new Error("Tipe: online/offline/hybrid.");
  if (data.berita && !["kegiatan", "ujian", "bimbingan"].includes(data.berita)) throw new Error("Berita: kegiatan/ujian/bimbingan.");
}

export function createPhotoDraft(store, { buffer, vaultId, source }) {
  // Source is an envelope ID, never a model-provided filename or path.
  const key = `${activeLogbook(store).id}:${source || createHash("sha256").update(buffer).digest("hex")}`;
  store.db.prepare("INSERT OR IGNORE INTO logbook_entries(source, book_id, vault_id, data) VALUES (?, ?, ?, ?)")
    .run(key, activeLogbook(store).id, vaultId, JSON.stringify(Object.fromEntries(fields.map(key => [key, ""]))));
  const row = store.db.prepare("SELECT id FROM logbook_entries WHERE source = ?").get(key);
  store.setSetting("logbook_dirty", "1");
  return row.id;
}

export function updateLogbook(store, id, patch) {
  if (!Number.isSafeInteger(id) || id < 1) throw new Error("ID logbook tidak valid.");
  const row = store.db.prepare("SELECT data FROM logbook_entries WHERE id = ? AND book_id = ?").get(id, activeLogbook(store).id);
  if (!row) throw new Error("Entri logbook tidak ditemukan.");
  const data = JSON.parse(row.data);
  for (const key of fields) if (Object.hasOwn(patch, key)) data[key] = patch[key];
  validateLogbook(data);
  store.db.prepare("UPDATE logbook_entries SET data = ?, revision = revision + 1 WHERE id = ?").run(JSON.stringify(data), id);
  store.setSetting("logbook_dirty", "1");
  return { id, ...data, missing: missingFields(data) };
}

export function evidenceName(store, row) {
  const file = store.getVaultFileById(row.vault_id);
  const extension = { "image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf" }[file?.mimetype];
  if (!extension) throw new Error(`Bukti logbook #${row.id} harus JPG, PNG, atau PDF.`);
  return `files/${row.id}${extension}`;
}

export async function syncLogbook(store, options = {}) {
  if (!store?.db || (!process.env.LOGBOOK_FOLDER_ID && !process.env.LOGBOOK_SHEET_ID)) return { synced: false, reason: "Google Sheets belum dikonfigurasi." };
  if (syncing.has(store)) return syncing.get(store);
  const task = (async () => {
    try {
      const books = listLogbooks(store);
      const snapshotFor = () => JSON.stringify(listLogbooks(store).map(book => [book.id, ...logbookRows(store, book.id).map(row => `${row.id}:${row.revision}`)]));
      const snapshot = snapshotFor();
      let url = "";
      if (process.env.LOGBOOK_FOLDER_ID && !store.getSetting("logbook_instance_id")) store.setSetting("logbook_instance_id", randomUUID());
      for (const book of books) {
        const rows = logbookRows(store, book.id);
        const values = [ [...CSV_COLUMNS, "id", "status"], ...rows.map(row => [
          ...CSV_COLUMNS.map(key => key === "file" ? evidenceName(store, row) : row[key] || ""),
          String(row.id), missingFields(row).length ? `draft: ${missingFields(row).join(", ")}` : "siap ekspor"
        ]) ];
        const tab = `Logbook ${book.id} - ${book.name.replace(/[\[\]:*?/\\]/g, "_")}`;
        if (process.env.LOGBOOK_FOLDER_ID) {
          const spreadsheetId = book.spreadsheet_id || await (options.provisioner || ensureBookSpreadsheet)(book, {
            folderId: process.env.LOGBOOK_FOLDER_ID, bookKey: `${store.getSetting("logbook_instance_id")}:${book.id}`
          });
          store.db.prepare("UPDATE logbook_books SET spreadsheet_id = ? WHERE id = ?").run(spreadsheetId, book.id);
          await (options.writer || writeSheet)(values, { spreadsheetId, tab: null });
        } else {
          // Backward compatibility until an existing installation configures its folder.
          url = await (options.writer || writeSheet)(values, { tab });
        }
      }
      if (process.env.LOGBOOK_FOLDER_ID) url = `https://docs.google.com/spreadsheets/d/${activeLogbook(store).spreadsheet_id}/edit`;
      const unchanged = snapshot === snapshotFor();
      if (unchanged) store.setSetting("logbook_dirty", "0");
      store.setSetting("logbook_sync_error", "");
      store.setSetting("logbook_synced_at", new Date().toISOString());
      return { synced: unchanged, url, ...(unchanged ? {} : { reason: "Ada perubahan baru saat sync; pembaruan berikutnya masih antre." }) };
    } catch (error) {
      store.setSetting("logbook_dirty", "1");
      store.setSetting("logbook_sync_error", "Sinkronisasi Google Sheets belum berhasil; data lokal aman.");
      return { synced: false, reason: "Sinkronisasi gagal; data lokal aman. Pembaruan akan dicoba kembali." };
    }
  })();
  syncing.set(store, task);
  try { return await task; } finally { syncing.delete(store); }
}

export function logbookStatus(store) {
  const rows = logbookRows(store);
  const book = activeLogbook(store);
  const syncedAt = new Date(store.getSetting("logbook_synced_at") || "");
  const syncTime = Number.isFinite(syncedAt.getTime())
    ? new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Jakarta", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(syncedAt).replace(",", "") + " WIB"
    : "belum";
  return `*Logbook #${book.id}: ${book.name}* (${rows.length} entri)\nFoto otomatis ke logbook: ${store.getSetting("logbook_enabled") === "1" ? "aktif" : "nonaktif"}\n` +
    rows.slice(-15).map(row => `#${row.id} ${row.tanggal || "tanpa tanggal"} — ${row.keterangan || "belum dideskripsikan"}\n${missingFields(row).length ? "Draft, lengkapi: " + missingFields(row).join(", ") : "Siap ekspor"}`).join("\n") +
    `\nSync terakhir: ${syncTime}\n${store.getSetting("logbook_sync_error") || ""}` +
    (store.getSetting("logbook_dirty") === "1" ? "\nAda pembaruan lokal yang belum tersinkron." : "") +
    (book.spreadsheet_id ? `\nhttps://docs.google.com/spreadsheets/d/${encodeURIComponent(book.spreadsheet_id)}/edit`
      : process.env.LOGBOOK_FOLDER_ID ? "\nSpreadsheet logbook belum tersinkron."
      : process.env.LOGBOOK_SHEET_ID ? `\nhttps://docs.google.com/spreadsheets/d/${encodeURIComponent(process.env.LOGBOOK_SHEET_ID)}/edit` : "\nGoogle Sheets belum dikonfigurasi.");
}

export function logbookDashboard(store) {
  const selected = activeLogbook(store).id;
  const counts = new Map();
  for (const row of store.db.prepare("SELECT book_id, data FROM logbook_entries").iterate()) {
    const count = counts.get(row.book_id) || { entries: 0, complete: 0, drafts: 0 };
    count.entries++;
    let data;
    try { data = JSON.parse(row.data); } catch { data = {}; }
    if (missingFields(data || {}).length) count.drafts++; else count.complete++;
    counts.set(row.book_id, count);
  }
  const syncedAt = new Date(store.getSetting("logbook_synced_at") || "").getTime();
  const folder = process.env.LOGBOOK_FOLDER_ID || "";
  return {
    books: listLogbooks(store).map(book => ({ id: book.id, name: book.name, active: book.id === selected,
      ...(counts.get(book.id) || { entries: 0, complete: 0, drafts: 0 }),
      spreadsheet_url: /^[a-zA-Z0-9_-]+$/.test(book.spreadsheet_id || "")
        ? `https://docs.google.com/spreadsheets/d/${book.spreadsheet_id}/edit` : null })),
    sync: { synced_at: Number.isFinite(syncedAt) ? syncedAt : null,
      pending: store.getSetting("logbook_dirty") === "1", error: store.getSetting("logbook_sync_error") || "" },
    folder_url: /^[a-zA-Z0-9_-]+$/.test(folder) ? `https://drive.google.com/drive/folders/${folder}` : null
  };
}

// Native tar.gz: includes CSV plus real attachments, no archiver dependency.
function tarEntry(name, contents) {
  const header = Buffer.alloc(512);
  header.write(name, 0, 100, "utf8");
  const octal = (value, offset, length) => header.write(value.toString(8).padStart(length - 1, "0") + "\0", offset, length, "ascii");
  octal(0o644, 100, 8); octal(0, 108, 8); octal(0, 116, 8);
  octal(contents.length, 124, 12); octal(0, 136, 12);
  header.fill(32, 148, 156); header[156] = 48;
  header.write("ustar\0", 257, 6, "ascii"); header.write("00", 263, 2);
  const checksum = header.reduce((sum, byte) => sum + byte, 0);
  header.write(checksum.toString(8).padStart(6, "0") + "\0 ", 148, 8, "ascii");
  return [header, contents, Buffer.alloc((512 - contents.length % 512) % 512)];
}

export function exportLogbook(store, destination) {
  const rows = logbookRows(store).filter(row => !missingFields(row).length);
  if (!rows.length) throw new Error("Belum ada entri lengkap untuk diekspor.");
  const csvCell = value => {
    let text = String(value || "");
    if (/^[\s]*[=+@-]/.test(text)) text = "'" + text;
    return `"${text.replace(/"/g, '""')}"`;
  };
  const records = rows.map(row => CSV_COLUMNS.map(key => key === "file" ? evidenceName(store, row) : row[key]));
  const csv = CSV_COLUMNS.join(",") + "\r\n" + records.map(row => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
  const chunks = tarEntry("data.csv", Buffer.from(csv));
  let total = Buffer.byteLength(csv);
  for (const row of rows) {
    const file = store.getVaultFileById(row.vault_id);
    const filepath = fs.realpathSync(file.filepath);
    const root = fs.realpathSync("vault") + path.sep;
    if (!filepath.startsWith(root)) throw new Error("Bukti berada di luar Vault.");
    total += fs.statSync(filepath).size;
    if (total > 40 * 1024 * 1024) throw new Error("Ekspor melebihi 40 MB. Ekspor langsung dari server diperlukan.");
    chunks.push(...tarEntry(evidenceName(store, row), fs.readFileSync(filepath)));
  }
  chunks.push(Buffer.alloc(1024));
  fs.writeFileSync(destination, gzipSync(Buffer.concat(chunks)));
  return rows.length;
}
