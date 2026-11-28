import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

const bash = process.platform === 'win32' ? 'C:/Program Files/Git/bin/bash.exe' : 'bash';
const unix = value => value.replaceAll('\\', '/').replace(/^([A-Za-z]):/, (_, drive) => '/' + drive.toLowerCase());
const quote = value => "'" + value.replaceAll("'", "'\\''") + "'";
const selector = path.resolve('scripts/ci-services.sh');

for (const [paths, native, force, expected] of [
  ['src/index.js\n', false, false, ['bot']],
  ['hermes_bridge/worker.py\n', false, false, ['hermes-chat', 'bot']],
  ['agent_workspace/Dockerfile\n', false, false, ['bot']],
  ['agent_workspace/Dockerfile\n', true, false, ['agent-workspace', 'bot']],
  ['deploy/compose.agentic.yml\n', true, false, ['agent-workspace', 'hermes-chat', 'bot']],
  ['scripts/ci-deploy.sh\n', true, false, ['agent-workspace', 'hermes-chat', 'bot']],
  ['scripts/test-agentic-runtime.py\n', true, false, ['hermes-chat', 'bot']],
  ['', true, true, ['agent-workspace', 'hermes-chat', 'bot']],
  ['', false, true, ['hermes-chat', 'bot']],
]) {
  test(`CI service selection: ${paths.trim() || 'rerun'}, native=${native}`, () => {
    const result = spawnSync(bash, [unix(selector), String(native), String(force)], { input: paths, encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(result.stdout.trim().split(/\r?\n/), expected);
  });
}

function deployment(t, failure = '') {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-ci-test-'));
  t.after(() => {
    assert.ok(path.resolve(root).startsWith(path.resolve(os.tmpdir()) + path.sep + 'john-ci-test-'));
    fs.rmSync(root, { recursive: true, force: true });
  });
  for (const dir of ['bin', 'deploy', 'scripts', 'data/ci-staging', 'data/agent-ssh']) fs.mkdirSync(path.join(root, dir), { recursive: true });
  for (const name of ['client', 'client.pub', 'host', 'known_hosts']) fs.writeFileSync(path.join(root, 'data/agent-ssh', name), 'fixture');
  fs.writeFileSync(path.join(root, 'data/agentic.enabled'), '');
  fs.writeFileSync(path.join(root, 'deploy/compose.agentic.yml'), '');
  fs.writeFileSync(path.join(root, 'scripts/test-agentic-runtime.py'), '# fixture');
  fs.copyFileSync(selector, path.join(root, 'scripts/ci-services.sh'));
  const source = fs.readFileSync('scripts/ci-deploy.sh', 'utf8').replace('repo=/home/ubuntu/john-mustard-hermes', 'repo=' + quote(unix(root)));
  fs.writeFileSync(path.join(root, 'deploy.sh'), source);
  const write = (name, text) => fs.writeFileSync(path.join(root, 'bin', name), '#!/usr/bin/env bash\nset -eu\n' + text, { mode: 0o755 });
  write('flock', 'exit 0\n'); write('sleep', 'exit 0\n');
  write('git', `printf 'git %s\\n' "$*" >> "$CI_TEST_LOG"
case "$*" in
  'remote get-url origin') echo https://github.com/RaftFeed/john-mustard-hermes.git ;;
  'diff --quiet') [ "$CI_TEST_FAILURE" != drift ] ;;
  'bundle list-heads '*) printf '%s refs/heads/ci-release\\n' "$CI_TEST_SHA" ;;
  'rev-parse FETCH_HEAD') echo "$CI_TEST_SHA" ;;
  'rev-parse HEAD') echo "$CI_TEST_OLD" ;;
  'branch --show-current') echo main ;;
  'diff --name-only '*) echo scripts/ci-deploy.sh ;;
  'switch --detach '*) touch "$CI_TEST_ROLLBACK" ;;
esac
`);
  write('docker', `printf 'docker %s\\n' "$*" >> "$CI_TEST_LOG"
if [ "$1" = inspect ]; then printf 'sha256:%064d\\n' 1; exit 0; fi
case " $* " in
  *' ps -a -q '*) last=; for value in "$@"; do last=$value; done; echo "cid-$last" ;;
  *' config --services '*) printf '%s\\n' bot hermes-chat agent-workspace ;;
  *' build '*) [ "$CI_TEST_FAILURE" != build ] ;;
  *' up '*)
    for arg in "$@"; do case "$arg" in *rollback.*.json) cp "$arg" "$CI_TEST_OVERRIDE" ;; esac; done ;;
  *' python - '*) if [ "$CI_TEST_FAILURE" = smoke ] && [ ! -f "$CI_TEST_ROLLBACK" ]; then exit 1; fi ;;
esac
`);
  write('curl', 'if [ "$CI_TEST_FAILURE" = health ] && [ ! -f "$CI_TEST_ROLLBACK" ]; then exit 1; fi\n');
  const log = path.join(root, 'commands.log');
  const result = spawnSync(bash, ['-c', `export PATH=${quote(unix(path.join(root, 'bin')))}:"$PATH"; bash ${quote(unix(path.join(root, 'deploy.sh')))} fixture.bundle ${'a'.repeat(40)}`], {
    encoding: 'utf8', env: { ...process.env, CI_TEST_FAILURE: failure, CI_TEST_SHA: 'a'.repeat(40), CI_TEST_OLD: 'b'.repeat(40),
      CI_TEST_LOG: unix(log), CI_TEST_ROLLBACK: unix(path.join(root, 'rollback')), CI_TEST_OVERRIDE: unix(path.join(root, 'override.json')) }
  });
  return { result, log: fs.existsSync(log) ? fs.readFileSync(log, 'utf8') : '',
    status: fs.existsSync(path.join(root, 'data/ci-deploy.status')) ? fs.readFileSync(path.join(root, 'data/ci-deploy.status'), 'utf8') : '',
    override: fs.existsSync(path.join(root, 'override.json')) ? JSON.parse(fs.readFileSync(path.join(root, 'override.json'), 'utf8')) : null };
}

test('CI deployment builds selected services before switching and verifies native tools', t => {
  const x = deployment(t);
  assert.equal(x.result.status, 0, x.result.stderr + x.result.stdout);
  assert.match(x.status, /^deployed-ok.*services=agent-workspace hermes-chat bot/);
  assert.ok(x.log.indexOf(' build ') < x.log.indexOf(' up '));
  assert.match(x.log, /python -m unittest/);
  assert.match(x.log, /exec -T hermes-chat python -\n/);
  assert.doesNotMatch(x.log, /--remove-orphans|--force-recreate runner|--force-recreate whatsapp/);
});

for (const failure of ['build', 'health', 'smoke']) {
  test(`CI rollback handles ${failure} failure without rebuilding previous images`, t => {
    const x = deployment(t, failure);
    assert.equal(x.result.status, 1, x.result.stderr + x.result.stdout);
    assert.match(x.status, /^rolled-back/);
    assert.match(x.log, /git switch --detach b{40}/);
    assert.equal((x.log.match(/ build /g) || []).length, 1);
    if (failure === 'build') {
      assert.equal(x.override, null);
      assert.doesNotMatch(x.log, / up /);
    } else {
      assert.deepEqual(Object.keys(x.override.services).sort(), ['agent-workspace', 'bot', 'hermes-chat']);
      for (const service of Object.values(x.override.services)) {
        assert.equal(service.image, 'sha256:' + '1'.padStart(64, '0'));
        assert.equal(service.pull_policy, 'never');
      }
    }
  });
}

test('CI deployment refuses tracked drift before touching containers', t => {
  const x = deployment(t, 'drift');
  assert.equal(x.result.status, 66);
  assert.doesNotMatch(x.log, /docker /);
  assert.equal(x.status, '');
});
