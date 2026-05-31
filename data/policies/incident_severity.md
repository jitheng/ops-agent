# Incident Severity Definitions

**Version:** 1.4
**Owner:** Site Reliability Engineering
**Effective Date:** 2023-09-01
**Sensitivity:** Internal

---

## Overview

This document defines the severity classification system for all operational incidents. Correct classification ensures the right level of response, notification, and post-incident review.

---

## Severity Levels

### P0 — Critical

**Definition:** A complete outage or confirmed security breach with immediate, significant customer or business impact.

**Qualifying Conditions (any one is sufficient):**
- Order placement is completely blocked for any region
- Payment processing is down (zero successful payments) for > 5 minutes
- Customer data breach is confirmed or highly suspected
- Fulfilment pipeline is fully stopped with no orders being dispatched
- Authentication service is unavailable (no customers can log in)

**Business Impact:** Revenue loss exceeding estimated $10,000/hour; reputational risk; possible regulatory notification required.

**Response SLA:** 15-minute first response; continuous updates every 15 minutes until resolved.

**Post-Mortem:** Required within 5 business days.

### P1 — High

**Definition:** Significant degradation affecting a material portion of users or a critical business flow with no immediate workaround.

**Qualifying Conditions (any one is sufficient):**
- Error rate > 5% on any critical user-facing endpoint for > 10 minutes
- Fulfilment throughput reduced by > 30% from baseline
- Refund processing blocked for a specific region
- On-call monitoring alerts firing without auto-recovery for > 15 minutes
- More than 10% of users reporting the same reproducible issue

**Business Impact:** Elevated customer support volume; some revenue impact; reputational risk if sustained.

**Response SLA:** 1-hour first response; updates every hour until resolved.

**Post-Mortem:** Required within 5 business days.

### P2 — Medium

**Definition:** Degraded performance or partial unavailability with limited user impact or a known workaround available.

**Qualifying Conditions:**
- Error rate > 1% but < 5% on user-facing endpoints
- A specific feature is unavailable but core checkout/payment flows are unaffected
- Performance degradation > 50% from baseline p95 latency but not causing errors
- Affecting < 10% of users with no escalating trend

**Business Impact:** Moderate customer support volume; minimal revenue impact; acceptable short-term.

**Response SLA:** 4-hour first response; next business day resolution target.

**Post-Mortem:** At team lead discretion.

### P3 — Low

**Definition:** Minor issues, cosmetic bugs, or degraded performance with negligible user impact.

**Qualifying Conditions:**
- Cosmetic UI issues (display errors, formatting problems)
- Non-critical feature degradation with a simple workaround
- Performance degradation < 10% from baseline
- Intermittent errors affecting < 1% of users with no reproducible pattern

**Business Impact:** Negligible; minor customer satisfaction impact.

**Response SLA:** Next business day acknowledgement; prioritised in normal sprint cadence.

**Post-Mortem:** Not required.

---

## Impact Assessment

Use the following matrix to confirm severity classification:

| Dimension | P0 | P1 | P2 | P3 |
|-----------|----|----|----|-----|
| Users affected | >50% or any with data exposure | 10–50% | 1–10% | <1% |
| Revenue impact/hour | >$10k | $1k–$10k | <$1k | Negligible |
| Core flow blocked | Yes (checkout/payment/auth) | Partial | No | No |
| Data security risk | Confirmed or high suspicion | Low | None | None |
| Auto-recovery likely | No | No | Possibly | Yes |

---

## Communication Requirements

### Internal Communication

| Severity | Channel | Frequency |
|----------|---------|-----------|
| P0 | #incidents + War Room + PagerDuty | Every 15 minutes |
| P1 | #incidents + PagerDuty | Every 60 minutes |
| P2 | #incidents | At start and resolution |
| P3 | Team Slack channel | At ticket creation |

### External Communication (Customer-Facing)

| Severity | Status Page Update | Customer Notification |
|----------|-------------------|----------------------|
| P0 | Required within 20 minutes | Email + in-app banner for affected users |
| P1 | Required within 1 hour | In-app banner if >10% affected |
| P2 | At team lead discretion | Not required |
| P3 | Not required | Not required |
