# Local Azure Table collector

This example starts two disposable loopback-only GlobalStack workers and evaluates two registered records through Afterstate. The second worker owns a peer outside the target's reset and snapshot scope.

## Run

Use Node.js 22, npm and an Afterstate source checkout with the record-set evaluator. Use GlobalStack 0.2.0 at revision `030ba7cf26c232a72247f32609a535c34298cd73`. The collector imports the Table request signer from that checkout. The software reference is *GlobalStack: a capture-validated local emulator for Azure*, The GlobalStack Authors, version 0.2.0. [GlobalStack citation metadata](https://github.com/haawklabs/globalstack/blob/main/CITATION.cff)

From the Afterstate repository root:

```sh
git clone https://github.com/haawklabs/globalstack.git ../globalstack-azure-table
git -C ../globalstack-azure-table checkout --detach 030ba7cf26c232a72247f32609a535c34298cd73
npm --prefix ../globalstack-azure-table ci --ignore-scripts --no-audit --no-fund
go build -o dist/afterstate ./cmd/afterstate

node examples/azure-table/collect.mjs --globalstack ../globalstack-azure-table \
  --afterstate dist/afterstate --operation reset
node examples/azure-table/collect.mjs --globalstack ../globalstack-azure-table \
  --afterstate dist/afterstate --operation restore
```

Each run uses generated fixture credentials and child-process ports on `127.0.0.1`. It requires no Azure account or configured emulator. Workers use private temporary directories, and the example removes them on completion. The report combines Afterstate's normalized set result with `"peer": "preserved"` when the updated peer marker matches after transition and target shutdown. The process exit code reflects the set result. A collector failure exits 2 with a fixed diagnostic.

The collector registers record keys, expected ledger entries and store identities before gathering evidence. It matches the exact management resource ID, account name and a fixture tag, then verifies signed Table metadata under that account. Entity observations use an authenticated point request at the registered partition and row keys. The collector recognizes the emulator's entity-specific 404 only after verifying the intended store.

- **Reset.** Confirm the original account is gone through both management and Table APIs. Reprovision the registered logical account and table, then read both original keys before writing any entities. This verifies absence in the registered logical namespace after recreation.
- **Restore.** Capture the first row and an independently registered table guard, with the second row absent. Update the first row and write the second before restoring. Verify the saved value of the first row and the absence of the second. Read the table guard around each observation so a missing or empty replacement table cannot prove absence. Verify snapshot deletion and worker shutdown before accepting the evidence.

The checks cover the declared fixtures and logical namespace. Physical erasure, concurrent writes and external cloud endpoints are outside the example's scope.

## Run the controls

Add `--control survives` to either command to reinsert the second entity after the operation. The signed Table write makes the overall result fail with exit 1. The live suite also covers a changed snapshot marker, missing and same-name replacement tables, a wrong account containing a same-name table, rejected authorization, an injected Table 503, and deliberately skipped snapshot deletion.

```sh
GLOBALSTACK_SOURCE=../globalstack-azure-table AFTERSTATE_BINARY=dist/afterstate \
  node --test examples/azure-table/collect.test.mjs
```
