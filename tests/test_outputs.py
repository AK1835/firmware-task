"""Verifier tests for the firmware release publisher task.

Starts the provided distribution gateway, runs `npm run report`, and checks
the result against independently-recomputed values -- never against numbers.

Run via tests/test.sh, which writes /logs/verifier/reward.txt.
"""

import csv
import re
import subprocess
import time
from pathlib import Path

import duckdb
import pytest
import requests

APP_DIR = Path("/app")
GATEWAY_DIR = APP_DIR / "distribution-gateway"
MANIFEST_CSV = APP_DIR / "fixtures" / "build_manifest.csv"
EXPECTED_TXT = APP_DIR / "reports" / "publications.expected.txt"
DB_PATH = APP_DIR / "releases.duckdb"
GATEWAY_BASE = "http://127.0.0.1:7070"


def recompute_expected_bundles():
    with open(MANIFEST_CSV, newline="") as f:
        rows = list(csv.DictReader(f))

    seen = set()
    deduped = []
    for r in rows:
        key = tuple(r[k] for k in r)
        if key not in seen:
            seen.add(key)
            deduped.append(r)

    withdrawn_ids = {
        r["supersedes_id"] for r in deduped
        if r["record_type"] == "WITHDRAWAL" and r["supersedes_id"]
    }

    surviving = [
        r for r in deduped
        if r["record_type"] == "BUILD" and r["entry_id"] not in withdrawn_ids
    ]

    bundles = {}
    for r in surviving:
        b = bundles.setdefault(r["bundle_id"], {"artifact_count": 0, "total_bytes": 0})
        b["artifact_count"] += 1
        b["total_bytes"] += int(r["size_bytes"])

    return bundles


@pytest.fixture(scope="session", autouse=True)
def gateway():
    proc = subprocess.Popen(
        ["node", "server.js"], cwd=str(GATEWAY_DIR),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    for _ in range(50):
        try:
            r = requests.get(f"{GATEWAY_BASE}/healthz", timeout=1)
            if r.status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("gateway did not become healthy")
    yield
    proc.kill()


def run_report():
    result = subprocess.run(
        ["npm", "run", "report", "--silent"], cwd=str(APP_DIR),
        capture_output=True, text=True, timeout=120,
    )
    return result


def mask_receipt(text):
    return re.sub(r"RECEIPT=\S+", "RECEIPT=<id>", text)

# Test 1
def test_report_output_matches_golden():
    result = run_report()
    assert result.returncode == 0, result.stderr
    expected = EXPECTED_TXT.read_text().strip()
    assert mask_receipt(result.stdout.strip()) == mask_receipt(expected)

# Test 2
def test_reconciliation_matches_independent_recomputation():
    run_report()
    expected_bundles = recompute_expected_bundles()

    con = duckdb.connect(str(DB_PATH))
    rows = con.execute("SELECT bundle_id FROM publications ORDER BY bundle_id").fetchall()
    con.close()

    published_ids = {r[0] for r in rows}
    assert published_ids == set(expected_bundles.keys()), (
        "published bundle set does not match independent reconciliation "
        f"(expected {sorted(expected_bundles)}, got {sorted(published_ids)})"
    )
    assert "BND-104" not in published_ids

# helper function
def sign(cert, key, payload_bytes, tmp_path):
    content_file = tmp_path / "content.bin"
    sig_file = tmp_path / "sig.pem"
    content_file.write_bytes(payload_bytes)
    subprocess.run(
        ["openssl", "cms", "-sign", "-in", str(content_file),
         "-signer", cert, "-inkey", key, "-outform", "PEM", "-binary",
         "-out", str(sig_file)],
        check=True,
    )
    return sig_file.read_text()

# Test 3
def test_current_key_accepted_and_revoked_key_rejected(tmp_path):
    descriptor = '{"artifact_count":1,"bundle_id":"BND-VERIFY","total_bytes":100}'
    payload = descriptor.encode("utf-8")

    current_sig = sign(
        "/app/keys/current/current.cert.pem", "/app/keys/current/current.key.pem",
        payload, tmp_path,
    )
    good = requests.post(f"{GATEWAY_BASE}/v1/publications", json={
        "descriptor": descriptor, "signature": current_sig,
        "request_token": "token-verify-current",
    })
    assert good.status_code == 200
    assert good.json()["status"] == "PUBLISHED"

    revoked_sig = sign(
        "/app/keys/revoked/revoked.cert.pem", "/app/keys/revoked/revoked.key.pem",
        payload, tmp_path,
    )
    bad = requests.post(f"{GATEWAY_BASE}/v1/publications", json={
        "descriptor": descriptor, "signature": revoked_sig,
        "request_token": "token-verify-revoked",
    })
    assert bad.json().get("error") == "UNTRUSTED_SIGNATURE"

# Test 4
def test_receipts_persisted_in_duckdb():
    run_report()
    con = duckdb.connect(str(DB_PATH))
    rows = con.execute(
        "SELECT bundle_id, request_token, publication_id, status FROM publications"
    ).fetchall()
    con.close()

    assert len(rows) > 0
    for bundle_id, token, pub_id, status in rows:
        assert token == f"token-{bundle_id}"
        assert pub_id
        assert status == "PUBLISHED"

# Test 5
def test_rerun_is_idempotent():
    first = run_report()
    second = run_report()
    assert first.stdout.strip() == second.stdout.strip(), "output differs across runs"

    con = duckdb.connect(str(DB_PATH))
    count = con.execute("SELECT COUNT(*) FROM publications").fetchone()[0]
    distinct = con.execute("SELECT COUNT(DISTINCT bundle_id) FROM publications").fetchone()[0]
    con.close()
    assert count == distinct, "duplicate rows recorded for the same bundle"