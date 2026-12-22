-- Общий кластер Patroni, отдельные логические базы и учётные записи.
\getenv auth AUTH_DB_PASSWORD
\getenv shipment SHIPMENT_DB_PASSWORD
\getenv notification NOTIFICATION_DB_PASSWORD
\getenv worker WORKER_DB_PASSWORD
\getenv dispatcher DISPATCH_DB_PASSWORD
\getenv backup BACKUP_DB_PASSWORD
\getenv metrics METRICS_DB_PASSWORD

SELECT format('CREATE ROLE %I LOGIN', role)
FROM unnest(ARRAY['auth_api','shipment_api','notification_api','notification_worker',
                  'shipment_dispatcher','backup','metrics']) role
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname=role) \gexec
ALTER ROLE auth_api PASSWORD :'auth';
ALTER ROLE shipment_api PASSWORD :'shipment';
ALTER ROLE shipment_dispatcher PASSWORD :'dispatcher';
ALTER ROLE notification_api PASSWORD :'notification';
ALTER ROLE notification_worker PASSWORD :'worker';
ALTER ROLE backup PASSWORD :'backup';
ALTER ROLE metrics PASSWORD :'metrics';
GRANT pg_monitor TO metrics;

SELECT format('CREATE DATABASE %I', db)
FROM unnest(ARRAY['auth_db','shipment_db','notification_db']) db
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname=db) \gexec
REVOKE ALL ON DATABASE auth_db, shipment_db, notification_db FROM PUBLIC;
GRANT CONNECT ON DATABASE auth_db TO auth_api, backup, metrics;
GRANT CONNECT ON DATABASE shipment_db TO shipment_api, shipment_dispatcher, backup, metrics;
GRANT CONNECT ON DATABASE notification_db TO notification_api, notification_worker, backup, metrics;
