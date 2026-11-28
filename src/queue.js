import assert from "node:assert";
import { parseFastCommand } from "./commands.js";

/**
 * Per-Chat FIFO Queue with 1.0s Burst Debouncing & Mid-Turn Mailbox Steering (Helmis pattern)
 * Coalesces rapid sequential messages within delayMs (default 1000ms),
 * routes follow-up messages during in-flight turns directly to the active turn mailbox,
 * and maintains strict sequential order per chat to prevent race conditions.
 *
 * Semantic coalescing: when a turn is only an instruction ("tambahin ke todo")
 * and the content arrives after the debounce window, the next short fragment is
 * merged into that instruction instead of becoming a new intent.
 */
const PENDING_TTL_MS = 60 * 60 * 1000;
const INSTRUCTION_ONLY_RE = /^\s*(?:tambah(?:in|kan)?|catat|simpan|bikin)(?:\s+(?:ke\s+)?(?:todo|to-do|tugas|catatan|notes?))?\s*[.!]?\s*$/i;

function stripMention(body) {
  return String(body || "").replace(/^@\S+\s*/, "").trim();
}

export function isInstructionOnly(body) {
  return INSTRUCTION_ONLY_RE.test(stripMention(body));
}

export function isContinuationFragment(body) {
  const text = stripMention(body);
  if (!text || text.length >= 100) return false;
  if (/^[#/]/.test(text)) return false;
  if (parseFastCommand(text)) return false;
  return true;
}

export class ChatQueue {
  constructor(handler, delayMs = 1000) {
    this.handler = handler;
    this.delayMs = delayMs;
    this.chats = new Map(); // chatId -> { queue: [], mailbox: null, timer: null, running: false }
  }

  getMailbox(chatId) {
    const entry = this.chats.get(chatId);
    return entry?.mailbox || null;
  }

  enqueue(incoming) {
    if (!incoming || !incoming.from) return;
    const chatId = incoming.from;

    let chat = this.chats.get(chatId);
    if (!chat) {
      chat = {
        queue: [],
        mailbox: null,
        timer: null,
        running: false,
        pendingInstruction: null
      };
      this.chats.set(chatId, chat);
    }

    // 0. Resolve a pending instruction across debounce windows: "tambahin ke
    // todo" then "beli ayam" two seconds later is one intent, not two.
    const pending = chat.pendingInstruction;
    if (pending && Date.now() - pending.at < PENDING_TTL_MS && isContinuationFragment(incoming.body)) {
      incoming = { ...incoming, body: `${pending.instruction}: ${stripMention(incoming.body)}` };
      chat.pendingInstruction = null;
    } else if (pending && Date.now() - pending.at >= PENDING_TTL_MS) {
      chat.pendingInstruction = null;
    }

    // 1. Jika turn sedang aktif berjalan di chat ini, rute pesan langsung ke mailbox aktif (Mid-Turn Steering)
    // KECUALI jika pesan adalah Fast Command: tahan di queue agar dieksekusi terpisah & bersih setelah turn selesai
    const cleanBody = (incoming.body || "").replace(/^@\S+\s*/, "").trim();
    const isFast = Boolean(parseFastCommand(cleanBody) || parseFastCommand(incoming.body || ""));
    const sender = String(incoming.senderNumber || incoming.from);
    if (chat.mailbox && !isFast && !incoming.voiceCall && !incoming.hasMedia && !incoming.mediaUrl &&
        sender === chat.activeSender && chat.queue.length === 0) {
      chat.mailbox.push(incoming);
      return;
    }

    // 2. Jika pesan media, bypass debounce delay
    if (incoming.hasMedia || incoming.voiceCall) {
      if (chat.timer) clearTimeout(chat.timer);
      chat.timer = null;
      chat.queue.push(incoming);
      this._processQueue(chatId);
      return;
    }

    // 3. Burst debouncing (1.0s)
    chat.queue.push(incoming);
    if (chat.timer) clearTimeout(chat.timer);

    chat.timer = setTimeout(() => {
      chat.timer = null;
      this._processQueue(chatId);
    }, this.delayMs);
  }

  async _processQueue(chatId) {
    const chat = this.chats.get(chatId);
    if (!chat || chat.running || chat.queue.length === 0) return;

    chat.running = true;

    // Ambil dan gabungkan seluruh batch debounce
    // Voice requests carry distinct audio buffers and completion callbacks.
    const first = chat.queue[0];
    const sender = String(first.senderNumber || first.from);
    const standalone = m => m.voiceCall || m.hasMedia || m.mediaUrl ||
      parseFastCommand((m.body || "").replace(/^@\S+\s*/, "").trim());
    let count = 1;
    if (!standalone(first)) {
      while (count < chat.queue.length) {
        const next = chat.queue[count];
        if (standalone(next) || String(next.senderNumber || next.from) !== sender) break;
        count++;
      }
    }
    chat.activeSender = sender;
    const batch = chat.queue.splice(0, count);

    // A lone instruction with no content opens a pending-action window.
    if (batch.length === 1 && isInstructionOnly(batch[0].body)) {
      chat.pendingInstruction = { instruction: stripMention(batch[0].body), at: Date.now() };
    }

    const firstMsg = { ...batch[0] };
    const combinedTexts = batch.map((m) => m.body).filter(Boolean);
    firstMsg.body = combinedTexts.join("\n");
    firstMsg.id = batch[batch.length - 1].id;
    firstMsg.timestamp = batch[batch.length - 1].timestamp;

    // Pasang mailbox aktif selama turn ReAct berlangsung
    const mailbox = [];
    chat.mailbox = mailbox;
    firstMsg.mailbox = mailbox;

    try {
      await this.handler(firstMsg);
    } catch (err) {
      console.error(`ChatQueue error [${chatId}]:`, err.message);
    } finally {
      chat.mailbox = null;
      chat.activeSender = null;
      chat.running = false;

      // Transfer pesan yang masuk di detik-detik akhir turn kembali ke queue
      if (mailbox.length > 0) {
        chat.queue.unshift(...mailbox);
        setTimeout(() => this._processQueue(chatId), 20);
      } else if (chat.queue.length > 0) {
        setTimeout(() => this._processQueue(chatId), 20);
      }
    }
  }
}

// ponytail: per-chat mailbox queue with zero external broker, stdlib map & timers
export function createDebounceQueue(handler, delayMs = 1000) {
  const manager = new ChatQueue(handler, delayMs);
  const enqueueFn = (msg) => manager.enqueue(msg);
  enqueueFn.manager = manager;
  return enqueueFn;
}

// ponytail: sliding window in-memory rate limiter, stdlib Map + Date.now
export class RateLimiter {
  constructor(limit = 15, windowMs = 60_000) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.senders = new Map();
  }

  isRateLimited(senderId) {
    if (!senderId) return false;
    const now = Date.now();
    const timestamps = (this.senders.get(senderId) || []).filter((t) => now - t < this.windowMs);
    if (timestamps.length >= this.limit) {
      this.senders.set(senderId, timestamps);
      return true;
    }
    timestamps.push(now);
    this.senders.set(senderId, timestamps);
    return false;
  }

  reset(senderId) {
    if (senderId) this.senders.delete(senderId);
    else this.senders.clear();
  }
}


if (process.argv[1]?.replace(/\\/g, "/").endsWith("src/queue.js")) {
  const processed = [];
  const midTurnReceived = [];

  const fakeHandler = async (msg) => {
    processed.push(msg.body);
    // Simulasi turn lama (80ms)
    await new Promise((r) => setTimeout(r, 80));
    // Simulasi ReAct loop draining mailbox
    if (msg.mailbox && msg.mailbox.length > 0) {
      const steered = msg.mailbox.splice(0, msg.mailbox.length);
      midTurnReceived.push(...steered);
    }
  };

  const queue = createDebounceQueue(fakeHandler, 40);

  // 1. Send 3 rapid messages (debounce coalescence)
  queue({ from: "user1", body: "halo", id: "1" });
  queue({ from: "user1", body: "tolong ingatkan", id: "2" });
  queue({ from: "user1", body: "besok jam 9", id: "3" });

  // 2. Setelah 60ms (turn mulai jalan), kirim mid-turn steering
  setTimeout(() => {
    queue({ from: "user1", body: "eh ganti jam 10 ya", id: "4" });
  }, 60);

  setTimeout(() => {
    assert.strictEqual(processed.length, 1);
    assert.strictEqual(processed[0], "halo\ntolong ingatkan\nbesok jam 9");
    assert.strictEqual(midTurnReceived.length, 1);
    assert.strictEqual(midTurnReceived[0].body, "eh ganti jam 10 ya");
    console.log("Queue debounce & mid-turn mailbox self-test OK");
  }, 200);
}
