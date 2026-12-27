"""Prints the SQL warehouse's HTTP path (/sql/1.0/warehouses/<id>) for dbt's databricks target."""
from workspace import Warehouse, client

wh = Warehouse(client())
print(wh.http_path)
wh.close()
