---
title: Customer Support SLA Policy
doc_id: sla-policy
owner: Support Operations
effective: 2026-01-01
---

# Customer Support SLA Policy

Lumora Analytics commits to first-response targets based on the customer's SLA tier and the ticket priority. The SLA tier is set by the subscription plan: Starter plans receive the **Standard** tier, Growth plans receive the **Priority** tier, and Enterprise plans receive the **Premium** tier.

## Priority definitions

- **P1 – Critical:** Production outage or data loss affecting all users; no workaround.
- **P2 – High:** Major feature degraded for many users; workaround is painful.
- **P3 – Normal:** Single-user or partial issue with an acceptable workaround.
- **P4 – Low:** Questions, how-to requests and cosmetic issues.

## First-response targets

| SLA tier | P1 | P2 | P3 | P4 |
|---|---|---|---|---|
| Premium (Enterprise plan) | 15 minutes | 1 hour | 4 hours | 8 hours |
| Priority (Growth plan) | 30 minutes | 2 hours | 8 hours | 24 hours |
| Standard (Starter plan) | 1 hour | 4 hours | 24 hours | 48 hours |

Premium P1 and P2 coverage is 24x7. Priority and Standard targets are measured in calendar minutes from ticket creation.

## Service credits for missed first-response targets

When a first-response target is missed, the customer is eligible for a service credit calculated as a percentage of that month's subscription fee, per breached ticket:

- Premium tier: **10%** per breached P1 ticket and **5%** per breached P2 ticket.
- Priority tier: **5%** per breached P1 ticket and **2%** per breached P2 ticket.
- Standard tier: no service credits; breaches are reviewed in the monthly quality report.
- P3 and P4 tickets never generate service credits.

Total service credits in a single month are capped at **30%** of that month's fee. Customers must request credits within **30 days** of the end of the month in which the breach occurred. Credits are applied to the next invoice and are never paid out as cash.

## Exclusions

SLA targets do not apply to scheduled maintenance announced at least 72 hours in advance, issues caused by customer-side integrations, or tickets opened through unsupported channels.
