CREATE TABLE snapshot (
    snapshot_id BIGSERIAL PRIMARY KEY,
    source_name TEXT NOT NULL,
    sha256 CHAR(64) UNIQUE NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_test BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE market (
    market_id INTEGER PRIMARY KEY,
    market_name TEXT NOT NULL,
    countryiso3 CHAR(3) NOT NULL,
    admin1 TEXT,
    admin2 TEXT,
    latitude NUMERIC(8,5),
    longitude NUMERIC(8,5)
);

CREATE TABLE commodity (
    commodity_id INTEGER PRIMARY KEY,
    commodity_name TEXT NOT NULL,
    category TEXT
);

CREATE TABLE observation (
    observation_id BIGSERIAL PRIMARY KEY,
    snapshot_id BIGINT NOT NULL REFERENCES snapshot(snapshot_id),
    observation_date DATE NOT NULL,
    market_id INTEGER NOT NULL REFERENCES market(market_id),
    commodity_id INTEGER NOT NULL REFERENCES commodity(commodity_id),
    unit TEXT NOT NULL,
    priceflag TEXT NOT NULL,
    pricetype TEXT NOT NULL,
    currency CHAR(3) NOT NULL,
    price NUMERIC(14,4),
    usdprice NUMERIC(14,4),
    UNIQUE (
        snapshot_id, observation_date, market_id, commodity_id,
        unit, priceflag, pricetype, currency
    ),
    CHECK (price IS NULL OR price >= 0),
    CHECK (usdprice IS NULL OR usdprice >= 0)
);

CREATE TABLE import_log (
    log_id BIGSERIAL PRIMARY KEY,
    snapshot_id BIGINT REFERENCES snapshot(snapshot_id),
    source_file TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    loaded_count INTEGER NOT NULL,
    duplicate_count INTEGER NOT NULL,
    rejected_count INTEGER NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE import_rejection (
    rejection_id BIGSERIAL PRIMARY KEY,
    log_id BIGINT REFERENCES import_log(log_id),
    source_row_number INTEGER,
    raw_row JSONB,
    reason TEXT NOT NULL
);
