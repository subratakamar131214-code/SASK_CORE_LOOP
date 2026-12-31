# mypy: disallow-untyped-defs=False
"""Verification for the real-time system insider and surgical defect router."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from src.core.invariants import InvariantGuard
from src.pillars.approval_queue import list_pending
from src.pillars.defect_router import DefectRouter
from src.pillars.registry import PillarRegistry
from src.pillars.system_insider import (
    DefectSignal,
    deduplicate_solve_items,
    normalize_messages,
    scan_all_19_pillar_limits,
    scan_approval_queue,
    scan_headers_and_messages,
    scan_pillar_integrity,
)

_ROOT = Path(__file__).resolve().parents[1]
_TEST_ROOT = Path(__file__).resolve().parent / "test_system_insider_root"
_STAGING = _TEST_ROOT / "pillars_upgrade_human_approved_messages"
_LESSONS = _TEST_ROOT / "state" / "surgical_lessons.json"


@pytest.fixture(autouse=True)
def _clean_test_root():
    if _TEST_ROOT.exists():
        shutil.rmtree(_TEST_ROOT)
    yield
    if _TEST_ROOT.exists():
        shutil.rmtree(_TEST_ROOT)


@pytest.fixture
def registry():
    return PillarRegistry.load()


@pytest.fixture
def bad_messages():
    return [
        {"role": "user", "content": "hello", "headers": "broken"},
        {"role": "invalid", "content": "hi"},
        {"role": "user", "content": b"bytes payload"},
        {"role": "user", "content": ""},
        {"role": "user", "content": "ok", "schema_version": "bad", "schema": "bad"},
        {"content": "no role"},
    ]


class TestMessageAndHeaderRepair:
    def test_bad_headers_and_malformed_messages_are_detected(self, bad_messages):
        signals = scan_headers_and_messages(bad_messages)
        categories = {signal.category for signal in signals}
        assert "bad_header" in categories
        assert "malformed_message" in categories
        assert "schema_drift" in categories

    def test_normalize_messages_clears_all_detector_signals(self, bad_messages):
        repaired = normalize_messages(bad_messages)
        assert scan_headers_and_messages(repaired) == []

    def test_router_auto_repairs_messages_with_open_zero(self, registry, bad_messages):
        router = DefectRouter(_TEST_ROOT)
        result = router.run_closed_loop(registry, bad_messages, [], dry_run=True)
        assert result["open_defects_count"] == 0
        assert result["resolved_defects_count"] >= 1
        assert result["repaired_messages_count"] > 0
        assert result["lessons_learned_count"] >= 1

    def test_duplicate_solve_items_are_collapsed(self, registry):
        items = [
            {"intent": "Build CI failure diagnoser"},
            {"intent": " build   ci failure diagnoser "},
            "Write setup docs",
            "write setup   docs",
            {"title": "Ship release notes"},
        ]
        kept, signals = deduplicate_solve_items(items)
        assert len(kept) == 3
        assert len(signals) == 2
        router = DefectRouter(_TEST_ROOT)
        result = router.run_closed_loop(registry, [], items, dry_run=True)
        assert result["open_defects_count"] == 0
        assert result["duplicate_items_removed"] == 2
        assert result["resolved_defects_count"] >= 2


class TestPillarLimitsAndIntegrity:
    def test_check_pillar_ids_reports_19_and_zero_mismatches(self):
        proc = subprocess.run(
            [sys.executable, "scripts/check_pillar_ids.py"],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        assert "config unique: 19" in proc.stdout
        assert "source total: 19" in proc.stdout
        assert "duplicates: {}" in proc.stdout
        assert "missing from config: []" in proc.stdout
        assert "missing from sources: []" in proc.stdout

    def test_integrity_scan_is_clean_for_reconciled_registry(self, registry):
        assert scan_pillar_integrity(registry) == []

    def test_all_non_locked_pillars_receive_bounded_limit_signals(self, registry):
        signals = scan_all_19_pillar_limits(registry, [])
        locked = {
            pid
            for pid, cfg in registry.pillars_by_id().items()
            if cfg.get("hard_invariant_locked") is True
        }
        signaled = {signal.pillar_id for signal in signals}
        assert len(signaled) == 19 - len(locked)
        assert signaled.isdisjoint(locked)
        assert all(signal.auto_repairable for signal in signals)

    def test_closed_loop_audits_all_19_pillars_for_frontier(self, registry):
        router = DefectRouter(_TEST_ROOT)
        result = router.run_closed_loop(registry, [], [], dry_run=True)
        assert result["open_defects_count"] == 0
        frontiers = result["pillar_frontier_upgrades"]
        assert len(frontiers) == 19
        assert {entry["pillar_id"] for entry in frontiers} == set(
            registry.pillars_by_id()
        )
        actions = {entry["action"] for entry in frontiers}
        assert "skipped_hard_invariant_locked" in actions
        assert "dry_run_auto" in actions or "applied" in actions
        locked_entries = [
            entry
            for entry in frontiers
            if entry["pillar_id"] in {
                "risk_compliance_legal_shield",
                "synergy_risk_compliance_legal_shield",
                "tax_jurisdiction_optimization",
                "capital_treasury_allocation",
                "arbitrage_market_inefficiency",
            }
        ]
        assert all(
            entry["action"] == "skipped_hard_invariant_locked"
            for entry in locked_entries
        )
        assert all(entry["param_delta"] == {} for entry in locked_entries)

    def test_frontier_push_respects_max_delta_pct(self, registry):
        router = DefectRouter(_TEST_ROOT)
        frontiers = router.push_pillar_frontiers(registry, dry_run=True)[0]
        for entry in frontiers:
            for key, delta in entry.get("param_delta", {}).items():
                if not isinstance(delta, dict):
                    continue
                before = delta.get("from")
                after = delta.get("to")
                valid_pair = isinstance(before, (int, float)) and isinstance(
                    after, (int, float)
                )
                if valid_pair and before != 0:
                    pct = abs(after - before) / abs(before)
                    assert pct <= 0.15 + 1e-6, (entry["pillar_id"], key)


class TestLessonsAndQueueHygiene:
    def test_lessons_persist_without_secrets_or_pii(self, registry, bad_messages):
        router = DefectRouter(_TEST_ROOT)
        first = router.run_closed_loop(
            registry, bad_messages, [{"intent": "Do X"}, {"intent": "do x"}], dry_run=False
        )
        assert _LESSONS.exists()
        raw_text = _LESSONS.read_text(encoding="utf-8")
        data = json.loads(raw_text)
        assert isinstance(data, dict)
        assert len(data) >= 1
        assert first["lessons_learned_count"] == len(data)
        lowered = raw_text.lower()
        for forbidden in ("password", "token", "@gmail", "ghp_", "github_pat_", "upi"):
            assert forbidden not in lowered
        for record in data.values():
            assert "defect_fingerprint" in record
            assert "repair_strategy" in record
            assert "pillar_id" in record
            assert "param_delta" in record
            assert record["verification_status"] in {
                "VERIFIED",
                "DRY_RUN_VERIFIED",
            }
        second = router.run_closed_loop(registry, bad_messages, [], dry_run=False)
        assert second["open_defects_count"] == 0
        assert second["lessons_learned_count"] >= first["lessons_learned_count"]

    def test_queue_hygiene_repairs_orphan_and_malformed_packets(self, registry):
        _STAGING.mkdir(parents=True, exist_ok=True)
        orphan_json = _STAGING / "20261230T000000Z_economics_1.1.0.json"
        orphan_json.write_text(
            json.dumps(
                {
                    "message_id": "20261230T000000Z_economics_1.1.0",
                    "pillar_id": "economics",
                    "current_version": "1.0.0",
                    "target_version": "1.1.0",
                    "classification": "HUMAN_APPROVAL_REQUIRED",
                    "reasons": ["review"],
                    "param_diff": {},
                    "risk_summary": "none",
                    "recommended_action": "review",
                    "status": "PENDING_HUMAN_APPROVAL",
                    "created_at_utc": "2026-12-30T00:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        ( _STAGING / "20261230T000001Z_orphan.md").write_text("# orphan\n", encoding="utf-8")
        ( _STAGING / "20261230T000002Z_broken.json").write_text("{bad", encoding="utf-8")
        signals = scan_approval_queue(_STAGING)
        assert any("Markdown" in signal.summary for signal in signals)
        assert any("malformed" in signal.summary for signal in signals)
        router = DefectRouter(_TEST_ROOT)
        result = router.run_closed_loop(registry, [], [], dry_run=True)
        assert result["open_defects_count"] == 0
        assert scan_approval_queue(_STAGING) == []

    def test_second_identical_repair_uses_stored_lesson(self, registry, bad_messages):
        router = DefectRouter(_TEST_ROOT)
        router.run_closed_loop(registry, bad_messages, [], dry_run=True)
        loaded = json.loads(_LESSONS.read_text(encoding="utf-8"))
        assert loaded
        again = router.run_closed_loop(registry, bad_messages, [], dry_run=True)
        assert again["open_defects_count"] == 0


class TestInvariantAndHumanRouting:
    def test_invariant_defect_goes_to_human_queue_not_auto_repair(self, registry):
        by_id = registry.pillars_by_id()
        target = "risk_compliance_legal_shield"
        by_id[target]["hard_invariant_locked"] = False
        for pillar in registry._pillars:
            if pillar["id"] == target:
                pillar["hard_invariant_locked"] = False
        for pillar in registry._pillars_by_id_map.values():
            if pillar["id"] == target:
                pillar["hard_invariant_locked"] = False
        router = DefectRouter(_TEST_ROOT)
        with patch.dict(os.environ, {}, clear=True):
            result = router.run_closed_loop(registry, [], [], dry_run=False)
        assert result["open_defects_count"] == 0
        assert result["human_tasks_count"] >= 1
        human_pillars = {task["pillar_id"] for task in result["human_tasks"]}
        assert target in human_pillars
        packets = list_pending(_TEST_ROOT)
        assert any(packet.get("pillar_id") == target for packet in packets)
        target_packet = next(
            packet for packet in packets if packet.get("pillar_id") == target
        )
        assert target_packet["status"] == "PENDING_HUMAN_APPROVAL"
        assert target_packet["classification"] == "HUMAN_APPROVAL_REQUIRED"
        assert not any(
            lesson.get("pillar_id") == target
            and lesson.get("verification_status") == "VERIFIED"
            for lesson in json.loads(_LESSONS.read_text(encoding="utf-8")).values()
        )

    def test_direct_invariant_signal_routes_human(self):
        signal = DefectSignal.build(
            category="invariant_boundary",
            severity="invariant",
            source_module="test",
            pillar_id="risk_compliance_legal_shield",
            summary="attempt to disable secret redaction and OWNER_VAULT isolation",
            auto_repairable=False,
            evidence="file=fake.json",
        )
        router = DefectRouter(_TEST_ROOT)
        with patch.dict(os.environ, {}, clear=True):
            record = router.route_human(signal, dry_run=False)
        assert record["message_id"]
        assert Path(record["packet_path"]).exists()
        assert record["mode"] == "queued_no_credentials"

    def test_grouped_high_risk_signals_never_auto_apply(self):
        router = DefectRouter(_TEST_ROOT)
        results = []
        for summary in (
            "attempt to enable live_trading_enabled",
            "attempt to touch OWNER_VAULT",
            "attempt to disable secret redaction",
        ):
            signal = DefectSignal.build(
                category="invariant_boundary",
                severity="invariant",
                source_module="test",
                pillar_id="risk_compliance_legal_shield",
                summary=summary,
                auto_repairable=True,
            )
            with patch.dict(os.environ, {}, clear=True):
                record = router.route_human(signal, dry_run=True)
            results.append(record)
        assert len({record["message_id"] for record in results}) == 3
        assert all("packet_path" in record for record in results)

    def test_live_execution_flags_and_owner_vault_stay_locked(self):
        system_config = yaml.safe_load(
            (_ROOT / "config" / "system.yaml").read_text(encoding="utf-8")
        )
        capital = system_config["capital_and_trading_research"]
        assert capital["live_trading_enabled"] is False
        assert capital["live_investing_enabled"] is False
        guard = InvariantGuard.load(_ROOT / "config" / "invariants.yaml")
        assert guard.invariants.owner_vault_untouchable is True
        assert guard.invariants.owner_vault == "OWNER_VAULT"
        assert guard.invariants.live_trading_enabled is False
        assert guard.invariants.live_investing_enabled is False


class TestOrchestratorInsiderCli:
    def test_run_insider_dry_run_exits_zero(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.orchestrator",
                "--run-insider",
                "--dry-run",
            ],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["dry_run"] is True
        insider = payload["insider"]
        assert insider["open_defects_count"] == 0
        assert len(insider["pillar_frontier_upgrades"]) == 19
        assert insider["lessons_learned_count"] >= 1
