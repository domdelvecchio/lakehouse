-- Polaris (relational-jdbc) connects with currentSchema=POLARIS_SCHEMA but does not create it.
-- Runs once, when the database volume is first initialised.
CREATE SCHEMA IF NOT EXISTS polaris_schema AUTHORIZATION polaris;
