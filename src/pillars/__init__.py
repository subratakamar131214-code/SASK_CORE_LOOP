"""Public pillar registry, base classes, unlock manager, hybrid upgrader,
approval queue, Gmail notifier, and all 19 pillars."""

from src.pillars import (
    approval_queue,
    arbitrage_market_inefficiency,
    base,
    capital_treasury_allocation,
    communication,
    defect_router,
    distribution_sales,
    economics,
    gmail_notifier,
    hybrid_upgrader,
    intelligence_telemetry,
    leverage_partnerships_ip,
    marketing,
    network_effects_virality,
    operations_automation,
    optionality_venture_bets,
    options,
    organizational_network_decentralization,
    pillar_proposal_engine,
    pricing_packaging_monetization,
    registry,
    retention_productization,
    risk_compliance_legal_shield,
    synergy_risk_compliance_legal_shield,
    system_insider,
    tax_jurisdiction_optimization,
    technical,
    unlock_manager,
)
from src.pillars.defect_router import DefectRouter
from src.pillars.system_insider import DefectSignal, SystemInsider

__all__ = [
    "approval_queue",
    "base",
    "registry",
    "unlock_manager",
    "economics",
    "marketing",
    "communication",
    "technical",
    "distribution_sales",
    "intelligence_telemetry",
    "pricing_packaging_monetization",
    "retention_productization",
    "operations_automation",
    "leverage_partnerships_ip",
    "capital_treasury_allocation",
    "tax_jurisdiction_optimization",
    "arbitrage_market_inefficiency",
    "network_effects_virality",
    "risk_compliance_legal_shield",
    "optionality_venture_bets",
    "options",
    "organizational_network_decentralization",
    "synergy_risk_compliance_legal_shield",
    "gmail_notifier",
    "hybrid_upgrader",
    "pillar_proposal_engine",
    "system_insider",
    "defect_router",
    "DefectSignal",
    "SystemInsider",
    "DefectRouter",
]

__all_types__ = [
    "PillarContext",
    "PillarResult",
    "UpgradeSpec",
    "PillarMechanism",
]

for name in __all_types__:
    globals()[name] = getattr(base, name)
