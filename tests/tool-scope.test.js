import test from "node:test";
import assert from "node:assert/strict";
import { availableToolDeclarations, executeTool } from "../src/llm/tools.js";
import { OWNER_PHONE } from "../src/db.js";

test("background jobs cannot discover or execute direct messaging", async () => {
  const owner = { chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE };
  assert.equal(availableToolDeclarations(owner).some(t => t.name === "sendDirectMessage"), true);
  const job = { ...owner, agentJobId: "job-test" };
  assert.equal(availableToolDeclarations(job).some(t => t.name === "sendDirectMessage"), false);
  // Empty arguments would produce recipient validation if the execution guard was skipped.
  const denied = await executeTool("sendDirectMessage", {}, job);
  assert.match(denied.toolResult.error, /background/i);
});
