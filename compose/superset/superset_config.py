# Superset configuration for the lab. Metadata lives in SQLite on the superset-home volume
# (one user, no workers). The only data source is Trino's lake_bi catalog, set up by
# scripts/superset/setup.py.
import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db?check_same_thread=false"

# Local HTTP only: no HTTPS redirect or strict security headers.
TALISMAN_ENABLED = False
SESSION_COOKIE_SECURE = False

# Charts read small aggregate tables; keep results fresh rather than cached.
CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
DATA_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
