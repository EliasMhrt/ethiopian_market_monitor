CREATE MATERIALIZED VIEW monthly_coffee_summary AS
SELECT date_trunc('month', o.observation_date) AS month,
       o.market_id,
       o.commodity_id,
       o.unit,
       o.pricetype,
       o.currency,
       o.priceflag,
       AVG(o.price) AS mean_price,
       COUNT(*) AS observation_count,
       COUNT(DISTINCT o.observation_date) AS distinct_dates
FROM observation o
JOIN snapshot s ON s.snapshot_id = o.snapshot_id AND s.is_test = FALSE
GROUP BY 1, 2, 3, 4, 5, 6, 7
WITH NO DATA;

CREATE OR REPLACE VIEW review_status AS
SELECT rc.case_id, rc.observation_id, rc.priority, rc.status,
       rc.opened_by, rc.created_at, rc.resolved_at,
       rd.decision, rd.reason AS decision_reason, rd.reviewer
FROM review_case rc
LEFT JOIN review_decision rd ON rd.case_id = rc.case_id;
