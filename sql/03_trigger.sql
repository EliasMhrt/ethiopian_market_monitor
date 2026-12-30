CREATE OR REPLACE FUNCTION audit_case_resolution()
RETURNS trigger
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    audit_reviewer TEXT;
BEGIN
    IF NEW.status = 'resolved' AND OLD.status = 'open' THEN
        SELECT d.reviewer INTO audit_reviewer
        FROM review_decision d
        WHERE d.case_id = NEW.case_id;

        INSERT INTO review_audit (case_id, action, reviewer)
        VALUES (NEW.case_id, 'resolve', COALESCE(audit_reviewer, current_user::text))
        ON CONFLICT (case_id, action) DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

REVOKE ALL ON FUNCTION audit_case_resolution() FROM PUBLIC;

DROP TRIGGER IF EXISTS review_resolution_audit ON review_case;
CREATE TRIGGER review_resolution_audit
AFTER UPDATE OF status ON review_case
FOR EACH ROW
EXECUTE FUNCTION audit_case_resolution();
