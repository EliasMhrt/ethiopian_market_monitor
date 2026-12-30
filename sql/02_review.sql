CREATE TABLE review_case (
    case_id BIGSERIAL PRIMARY KEY,
    observation_id BIGINT NOT NULL REFERENCES observation(observation_id),
    reason TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('normal', 'high')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    opened_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    CONSTRAINT case_status_resolved_at_sync CHECK (
        (status = 'open' AND resolved_at IS NULL)
        OR (status = 'resolved' AND resolved_at IS NOT NULL)
    )
);

CREATE UNIQUE INDEX one_open_case_per_observation
ON review_case (observation_id)
WHERE status = 'open';

CREATE TABLE review_decision (
    case_id BIGINT PRIMARY KEY REFERENCES review_case(case_id),
    decision TEXT NOT NULL CHECK (decision IN ('Keep', 'Follow up', 'Insufficient evidence')),
    reason TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE review_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    case_id BIGINT NOT NULL REFERENCES review_case(case_id),
    action TEXT NOT NULL DEFAULT 'resolve',
    reviewer TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, action)
);
