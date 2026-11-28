---
title: Support Escalation Runbook
doc_id: escalation-runbook
owner: Support Operations
effective: 2026-01-15
---

# Support Escalation Runbook

## P1 incidents

1. The on-call support engineer acknowledges the ticket and posts in #incident within the tier's first-response target.
2. If not mitigated within **1 hour**, escalate to the Engineering incident commander.
3. Customer updates are sent every **30 minutes** for Premium customers and every **60 minutes** for others until resolved.
4. A written root-cause analysis (RCA) is shared with Premium customers within **5 business days**.

## Escalation paths by category

- **Billing:** Support → Billing Operations → Finance Manager.
- **Access/SSO:** Support → Identity team; Enterprise SSO outages are always treated as P1.
- **Performance and Bug:** Support → Tier 2 → owning Engineering squad.
- **Data Export:** Support → Data Platform team.

## Repeat breaches

If an account has two or more SLA breaches in a calendar month, the Support Manager reviews staffing for that queue and notifies the account's CSM the same day.
