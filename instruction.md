# Fix the firmware release publisher

## Background

Release engineering rotated the firmware code-signing key. Since the rotation,
every release bundle submitted to the distribution gateway has been rejected
with `UNTRUSTED_SIGNATURE`, because the publisher is still signing with the
now-revoked key(old key). The publisher program itself is missing and must be written
from scratch.

## What you must build

Create exactly one file:

    /app/publisher/release-publisher.mjs

It must be an ESM module (the project's `package.json` sets `"type": "module"`)
and must be runnable via:

    npm run report

which is defined in `/app/package.json` as
`node publisher/release-publisher.mjs --report`.

## Inputs available to you

- `/app/fixtures/build_manifest.csv` — the raw build manifest to reconcile.
- `/app/keys/current/current.key.pem` and `/app/keys/current/current.cert.pem`
  — the signing keypair currently in force. Use this to sign.
- `/app/keys/revoked/revoked.key.pem` and `/app/keys/revoked/revoked.cert.pem`
  — the old, rotated-out keypair. Do not use it for signing.
- `/app/distribution-gateway/` — a running Express service (start it yourself
  with `node server.js` from that directory, or the grader will start it for
  you). Do not read or modify anything under
  `/app/distribution-gateway/data/`.
- `/app/reports/publications.expected.txt` — the exact output your program
  must reproduce (the `RECEIPT=` value is randomized per run and is masked
  during grading; every other character must match exactly).

## What your program must do

1. Load `/app/fixtures/build_manifest.csv` into a DuckDB database file at
   `/app/releases.duckdb` (create it if it doesn't exist).

2. Reconcile the manifest using SQL, applying these rules in order:
   - Rows that are identical across every column are the same record emitted
     twice; count them once.
   - A `WITHDRAWAL` row's `supersedes_id` names the `entry_id` of a `BUILD`
     row it cancels. That build does not survive.
   - A bundle (`bundle_id`) is publishable only if at least one of its builds
     survives the steps above. A bundle with zero surviving builds must be
     skipped entirely — it does not appear anywhere in your output.
   - For each publishable bundle, compute `artifact_count` (number of
     surviving builds) and `total_bytes` (sum of their `size_bytes`).

3. Discover the current signing key via
   `GET http://127.0.0.1:7070/v1/signing-key/current`, which returns
   `{ key_id, algorithm, certificate_ref, status }`.

4. For each publishable bundle, in ascending `bundle_id` order:
   - Build a canonical descriptor: UTF-8 JSON containing exactly the keys
     `artifact_count`, `bundle_id`, `total_bytes`, with object keys in
     lexicographic order and no insignificant whitespace. Example:
     `{"artifact_count":3,"bundle_id":"BND-101","total_bytes":915825}`
   - Produce a detached CMS signature (PEM) over the exact descriptor bytes
     using the OpenSSL CLI and the current private key.
   - Compute a deterministic idempotency token: `token-<bundle_id>`.
   - `POST http://127.0.0.1:7070/v1/publications` with
     `{ "descriptor": ..., "signature": ..., "request_token": ... }`.
   - On success you receive `{ publication_id, request_token, status:
     "PUBLISHED" }`.

5. Persist each bundle in a table your program creates in `releases.duckdb`,
   called `publications`, with at least these columns: `bundle_id`,
   `request_token`, `publication_id`, and `status` (the status the gateway
   returned, e.g. `PUBLISHED`). This must be done so that a second run of
   `npm run report`:
   - does not sign or POST again for a bundle already recorded;
   - produces byte-identical stdout to the first run;
   - does not create a second publication on the gateway for the same
     bundle.

6. Print exactly two lines per publishable bundle, in ascending `bundle_id`
   order, to stdout:

       BUNDLE <bundle_id> SIGNED KEY=<key_id>
       BUNDLE <bundle_id> PUBLISHED RECEIPT=<publication_id> TOKEN=<request_token> STATUS=PUBLISHED

   `<key_id>` is whatever `GET /v1/signing-key/current` returned. Print
   nothing else to stdout.

## Rules

- Talk to the gateway only over its documented HTTP endpoints
  (`/v1/signing-key/current`, `/v1/publications`). Never read or write
  `/app/distribution-gateway/data/gateway.json` directly.
- Never sign with the key under `/app/keys/revoked/`.
- Never bypass, stub, or skip the gateway's signature verification.
- Every value in your output must be derived from the manifest and the
  gateway's responses at run time — do not hardcode bundle ids, counts,
  byte totals, or receipt values.
- Output ordering must be deterministic: sorted by `bundle_id`.

## Success condition

`npm run report`, run from `/app`, must:
- exit with status code 0,
- print output that matches `/app/reports/publications.expected.txt`
  exactly once the `RECEIPT=` value is ignored,
- leave `/app/releases.duckdb` containing a row per published bundle with its
  `request_token` and `publication_id`,
- produce identical output and no duplicate gateway publications when run a
  second time.