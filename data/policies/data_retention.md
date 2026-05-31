# Data Retention Policy

**Version:** 4.2
**Owner:** Legal & Compliance
**Effective Date:** 2024-06-01
**Sensitivity:** Restricted

---

## Overview

This policy defines how long different categories of business and customer data are retained, when they are deleted or anonymised, and the procedures for lawful erasure requests. All teams must comply with this policy. Non-compliance may result in regulatory penalties.

---

## Retention Schedules by Data Type

| Data Type | Retention Period | Action at Expiry |
|-----------|-----------------|-----------------|
| Order records (transactional) | 7 years | Anonymise PII fields; retain aggregated metrics |
| Payment records | 7 years | Retain per PCI-DSS; payment instrument data removed after 90 days if no recurring billing |
| Customer PII (name, email, address) | 2 years from last activity, or until erasure request | Pseudonymise or delete |
| Application logs (system) | 90 days | Purge automatically |
| Audit logs (security, access) | 3 years | Archive to cold storage; accessible on request |
| Incident records | 5 years | Archive |
| Support tickets | 3 years from resolution | Archive; PII redacted after 1 year |
| Analytics / aggregated metrics | Indefinite | No PII; retained for business intelligence |
| Marketing communications | Until opt-out + 30 days | Delete opt-in records |
| Employee data | Duration of employment + 7 years | Per HR policy |

---

## Regional Compliance

### GDPR (EU-West)

The General Data Protection Regulation applies to all data subjects with a billing or shipping address in the European Economic Area (EEA), UK, Switzerland, and Norway.

**Key obligations:**
- Lawful basis for processing must be documented for each data category
- Data subjects have the right to access, correct, and erase their personal data
- Data breach notification to the relevant supervisory authority within 72 hours
- Data Processing Agreements (DPAs) required with all third-party processors
- Data transfers outside the EEA require Standard Contractual Clauses (SCCs) or equivalent

**Retention principle:** Personal data must not be kept longer than necessary for its original purpose. The 2-year inactivity rule applies unless a longer period is required by law (e.g., financial records at 7 years).

### APAC

**Australia (Privacy Act 1988):**
- Customer PII retained no longer than 7 years from last transaction
- Security incidents involving Australian customers may require notification to the OAIC (Office of the Australian Information Commissioner)

**Japan (APPI):**
- Data must not be transferred outside Japan without adequate protection measures
- Retention aligns with financial regulation: transaction records 7 years

**India (DPDP Act 2023):**
- Personal data of Indian residents subject to Data Fiduciary obligations
- Data localisation requirements for certain sensitive categories

---

## Deletion Procedures

### Automated Deletion

A scheduled job runs nightly to identify and process expired records:
1. Query records where `created_at < NOW() - INTERVAL '<retention_period>'`
2. For PII fields: replace with `[REDACTED]` or pseudonymous token; preserve transactional structure
3. For full deletions: hard delete rows; log deletion event to `audit_log` with `data_type`, `record_count`, and `policy_version`
4. Deletion events are irreversible; no recycle bin

### Manual Erasure Requests (Right to Erasure / Right to be Forgotten)

Upon receiving a verified erasure request:
1. Verify the requestor's identity (email confirmation + account ownership check)
2. Search all systems for data associated with the customer ID
3. Delete or anonymise all non-legally-required data within 30 calendar days
4. Confirm completion to the requestor in writing
5. Log the erasure event in `audit_log`

**Exceptions:** Data that must be retained for legal proceedings, tax records, or fraud investigations cannot be erased until the legal hold is lifted.

---

## Audit Requirements

All data deletion and anonymisation events must be logged to the `audit_log` table with:
- `user_id_hash` (of the operator who triggered the deletion, if manual)
- `action`: `"data_deletion"` or `"data_anonymisation"`
- `resource`: data type and approximate record count
- `policy_version`: this document's version number
- `ts`: timestamp

Audit logs themselves are retained for 3 years and must not be modified or deleted (immutable audit trail).

Quarterly compliance reviews are conducted by Legal & Compliance to verify deletion jobs are running correctly and erasure request SLAs are being met.
