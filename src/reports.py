from datetime import date


def month_bounds(start_month, end_month):
    y, m = map(int, start_month.split("-"))
    start = date(y, m, 1)
    y2, m2 = map(int, end_month.split("-"))
    end = date(y2 + (m2 == 12), (m2 % 12) + 1, 1)
    return start, end


class SeriesFilter:
    def __init__(self, start_month="2025-01", end_month="2025-12",
                 commodity_id=151, unit="KG", pricetype="Retail", currency="ETB",
                 priceflags=("actual",), snapshot_id=None):
        self.start, self.end = month_bounds(start_month, end_month)
        self.commodity_id = commodity_id
        self.unit = unit
        self.pricetype = pricetype
        self.currency = currency
        self.priceflags = tuple(priceflags)
        self.snapshot_id = snapshot_id

    def range_params(self):
        return (self.start, self.end)

    def series_params(self):
        return (self.commodity_id, self.unit, self.pricetype,
                self.currency, list(self.priceflags))

    def series_pred(self, alias="o"):
        return (f"{alias}.commodity_id = %s AND {alias}.unit = %s "
                f"AND {alias}.pricetype = %s AND {alias}.currency = %s "
                f"AND {alias}.priceflag = ANY(%s)")

    def ctes_params(self, with_months=True, with_source=True):
        params = list(self.range_params()) if with_months else []
        if with_source and self.snapshot_id is not None:
            params.append(self.snapshot_id)
        return tuple(params)

    def ctes(self, with_months=True, with_source=True):
        parts = []
        if with_months:
            parts.append(
                "months(month) AS ("
                "VALUES (%s::date) UNION ALL "
                "SELECT (month + INTERVAL '1 month')::date "
                "FROM months WHERE month < (%s::date - INTERVAL '1 month')::date)")
        if with_source:
            if self.snapshot_id is not None:
                parts.append("source_obs AS (SELECT o.* FROM observation o WHERE o.snapshot_id = %s)")
            else:
                parts.append(
                    "source_obs AS (SELECT o.* FROM observation o "
                    "JOIN snapshot s ON s.snapshot_id = o.snapshot_id AND s.is_test = FALSE)")
        prefix = "WITH RECURSIVE " if with_months else "WITH "
        return prefix + ", ".join(parts)


def history(f, market_id):
    sql = f"""
    {f.ctes()}
    SELECT m.month::date AS month, o.observation_id, o.price, o.priceflag,
           o.pricetype, o.currency,
           (SELECT string_agg(rs.case_id || ':' || rs.status ||
                              COALESCE(':' || rs.decision, ''), ', ')
            FROM review_status rs WHERE rs.observation_id = o.observation_id) AS review_status
    FROM months m
    LEFT JOIN source_obs o
      ON o.market_id = %s AND {f.series_pred()}
     AND date_trunc('month', o.observation_date) = m.month
    ORDER BY m.month
    """
    return sql, (*f.ctes_params(), market_id, *f.series_params())


def compare(f, market_a, market_b):
    sql = f"""
    {f.ctes()}
    , pivot AS (
        SELECT m.month::date AS month,
               bed.observation_id AS bed_observation_id, bed.price AS bed_price,
               mech.observation_id AS mech_observation_id, mech.price AS mech_price
        FROM months m
        LEFT JOIN source_obs bed
          ON bed.market_id = %s AND {f.series_pred('bed')}
         AND date_trunc('month', bed.observation_date) = m.month
        LEFT JOIN source_obs mech
          ON mech.market_id = %s AND {f.series_pred('mech')}
         AND date_trunc('month', mech.observation_date) = m.month
    ), changes AS (
        SELECT *,
               LAG(month) OVER (ORDER BY month) AS prior_month,
               LAG(bed_price) OVER (ORDER BY month) AS prior_bed_price,
               LAG(mech_price) OVER (ORDER BY month) AS prior_mech_price,
               LAG(bed_observation_id) OVER (ORDER BY month) AS prior_bed_observation_id,
               LAG(mech_observation_id) OVER (ORDER BY month) AS prior_mech_observation_id
        FROM pivot
    )
    SELECT month, bed_price, mech_price, bed_price - mech_price AS gap,
           CASE WHEN prior_month = month - INTERVAL '1 month'
                     AND prior_bed_price IS NOT NULL AND prior_mech_price IS NOT NULL
                     AND ((bed_price > prior_bed_price AND mech_price < prior_mech_price)
                       OR (bed_price < prior_bed_price AND mech_price > prior_mech_price))
                THEN TRUE ELSE FALSE END AS rule_match,
           bed_observation_id, mech_observation_id,
           prior_bed_observation_id, prior_mech_observation_id
    FROM changes
    WHERE bed_price IS NOT NULL AND mech_price IS NOT NULL
    ORDER BY month
    """
    params = (*f.ctes_params(), market_a, *f.series_params(),
              market_b, *f.series_params())
    excluded_sql = f"""
    {f.ctes()}
    , pivot AS (
        SELECT m.month::date AS month,
               bed.price AS bed_price, mech.price AS mech_price
        FROM months m
        LEFT JOIN source_obs bed
          ON bed.market_id = %s AND {f.series_pred('bed')}
         AND date_trunc('month', bed.observation_date) = m.month
        LEFT JOIN source_obs mech
          ON mech.market_id = %s AND {f.series_pred('mech')}
         AND date_trunc('month', mech.observation_date) = m.month
    )
    (SELECT m.month::date FROM months m
     EXCEPT SELECT month FROM pivot WHERE bed_price IS NOT NULL)
    UNION
    (SELECT m.month::date FROM months m
     EXCEPT SELECT month FROM pivot WHERE mech_price IS NOT NULL)
    ORDER BY 1
    """
    return sql, params, excluded_sql, params


def changes(f, market_id, threshold=0.10):
    sql = f"""
    {f.ctes(with_months=False)}
    , monthly AS (
        SELECT date_trunc('month', o.observation_date)::date AS month,
               o.observation_id, o.price
        FROM source_obs o
        WHERE o.market_id = %s AND {f.series_pred()}
          AND o.observation_date >= %s AND o.observation_date < %s
    ), with_lag AS (
        SELECT *, LAG(month) OVER (ORDER BY month) AS prior_month,
                  LAG(observation_id) OVER (ORDER BY month) AS prior_observation_id,
                  LAG(price) OVER (ORDER BY month) AS prior_price
        FROM monthly
    )
    SELECT %s::numeric AS threshold, prior_month, month, prior_price, price,
           price - prior_price AS change_amount,
           (price - prior_price) / prior_price AS change_pct,
           prior_observation_id, observation_id
    FROM with_lag
    WHERE prior_month = month - INTERVAL '1 month'
      AND prior_price > 0 AND price IS NOT NULL
      AND ABS(price - prior_price) / prior_price >= %s
    ORDER BY month
    """
    params = (*f.ctes_params(with_months=False), market_id, *f.series_params(), *f.range_params(), threshold, threshold)
    return sql, params


def coverage(f, admin1=None, market_ids=None):
    mkt_clause = ""
    mkt_params = []
    if market_ids:
        mkt_clause = "AND m.market_id = ANY(%s)"
        mkt_params.append(list(market_ids))
    flag_cols = [
        f"COUNT(DISTINCT date_trunc('month', o.observation_date)) "
        f"FILTER (WHERE o.priceflag = %s) AS flag_{i}_months"
        for i, _ in enumerate(f.priceflags)
    ]
    sql = f"""
    {f.ctes(with_months=False)}
    SELECT m.market_id, m.market_name, m.admin1,
           COUNT(DISTINCT date_trunc('month', o.observation_date)) AS matched_months
           {', ' + ', '.join(flag_cols) if flag_cols else ''}
    FROM market m
    LEFT JOIN source_obs o
      ON o.market_id = m.market_id AND {f.series_pred()}
     AND o.observation_date >= %s AND o.observation_date < %s
    WHERE (%s::text IS NULL OR m.admin1 = %s) {mkt_clause}
    GROUP BY m.market_id, m.market_name, m.admin1
    ORDER BY m.market_id
    """
    params = (*f.ctes_params(with_months=False), *f.priceflags, *f.series_params(), *f.range_params(), admin1, admin1,
              *mkt_params)
    return sql, params


def rule(f, market_a, market_b):
    sql = f"""
    {f.ctes()}
    , monthly AS (
        SELECT m.month::date AS month,
               bed.observation_id AS bed_id, bed.price AS bed_price,
               mech.observation_id AS mech_id, mech.price AS mech_price
        FROM months m
        LEFT JOIN source_obs bed
          ON bed.market_id = %s AND {f.series_pred('bed')}
         AND date_trunc('month', bed.observation_date) = m.month
        LEFT JOIN source_obs mech
          ON mech.market_id = %s AND {f.series_pred('mech')}
         AND date_trunc('month', mech.observation_date) = m.month
    ), changes AS (
        SELECT *,
               LAG(month) OVER (ORDER BY month) AS prior_month,
               LAG(bed_id) OVER (ORDER BY month) AS prior_bed_id,
               LAG(bed_price) OVER (ORDER BY month) AS prior_bed_price,
               LAG(mech_id) OVER (ORDER BY month) AS prior_mech_id,
               LAG(mech_price) OVER (ORDER BY month) AS prior_mech_price
        FROM monthly
    )
    SELECT month AS rule_month, prior_month,
           prior_bed_price, bed_price, prior_mech_price, mech_price,
           CASE WHEN bed_price > prior_bed_price THEN 'rise'
                WHEN bed_price < prior_bed_price THEN 'fall'
                ELSE 'unchanged' END AS bed_movement,
           CASE WHEN mech_price > prior_mech_price THEN 'rise'
                WHEN mech_price < prior_mech_price THEN 'fall'
                ELSE 'unchanged' END AS mech_movement,
           prior_bed_id, bed_id, prior_mech_id, mech_id
    FROM changes
    WHERE prior_month = month - INTERVAL '1 month'
      AND prior_bed_price IS NOT NULL AND prior_mech_price IS NOT NULL
      AND bed_price IS NOT NULL AND mech_price IS NOT NULL
      AND ((bed_price > prior_bed_price AND mech_price < prior_mech_price)
        OR (bed_price < prior_bed_price AND mech_price > prior_mech_price))
    ORDER BY month
    """
    params = (*f.ctes_params(), market_a, *f.series_params(),
              market_b, *f.series_params())
    return sql, params
