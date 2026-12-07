# Design partner interview script

**Audience:** Human owner conducting the call

**Objective:** Capture recurring pain, failure cost, budget ownership, and trust needs.

## Prepared by the system

- Questionnaire focused on recurring expensive B2B pain
- Sanitized insight schema that the sensor layer treats as top priority
- Follow-up checklist for reliability proof

## Human-owned actions

- [ ] Run the call yourself and build genuine trust
- [ ] Record only sanitized notes; remove names, emails, and private data
- [ ] Save sanitized answers to the interview insights file for ingestion

## Checklist

- [ ] At least one concrete recurring bottleneck is documented
- [ ] Budget owner is named by role, not by personal data
- [ ] Recurring reliability need is explicit

## Brief

Prepared at 2026-12-07T12:18:20Z.

## Questions

1. What breaks in the workflow, and how often does it recur?
2. What does one failure cost in downtime, rework, or compliance exposure?
3. Who owns the budget for fixing this, and what approval process applies?
4. What do you use today, and what makes you switch or renew?
5. What would make you trust a small tool enough to run it on every release?
6. What reliability evidence would you need before paying monthly?

## Sanitized insight file

Write `{"insights": [{"insight_id": "int-1", "niche_id": "ci-failure-diagnoser", "role": "staff engineer", "bottleneck": "release triage", "budget_owner": "platform manager", "recurring_need": "every deploy", "quote": "sanitized quote", "captured_at": "2026-01-01T00:00:00Z", "budget_signal_usd": 0.0}]}` to `state/handoff/interview_insights.json` (never commit raw notes).
