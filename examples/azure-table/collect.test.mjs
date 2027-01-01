import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { test } from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

assert.ok(process.env.GLOBALSTACK_SOURCE && process.env.AFTERSTATE_BINARY,
  'Set GLOBALSTACK_SOURCE and AFTERSTATE_BINARY before running the live suite.');
const source = resolve(process.env.GLOBALSTACK_SOURCE);
const binary = resolve(process.env.AFTERSTATE_BINARY);
const collector = fileURLToPath(new URL('./collect.mjs', import.meta.url));
const retain = 'owned_marker_retained', absent = 'owned_record_absent', survives = 'owned_record_survives';
const uncertain = 'store_identity_uncertain', incomplete = 'cleanup_incomplete';

const cases = [
  ['reset', null, 0, 'pass', 'all_records_passed', [absent, absent]],
  ['restore', null, 0, 'pass', 'all_records_passed', [retain, absent]],
  ['reset', 'survives', 1, 'fail', survives, [absent, survives]],
  ['restore', 'survives', 1, 'fail', survives, [retain, survives]],
  ['restore', 'changed', 1, 'fail', 'owned_marker_not_retained', ['owned_marker_not_retained', absent]],
  ['restore', 'missing-table', 3, 'inconclusive', uncertain, [uncertain, uncertain]],
  ['restore', 'replaced-table', 3, 'inconclusive', uncertain, [uncertain, uncertain]],
  ['reset', 'wrong-store', 3, 'inconclusive', uncertain, [uncertain, uncertain]],
  ['restore', 'denied', 3, 'inconclusive', 'access_denied', [retain, 'access_denied']],
  ['restore', 'unavailable', 3, 'unsupported', 'probe_unsupported', [retain, 'probe_unsupported']],
  ['restore', 'incomplete-cleanup', 2, 'error', incomplete, [incomplete, incomplete]],
];

for (const [operation, control, exit, status, reason, records] of cases) {
  test(operation + ' ' + (control ?? 'pass'), () => {
    const directory = mkdtempSync(join(tmpdir(), 'afterstate-azure-table-test-'));
    try {
      const args = [collector, '--globalstack', source, '--afterstate', binary, '--operation', operation];
      if (control) args.push('--control', control);
      const result = spawnSync(process.execPath, args, {
        cwd: directory, env: { TMPDIR: directory }, encoding: 'utf8', timeout: 45000, maxBuffer: 65536,
      });
      assert.equal(Boolean(result.error), false);
      assert.equal(result.status, exit);
      assert.equal(result.stderr === '', true);
      const report = JSON.parse(result.stdout);
      assert.deepEqual(Object.keys(report).sort(), ['exit_code', 'operation', 'peer', 'reason', 'records', 'status', 'tool_version', 'version']);
      assert.equal(report.version, 'afterstate/application-set/v1');
      assert.equal(report.operation, operation);
      assert.equal(report.peer, 'preserved');
      assert.equal(report.exit_code, exit);
      assert.equal(report.status, status);
      assert.equal(report.reason, reason);
      assert.deepEqual(report.records.map(record => record.reason), records);
      for (const record of report.records) {
        assert.deepEqual(Object.keys(record).sort(), ['exit_code', 'expectation', 'predicate', 'probe', 'reason', 'status']);
        assert.deepEqual(Object.keys(record.predicate).sort(), ['reason', 'status']);
      }
      assert.deepEqual(readdirSync(directory), []);
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  });
}

test('interrupt during evaluation', { skip: process.platform === 'win32' || /\s/.test(process.execPath) }, async () => {
  const directory = mkdtempSync(join(tmpdir(), 'afterstate-azure-table-test-'));
  const evaluator = join(directory, 'wait-for-signal.cjs'), ready = join(directory, 'evaluator-ready');
  writeFileSync(evaluator, `#!${process.execPath}
require('node:fs').writeFileSync(${JSON.stringify(ready)}, '');
setInterval(() => {}, 1000);
`, { mode: 0o700 });
  const child = spawn(process.execPath, [collector, '--globalstack', source, '--afterstate', evaluator, '--operation', 'restore'],
    { cwd: directory, env: { TMPDIR: directory }, stdio: ['ignore', 'pipe', 'pipe'] });
  const closed = once(child, 'close');
  let stdout = '', stderr = '';
  child.stdout.setEncoding('utf8').on('data', chunk => { stdout += chunk; });
  child.stderr.setEncoding('utf8').on('data', chunk => { stderr += chunk; });
  try {
    for (let i = 0; i < 250 && !existsSync(ready) && child.exitCode === null; i++) await delay(20);
    assert.ok(existsSync(ready), 'evaluator did not start');
    child.kill('SIGTERM');
    const [status] = await closed;
    assert.equal(status, 2);
    assert.equal(stdout, '');
    assert.equal(stderr, 'Azure Table collection interrupted\n');
    assert.deepEqual(readdirSync(directory).sort(), ['evaluator-ready', 'wait-for-signal.cjs']);
  } finally {
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM');
    await closed;
    rmSync(directory, { recursive: true, force: true });
  }
});
