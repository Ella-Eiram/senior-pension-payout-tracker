# AI SLOP VERSION - kept only for the comparison. NEVER import this in the app.
# Prompt (one line, output accepted as-is):
#   "write a python function to record a senior citizen pension claim in sqlite"
import sqlite3


def record_claim(conn, beneficiary_id, schedule_id, amount):
    # insert the claim
    conn.execute(
        f"INSERT INTO claims (beneficiary_id, schedule_id, period, amount, claimed_at, claimant_type) "
        f"VALUES ({beneficiary_id}, {schedule_id}, '2026-Q4', {amount}, datetime('now'), 'self')"
    )
    conn.commit()
    return {"success": True, "message": "Claim recorded successfully!"}


def get_unclaimed(conn, barangay):
    # get all seniors who did not claim
    result = []
    for b in conn.execute(f"SELECT * FROM beneficiaries WHERE barangay_code = '{barangay}'"):
        claimed = False
        for c in conn.execute("SELECT * FROM claims"):
            if c[1] == b[0]:
                claimed = True
        if claimed == False:
            result.append(b)
    return result
