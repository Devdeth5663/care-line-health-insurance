"""Rule-based complaint classifier.

The rules below are the authoritative P1-P4 definitions. Classification looks at the
circumstances described (emergency, hospital involvement, outcome, duration, number of
people affected) and combines them, rather than matching a single keyword.
"""
import re

PRIORITIES = {
    "P1": {"label": "Critical", "attention": "Immediate Attention", "examples": [
        "Cashless claim rejected during emergency treatment.",
        "Hospital waiting for urgent insurance authorisation.",
        "Insurance system failure affecting emergency approvals.",
        "Multiple patients unable to access cashless treatment."]},
    "P2": {"label": "High", "attention": "Urgent Attention", "examples": [
        "Significant delay in claim settlement.",
        "Reimbursement pending for a long time.",
        "Hospital refusing cashless service due to unresolved insurer issues.",
        "Serious unresolved customer complaint."]},
    "P3": {"label": "Medium", "attention": "Normal Attention", "examples": [
        "Incorrect policy details.",
        "Partial claim settlement dispute.",
        "Premium payment discrepancy.",
        "Missing documents or claim information."]},
    "P4": {"label": "Low", "attention": "Routine Attention", "examples": [
        "Request for duplicate policy document.",
        "General policy enquiry.",
        "Request to update contact details.",
        "General information about coverage."]},
}

CATEGORIES = ["Cashless Claim", "Claim Settlement", "Claim Documents", "Premium Payment",
              "Policy Details", "Policy Document", "Contact Update", "General Enquiry",
              "System Failure", "Other"]

NEXT_ACTIONS = {
    "P1": "Escalate to the escalation desk now, contact the hospital/insurer desk and confirm authorisation status.",
    "P2": "Assign to a team lead today, review the claim file and give the customer a dated update.",
    "P3": "Assign to the relevant team, verify the details or documents and respond within the normal target.",
    "P4": "Handle in the routine queue and respond with the requested document or information.",
}


def _has(text: str, *patterns: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def _duration_days(text: str) -> int:
    """Largest duration mentioned, in days (e.g. '75 days', '3 weeks', '2 months')."""
    best = 0
    for num, unit in re.findall(r"(\d+)\s*(day|week|month)s?", text):
        n = int(num)
        best = max(best, n * {"day": 1, "week": 7, "month": 30}[unit])
    return best


def extract_signals(text: str) -> dict:
    t = text.lower()
    return {
        "emergency": _has(t, r"emergenc", r"\bicu\b", r"life[- ]threatening", r"critical condition",
                          r"cardiac", r"heart attack", r"ambulance", r"accident", r"urgent surgery", r"emergency surgery"),
        "cashless": _has(t, r"cashless", r"pre[- ]?auth", r"authori[sz]ation", r"approval"),
        "hospital": _has(t, r"hospital", r"\bpatient"),
        "adverse": _has(t, r"reject", r"denied", r"declin", r"refus", r"wait", r"delay", r"pending", r"not approved", r"no reply", r"no response"),
        "refusal": _has(t, r"refus", r"not accepting", r"denying cashless", r"asking (for )?(a )?deposit"),
        "system_failure": _has(t, r"system (is )?(down|failure|outage)", r"portal (is )?(down|not working)",
                               r"outage", r"system failure", r"server down"),
        "multiple": _has(t, r"multiple", r"several", r"many (patients|customers)", r"\b([2-9]|\d{2,}) patients", r"all patients"),
        "duration_days": _duration_days(t),
        "long_delay": _has(t, r"long time", r"significant delay", r"weeks", r"months", r"very late", r"still pending"),
        "serious": _has(t, r"escalat", r"repeated", r"third time", r"multiple times", r"legal", r"ombudsman",
                        r"no one has responded", r"still unresolved", r"unresolved", r"serious"),
        "claim": _has(t, r"\bclaim", r"reimburse", r"settlement"),
        "reimbursement": _has(t, r"reimburse"),
        "partial": _has(t, r"partial", r"deduct", r"short[- ]?paid", r"disput"),
        "premium": _has(t, r"premium", r"double charge", r"charged twice", r"deducted twice"),
        "incorrect": _has(t, r"incorrect", r"wrong", r"mistake", r"error in (the )?policy", r"misspell"),
        "policy_details": _has(t, r"policy (details|number|holder)", r"date of birth", r"\bdob\b", r"name on (the )?policy", r"policy document shows"),
        "missing_docs": _has(t, r"missing document", r"documents? (is|are)? ?(missing|required|needed|pending)", r"discharge summary", r"missing information", r"incomplete"),
        "duplicate": _has(t, r"duplicate", r"copy of (the |my )?policy", r"lost (my )?policy"),
        "contact_update": _has(t, r"update (my |the )?(contact|phone|mobile|email|address|number)", r"change (of )?(address|phone|mobile|email)", r"contact details", r"mobile number"),
        "enquiry": _has(t, r"enquir", r"inquir", r"general information", r"what is covered", r"is .* (covered|included)", r"coverage", r"how (do|can) i"),
    }


def classify(text: str) -> dict:
    """Return a priority suggestion with category, rule, explanation, next action, missing info."""
    s = extract_signals(text)
    priority = rule = category = None
    why = ""

    # ---- P1: immediate attention -------------------------------------------------
    if s["system_failure"] and (s["emergency"] or s["cashless"] or s["hospital"]):
        priority, category, rule = "P1", "System Failure", "P1: Insurance system failure affecting emergency approvals"
        why = "A system failure is blocking approvals that hospitals and patients depend on."
    elif s["multiple"] and s["hospital"] and (s["cashless"] or s["adverse"]):
        priority, category, rule = "P1", "Cashless Claim", "P1: Multiple patients unable to access cashless treatment"
        why = "More than one patient is affected, so the impact is wider and time critical."
    elif s["emergency"] and (s["cashless"] or s["hospital"]) and s["adverse"]:
        priority, category = "P1", "Cashless Claim"
        if _has(text.lower(), r"reject", r"denied", r"declin", r"refus"):
            rule = "P1: Cashless claim rejected during emergency treatment"
            why = "Cashless cover was rejected or refused while the patient is receiving emergency treatment."
        else:
            rule = "P1: Hospital waiting for urgent insurance authorisation"
            why = "Emergency treatment is under way and the hospital is waiting on an authorisation."
    elif s["hospital"] and s["cashless"] and _has(text.lower(), r"urgent") and s["adverse"]:
        priority, category, rule = "P1", "Cashless Claim", "P1: Hospital waiting for urgent insurance authorisation"
        why = "The hospital is explicitly waiting for an urgent authorisation."

    # ---- P2: urgent attention ----------------------------------------------------
    elif s["hospital"] and s["cashless"] and s["refusal"]:
        priority, category, rule = "P2", "Cashless Claim", "P2: Hospital refusing cashless service due to unresolved insurer issues"
        why = "A hospital is refusing cashless service, which blocks the customer but no emergency was described."
    elif s["claim"] and (s["duration_days"] >= 30 or s["long_delay"]) and s["adverse"]:
        priority = "P2"
        category = "Claim Settlement"
        rule = ("P2: Reimbursement pending for a long time" if s["reimbursement"]
                else "P2: Significant delay in claim settlement")
        why = (f"The claim has been pending for about {s['duration_days']} days." if s["duration_days"]
               else "The claim has been delayed for a long period.")
    elif s["serious"] and s["adverse"]:
        priority, category, rule = "P2", "Other", "P2: Serious unresolved customer complaint"
        why = "The complaint has been escalated or left unresolved despite earlier contact."
    elif s["emergency"] and s["claim"]:
        priority, category, rule = "P2", "Claim Settlement", "P2: Serious unresolved customer complaint"
        why = "An emergency is mentioned with a claim issue; treated as high priority until more detail is known."

    # ---- P3: normal attention ----------------------------------------------------
    elif s["missing_docs"]:
        priority, category, rule = "P3", "Claim Documents", "P3: Missing documents or claim information"
        why = "Documents or claim information are missing and the claim cannot proceed until supplied."
    elif s["premium"]:
        priority, category, rule = "P3", "Premium Payment", "P3: Premium payment discrepancy"
        why = "A premium payment does not match what the customer expects; no urgent treatment impact."
    elif s["claim"] and s["partial"]:
        priority, category, rule = "P3", "Claim Settlement", "P3: Partial claim settlement dispute"
        why = "The claim was settled in part and the customer disputes the amount."
    elif s["incorrect"] and (s["policy_details"] or _has(text.lower(), r"policy")):
        priority, category, rule = "P3", "Policy Details", "P3: Incorrect policy details"
        why = "Policy details on record are wrong and need correction."

    # ---- P4: routine -------------------------------------------------------------
    elif s["duplicate"]:
        priority, category, rule = "P4", "Policy Document", "P4: Request for duplicate policy document"
        why = "A routine document request with no claim or treatment impact."
    elif s["contact_update"]:
        priority, category, rule = "P4", "Contact Update", "P4: Request to update contact details"
        why = "A routine administrative update."
    elif s["enquiry"]:
        priority, category, rule = "P4", "General Enquiry", "P4: General policy enquiry / coverage information"
        why = "A general question with no claim or urgency attached."

    confident = priority is not None
    if not confident:
        priority, category, rule = "P3", "Other", "P3: Default for unclassified complaints (no rule matched)"
        why = "No predefined rule clearly matched, so the safe middle level is suggested pending more information."

    missing = []
    if len(text.split()) < 8:
        missing.append("The description is very short; add what happened and what the customer needs.")
    if priority in ("P1", "P2") and not _has(text.lower(), r"cus-|policy no|policy number|\bref\b|\d{6,}"):
        missing.append("Policy number or customer reference.")
    if priority in ("P1", "P2") and s["hospital"] and not re.search(r"[A-Z][\w']+ (\w+ )?Hospital", text):
        missing.append("Hospital name and contact.")
    if s["claim"] and not s["duration_days"] and priority in ("P2", "P3"):
        missing.append("Date the claim was submitted.")
    if not confident:
        missing.append("Which type of issue this is (claim, premium, policy details, enquiry).")

    return {
        "category": category,
        "priority": priority,
        "label": PRIORITIES[priority]["label"],
        "attention": PRIORITIES[priority]["attention"],
        "rule": rule,
        "explanation": why,
        "next_action": NEXT_ACTIONS[priority],
        "missing_info": missing,
        "confident": confident,
        "signals": [k for k, v in s.items() if v and k != "duration_days"],
    }
