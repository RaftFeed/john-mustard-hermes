const THOUGHT_OPENER_REGEX = /^(?:Analyzing\b|Thinking Process|Chain of Thought|My Initial Approach|Understanding the User|Okay,\s*(?:here'?s|let'?s|let\s*me|i(?:'ll|\s+need|\s+should|\s+will|\s+can|\s+think|\s+see|\s+have|'m)|break\s*down|so\s+\w+\s+has run)|Interpretation|Breakdown|Examining|Investigating|Process(?:ing)?:|Wait\b|Hmm+\b|Let\s*me\b|Let'?s\b|Aha!?\b|Look at\b|Looking at\b|Now I\b|I (?:need|should|will|can|think|see|have)\b|The tool\b|The response\b|So the\b|Alright\b|First,\s|Debugging\b|Troubleshooting\b|Diagnostic\b|User (?:wants|asked|is asking)\b|The user\b|Checking (?:the|vault|database|notes)\b|Here'?s (?:the|a) summary\b|Assuming I'm\b|As an? (?:expert|developer)\b|Expert developer\b)/i;

// Hard reasoning fingerprints: leaked tool-result dumps / raw tool-call notation.
// These never appear in a genuine user-facing reply, so they are never salvageable.
const THOUGHT_FINGERPRINT_REGEX = /(?:\bdefault_api:\s*\w|\bLet'?s (?:re-?read|see|check)\b|\bre-?read the (?:first|previous)\b|\btool (?:output|result|call)s?\b|"(?:deletedId|formattedList|remainingCount|toolResult|todoId|success)"|\btool_calls\b|\bchain[- ]of[- ]thought\b|\b(?:I\s+just\s+called|called|calling|I just tried to|tried calling)\s+\w+(?:Todo|Reminder|Detail|Vault|File)\b|\bwith todoId:\b|\bgetTodoDetail\b|\b(?:in the output of|output of)\s+\w+(?:Todos|Reminders|Files|Vault)\b|\btodo:\s*\{[^}]*id:\s*\d+|\bLooking at the vault\b|\bChecking the vault\b|\bUser wants to\b|\bassuming I'm an? (?:expert|developer|reviewer)\b|\bexpert developer\b|\bDebugging the \w+(?:Function|Method|Tool)?\b|\b\w+\s+has run\b|\bDid the \w+\s+get added\b|\bbypass the return value\b|\bcheck the underlying data structure\b|\bground truth\b|\bBefore I jump to conclusions\b|\bI'll call \w+\b|\bcall \w+\s+to see if\b)/i;

// A real reply appended after a reasoning preamble (used to salvage mixed outputs).
const THOUGHT_TRAILING_REPLY_REGEX = /\n\n(?=(?:🤠|🌄|🌅|⏰|Siap|Beres|Halo|Woles|Waduh|Oke|Baik|Yuk|Untuk|Berikut|Daftar|Maaf|Tentu|Mau\b|File\b|Format\b|Bisa\b|Kamu\b|Lu\b|Ada\b|Saya\b|Aku\b|Gue\b|Gw\b|Lord\b|Mami\b|Papi\b|\[(?:To-Do|Pengingat|\d+)[^\]]*\]|\*[A-Z])[^\n]*)/i;

// Header penanda output "daftar penuh" (to-do list / daftar acara / vault / catatan / kontak / dsb). Kartu satuan (add/update) tidak termasuk.
export const FULL_LIST_HEADER_REGEX = /\[To-Do List|\[Daftar|\[Document Vault|\*\[Document Vault|📁 \[Document Vault|\[Catatan Pribadi|\[Direktori Kontak|👥 \[Direktori Kontak|Tidak ada (?:tugas|acara|pengingat|catatan|file)|Belum ada (?:jadwal|agenda|pengingat|catatan|skill|ide|request|file|tugas)|Direktori kontak masih kosong|\*\[HERMES|\*\[SERVER HEALTH/i;

// Tool yang menerima nomor urut visual; dipakai untuk pra-resolve per batch.
export const TODO_INDEX_ARG_BY_TOOL = { completeTodo: "todoId", deleteTodo: "todoId", updateTodo: "todoId", getTodoDetail: "todoId" };
export const REMINDER_INDEX_ARG_BY_TOOL = { deleteReminder: "reminderId", updateReminder: "reminderId" };
// Nomor urut untuk batal-selesai diresolusi terhadap daftar yang menyertakan tugas selesai.
export const UNCOMPLETE_INDEX_ARG_BY_TOOL = { uncompleteTodo: "todoId" };

export function isInternalThoughtText(text) {
  if (!text || typeof text !== "string") return false;
  const t = text.trim().replace(/^[\s#*_~`>]+/, "");
  if (THOUGHT_OPENER_REGEX.test(t) || THOUGHT_FINGERPRINT_REGEX.test(t)) return true;

  const lines = t.split("\n").map((l) => l.trim().replace(/^[\s#*_~`>]+/, "")).filter(Boolean);
  if (lines.length > 0) {
    if (THOUGHT_OPENER_REGEX.test(lines[0]) || (lines[1] && THOUGHT_OPENER_REGEX.test(lines[1]))) {
      return true;
    }
    for (const line of lines.slice(0, 5)) {
      if (/^(?:Debugging the\b|Here'?s (?:the|a) summary\b|Okay,\s*so\s*\w+\s*has run\b)/i.test(line)) {
        return true;
      }
    }
  }
  return false;
}

export function stripThoughtBlocks(text) {
  if (!text || typeof text !== "string") return "";
  const cleaned = text.replace(/<thought>[\s\S]*?<\/thought>/gi, "").trim();

  if (isInternalThoughtText(cleaned)) {
    // Check if there is an Indonesian/formatted response section after thought paragraphs
    const match = cleaned.match(THOUGHT_TRAILING_REPLY_REGEX);
    if (match && match.index !== undefined) {
      const trailing = cleaned.slice(match.index).trim();
      // Only salvage if trailing part is a clean user-facing reply (not containing leaked tool dumps)
      if (!THOUGHT_FINGERPRINT_REGEX.test(trailing) && !isInternalThoughtText(trailing)) {
        return trailing;
      }
    }
    // Tool-result dumps / raw tool-call notation without clean trailing reply: drop entirely
    if (THOUGHT_FINGERPRINT_REGEX.test(cleaned)) {
      return "";
    }
    // Entire text is internal thinking trace
    return "";
  }

  return cleaned;
}

export function extractCandidateText(content) {
  if (!content || !Array.isArray(content.parts)) return "";

  // 1. Prioritaskan parts yang bukan internal thought/reasoning (thought !== true)
  const nonThoughtParts = content.parts.filter((p) => p.text && !p.thought);
  if (nonThoughtParts.length > 0) {
    let combined = nonThoughtParts.map((p) => p.text).join("\n").trim();
    combined = stripThoughtBlocks(combined);
    if (isInternalThoughtText(combined)) {
      return "";
    }
    return combined;
  }

  // 2. Fallback jika seluruh part bertanda thought atau hanya 1 text part
  const anyTextPart = content.parts.find((p) => p.text);
  if (!anyTextPart) return "";
  let raw = anyTextPart.text;
  raw = stripThoughtBlocks(raw);
  if (isInternalThoughtText(raw)) {
    // Seluruh teks adalah CoT internal yang bocor, jangan kirim ke user
    return "";
  }
  return raw;
}
