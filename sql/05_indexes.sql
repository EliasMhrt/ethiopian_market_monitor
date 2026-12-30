CREATE INDEX observation_report_idx
ON observation (
    observation_date,
    market_id,
    commodity_id,
    unit,
    pricetype,
    currency,
    priceflag
);
