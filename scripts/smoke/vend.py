"""Prints, as KEY=VALUE lines, the S3 credentials Polaris vends for one table.

Usage: python scripts/smoke/vend.py <namespace> <table>
Used by `just scope-check`; the output holds live temporary secrets, so it is never stored.
"""
import json
import os
import sys
import urllib.parse
import urllib.request

ns, table = sys.argv[1], sys.argv[2]
base, env = os.environ["POLARIS_URI"], os.environ

form = urllib.parse.urlencode({
    "grant_type": "client_credentials",
    "client_id": env["POLARIS_CLIENT_ID"],
    "client_secret": env["POLARIS_CLIENT_SECRET"],
    "scope": "PRINCIPAL_ROLE:ALL",
}).encode()
token = json.load(urllib.request.urlopen(f"{base}/v1/oauth/tokens", form))["access_token"]

req = urllib.request.Request(
    f"{base}/v1/{env['LAKE_CATALOG']}/namespaces/{ns}/tables/{table}",
    headers={"Authorization": f"Bearer {token}", "X-Iceberg-Access-Delegation": "vended-credentials"},
)
cfg = json.load(urllib.request.urlopen(req))["config"]
print(f"AWS_ACCESS_KEY_ID={cfg['s3.access-key-id']}")
print(f"AWS_SECRET_ACCESS_KEY={cfg['s3.secret-access-key']}")
print(f"AWS_SESSION_TOKEN={cfg['s3.session-token']}")
print(f"AWS_ENDPOINT_URL={cfg['s3.endpoint']}")
print(f"AWS_REGION={cfg.get('client.region', 'us-east-1')}")
