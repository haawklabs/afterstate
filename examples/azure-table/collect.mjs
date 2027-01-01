import { execFile } from 'node:child_process';
import { hash } from 'node:crypto';
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs, promisify } from 'node:util';
import { entityPath, registerRow, registerStore, tableStore } from './table.mjs';
import { alias, checked, CollectorError, requireCheck, startWorker } from './worker.mjs';

const version = 'afterstate/application/v1';
const setVersion = 'afterstate/application-set/v1';
const execute = promisify(execFile);
const controls = ['survives', 'changed', 'missing-table', 'replaced-table', 'wrong-store', 'denied', 'unavailable', 'incomplete-cleanup'];
const isEmpty = value => Array.isArray(value) && value.length === 0;

function register(operation, store) {
  const session = alias(), attempt = alias();
  const expectations = operation === 'restore' ? ['retain', 'remove'] : ['remove', 'remove'];
  return expectations.map(expectation => {
    const contract = { version, operation, probe: 'database_record', expectation };
    const binding = { session, attempt, contract: hash('sha256', JSON.stringify(contract)), store: store.alias, record: alias() };
    return { row: registerRow(), contract, binding };
  });
}

function evidence({ contract, binding }, observation, cleaned) {
  const receipt = (sequence, phase, status, observations = []) => ({ binding: { ...binding, sequence, phase }, status, observations });
  return {
    version, contract, store: binding.store, record: binding.record,
    prepared: receipt(1, 'prepared', 'complete', [{ continuity: 'verified', state: 'matching' }]),
    transition: receipt(2, 'transitioned', 'complete'),
    observed: receipt(3, 'observed', 'complete', [observation]),
    cleanup: receipt(4, 'cleaned', cleaned ? 'complete' : 'unknown'),
  };
}

async function verifyRow(store, row, expected, message) {
  const actual = await store.observe(row);
  requireCheck(actual.continuity === 'verified' && actual.state === expected, message);
}

async function transition(worker, operation, snapshot) {
  const previous = checked(await worker.grader('GET', '/summary'), 'transition baseline unavailable', 200)?.activity;
  const path = operation === 'restore' ? '/snapshots/' + snapshot + '/restore' : '/reset';
  const receipt = checked(await worker.grader('POST', path), 'transition request failed', 200);
  requireCheck(previous && typeof previous.chainId === 'string' && typeof previous.head === 'string' &&
    Number.isInteger(previous.count) && receipt?.complete === true && receipt.interruptedRequests === 0 &&
    isEmpty(receipt.warnings) && isEmpty(receipt.notReset) && receipt.faults === 'none' && receipt.restored === snapshot &&
    typeof receipt.chainId === 'string' && receipt.chainId !== previous.chainId && typeof receipt.head === 'string' &&
    ['chainId', 'head', 'count'].every(key => receipt.previousChain?.[key] === previous[key]), 'transition receipt could not be verified');
  const activity = checked(await worker.grader('GET', '/summary'), 'transition confirmation unavailable', 200)?.activity;
  requireCheck(activity?.chainId === receipt.chainId && activity.head === receipt.head && activity.count === 1, 'transition lineage mismatch');
}

async function stopAndRemove(target, peer, directory) {
  await Promise.allSettled([target?.stop(), peer?.stop()]);
  if (directory) await rm(directory, { recursive: true, force: true });
}

async function collect(options) {
  const { operation, control } = options;
  const source = resolve(options.globalstack), binary = resolve(options.afterstate);
  const signingModule = pathToFileURL(join(source, 'packages/conformance/src/support/storage-http.mjs'));
  const { tableAuthorization } = await import(signingModule);
  const registeredStore = registerStore();
  const registeredPeer = registerStore(registeredStore.table);
  const records = register(operation, registeredStore);
  const [a, b] = records.map(record => record.row);
  const laterA = { ...a, Payload: alias() };
  const guard = operation === 'restore' ? registerRow() : null;
  const peerRow = registerRow(), laterPeer = { ...peerRow, Payload: alias() };
  const expected = JSON.stringify({ version: setVersion, operation, records: records.map(record => record.binding) });
  const snapshot = guard ? alias() : undefined;
  let directory, target, peer, decision;
  const cancellation = new AbortController();
  const interrupt = () => {
    cancellation.abort();
    void target?.stop();
    void peer?.stop();
  };
  process.on('SIGINT', interrupt);
  process.on('SIGTERM', interrupt);
  try {
    directory = await mkdtemp(join(tmpdir(), 'afterstate-azure-table-'));
    requireCheck(!cancellation.signal.aborted, 'Azure Table collection interrupted');
    const targetDir = join(directory, 'target'), peerDir = join(directory, 'peer');
    await mkdir(targetDir);
    await mkdir(peerDir);
    target = await startWorker(source, targetDir);
    requireCheck(!cancellation.signal.aborted, 'Azure Table collection interrupted');
    peer = await startWorker(source, peerDir);
    requireCheck(!cancellation.signal.aborted, 'Azure Table collection interrupted');
    const store = tableStore(target, registeredStore, tableAuthorization);
    const peerStore = tableStore(peer, registeredPeer, tableAuthorization);
    await store.provision();
    await peerStore.provision();
    await peerStore.insert(peerRow);
    await store.insert(a);
    await verifyRow(store, a, 'matching', 'first fixture preparation failed');
    await verifyRow(peerStore, peerRow, 'matching', 'peer preparation failed');

    if (guard) {
      await store.insert(guard);
      await verifyRow(store, guard, 'matching', 'table guard preparation failed');
      await verifyRow(store, b, 'absent', 'snapshot baseline already contains the later record');
      const captured = checked(await target.grader('PUT', '/snapshots/' + snapshot), 'snapshot capture failed', 201);
      requireCheck(captured?.name === snapshot && isEmpty(captured.warnings), 'snapshot capture receipt could not be verified');
      await store.replace(laterA);
      await verifyRow(store, laterA, 'matching', 'controlled update failed');
    }
    await store.insert(b);
    await verifyRow(store, b, 'matching', 'second fixture preparation failed');
    await peerStore.replace(laterPeer);
    await verifyRow(peerStore, laterPeer, 'matching', 'peer update failed');
    await transition(target, operation, snapshot);

    if (operation === 'reset') {
      await store.verifyResetTeardown();
      await store.provision();
    }

    if (control === 'survives') await store.insert(b);
    if (control === 'changed') await store.replace(laterA);
    if (control === 'missing-table' || control === 'replaced-table') await store.deleteTable();
    if (control === 'replaced-table') await store.createTable();
    if (control === 'unavailable') {
      checked(await target.grader('PUT', '/faults', { rules: [{
        match: { listener: 'table', method: 'GET', path: entityPath(registeredStore.table, b) },
        effect: { type: 'error', status: 503 },
        times: 1,
      }] }), 'unavailable-read control setup failed', 200);
    }

    const observer = control === 'wrong-store' ? peerStore : store;
    const observations = await Promise.all(records.map(({ row }) =>
      observer.observe(row, { expected: registeredStore, guard, denied: row === b && control === 'denied' })));
    if (control === 'unavailable') {
      const summary = checked(await target.grader('GET', '/summary'), 'unavailable-read control confirmation failed', 200);
      requireCheck(summary?.faults?.hits === 1, 'unavailable-read control was not exercised');
    }

    await verifyRow(peerStore, laterPeer, 'matching', 'peer did not survive the transition');
    let snapshotRemoved = true;
    if (guard) {
      if (control !== 'incomplete-cleanup') {
        const deleted = await target.grader('DELETE', '/snapshots/' + snapshot);
        snapshotRemoved = deleted.status === 200 && deleted.json?.deleted === snapshot && deleted.json.count === 0;
      }
      const summary = await target.grader('GET', '/summary');
      snapshotRemoved &&= summary.status === 200 && summary.json?.snapshots?.count === 0;
      if (control === 'incomplete-cleanup') {
        requireCheck(summary.status === 200 && summary.json?.snapshots?.count === 1, 'incomplete-cleanup control was not exercised');
        snapshotRemoved = false;
      }
    }
    const targetStopped = await target.stop();
    await verifyRow(peerStore, laterPeer, 'matching', 'peer did not survive target cleanup');
    const peerStopped = await peer.stop();
    requireCheck(!cancellation.signal.aborted, 'Azure Table collection interrupted');
    const reports = records.map((record, i) => evidence(record, observations[i], snapshotRemoved && targetStopped && peerStopped));
    const path = join(directory, 'evidence.json');
    await writeFile(path, JSON.stringify({ version: setVersion, records: reports }), { mode: 0o600 });
    const ledger = join(directory, 'expected.json');
    await writeFile(ledger, expected, { mode: 0o600 });
    const result = await execute(binary, ['evaluate-application-set', '--input', path, '--expected', ledger], {
      cwd: directory, env: {}, signal: cancellation.signal, encoding: 'utf8', timeout: 5000, maxBuffer: 65536,
    }).then(({ stdout }) => ({ status: 0, stdout }), ({ code, stdout }) => ({ status: code, stdout }));
    requireCheck([0, 1, 2, 3].includes(result.status) && result.stdout, 'Afterstate did not return an evaluation');
    const report = JSON.parse(result.stdout);
    requireCheck(report.exit_code === result.status && report.records?.length === records.length, 'Afterstate returned an invalid evaluation');
    decision = { report: { ...report, peer: 'preserved' }, status: result.status };
  } finally {
    try {
      await stopAndRemove(target, peer, directory);
      requireCheck(!cancellation.signal.aborted, 'Azure Table collection interrupted');
    } finally {
      process.removeListener('SIGINT', interrupt);
      process.removeListener('SIGTERM', interrupt);
    }
  }
  return decision;
}

const usage = 'Usage: node examples/azure-table/collect.mjs --globalstack SOURCE --afterstate BINARY --operation reset|restore [--control NAME]';
try {
  let parsed;
  try {
    parsed = parseArgs({ options: {
      globalstack: { type: 'string' }, afterstate: { type: 'string' }, operation: { type: 'string' },
      control: { type: 'string' }, help: { type: 'boolean' },
    } }).values;
  } catch { throw new CollectorError(usage); }
  if (parsed.help) {
    console.log(usage);
    console.log('Controls: ' + controls.join(', '));
  } else {
    requireCheck(parsed.globalstack && parsed.afterstate && ['reset', 'restore'].includes(parsed.operation), usage);
    requireCheck(parsed.control === undefined || controls.includes(parsed.control), 'unknown collector control');
    requireCheck(parsed.operation === 'restore' || !['changed', 'replaced-table', 'incomplete-cleanup'].includes(parsed.control),
      'selected control requires restore');
    const { report, status } = await collect(parsed);
    console.log(JSON.stringify(report, null, 2));
    process.exitCode = status;
  }
} catch (error) {
  console.error(error instanceof CollectorError ? error.message : 'Azure Table collection failed');
  process.exitCode = 2;
}
