CREATE SEQUENCE IF NOT EXISTS shipment_revision;
CREATE TABLE IF NOT EXISTS shipments (
    tracking_no TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('created','in_transit','out_for_delivery','delivered','failed')),
    client_id TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revision BIGINT NOT NULL DEFAULT nextval('shipment_revision')
);

CREATE TABLE IF NOT EXISTS status_history (
    revision BIGINT PRIMARY KEY,
    tracking_no TEXT NOT NULL REFERENCES shipments(tracking_no) ON DELETE CASCADE,
    status TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS shipment_history ON status_history(tracking_no, revision);

CREATE TABLE IF NOT EXISTS outbox (
    id BIGSERIAL PRIMARY KEY,
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published BOOLEAN NOT NULL DEFAULT false,
    published_at TIMESTAMPTZ,
    available_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_outbox_unpublished ON outbox(id) WHERE NOT published;

\if :import_legacy
    \copy shipments(tracking_no,status,client_id,updated_at,revision) FROM 'shipments.csv' CSV
    \copy outbox(id,event_type,payload,created_at,published,published_at,available_at) FROM 'outbox.csv' CSV
    SELECT setval('outbox_id_seq', COALESCE(max(id),1), count(*)>0) FROM outbox;
    SELECT setval('shipment_revision', GREATEST(
        COALESCE((SELECT max(revision) FROM shipments),0),
        COALESCE((SELECT max((payload->>'revision')::bigint) FROM outbox),0)
    )+1, false);
    -- Сохраняем только историю текущего владельца после последнего удаления номера.
    INSERT INTO status_history(revision,tracking_no,status,updated_at)
    SELECT (o.payload->>'revision')::bigint, s.tracking_no, o.payload->>'status',
           COALESCE((o.payload->>'updated_at')::timestamptz, o.created_at)
    FROM shipments s JOIN outbox o ON o.payload->>'tracking_no'=s.tracking_no
    WHERE o.event_type='shipment.status_changed' AND o.payload->>'client_id'=s.client_id
      AND o.payload->>'revision' IS NOT NULL AND NOT EXISTS (
          SELECT FROM outbox d WHERE d.event_type='shipment.deleted'
          AND d.payload->>'tracking_no'=s.tracking_no AND d.id>o.id);
    INSERT INTO status_history(revision,tracking_no,status,updated_at)
    SELECT revision,tracking_no,status,updated_at FROM shipments ON CONFLICT DO NOTHING;
\endif

GRANT SELECT, INSERT, UPDATE, DELETE ON shipments TO shipment_api;
GRANT SELECT, INSERT ON status_history TO shipment_api;
GRANT INSERT, UPDATE (available_at), SELECT (id) ON outbox TO shipment_api;
GRANT USAGE ON SEQUENCE shipment_revision, outbox_id_seq TO shipment_api;
GRANT SELECT, UPDATE (published, published_at) ON outbox TO shipment_dispatcher;
