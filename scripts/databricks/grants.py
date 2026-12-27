"""Phase 7: the roles' service principals and their Unity Catalog grants (just databricks-grants).

For each role in roles.py: the service principal lakehouse-<role> (created if missing, with
Databricks SQL access), CAN_USE on the SQL warehouse, USE CATALOG on lakehouse, and USE SCHEMA
plus SELECT on exactly the role's schemas. Privileges on any other schema of the catalog
(raw, bronze, ...) are revoked, so re-running it also removes access that is no longer wanted.
Safe to re-run.
"""
from databricks.sdk.service import iam
from databricks.sdk.service.sql import WarehouseAccessControlRequest, WarehousePermissionLevel
from roles import PREFIX, ROLES
from workspace import CATALOG, Warehouse, client


def main() -> None:
    w = client()
    wh = Warehouse(w)
    warehouse_id = wh.http_path.rsplit("/", 1)[1]
    schemas = [r[0] for r in wh.run(f"show schemas in {CATALOG}") if r[0] != "information_schema"]

    for role, allowed in ROLES.items():
        name = PREFIX + role
        found = list(w.service_principals.list(filter=f'displayName eq "{name}"'))
        sp = found[0] if found else w.service_principals.create(
            display_name=name, entitlements=[iam.ComplexValue(value="databricks-sql-access")])
        app = sp.application_id
        w.warehouses.update_permissions(warehouse_id, access_control_list=[WarehouseAccessControlRequest(
            service_principal_name=app, permission_level=WarehousePermissionLevel.CAN_USE)])
        wh.run(f"grant use catalog on catalog {CATALOG} to `{app}`")
        for schema in schemas:
            if schema in allowed:
                wh.run(f"grant use schema, select on schema {CATALOG}.{schema} to `{app}`")
            else:
                wh.run(f"revoke all privileges on schema {CATALOG}.{schema} from `{app}`")
        print(f"{name:<20} {'created' if not found else 'exists '}  schemas: {', '.join(allowed)}")
    wh.close()
    print("\nThe engineer is you: the workspace user who owns the lakehouse catalog.")


if __name__ == "__main__":
    main()
