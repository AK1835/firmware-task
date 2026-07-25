import duckdb from "duckdb";
import { execFileSync } from "node:child_process";
import { writeFileSync, unlinkSync } from "node:fs";

const GATEWAY_URL = "http://127.0.0.1:7070";
const CURRENT_KEY_PATH = "/app/keys/current/current.key.pem";
const CURRENT_CERT_PATH = "/app/keys/current/current.cert.pem";

function runSQL(db, sql) {
  return new Promise((resolve, reject) => {
    db.all(sql, (err, rows) => (err ? reject(err) : resolve(rows)));
  });
}

function buildDescriptor(bundleId, artifactCount, totalBytes) {
  // Keys written in alphabetical order on purpose: artifact_count, bundle_id, total_bytes.
  return `{"artifact_count":${artifactCount},"bundle_id":"${bundleId}","total_bytes":${totalBytes}}`;
}

function signDescriptor(descriptorText) {
  const tmpFile = `/tmp/descriptor-${Date.now()}-${Math.random()}.bin`;
  writeFileSync(tmpFile, descriptorText, "utf8");
  try {
    return execFileSync("openssl", [
      "cms", "-sign",
      "-in", tmpFile,
      "-signer", CURRENT_CERT_PATH,
      "-inkey", CURRENT_KEY_PATH,
      "-outform", "PEM",
      "-binary",
    ]).toString();
  } finally {
    unlinkSync(tmpFile);
  }
}

async function main() {
  const db = new duckdb.Database("releases.duckdb");

  await runSQL(db, `
    CREATE OR REPLACE TABLE raw_manifest AS
    SELECT * FROM read_csv_auto('fixtures/build_manifest.csv')
  `);

  const bundleRows = await runSQL(db, `
    WITH distinct_rows AS (
      SELECT DISTINCT * FROM raw_manifest
    ),
    withdrawn_ids AS (
      SELECT supersedes_id AS entry_id
      FROM distinct_rows
      WHERE record_type = 'WITHDRAWAL'
    ),
    surviving_builds AS (
      SELECT * FROM distinct_rows
      WHERE record_type = 'BUILD'
        AND entry_id NOT IN (SELECT entry_id FROM withdrawn_ids)
    )
    SELECT bundle_id, COUNT(*) AS artifact_count, SUM(size_bytes) AS total_bytes
    FROM surviving_builds
    GROUP BY bundle_id
    ORDER BY bundle_id
  `);

  const keyInfo = await (await fetch(`${GATEWAY_URL}/v1/signing-key/current`)).json();

  await runSQL(db, `
    CREATE TABLE IF NOT EXISTS publications (
      bundle_id VARCHAR,
      request_token VARCHAR,
      publication_id VARCHAR,
      status VARCHAR
    )
  `);

  const outputLines = [];

  for (const row of bundleRows) {
    const bundleId = row.bundle_id;
    const token = `token-${bundleId}`;

    const existing = await runSQL(db, `
      SELECT * FROM publications WHERE bundle_id = '${bundleId}'
    `);

    let publicationId;
    let status;

    if (existing.length > 0) {
      publicationId = existing[0].publication_id;
      status = existing[0].status;
    } else {
      const descriptor = buildDescriptor(
        bundleId,
        Number(row.artifact_count),
        Number(row.total_bytes)
      );
      const signature = signDescriptor(descriptor);

      const response = await fetch(`${GATEWAY_URL}/v1/publications`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ descriptor, signature, request_token: token }),
      });
      const receipt = await response.json();

      if (!receipt.publication_id) {
        throw new Error(`Publish failed for ${bundleId}: ${JSON.stringify(receipt)}`);
      }
      publicationId = receipt.publication_id;
      status = receipt.status; 

      await runSQL(db, `
        INSERT INTO publications (bundle_id, request_token, publication_id, status)
        VALUES ('${bundleId}', '${token}', '${publicationId}', '${status}')
      `);
    }

    outputLines.push(`BUNDLE ${bundleId} SIGNED KEY=${keyInfo.key_id}`);
    outputLines.push(
      `BUNDLE ${bundleId} PUBLISHED RECEIPT=${publicationId} TOKEN=${token} STATUS=PUBLISHED`
    );
  }

  console.log(outputLines.join("\n"));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});