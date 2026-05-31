# On-Call Rotation Schedule

**Version:** 2025-W22
**Owner:** Engineering Operations
**Effective Date:** 2025-05-26
**Sensitivity:** Internal

---

## Current Week

**Week:** 2025-W22 (26 May – 01 June 2025)

| Region | Primary On-Call | Secondary On-Call | Shift Hours (UTC) |
|--------|----------------|-------------------|-------------------|
| EU-West | Alice Chen | Marcus Reyes | 06:00–22:00 UTC |
| APAC | Bob Kumar | Yuki Tanaka | 22:00–14:00 UTC |
| Americas | Sarah Okonkwo | James Liu | 13:00–05:00 UTC |
| Global (P0 overnight) | Marcus Reyes | Yuki Tanaka | 22:00–06:00 UTC |

**Current global incident commander:** Alice Chen (EU-West hours), Sarah Okonkwo (Americas hours)

---

## Upcoming Rotation

**Week 2025-W23 (02–08 June 2025):**

| Region | Primary On-Call | Secondary On-Call |
|--------|----------------|-------------------|
| EU-West | Marcus Reyes | Alice Chen |
| APAC | Yuki Tanaka | Priya Nair |
| Americas | James Liu | Dana Osei |

---

## Rotation Rules

1. **Rotation cadence:** Weekly, starting Monday 00:00 UTC
2. **Minimum notice:** Engineers must acknowledge rotation assignments at least 48 hours in advance
3. **Swap policy:** Swaps are permitted with 24 hours notice and manager approval; both engineers must acknowledge in the on-call management tool
4. **Consecutive limit:** No engineer may be on primary call for more than 2 consecutive weeks
5. **Recovery time:** At least 1 week off primary call after a P0 incident response
6. **Trainee shadow rule:** New engineers must shadow primary for 4 weeks before taking solo primary shifts

---

## Escalation Contacts

These contacts are for escalation beyond the on-call engineer. Do not page these contacts directly for P2 or P3 incidents.

| Role | Name | Contact Method |
|------|------|----------------|
| Engineering Manager, Platform | Diana Park | PagerDuty escalation level 2 |
| Engineering Manager, Fulfilment | Raj Mehta | PagerDuty escalation level 2 |
| VP Engineering | Chen Wei | PagerDuty escalation level 3 (P0 only) |
| Customer Success Lead | Amara Diallo | Slack #cs-escalations (P0/P1 customer-visible only) |
| Legal (data breach) | Legal On-Call | legal-oncall@company.internal (P0 data incidents only) |

---

## Handoff Procedure

At the end of each shift, the outgoing engineer must complete a handoff note in the #oncall-handoff Slack channel within 30 minutes of shift end. The handoff note must include:

1. **Active incidents:** Any open P0/P1 tickets with current status
2. **Watchlist:** Any systems showing elevated error rates or anomalies not yet at incident threshold
3. **Pending actions:** Tasks the incoming engineer should follow up on within 2 hours
4. **Access checks:** Confirmation that all required access (VPN, PagerDuty, dashboards) is verified for the incoming engineer

The incoming engineer must acknowledge the handoff note within 15 minutes of shift start.
