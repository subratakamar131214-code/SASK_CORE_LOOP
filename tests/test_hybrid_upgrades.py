# mypy: disallow-untyped-defs=False, disallow-incomplete-defs=False, disallow-untyped-calls=False, warn-return-any=False
"""Verification for the 19-pillar hybrid upgrade engine.

Covers:
* 19-pillar config/source reconciliation via scripts/check_pillar_ids.py
* configured hybrid_upgrade_policy in config/pillars.yaml
* AUTO_APPLY vs HUMAN_APPROVAL_REQUIRED vs REJECTED classification
* queued JSON + Markdown packets in pillars_upgrade_human_approved_messages/
* approval_queue list_pending / mark_sent / cleanup_processed
* gmail_notifier.py & approve.py dry-run / missing-env fallback + mocked SMTP TLS
* hard_invariant_locked, live_trading_enabled: false, live_investing_enabled: false,
  and OWNER_VAULT isolation
"""

from __future__ import annotations

import json
import os
import re
import smtplib
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from src.core.invariants import InvariantGuard
from src.orchestrator import build_parser
from src.pillars import approval_queue
from src.pillars.approve import (
    Classification,
    dispatch_approval_email,
    write_approval_packet,
)
from src.pillars.base import UpgradeSpec
from src.pillars.gmail_notifier import dispatch as gmail_dispatch
from src.pillars.hybrid_upgrader import (
    AUTO_APPLY,
    HUMAN_APPROVAL_REQUIRED,
    REJECTED,
    classify_upgrade,
    list_pending,
    process_upgrade,
)
from src.pillars.registry import PillarRegistry
from src.pillars.unlock_manager import regime_status

_ROOT = Path(__file__).resolve().parents[1]
_TEST_ROOT = Path(__file__).resolve().parent / "test_hybrid_upgrades_root"
STAGING = _TEST_ROOT / "pillars_upgrade_human_approved_messages"

REQUIRED_HUMAN_PILLARS = {
    "risk_compliance_legal_shield",
    "synergy_risk_compliance_legal_shield",
    "tax_jurisdiction_optimization",
    "capital_treasury_allocation",
    "arbitrage_market_inefficiency",
    "pricing_packaging_monetization",
}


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
def pillars_config():
    return yaml.safe_load((_ROOT / "config" / "pillars.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def system_config():
    return yaml.safe_load((_ROOT / "config" / "system.yaml").read_text(encoding="utf-8"))


def _auto_spec() -> UpgradeSpec:
    return UpgradeSpec(
        target_version="1.1.0",
        param_overrides={"weight": 0.126},
        reason="bounded weight tuning from non-sensitive telemetry",
        requires_verification=True,
    )


def _human_spec() -> UpgradeSpec:
    return UpgradeSpec(
        target_version="1.1.0",
        param_overrides={"weight": 0.126, "unlock_mode": "immediate"},
        reason="protected field change requiring human approval",
        requires_verification=True,
    )


def _rejected_spec() -> UpgradeSpec:
    return UpgradeSpec(
        target_version="",
        param_overrides={},
        reason="   ",
        requires_verification=True,
    )


# ---------------------------------------------------------------------------
# 1. 19-pillar reconciliation and configured policy
# ---------------------------------------------------------------------------


class TestPillarArchitecture:
    def test_check_pillar_ids_reports_19_and_zero_mismatches(self):
        proc = subprocess.run(
            [sys.executable, "scripts/check_pillar_ids.py"],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        out = proc.stdout
        assert "config unique: 19" in out
        assert "config total: 19" in out
        assert "source unique: 19" in out
        assert "source total: 19" in out
        assert "duplicates: {}" in out
        assert "missing from config: []" in out
        assert "missing from sources: []" in out

    def test_registry_has_19_pillars(self, registry):
        assert len(registry.pillars_by_id()) == 19
        assert len(registry.active_pillars) == 19

    def test_config_policy_has_required_human_approval_pillars(self, pillars_config):
        policy = pillars_config["hybrid_upgrade_policy"]
        assert policy["max_delta_pct"] == 0.15
        assert policy["staging_dir"] == "pillars_upgrade_human_approved_messages"
        assert set(policy["human_approval_required_pillars"]) >= REQUIRED_HUMAN_PILLARS
        assert set(policy["human_approval_required_fields"]) >= {
            "hard_invariant_locked",
            "live_trading_enabled",
            "live_investing_enabled",
            "owner_vault_usd",
            "capital_required_usd",
            "unlock_mode",
        }
        assert policy["email_delivery"]["enabled"] is False
        assert policy["email_delivery"]["smtp_host"] == "smtp.gmail.com"
        assert policy["email_delivery"]["smtp_port"] == 587
        assert policy["email_delivery"]["mode"] == "dry_run_queue"

    def test_orchestrator_exposes_pillar_and_approval_flags(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "--pillar-status",
                "--list-pending-approvals",
                "--dispatch-pending-approvals",
            ]
        )
        assert args.pillar_status is True
        assert args.list_pending_approvals is True
        assert args.dispatch_pending_approvals is True
        for flag in ("--scan-channels", "--max-outcome-plan", "--dry-run"):
            assert flag in parser.format_help()


# ---------------------------------------------------------------------------
# 2. AUTO_APPLY vs HUMAN_APPROVAL_REQUIRED vs REJECTED
# ---------------------------------------------------------------------------


class TestClassification:
    def test_auto_apply_for_bounded_tuning(self, registry):
        config = registry.pillars_by_id()["economics"]
        classification, reasons = classify_upgrade("economics", _auto_spec(), config)
        assert classification == AUTO_APPLY
        assert reasons == []

    @pytest.mark.parametrize("pillar_id", sorted(REQUIRED_HUMAN_PILLARS))
    def test_human_approval_for_all_protected_pillars(self, registry, pillar_id):
        config = registry.pillars_by_id()[pillar_id]
        classification, reasons = classify_upgrade(pillar_id, _human_spec(), config)
        assert classification == HUMAN_APPROVAL_REQUIRED
        assert reasons

    def test_human_approval_for_protected_field_override(self, registry):
        config = registry.pillars_by_id()["economics"]
        for field, value in (
            ("hard_invariant_locked", True),
            ("live_trading_enabled", False),
            ("live_investing_enabled", False),
            ("owner_vault_usd", 0.0),
            ("capital_required_usd", 0.0),
            ("unlock_mode", "immediate"),
        ):
            spec = UpgradeSpec(
                target_version="1.1.0",
                param_overrides={field: value},
                reason="try protected field change",
                requires_verification=True,
            )
            classification, reasons = classify_upgrade("economics", spec, config)
            assert classification == HUMAN_APPROVAL_REQUIRED, field
            assert any(field in reason for reason in reasons)

    def test_human_approval_for_major_version_bump(self, registry):
        config = registry.pillars_by_id()["economics"]
        spec = UpgradeSpec(
            target_version="2.0.0",
            param_overrides={},
            reason="breaking interface rewrite",
            requires_verification=True,
        )
        classification, reasons = classify_upgrade("economics", spec, config)
        assert classification == HUMAN_APPROVAL_REQUIRED
        assert any("major version" in reason for reason in reasons)

    def test_human_approval_when_delta_exceeds_max_delta_pct(self, registry):
        config = registry.pillars_by_id()["economics"]
        spec = UpgradeSpec(
            target_version="1.1.0",
            param_overrides={"weight": 0.20},
            reason="large weight jump",
            requires_verification=True,
        )
        classification, reasons = classify_upgrade("economics", spec, config)
        assert classification == HUMAN_APPROVAL_REQUIRED
        assert any("max_delta_pct" in reason for reason in reasons)

    def test_rejected_when_target_or_reason_missing(self, registry):
        config = registry.pillars_by_id()["marketing"]
        classification, reasons = classify_upgrade(
            "marketing", _rejected_spec(), config
        )
        assert classification == REJECTED
        assert reasons

    def test_rejected_when_disabling_secret_redaction(self, registry):
        config = registry.pillars_by_id()["risk_compliance_legal_shield"]
        spec = UpgradeSpec(
            target_version="1.1.0",
            param_overrides={"secret_redaction_required": False},
            reason="disable redaction",
            requires_verification=True,
        )
        classification, reasons = classify_upgrade(
            "risk_compliance_legal_shield", spec, config
        )
        assert classification == REJECTED
        assert any("secret_redaction_required" in reason for reason in reasons)

    def test_rejected_when_disabling_hard_invariant_lock(self, registry):
        config = registry.pillars_by_id()["economics"]
        spec = UpgradeSpec(
            target_version="1.1.0",
            param_overrides={"hard_invariant_locked": False},
            reason="unlock pillar",
            requires_verification=True,
        )
        classification, reasons = classify_upgrade("economics", spec, config)
        assert classification == REJECTED
        assert any("hard_invariant_locked" in reason for reason in reasons)

    @pytest.mark.parametrize(
        "field", ["live_trading_enabled", "live_investing_enabled"]
    )
    def test_rejected_when_enabling_live_trading_or_investing(
        self, registry, field
    ):
        config = registry.pillars_by_id()["capital_treasury_allocation"]
        spec = UpgradeSpec(
            target_version="1.1.0",
            param_overrides={field: True},
            reason="enable live execution",
            requires_verification=True,
        )
        classification, reasons = classify_upgrade(
            "capital_treasury_allocation", spec, config
        )
        assert classification == REJECTED
        assert any(field in reason for reason in reasons)


# ---------------------------------------------------------------------------
# 3. process_upgrade routing
# ---------------------------------------------------------------------------


class TestProcessUpgrade:
    def test_auto_apply_dry_run_does_not_mutate_or_queue(self, registry):
        result = process_upgrade(
            registry, "economics", _auto_spec(), dry_run=True, root=_TEST_ROOT
        )
        assert result["classification"] == AUTO_APPLY
        assert result["applied"] is False
        assert result["queued"] is False
        assert result["dispatch_mode"] == "dry_run_auto"
        assert not STAGING.exists() or list(STAGING.iterdir()) == []

    def test_auto_apply_applies_surgical_upgrade(self, registry):
        result = process_upgrade(
            registry, "economics", _auto_spec(), dry_run=False, root=_TEST_ROOT
        )
        assert result["classification"] == AUTO_APPLY
        assert result["applied"] is True
        assert result["queued"] is False
        assert result["dispatch_mode"] == "auto_apply"
        audit = result["audit"]
        assert isinstance(audit, dict)
        assert audit["pillar_id"] == "economics"

    def test_human_approval_queues_packet_in_dry_run(self, registry):
        result = process_upgrade(
            registry,
            "risk_compliance_legal_shield",
            _human_spec(),
            dry_run=True,
            root=_TEST_ROOT,
        )
        assert result["classification"] == HUMAN_APPROVAL_REQUIRED
        assert result["applied"] is False
        assert result["queued"] is True
        assert result["dispatch_mode"] == "dry_run"
        json_path = Path(str(result["packet_path"]))
        md_path = Path(str(result["markdown_path"]))
        assert json_path.exists()
        assert md_path.exists()

    def test_human_approval_does_not_modify_config(self, registry):
        config_path = _ROOT / "config" / "pillars.yaml"
        before = config_path.read_bytes()
        with patch.dict(os.environ, {}, clear=True):
            result = process_upgrade(
                registry,
                "capital_treasury_allocation",
                _human_spec(),
                dry_run=False,
                root=_TEST_ROOT,
            )
        assert result["classification"] == HUMAN_APPROVAL_REQUIRED
        assert result["applied"] is False
        assert result["queued"] is True
        assert result["dispatch_mode"] == "queued_no_credentials"
        assert config_path.read_bytes() == before

    def test_rejected_upgrade_does_not_queue_or_apply(self, registry):
        result = process_upgrade(
            registry,
            "economics",
            _rejected_spec(),
            dry_run=False,
            root=_TEST_ROOT,
        )
        assert result["classification"] == REJECTED
        assert result["applied"] is False
        assert result["queued"] is False
        assert result["dispatch_mode"] == "rejected"
        assert not STAGING.exists() or list(STAGING.iterdir()) == []


# ---------------------------------------------------------------------------
# 4. Approval queue packets: JSON + Markdown, zero secrets/PII
# ---------------------------------------------------------------------------


class TestApprovalPackets:
    def test_packet_pair_naming_and_fields(self, registry):
        result = process_upgrade(
            registry, "marketing", _human_spec(), dry_run=True, root=_TEST_ROOT
        )
        json_path = Path(str(result["packet_path"]))
        md_path = Path(str(result["markdown_path"]))
        name = json_path.name
        assert re.fullmatch(r"\d{8}T\d{6}Z_marketing_1\.1\.0\.json", name)
        assert md_path.name == name[:-5] + ".md"
        packet = json.loads(json_path.read_text(encoding="utf-8"))
        for key in (
            "message_id",
            "pillar_id",
            "current_version",
            "target_version",
            "classification",
            "reasons",
            "param_diff",
            "risk_summary",
            "recommended_action",
            "status",
            "created_at_utc",
        ):
            assert key in packet, key
        assert packet["pillar_id"] == "marketing"
        assert packet["current_version"] == "1.0.0"
        assert packet["target_version"] == "1.1.0"
        assert packet["classification"] == HUMAN_APPROVAL_REQUIRED
        assert packet["status"] == approval_queue.STATUS_PENDING
        md_text = md_path.read_text(encoding="utf-8")
        assert "# Pillar upgrade approval: marketing" in md_text
        assert "PENDING_HUMAN_APPROVAL" in md_text

    def test_packets_contain_no_secrets_or_pii(self, registry):
        result = process_upgrade(
            registry,
            "risk_compliance_legal_shield",
            _human_spec(),
            dry_run=True,
            root=_TEST_ROOT,
        )
        json_text = Path(str(result["packet_path"])).read_text(encoding="utf-8")
        md_text = Path(str(result["markdown_path"])).read_text(encoding="utf-8")
        combined = (json_text + md_text).lower()
        for forbidden in (
            "app_password",
            "ghp_",
            "github_pat_",
            "gsk_",
            "test-password",
            "owner_gmail_address",
            "gmail_smtp_app_password",
        ):
            assert forbidden not in combined, forbidden

    def test_list_pending_and_mark_sent_and_cleanup(self, registry):
        first = process_upgrade(
            registry, "marketing", _human_spec(), dry_run=True, root=_TEST_ROOT
        )
        second = process_upgrade(
            registry, "communication", _human_spec(), dry_run=True, root=_TEST_ROOT
        )
        pending = list_pending(_TEST_ROOT)
        assert {p["message_id"] for p in pending} == {
            first["message_id"],
            second["message_id"],
        }
        assert approval_queue.pending_count(_TEST_ROOT) == 2
        assert approval_queue.mark_sent(str(first["message_id"]), root=_TEST_ROOT) is True
        updated = {
            p["message_id"]: p for p in approval_queue.list_pending(_TEST_ROOT)
        }
        assert updated[first["message_id"]]["status"] == approval_queue.STATUS_SENT
        assert updated[second["message_id"]]["status"] == (
            approval_queue.STATUS_PENDING
        )
        removed = approval_queue.cleanup_processed(_TEST_ROOT)
        assert removed == 1
        remaining = approval_queue.list_pending(_TEST_ROOT)
        assert [p["message_id"] for p in remaining] == [second["message_id"]]

    def test_list_pending_returns_empty_when_dir_missing(self):
        missing = _TEST_ROOT / "does_not_exist"
        assert list_pending(missing) == []


# ---------------------------------------------------------------------------
# 5. gmail_notifier.py & approve.py dry-run / missing-env + mocked SMTP TLS
# ---------------------------------------------------------------------------


class TestGmailNotifierDryRun:
    def test_dry_run_returns_dry_run_mode_without_smtp(self):
        with patch("smtplib.SMTP") as smtp_mock:
            res = gmail_dispatch(
                to_address=None,
                subject="Pillar upgrade approval: test",
                body="body",
                dry_run=True,
                message_id="msg-1",
            )
            smtp_mock.assert_not_called()
        assert res["sent"] is False
        assert res["mode"] == "dry_run"
        assert res["message_id"] == "msg-1"

    def test_missing_env_returns_queued_no_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            res = gmail_dispatch(
                to_address="owner@example.com",
                subject="Approval",
                body="body",
                dry_run=False,
                message_id="msg-2",
            )
        assert res["sent"] is False
        assert res["mode"] == "queued_no_credentials"
        assert res["message_id"] == "msg-2"


class TestMockedSmtpTlsDispatch:
    @patch("smtplib.SMTP")
    def test_mock_tls_dispatch_marks_sent(self, smtp_mock, registry):
        queued = process_upgrade(
            registry, "marketing", _human_spec(), dry_run=True, root=_TEST_ROOT
        )
        message_id = str(queued["message_id"])
        mock_instance = MagicMock()
        mock_server = MagicMock()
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
            res = gmail_dispatch(
                to_address="approver@example.com",
                subject="Pillar upgrade approval: marketing",
                body="body",
                dry_run=False,
                message_id=message_id,
                root=_TEST_ROOT,
            )
        assert res["sent"] is True
        assert res["mode"] == "smtp_tls"
        mock_server.starttls.assert_called_once()
        mock_server.login.assert_called_once_with(
            "owner@example.com", "test-password"
        )
        assert "test-password" not in json.dumps(res)
        packets = {p["message_id"]: p for p in approval_queue.list_pending(_TEST_ROOT)}
        assert packets[message_id]["status"] == approval_queue.STATUS_SENT

    @patch("smtplib.SMTP")
    def test_mock_smtp_failure_returns_failed_mode(self, smtp_mock, registry):
        queued = process_upgrade(
            registry, "marketing", _human_spec(), dry_run=True, root=_TEST_ROOT
        )
        message_id = str(queued["message_id"])
        mock_instance = MagicMock()
        smtp_mock.return_value = mock_instance
        mock_instance.__enter__.side_effect = smtplib.SMTPException("bounced")
        env = {
            "OWNER_GMAIL_ADDRESS": "owner@example.com",
            "GMAIL_SMTP_APP_PASSWORD": "test-password",
        }
        with patch.dict(os.environ, env, clear=True):
            res = gmail_dispatch(
                to_address="approver@example.com",
                subject="Approval",
                body="body",
                dry_run=False,
                message_id=message_id,
                root=_TEST_ROOT,
            )
        assert res["sent"] is False
        assert res["mode"] == "smtp_failed"
        packets = {p["message_id"]: p for p in approval_queue.list_pending(_TEST_ROOT)}
        assert packets[message_id]["status"] == approval_queue.STATUS_PENDING


class TestApproveDispatchFallback:
    def test_dry_run_queue_when_to_or_from_missing(self):
        spec = _human_spec()
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            spec,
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

    def test_missing_smtp_password_returns_queued(self):
        spec = _human_spec()
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            spec,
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

    @patch("smtplib.SMTP")
    def test_approve_mock_tls_dispatch_succeeds(self, smtp_mock):
        spec = _human_spec()
        json_path = write_approval_packet(
            "risk_compliance_legal_shield",
            spec,
            Classification.HUMAN_APPROVAL_REQUIRED,
            STAGING,
        )
        mock_instance = MagicMock()
        mock_server = MagicMock()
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


# ---------------------------------------------------------------------------
# 6. hard_invariant_locked, live flags, OWNER_VAULT isolation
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
            assert "live_trading_enabled" not in overrides
            assert "live_investing_enabled" not in overrides

    def test_pillars_with_hard_invariant_locked_are_true(self, registry):
        locked_ids = [
            p["id"] for p in registry._pillars if p.get("hard_invariant_locked") is True
        ]
        assert len(locked_ids) >= 3
        assert "risk_compliance_legal_shield" in locked_ids
        assert "capital_treasury_allocation" in locked_ids

    def test_immediate_pillars_without_invariant_protection_exist(self, registry):
        unlocked = [
            p["id"] for p in registry._pillars if p.get("hard_invariant_locked") is False
        ]
        assert unlocked

    def test_invariant_guard_has_owner_vault_untouchable_rule(self, guard):
        assert guard.invariants.owner_vault_untouchable is True

    def test_invariant_guard_owner_vault_is_named(self, guard):
        assert guard.invariants.owner_vault == "OWNER_VAULT"

    def test_invariant_guard_live_trading_and_investing_are_false(self, guard):
        assert guard.invariants.live_trading_enabled is False
        assert guard.invariants.live_investing_enabled is False

    def test_invariant_guard_capital_research_only_enabled(self, guard):
        assert guard.invariants.capital_research_only is True

    def test_invariant_guard_redacts_before_write(self, guard):
        assert guard.invariants.redact_before_write is True

    def test_invariant_guard_rejects_paid_resources(self, guard):
        with pytest.raises(Exception) as exc_info:
            guard.assert_paid_resources_disabled(True)
        assert "paid" in str(exc_info.value).lower()
