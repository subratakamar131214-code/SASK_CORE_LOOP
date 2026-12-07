# Benchmark and reliability proof plan

**Audience:** Human owner and design partner engineers

**Objective:** Run a reproducible offline benchmark before asking for money.

## Prepared by the system

- Deterministic product builds and generated tests
- Sanitized scoring evidence and component breakdown
- Offline cycle command that writes nothing to the repository

## Human-owned actions

- [ ] Ask the design partner for permission before running on their logs
- [ ] Run the benchmark with the partner present and record the outcome
- [ ] Record only sanitized results; never copy raw customer logs

## Checklist

- [ ] Benchmark runs offline with zero network calls
- [ ] Generated tests pass in the partner environment
- [ ] Results are reproducible across two runs

## Brief

Repository: SASK_CORE_LOOP. Prepared at 2026-12-07T12:18:20Z.

- `ci-failure-diagnoser`: total 0.646, evidence none
- `openapi-schema-migrator`: total 0.581, evidence none
