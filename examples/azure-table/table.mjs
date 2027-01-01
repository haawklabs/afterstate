import { randomBytes } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { alias, checked, requireCheck } from './worker.mjs';

export function registerStore(table = 'Records' + alias()) {
  const group = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/example' + alias();
  const account = 'as' + alias().slice(0, 18);
  const resource = group + '/providers/Microsoft.Storage/storageAccounts/' + account;
  return { group, account, resource, table, tag: alias(), alias: alias() };
}

export function registerRow() {
  return { PartitionKey: alias(), RowKey: alias(), Payload: alias() };
}

export function entityPath(table, { PartitionKey, RowKey }) {
  return `/${table}(PartitionKey='${PartitionKey}',RowKey='${RowKey}')`;
}

export function tableStore(worker, registered, authorize) {
  const { group, account, resource, table, tag } = registered;
  const metadata = `/Tables('${table}')`;
  const accountRequest = (method, path = resource, body) => worker.arm(method, path, '2023-05-01', body);
  let key;
  function request(method, path, body, signingKey = key) {
    const date = new Date().toUTCString();
    return worker.table(method, path, {
      host: account + '.table.core.windows.net', 'x-ms-date': date, 'x-ms-version': '2023-11-03',
      authorization: authorize(account, signingKey, new URL(path, 'http://127.0.0.1'), date),
      accept: 'application/json;odata=nometadata',
    }, body);
  }

  function matchesAccount(info, expected) {
    return info?.id === expected.resource && info.name === expected.account && info.tags?.fixture === expected.tag;
  }

  async function verifyTable() {
    const reply = await request('GET', metadata);
    return reply.status === 200 && reply.json?.TableName === table;
  }

  async function createTable() {
    checked(await request('POST', '/Tables', { TableName: table }), 'table creation failed', 201);
    requireCheck(await verifyTable(), 'table identity mismatch');
  }

  async function pointState(row, denied = false) {
    const signingKey = denied ? randomBytes(32).toString('base64') : key;
    const { status, json } = await request('GET', entityPath(table, row), undefined, signingKey);
    if (status === 404 && json?.error?.code === 'EntityNotFound' &&
        json.error.message === 'The specified entity does not exist.') return 'absent';
    if (status === 401 || status === 403) return 'denied';
    if (status === 200 && json?.PartitionKey === row.PartitionKey && json?.RowKey === row.RowKey && typeof json?.Payload === 'string') {
      return json.Payload === row.Payload ? 'matching' : 'changed';
    }
    return 'unsupported';
  }

  return {
    createTable,
    async provision() {
      checked(await worker.arm('PUT', group, '2022-09-01', { location: 'eastus' }), 'resource group creation failed', 200, 201);
      checked(await accountRequest('PUT', resource, {
        kind: 'StorageV2', location: 'eastus', sku: { name: 'Standard_LRS' }, tags: { fixture: tag },
      }), 'storage account creation failed', 200, 201, 202);
      for (let attempt = 0; ; attempt++) {
        const info = checked(await accountRequest('GET'), 'storage account lookup failed', 200);
        requireCheck(matchesAccount(info, registered), 'storage account identity mismatch');
        const state = info.properties?.provisioningState;
        if (state === 'Succeeded') break;
        requireCheck(attempt < 39 && ['Creating', 'ResolvingDns'].includes(state), 'storage account provisioning incomplete');
        await delay(25);
      }
      key = checked(await accountRequest('POST', resource + '/listKeys'), 'storage key lookup failed', 200)?.keys?.[0]?.value;
      requireCheck(typeof key === 'string' && key.length > 0, 'storage key unavailable');
      await createTable();
    },
    async verifyResetTeardown() {
      const arm = await accountRequest('GET');
      const tableReply = await request('GET', metadata);
      requireCheck(arm.status === 404 && ['ResourceGroupNotFound', 'ResourceNotFound'].includes(arm.json?.error?.code) &&
        tableReply.status === 404 && tableReply.json?.error?.code === 'ResourceNotFound', 'reset teardown could not be verified');
    },
    async insert(row) {
      checked(await request('POST', '/' + table, row), 'entity insert failed', 201);
    },
    async replace(row) {
      checked(await request('PUT', entityPath(table, row), row), 'entity update failed', 204);
    },
    async deleteTable() {
      checked(await request('DELETE', metadata), 'control table deletion failed', 204);
    },
    async observe(row, { expected = registered, guard, denied = false } = {}) {
      const unknownStore = { continuity: 'unknown', state: 'unsupported' };
      const info = await accountRequest('GET');
      if (info.status !== 200 || !matchesAccount(info.json, expected) ||
          info.json.properties?.provisioningState !== 'Succeeded' || table !== expected.table || !await verifyTable()) {
        return unknownStore;
      }
      // Only restore receives a guard. Reset observes the freshly provisioned empty table.
      if (guard && await pointState(guard) !== 'matching') return unknownStore;
      const state = await pointState(row, denied);
      if (guard && await pointState(guard) !== 'matching') return unknownStore;
      return { continuity: 'verified', state };
    },
  };
}
