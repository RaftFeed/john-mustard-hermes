import test from "node:test";
import assert from "node:assert";
import { createDebounceQueue, isContinuationFragment, isInstructionOnly } from "../src/queue.js";

test("ChatQueue: burst debouncing coalesces rapid messages into single payload", async () => {
  const processed = [];
  const fakeHandler = async (msg) => {
    processed.push(msg.body);
  };

  const queue = createDebounceQueue(fakeHandler, 40);
  queue({ from: "chat1", body: "halo", id: "1" });
  queue({ from: "chat1", body: "tolong ingatkan", id: "2" });
  queue({ from: "chat1", body: "besok jam 9", id: "3" });

  await new Promise((r) => setTimeout(r, 90));

  assert.strictEqual(processed.length, 1);
  assert.strictEqual(processed[0], "halo\ntolong ingatkan\nbesok jam 9");
});

test("ChatQueue: mid-turn mailbox injection routes messages while turn is active", { timeout: 5000 }, async () => {
  const processed = [];
  const midTurnReceived = [];
  let markStarted, releaseTurn, markFinished;
  const started = new Promise(resolve => { markStarted = resolve; });
  const resume = new Promise(resolve => { releaseTurn = resolve; });
  const finished = new Promise(resolve => { markFinished = resolve; });

  const fakeHandler = async (msg) => {
    processed.push(msg.body);
    markStarted();
    await resume;
    if (msg.mailbox && msg.mailbox.length > 0) {
      const steered = msg.mailbox.splice(0, msg.mailbox.length);
      midTurnReceived.push(...steered);
    }
    markFinished();
  };

  const queue = createDebounceQueue(fakeHandler, 30);
  queue({ from: "chat2", body: "pesan awal", id: "a" });

  await started;
  queue({ from: "chat2", body: "pesan susulan saat turn jalan", id: "b" });
  releaseTurn();
  await finished;

  assert.strictEqual(processed.length, 1);
  assert.strictEqual(midTurnReceived.length, 1);
  assert.strictEqual(midTurnReceived[0].body, "pesan susulan saat turn jalan");
});

test("ChatQueue: fast commands bypass mid-turn mailbox and execute as separate sequential turn", async () => {
  const processed = [];
  const midTurnReceived = [];

  const fakeHandler = async (msg) => {
    processed.push(msg.body);
    await new Promise((r) => setTimeout(r, 60));
    if (msg.mailbox && msg.mailbox.length > 0) {
      const steered = msg.mailbox.splice(0, msg.mailbox.length);
      midTurnReceived.push(...steered);
    }
  };

  const queue = createDebounceQueue(fakeHandler, 20);
  queue({ from: "chat3", body: "pesan awal turn panjang", id: "m1" });

  setTimeout(() => {
    queue({ from: "chat3", body: "1 apus", id: "m2" });
  }, 35);

  await new Promise((r) => setTimeout(r, 180));

  assert.strictEqual(midTurnReceived.length, 0); // Not injected into active mailbox!
  assert.strictEqual(processed.length, 2); // Executed as clean second turn!
  assert.strictEqual(processed[1], "1 apus");
});

test("ChatQueue: instruction then content across debounce windows is one intent", { timeout: 5000 }, async () => {
  const processed = [];
  const queue = createDebounceQueue(async (msg) => { processed.push(msg.body); }, 20);

  queue({ from: "chat4", body: "tambahin ke todo", id: "p1" });
  await new Promise((r) => setTimeout(r, 60)); // past the debounce window
  queue({ from: "chat4", body: "beli ayam", id: "p2" });
  await new Promise((r) => setTimeout(r, 80));

  assert.strictEqual(processed.length, 2);
  assert.strictEqual(processed[0], "tambahin ke todo");
  assert.strictEqual(processed[1], "tambahin ke todo: beli ayam");
});

test("ChatQueue: fragments after content are separate intents", { timeout: 5000 }, async () => {
  const processed = [];
  const queue = createDebounceQueue(async (msg) => { processed.push(msg.body); }, 20);

  queue({ from: "chat5", body: "tambahin ke todo beli ayam", id: "q1" });
  await new Promise((r) => setTimeout(r, 60));
  queue({ from: "chat5", body: "makasih", id: "q2" });
  await new Promise((r) => setTimeout(r, 80));

  assert.strictEqual(processed.length, 2);
  assert.strictEqual(processed[1], "makasih");
});

test("ChatQueue: semantic coalescing helpers", () => {
  assert.ok(isInstructionOnly("tambahin ke todo"));
  assert.ok(isInstructionOnly("catat"));
  assert.ok(!isInstructionOnly("tambahin ke todo beli ayam"));
  assert.ok(isContinuationFragment("beli ayam"));
  assert.ok(!isContinuationFragment("a".repeat(150)));
  assert.ok(!isContinuationFragment("#todo beli ayam"));
});

