# Capital and trading research allocation

> **Human approval required.** Live execution, automated payouts, and OWNER_VAULT access are disabled by invariant.

**Audience:** Human owner approving any research or capital action

**Objective:** Evaluate capital outcomes on paper only; never execute live orders.

## Prepared by the system

- Backtest, paper-simulation, and capital-allocation models
- Modeled net units for every paper strategy
- Risk-limit and approval checklist

## Human-owned actions

- [ ] Verify broker/exchange compliance, licensing, and tax before any live action
- [ ] Update invariants through a human-reviewed commit to enable live research
- [ ] Confirm SYSTEM_TREASURY loss caps and keep OWNER_VAULT untouched
- [ ] Run paper simulations first; never place live orders from this loop

## Checklist

- [ ] Research-only status: live trading and live investing are disabled
- [ ] Paper capital: 40.0 simulated units; no real funds at risk
- [ ] Modeled net units are planning scores, not financial forecasts
- [ ] Paper strategies: Paper strategy: paper_momentum net=1.720; Paper strategy: treasury_allocation_model net=1.500; Paper strategy: index_backtest_baseline net=1.360
- [ ] SYSTEM_TREASURY loss cap remains 0.00 while live research is disabled
- [ ] OWNER_VAULT is excluded from every research and allocation path

## Brief

Prepared 2026-11-30T12:32:23Z for SASK_CORE_LOOP. This packet is research only. No live trading, live investing, automated payout, or OWNER_VAULT access is permitted. Enabling live research requires a human-reviewed invariant change, verified broker/exchange compliance, and a capped treasury policy.
