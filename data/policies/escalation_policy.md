# Escalation Policy

**Version:** 2.1
**Owner:** Engineering Operations
**Effective Date:** 2024-01-15
**Sensitivity:** Internal

---

## Severity Tiers

All incidents must be classified by severity within 5 minutes of detection.

### P0 — Critical

**Definition:** Complete customer-facing outage or data breach. Zero orders are being processed or a security incident is confirmed.

**Response SLA:** Immediate — first response within 15 minutes of detection.

**Notification Requirements:**
- On-call engineer: immediate page
- Engineering Manager: within 15 minutes
- VP Engineering: within 30 minutes
- Customer Success Lead: within 30 minutes (if customer-visible)

**Action Required:** Incident commander assigned; war room opened; status page updated within 20 minutes.

### P1 — High

**Definition:** Degraded performance affecting more than 10% of active users or a critical business flow (checkout, payment, fulfilment) is impaired.

**Response SLA:** First response within 1 hour of detection.

**Notification Requirements:**
- On-call engineer: immediate page
- Team lead: within 30 minutes
- Engineering Manager: within 1 hour

**Action Required:** Incident tracking ticket opened; mitigation plan documented.

### P2 — Medium

**Definition:** Degraded performance affecting fewer than 10% of users, or a non-critical flow is impaired with a known workaround.

**Response SLA:** First response within 4 hours of detection.

**Notification Requirements:**
- On-call engineer: non-urgent page or Slack notification
- Team lead: Slack notification

**Action Required:** Ticket opened; scheduled for next business day review.

### P3 — Low

**Definition:** Cosmetic issues, minor bugs, or degraded performance with negligible user impact and a known workaround.

**Response SLA:** Next business day.

**Notification Requirements:**
- Slack notification to relevant team channel

**Action Required:** Ticket created and added to backlog.

---

## Contact Matrix

| Region | P0 Primary | P0 Secondary | P1 Primary |
|--------|-----------|--------------|------------|
| EU-West | Alice Chen | Marcus Reyes | EU-West On-Call |
| APAC | Bob Kumar | Yuki Tanaka | APAC On-Call |
| Americas | Sarah Okonkwo | James Liu | Americas On-Call |

For global incidents (affecting multiple regions), EU-West primary serves as global incident commander during UTC business hours; Americas primary outside those hours.

---

## Escalation Steps

1. **Detect** — Automated alert or manual observation triggers incident declaration
2. **Acknowledge** — On-call engineer acknowledges within SLA; sets status to `acknowledged`
3. **Classify** — Assign P0/P1/P2/P3 within 5 minutes
4. **Notify** — Notify all required contacts per severity tier
5. **Mitigate** — Implement rollback or mitigation; document all actions in incident ticket
6. **Resolve** — Confirm resolution; update status page; notify affected parties
7. **Post-mortem** — P0 and P1 require written post-mortem within 5 business days

---

## Regional Variations

### EU-West
- GDPR notification required within 72 hours for any data breach involving EU customer PII
- All P0 incidents in EU-West must have a legal review flag on the incident ticket

### APAC
- Follow local business hours for P2/P3; APAC on-call covers P0/P1 around the clock
- Regulatory incidents in Australia require separate notification to the ACSC (Australian Cyber Security Centre)

### Americas
- US-based incidents affecting payments require notification to the payments compliance team within 4 hours
