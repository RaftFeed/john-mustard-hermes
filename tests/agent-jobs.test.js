import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { manageAgentJobs, configureAgentJobs, tickAgentJobs, cronMatches, ownerSessionKey } from "../src/agent-jobs.js";
import { OWNER_PHONE, Storage } from "../src/db.js";
import { parseFastCommand, executeFastCommand } from "../src/commands.js";
const context = {chatId:`${OWNER_PHONE}@c.us`,senderNumber:OWNER_PHONE};
function store(t) {
  const db = new DatabaseSync(":memory:"), settings=new Map();t.after(()=>db.close());
  db.exec("CREATE TABLE chat_history(id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, content TEXT, created_at INTEGER)");
  return {db,getSetting:(k,d)=>settings.get(k)||d,setSetting:(k,v)=>settings.set(k,v)};
}
const settle = () => new Promise(resolve=>setTimeout(resolve,30));
test("new owner session bounds automatic history by ID while retaining stored history", t => {
  const s = new Storage(":memory:"); t.after(() => s.db.close());
  const insert = s.db.prepare("INSERT INTO chat_history(chat_id,role,content,created_at) VALUES(?,?,?,?)");
  const now = Date.now();
  insert.run(context.chatId, "user", "old owner chat", now);
  insert.run("other@c.us", "user", "other chat", now);
  const oldKey = ownerSessionKey(s, context.chatId);
  const jobKey = ownerSessionKey(s, context.chatId, "job");
  manageAgentJobs(s, {action: "new-session"}, context);
  const afterId = Number(s.getSetting("agent.history.afterId", "0"));
  assert.equal(afterId, 2);
  assert.notEqual(ownerSessionKey(s, context.chatId), oldKey);
  assert.equal(ownerSessionKey(s, context.chatId, "job"), jobKey);
  insert.run(context.chatId, "user", "new owner chat", now);
  assert.deepEqual(s.getRecentChatHistory(context.chatId,25,3600_000,afterId).map(h=>h.content), ["new owner chat"]);
  assert.deepEqual(s.getRecentChatHistory(context.chatId).map(h=>h.content), ["old owner chat", "new owner chat"]);
  assert.equal(s.db.prepare("SELECT count(*) AS n FROM chat_history").get().n, 3);
});
test("agent jobs isolate owner DM, reject recursion and persist session selection", t=>{
  const s=store(t);
  assert.throws(()=>manageAgentJobs(s,{action:"start",prompt:"x"},{chatId:"123@g.us",senderNumber:OWNER_PHONE}));
  assert.throws(()=>manageAgentJobs(s,{action:"list"},{chatId:"123@c.us"}));
  assert.throws(()=>manageAgentJobs(s,{action:"goal",prompt:"x"},{...context,agentJobId:"other"}));
  const key=ownerSessionKey(s,context.chatId);manageAgentJobs(s,{action:"new-session"},context);
  assert.notEqual(key,ownerSessionKey(s,context.chatId));
  assert.equal(ownerSessionKey(s,context.chatId,"job"),ownerSessionKey(s,context.chatId,"job"));
});
test("cron is WIB, validates fields and respects day alternatives",()=>{
  assert.equal(cronMatches("0 7 * * *",Date.parse("2026-10-29T00:00:00Z")),true);
  assert.equal(cronMatches("*/15 7 * * *",Date.parse("2026-10-29T00:15:00Z")),true);
  assert.equal(cronMatches("0 7 1 * 4",Date.parse("2026-10-29T00:00:00Z")),true);
  assert.throws(()=>cronMatches("61 * * * *",Date.now()));
  assert.throws(()=>cronMatches("* * *",Date.now()));
});
test("bounded goals, completion, scheduling dedup and restart recovery",async t=>{
  const s=store(t);let calls=0;const notifications=[];
  configureAgentJobs(s,async()=>{calls++;return "verified";},async(...v)=>notifications.push(v));
  const goal=manageAgentJobs(s,{action:"goal",prompt:"build",maxTurns:2},context).job;
  tickAgentJobs(s);tickAgentJobs(s);await settle();assert.equal(calls,1);
  tickAgentJobs(s,Date.now()+16000);await settle();
  assert.equal(manageAgentJobs(s,{action:"status",id:goal.id},context).job.status,"needs_attention");
  assert.equal(notifications.length,1);
  const job=manageAgentJobs(s,{action:"start",prompt:"recover",notify:false},context).job;
  s.db.prepare("UPDATE agent_jobs SET status='running',lease_until=1 WHERE id=?").run(job.id);
  tickAgentJobs(s);await settle();assert.equal(manageAgentJobs(s,{action:"status",id:job.id},context).job.status,"done");
  const scheduled=manageAgentJobs(s,{action:"schedule",prompt:"check",cron:"* * * * *"},context).job;
  tickAgentJobs(s);await settle();const before=calls;tickAgentJobs(s);await settle();assert.equal(calls,before);
  assert.equal(manageAgentJobs(s,{action:"status",id:scheduled.id},context).job.status,"queued");
});
test("pause aborts active wait and retains paused state; fast commands never call a model",async t=>{
  const s=store(t);let aborted=false;
  configureAgentJobs(s,(_,options)=>new Promise((_,reject)=>options.signal.addEventListener("abort",()=>{aborted=true;reject(new Error("abort"));})),()=>{});
  const job=manageAgentJobs(s,{action:"start",prompt:"wait"},context).job;
  tickAgentJobs(s);await settle();
  manageAgentJobs(s,{action:"pause",id:job.id},context);await settle();assert.equal(aborted,true);
  assert.equal(manageAgentJobs(s,{action:"status",id:job.id},context).job.status,"paused");
  const cmd=parseFastCommand("#agent schedule 0 7 * * * | cek repo");assert.equal(cmd.type,"agent");
  assert.match(await executeFastCommand(cmd,{store:s,...context,isOwner:true}),/queued/);
  assert.match(await executeFastCommand(cmd,{store:s,...context,isOwner:false}),/DM owner/);
});
test("expired scheduled runs recover outside their cron minute and capacity errors retry",async t=>{
  const s=store(t);let calls=0;
  configureAgentJobs(s,async()=>{if (++calls===1) throw Object.assign(new Error("busy"),{failureCode:"BRIDGE_BUSY"});return "recovered";},()=>{});
  const job=manageAgentJobs(s,{action:"schedule",prompt:"recover schedule",cron:"0 7 * * *",notify:false},context).job;
  s.db.prepare("UPDATE agent_jobs SET status='running',lease_until=1,due_at=1 WHERE id=?").run(job.id);
  tickAgentJobs(s,Date.parse("2026-10-29T02:00:00Z"));await settle();
  assert.equal(manageAgentJobs(s,{action:"status",id:job.id},context).job.status,"recovering");
  tickAgentJobs(s,Date.now()+20000);await settle();assert.equal(calls,2);
  assert.equal(manageAgentJobs(s,{action:"status",id:job.id},context).job.status,"queued");
});
