"""Verification for the hybrid upgrade engine: classification, packet staging,
gmail_notifier dry-run / missing-env fallback, and SMTP TLS dispatch, plus
invariant and OWNER_VAULT isolation gates.

Covers:
* AUTO_APPLY vs HUMAN_APPROVAL_REQUIRED vs REJECTED
* Queued JSON + Markdown packets inside pillars_upgrade_human_approved_messages/
* gmail_notifier.py & approve.py dry-run / missing-env fallback + mocked SMTP TLS dispatch
* hard_invariant_locked, live_trading_enabled: false, live_investing_enabled: false,
  and OWNER_VAULT isolation
"""

from __future__ import annotations

import json
import os
import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from src.core.invariants import InvariantGuard
from src.pillars.approve import (
    ApprovalPolicy,
    Classification,
    classify,
    dispatch_approval_email,
    write_approval_packet,
)
from src.pillars.base import UpgradeSpec
from src.pillars.gmail_notifier import dispatch as gmail_dispatch
from src.pillars.hybrid_upgrader import list_pending, process_upgrade
from src.pillars.registry import PillarRegistry
from src.pillars.unlock_manager import regime_status

_ROOT = Path(__file__).resolve().parents[1]
_TEST_ROOT = Path(__file__).resolve().parent / "test_hybrid_upgrades_root"
STAGING = _TEST_ROOT / "pillars_upgrade_human_approved_messages"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _clean_staging():
    if STAGING.exists():
        for child in STAGING.iterdir():
            child.unlink()
        STAGING.rmdir()
    yield
    if STAGING.exists():
        for child in STAGING.iterdir():
            child.unlink()
        STAGING.rmdir()


@pytest.fixture
def registry():
    return PillarRegistry.load()


@pytest.fixture
def guard():
    return InvariantGuard.load(_ROOT / "config" / "invariants.yaml")


@pytest.fixture
def system_config():
    return yaml.safe_load((_ROOT / "config" / "system.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def policy():
    return ApprovalPolicy(
        human_approval_required_pillars=["risk_compliance_legal_shield"],
    )


@pytest.fixture
def auto_spec():
    return UpgradeSpec(
        target_version="2.0.0",
        param_overrides={"score_weight": 0.85},
        reason="tune scoring threshold",
        requires_verification=True,
    )


@pytest.fixture
def human_spec():
    return UpgradeSpec(
        target_version="2.0.0",
        param_overrides={"hard_invariant_locked": True},
        reason="relax invariant guard",
        requires_verification=True,
    )


@pytest.fixture
def rejected_spec():
    return UpgradeSpec(
        target_version="",
        param_overrides={},
        reason="   ",
        requires_verification=True,
    )


# ---------------------------------------------------------------------------
# 1. AUTO_APPLY vs HUMAN_APPROVAL_REQUIRED vs REJECTED
# ---------------------------------------------------------------------------


class TestClassification:
    def test_auto_apply_for_normal_upgrade(self, auto_spec, policy):
        cls = classify(auto_spec, "arbitrage_market_inefficiency", policy)
        assert cls == Classification.AUTO_APPLY

    def test_human_approval_for_listed_pillar(self, auto_spec, policy):
        cls = classify(auto_spec, "risk_compliance_legal_shield", policy)
        assert cls == Classification.HUMAN_APPROVAL_REQUIRED

    def test_human_approval_for_protected_field_override(self, human_spec, policy):
        cls = classify(human_spec, "capital_treasury_allocation", policy)
        assert cls == Classification.HUMAN_APPROVAL_REQUIRED

    def test_rejected_when_target_or_reason_missing(self, rejected_spec, policy):
        cls = classify(rejected_spec, "marketing", policy)
        assert cls == Classification.REJECTED

    def test_rejected_when_reason_only_whitespace(self, auto_spec, policy):
        bad = UpgradeSpec(
            target_version="2.0.0",
            param_overrides={},
            reason="   ",
            requires_verification=True,
        )
        cls = classify(bad, "marketing", policy)
        assert cls == Classification.REJECTED


# ---------------------------------------------------------------------------
# 2. Queued JSON + Markdown packets inside staging dir
# ---------------------------------------------------------------------------


class TestApprovalPackets:
    def test_json_and_md_written_for_auto(self, auto_spec, policy):
        json_path = write_approval_packet(
            "arbitrage_market_inefficiency", auto_spec, Classification.AUTO_APPLY, STAGING
        )
        md_path = STAGING / "arbitrage_market_inefficiency.2.0.0.upgrade.md"
        assert json_path.exists()
        assert md_path.exists()
        packet = json.loads(json_path.read_text(encoding="utf-8"))
        assert packet["pillar_id"] == "arbitrage_market_inefficiency"
        assert packet["classification"] == Classification.AUTO_APPLY
        assert packet["target_version"] == "2.0.0"
        assert "score_weight" in packet["param_overrides"]
        md_text = md_path.read_text(encoding="utf-8")
        assert "# Upgrade packet: arbitrage_market_inefficiency" in md_text
        assert "classification: AUTO_APPLY" in md_text
        assert "score_weight: 0.85" in md_text

    def test_json_and_md_written_for_human_approval(self, human_spec, policy):
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            human_spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        packet = json.loads(json_path.read_text(encoding="utf-8"))
        assert packet["classification"] == Classification.HUMAN_APPROVAL_REQUIRED
        assert "hard_invariant_locked" in packet["param_overrides"]

    def test_list_pending_reads_queued_packets(self, auto_spec, policy):
        write_approval_packet(
            "arbitrage_market_inefficiency", auto_spec, Classification.AUTO_APPLY, STAGING
        )
        write_approval_packet(
            "capital_treasury_allocation",
            auto_spec,
            Classification.AUTO_APPLY,
            STAGING,
        )
        pending = list_pending(_TEST_ROOT)
        ids = {p["pillar_id"] for p in pending}
        assert ids == {
            "arbitrage_market_inefficiency",
            "capital_treasury_allocation",
        }

    def test_list_pending_returns_empty_when_dir_missing(self):
        missing = _TEST_ROOT / "does_not_exist"
        assert list_pending(missing) == []


# ---------------------------------------------------------------------------
# 3. process_upgrade wires classification + staging + optional dispatch
# ---------------------------------------------------------------------------


class TestHybridUpgrader:
    def test_process_auto_write_only(self, auto_spec, policy):
        result = process_upgrade(_TEST_ROOT, auto_spec, "economics", policy)
        assert result["classification"] == Classification.AUTO_APPLY
        assert result["dispatched"] is False
        assert result["dispatch_mode"] == "none"
        assert Path(result["packet_path"]).exists()

    def test_process_human_writes_and_dispatches_when_requested(
        self, human_spec, policy
    ):
        result = process_upgrade(
            _TEST_ROOT,
            human_spec,
            "risk_compliance_legal_shield",
            policy,
            dispatch=True,
        )
        assert result["classification"] == Classification.HUMAN_APPROVAL_REQUIRED
        assert result["dispatched"] is False  # dry_run default in process_upgrade
        assert result["dispatch_mode"] == "dry_run_queue"


# ---------------------------------------------------------------------------
# 4. gmail_notifier.py & approve.py dry-run / missing-env fallback
# ---------------------------------------------------------------------------


class TestGmailNotifierDryRun:
    def test_dry_run_returns_queued_result_without_smtp(self):
        res = gmail_dispatch(
            to_address="owner@example.com",
            subject="Pillar upgrade approval: test",
            body="body",
            dry_run=True,
        )
        assert res["delivered"] is False
        assert res["mode"] == "dry_run"
        assert res["subject"] == "Pillar upgrade approval: test"

    def test_missing_env_returns_queued_no_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            res = gmail_dispatch(
                to_address="owner@example.com",
                subject="Approval",
                body="body",
                dry_run=False,
            )
            assert res["delivered"] is False
            assert res["mode"] == "queued_no_credentials"


class TestApproveDispatchFallback:
    def test_dry_run_queue_when_to_or_from_missing(self, human_spec, policy):
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            human_spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        res = dispatch_approval_email(
            pillar_id="risk_compliance_legal_shield",
            classification=Classification.HUMAN_APPROVAL_REQUIRED,
            staging_path=json_path,
            to_address=None,
            from_address=None,
            dry_run=False,
        )
        assert res["delivered"] is False
        assert res["mode"] == "dry_run_queue"

    def test_missing_smtp_password_returns_queued(self, human_spec, policy):
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            human_spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        with patch.dict(os.environ, {}, clear=True):
            res = dispatch_approval_email(
                pillar_id="risk_compliance_legal_shield",
                classification=Classification.HUMAN_APPROVAL_REQUIRED,
                staging_path=json_path,
                to_address="owner@example.com",
                from_address="owner@example.com",
                dry_run=False,
            )
            assert res["delivered"] is False
            assert res["mode"] == "queued_no_credentials"


class TestMockedSmtpTlsDispatch:
    @patch("smtplib.SMTP")
    def test_mock_tls_dispatch_succeeds(self, smtp_mock, human_spec, policy):
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            human_spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        mock_server = MagicMock()
        mock_instance = MagicMock()
        smtp_mock.return_value = mock_instance
        mock_instance.__enter__.return_value = mock_server
        mock_server.starttls.return_value = (None, None)
        mock_server.login.return_value = None
        mock_server.send_message.return_value = None
        env = {
            "OWNER_GMAIL_ADDRESS": "owner@example.com",
            "GMAIL_SMTP_APP_PASSWORD": "test-password",
        }
        with patch.dict(os.environ, env, clear=True):
            res = dispatch_approval_email(
                pillar_id="risk_compliance_legal_shield",
                classification=Classification.HUMAN_APPROVAL_REQUIRED,
                staging_path=json_path,
                to_address="approver@example.com",
                from_address="owner@example.com",
                dry_run=False,
            )
            assert res["delivered"] is True
            assert res["mode"] == "smtp_tls"
            mock_server.starttls.assert_called_once()
            mock_server.login.assert_called_once()

    @patch("smtplib.SMTP")
    def test_mock_smtp_failure_returns_failed_mode(self, smtp_mock, human_spec, policy):
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            human_spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        mock_instance = MagicMock()
        smtp_mock.return_value = mock_instance
        mock_instance.__enter__.side_effect = smtplib.SMTPException("bounced")
        env = {
            "OWNER_GMAIL_ADDRESS": "owner@example.com",
            "GMAIL_SMTP_APP_PASSWORD": "test-password",
        }
        with patch.dict(os.environ, env, clear=True):
            res = dispatch_approval_email(
                pillar_id="risk_compliance_legal_shield",
                classification=Classification.HUMAN_APPROVAL_REQUIRED,
                staging_path=json_path,
                to_address="approver@example.com",
                from_address="owner@example.com",
                dry_run=False,
            )
            assert res["delivered"] is False
            assert res["mode"] == "smtp_failed"


# ---------------------------------------------------------------------------
# 5. hard_invariant_locked, live flags, OWNER_VAULT isolation
# ---------------------------------------------------------------------------


class TestInvariantAndVaultIsolation:
    def test_hard_invariant_locked_reads_from_config(self, registry, guard):
        status = regime_status(registry, 2000.0, guard)
        assert status["hard_invariants_unchanged"] is True

    def test_live_trading_and_investing_flags_are_false_in_system_config(
        self, system_config
    ):
        capital = system_config.get("capital_and_trading_research", {})
        msg = "live_trading_enabled must be false in system.yaml"
        assert capital.get("live_trading_enabled") is False, msg
        msg2 = "live_investing_enabled must be false in system.yaml"
        assert capital.get("live_investing_enabled") is False, msg2

    def test_no_pillar_overrides_live_trading_flag(self, registry):
        for pillar in registry._pillars:
            overrides = pillar.get("param_overrides", {})
            if not isinstance(overrides, dict):
                continue
            assert "live_trading_enabled" not in overrides, (
                f"{pillar['id']}: must not override live_trading_enabled"
            )
            assert "live_investing_enabled" not in overrides, (
                f"{pillar['id']}: must not override live_investing_enabled"
            )

    def test_pillars_with_hard_invariant_locked_are_true(self, registry):
        locked_ids = [
            p["id"]
            for p in registry._pillars
            if p.get("hard_invariant_locked") is True
        ]
        msg = (
            f"Expected >=3 pillars with hard_invariant_locked=True, "
            f"got {locked_ids}"
        )
        assert len(locked_ids) >= 3, msg
        assert "risk_compliance_legal_shield" in locked_ids
        assert "capital_treasury_allocation" in locked_ids

    def test_immediate_pillars_without_invariant_protection_exist(self, registry):
        unlocked = [p["id"] for p in registry._pillars if p.get("hard_invariant_locked") is False]
        assert len(unlocked) > 0, "Expected some pillars without invariant lock (immediate mode)"

    def test_invariant_guard_has_owner_vault_untouchable_rule(self, guard):
        assert guard.invariants.owner_vault_untouchable is True

    def test_invariant_guard_owner_vault_is_named(self, guard):
        assert guard.invariants.owner_vault == "OWNER_VAULT"

    def test_invariant_guard_live_trading_and_investing_are_false(self, guard):
        assert guard.invariants.live_trading_enabled is False
        assert guard.invariants.live_investing_enabled is False

    def test_invariant_guard_capital_research_only_enabled(self, guard):
        assert guard.invariants.capital_research_only is True

    def test_invariant_guard_rejects_paid_resources(self, guard):
        with pytest.raises(Exception) as exc_info:
            guard.assert_paid_resources_disabled(True)
        assert "paid" in str(exc_info.value).lower()
