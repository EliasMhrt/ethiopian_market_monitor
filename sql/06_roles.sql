DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analyst') THEN
        CREATE ROLE analyst NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'reviewer') THEN
        CREATE ROLE reviewer NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'importer') THEN
        CREATE ROLE importer NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analyst_login') THEN
        CREATE ROLE analyst_login LOGIN IN ROLE analyst;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'reviewer_login') THEN
        CREATE ROLE reviewer_login LOGIN IN ROLE reviewer;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'importer_login') THEN
        CREATE ROLE importer_login LOGIN IN ROLE importer;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO analyst, reviewer, importer;
GRANT EXECUTE ON FUNCTION audit_case_resolution() TO analyst, reviewer, importer;

GRANT SELECT ON market, commodity, observation, snapshot, review_case,
    review_decision, review_audit, review_status, monthly_coffee_summary TO analyst;

GRANT SELECT ON market, commodity, observation, snapshot, review_case,
    review_decision, review_audit, review_status, monthly_coffee_summary TO reviewer;
GRANT INSERT, UPDATE ON review_case TO reviewer;
GRANT INSERT ON review_decision TO reviewer;

GRANT SELECT, INSERT, UPDATE ON market, commodity, observation, snapshot,
    import_log, import_rejection TO importer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO reviewer, importer;

ALTER MATERIALIZED VIEW monthly_coffee_summary OWNER TO importer;

REVOKE INSERT, UPDATE, DELETE ON review_audit FROM PUBLIC, analyst, reviewer, importer;
REVOKE INSERT, UPDATE, DELETE ON observation FROM analyst, reviewer;
REVOKE INSERT, UPDATE, DELETE ON review_case FROM analyst;
