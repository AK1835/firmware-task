# Author Notes — Firmware Release Publisher

## Design summary

The candidate writes one file, `publisher/release-publisher.mjs`, that:
reconciles a CSV manifest via SQL in DuckDB, signs each surviving bundle with
OpenSSL CMS using the currently-trusted key, submits it to a provided Express
gateway, persists receipts/tokens for idempotency, and prints deterministic
status lines matched against a golden file.

## Traps / difficulty devices

1. **Wrong-key trap.** Both a current and a revoked keypair are present.
   Signing with the revoked key reproduces the original production incident
   (`UNTRUSTED_SIGNATURE`). Graded two ways: the golden-output diff (which
   fails if any bundle got rejected) and an independent test that signs with
   the revoked key itself and confirms the gateway rejects it — so a solution
   can't hardcode `STATUS=PUBLISHED` and still pass.
2. **Byte-exact canonicalization.** The signed bytes and the POSTed bytes must
   match exactly (sorted keys, no whitespace). Off-by-one-character bugs here
   fail verification, not a diff — a strong signal-to-noise trap.
3. **Reconciliation semantics.** BND-104 has every build withdrawn, so it
   must vanish from output entirely. A second test recomputes the publishable
   set independently in plain Python from the raw CSV and checks bundle
   membership, so the SQL can't accidentally hardcode the expected 3 bundles.
4. **Idempotency.** Re-running must not double-publish and must produce
   byte-identical stdout. This is checked live (running the program twice),
   not by inspecting the candidate's code.
5. **Boundary rule.** The gateway's private ledger file is off-limits;
   correctness is only checked through documented endpoints and DuckDB state.

## Verification proofs

**Proof A — empty run scores 0.**
With `environment/publisher/` left empty (no solution installed):

```
$ docker build -t firmware-task-img environment/
$ docker run --rm -it `
    -v "C:\Users\akula\Downloads\skeleton\tests:/tests:ro" `
    firmware-task-img bash -lc "bash /tests/test.sh; cat /logs/verifier/reward.txt"

...
PASSED ../tests/test_outputs.py::test_current_key_accepted_and_revoked_key_rejected
FAILED ../tests/test_outputs.py::test_report_output_matches_golden - AssertionError: node:internal/modules/cjs/loader:1210
(Error: Cannot find module '/app/publisher/release-publisher.mjs')
FAILED ../tests/test_outputs.py::test_reconciliation_matches_independent_recomputation - duckdb.duckdb.CatalogException: Catalog Error: Table with name publications does not exist!
FAILED ../tests/test_outputs.py::test_receipts_persisted_in_duckdb - duckdb.duckdb.CatalogException: Catalog Error: Table with name publications does not exist!
FAILED ../tests/test_outputs.py::test_rerun_is_idempotent - duckdb.duckdb.CatalogException: Catalog Error: Table with name publications does not exist!
=================================================== 4 failed, 1 passed, 2 warnings in 3.03s ===================================================
pytest exit code: 1
0
```

**Proof B — reference solution scores 1.**

```
$ docker run --rm -it `
    -v "C:\Users\akula\Downloads\skeleton\tests:/tests:ro" `
    -v "C:\Users\akula\Downloads\skeleton\solution:/solution:ro" `
    firmware-task-img bash -lc "bash /solution/publish.sh && bash /tests/test.sh; cat /logs/verifier/reward.txt"
Reference publisher installed at /app/publisher/release-publisher.mjs

=========================================================== short test summary info ===========================================================
PASSED ../tests/test_outputs.py::test_report_output_matches_golden
PASSED ../tests/test_outputs.py::test_reconciliation_matches_independent_recomputation
PASSED ../tests/test_outputs.py::test_current_key_accepted_and_revoked_key_rejected
PASSED ../tests/test_outputs.py::test_receipts_persisted_in_duckdb
PASSED ../tests/test_outputs.py::test_rerun_is_idempotent
======================================================== 5 passed, 1 warning in 3.38s =========================================================
pytest exit code: 0
1
```

## Known limitations / open questions

- "Exact duplicate row" is defined as identical across every column; a
  narrower definition (e.g. same `entry_id` only) is not exercised by the
  fixture and is out of scope.
- Partial-withdrawal semantics (a withdrawal referencing a build that itself
  no longer exists) are not present in the fixture and are not graded.