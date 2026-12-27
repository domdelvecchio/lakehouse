"""Prints "<client id> <secret>" for a role's service principal: a new OAuth secret with a lifetime.

Used by `just databricks-ontop` (role analyst, 7 days). Expired and surplus secrets are deleted.
Usage: python role_secret.py <role> [lifetime seconds]
"""
import sys

from roles import ROLES, new_secret
from workspace import client

role = sys.argv[1] if len(sys.argv) > 1 else ""
if role not in ROLES:
    sys.exit(f"Usage: role_secret.py <{'|'.join(ROLES)}> [lifetime seconds]")
client_id, secret = new_secret(client(), role, int(sys.argv[2]) if len(sys.argv) > 2 else 3600)
print(client_id, secret)
