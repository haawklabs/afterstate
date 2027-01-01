import { fork } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { request } from 'node:http';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

export const alias = () => randomBytes(16).toString('hex');

export class CollectorError extends Error {}

export function requireCheck(ok, message) {
  if (!ok) throw new CollectorError(message);
}

export function checked(reply, message, ...statuses) {
  requireCheck(statuses.includes(reply.status), message);
  return reply.json;
}

function send(port, method, path, headers, body) {
  return new Promise(resolve => {
    const payload = body === undefined ? '' : JSON.stringify(body);
    const unavailable = () => resolve({ status: null });
    const req = request({
      hostname: '127.0.0.1', port, method, path, agent: false,
      headers: { 'content-type': 'application/json', 'content-length': Buffer.byteLength(payload), ...headers },
    }, res => {
      let size = 0;
      const chunks = [];
      res.on('data', chunk => {
        size += chunk.length;
        if (size > 65536) req.destroy();
        else chunks.push(chunk);
      });
      res.on('aborted', unavailable);
      res.on('error', unavailable);
      res.on('end', () => {
        let json;
        try { json = JSON.parse(Buffer.concat(chunks)); } catch { /* An unreadable body cannot establish identity. */ }
        resolve({ status: res.statusCode, json });
      });
    });
    const timer = setTimeout(() => req.destroy(), 5000);
    req.on('close', () => { clearTimeout(timer); unavailable(); });
    req.on('error', unavailable);
    req.end(payload);
  });
}

export async function startWorker(source, directory) {
  const endpoints = pathToFileURL(join(source, 'apps/emulator/endpoints.mjs'));
  const { endpointDefinitions } = await import(endpoints);
  const ports = Object.fromEntries(endpointDefinitions.map(({ env, scheme }) => [env, scheme ? 'off' : '0']));
  const admin = alias(), token = alias() + alias();
  const child = fork(join(source, 'apps/emulator/server.mjs'), [], {
    cwd: directory, execArgv: [], stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
    env: {
      ...ports, HOME: directory, TMPDIR: directory,
      GLOBALSTACK_HOST: '127.0.0.1', GLOBALSTACK_GRADER_HOST: '127.0.0.1', GLOBALSTACK_GRADER_PORT: '0',
      GLOBALSTACK_ALLOW_AGENT_ADMIN: '0', GLOBALSTACK_OUTBOUND: 'deny', GLOBALSTACK_GRADER_TOKEN: token,
      GLOBALSTACK_ROLE_CHECKS: 'true', GLOBALSTACK_AZURE_CLIENT_SECRET: alias(), GLOBALSTACK_AZURE_ACCESS_TOKEN: admin,
    },
  });
  const exit = new Promise(resolve => {
    child.once('exit', code => resolve(code === 0));
    child.once('error', () => resolve(false));
  });
  let stopping;
  function stop() {
    stopping ??= (async () => {
      const signalled = child.kill('SIGTERM');
      const timeout = setTimeout(() => child.kill('SIGKILL'), 5000);
      try { return (await exit) && signalled; } finally { clearTimeout(timeout); }
    })();
    return stopping;
  }
  let timer;
  try {
    const ready = await Promise.race([
      new Promise(resolve => child.once('message', resolve)),
      exit.then(() => null),
      new Promise(resolve => { timer = setTimeout(() => resolve(null), 8000); }),
    ]);
    requireCheck(ready?.type === 'ready' &&
      ['arm', 'table', 'grader'].every(name => Number.isInteger(ready.ports?.[name]) && ready.ports[name] > 0),
    'GlobalStack worker did not start');
    return {
      stop,
      arm(method, path, version, body) {
        return send(ready.ports.arm, method, path + '?api-version=' + version, { authorization: 'Bearer ' + admin }, body);
      },
      table: (method, path, headers, body) => send(ready.ports.table, method, path, headers, body),
      grader(method, path, body) {
        return send(ready.ports.grader, method, '/grader/v1' + path, { authorization: 'Bearer ' + token }, body);
      },
    };
  } catch (error) {
    await stop();
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
