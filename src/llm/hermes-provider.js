import { generateContent } from "./cascade.js";
import { geminiPayloadToOpenAI } from "./adapter.js";

// Keep all provider calls on John's existing key rotation and model cascade.
export function createHermesProvider(rotator, cascade, deadline, maxCalls = 5, onModel = null, budget = null, signal = null) {
  let calls = 0;
  return async function provide(request) {
    signal?.throwIfAborted();
    calls = budget ? ++budget.calls : calls + 1;
    if (calls > maxCalls || Date.now() >= deadline) throw new Error("Turn budget exhausted");
    if (request.stream || !Array.isArray(request.messages)) throw new Error("Only non-streaming chat is supported");
    const names = new Map();
    const contents = [];
    const system = [];
    for (const message of request.messages) {
      if (message.role === "system" || message.role === "developer") {
        system.push(String(message.content || "")); continue;
      }
      if (message.role === "tool") {
        const name = names.get(message.tool_call_id);
        if (!name) throw new Error("Unknown tool response");
        contents.push({ role: "user", parts: [{ functionResponse: { name, id: message.tool_call_id,
          response: { result: message.content } } }] });
        continue;
      }
      const parts = [];
      if (typeof message.content === "string" && message.content) parts.push({ text: message.content });
      else if (Array.isArray(message.content)) {
        for (const part of message.content) {
          if (part.type !== "text") throw new Error("Hermes text pilot does not accept media");
          parts.push({ text: part.text });
        }
      }
      for (const call of message.tool_calls || []) {
        names.set(call.id, call.function.name);
        parts.push({ functionCall: { name: call.function.name, args: JSON.parse(call.function.arguments || "{}") } });
      }
      if (parts.length) contents.push({ role: message.role === "assistant" ? "model" : "user", parts });
    }
    // Reserve the last provider call for a final answer from verified results.
    const finalize = calls >= maxCalls || deadline - Date.now() < 15_000;
    const mode = finalize || !request.tools?.length || request.tool_choice === "none" ? "NONE" : request.tool_choice === "required" ? "ANY" : "AUTO";
    const response = await generateContent(rotator, {
      systemInstruction: { parts: [{ text: system.join("\n\n") }] }, contents,
      tools: [{ functionDeclarations: (request.tools || []).map(t => ({
        name: t.function.name, description: t.function.description, parameters: t.function.parameters
      })) }], toolConfig: { functionCallingConfig: { mode } }
    }, cascade, { deadline, onModel, signal });
    signal?.throwIfAborted();
    const candidate = response.candidates?.[0]?.content;
    const content = candidate && { ...candidate, role: "model", parts: candidate.parts?.filter(p => !p.thought) };
    const message = content ? geminiPayloadToOpenAI("", { contents: [content] }).messages[0] : null;
    if (!message) throw new Error("Empty provider response");
    const usage = response.usageMetadata || {};
    return { id: `john_${calls}`, object: "chat.completion", model: response.modelVersion || cascade[0],
      choices: [{ index: 0, message, finish_reason: message.tool_calls?.length ? "tool_calls" : "stop" }],
      usage: { prompt_tokens: usage.promptTokenCount || 0, completion_tokens: usage.candidatesTokenCount || 0,
        total_tokens: usage.totalTokenCount || 0 } };
  };
}
