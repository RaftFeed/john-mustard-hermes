import test from 'node:test';
import assert from 'node:assert/strict';
import { verifiedRemoteClaim, detectUnexecutedMutationClaim } from '../src/llm/guards.js';

test('verified remote reports exempt only successful server-domain claims', () => {
  const trajectory = [{name:'manageRemoteServer', result:{success:true, output:'Sudah aku ubah konfigurasi server.'}}];
  const text = 'Sudah aku ubah konfigurasi server.';
  assert.equal(detectUnexecutedMutationClaim(text, []), true);
  assert.equal(verifiedRemoteClaim(text, trajectory), true);
  assert.equal(verifiedRemoteClaim(text, []), false);
  assert.equal(verifiedRemoteClaim('Sudah aku hapus container Minecraft.', [{name:'manageRemoteServer',result:{success:true,output:'Uptime 14 days'}}]), false);
  assert.equal(verifiedRemoteClaim(text, [{name:'manageRemoteServer',result:{success:false,error:'timeout'}}]), false);
  assert.equal(verifiedRemoteClaim(text, [{name:'manageRemoteServer',result:{success:true,output:''}}]), false);
  assert.equal(verifiedRemoteClaim('Sudah aku tambah tugas dan ubah server.',trajectory),false);
  assert.equal(verifiedRemoteClaim('Sudah aku simpan catatan server.',trajectory),false);
});
