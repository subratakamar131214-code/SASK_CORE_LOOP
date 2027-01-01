# mypy: disallow-untyped-defs=False
"""Focused checks for hardened Gmail SMTP delivery and smoke-test CLI.

Covers:
* 16-character Gmail App Password space/hyphen normalization
* smtp.gmail.com:587 with ehlo() -> starttls() -> ehlo() -> login() -> send_message()
* dry-run and missing-env fallbacks with zero crashes and zero secret leaks
* sanitized SMTP error output (never echoes address or password)
* --send-smtp-smoke-test --dry-run exits 0 with sanitized JSON
* explicit invariant flags and measurable telemetry outputs
"""

from __future__ import annotations

import json
import os
import smtplib
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from src.core.invariants import InvariantGuard
from src.orchestrator import build_parser
from src.pillars import approval_queue
from src.pillars.gmail_notifier import dispatch as gmail_dispatch
from src.pillars.gmail_notifier import (
    normalize_app_password,
    normalize_owner_address,
)

_ROOT = Path(__file__).resolve().parents[1]
_TEST_ROOT = Path(__file__).resolve().parent / "test_gmail_smtp_root"
STAGING = _TEST_ROOT / "pillars_upgrade_human_approved_messages"


def _reset_staging() -> None:
    if STAGING.exists():
        for child in STAGING.iterdir():
            child.unlink()
        STAGING.rmdir()


def _mock_smtp():
    smtp_mock = MagicMock()
    mock_instance = MagicMock()
    mock_server = MagicMock()
    smtp_mock.return_value = mock_instance
    mock_instance.__enter__.return_value = mock_server
    mock_server.starttls.return_value = (None, None)
    mock_server.login.return_value = None
    mock_server.send_message.return_value = None
    return smtp_mock, mock_server


class TestCredentialNormalization:
    def test_app_password_spaces_stripped(self):
        assert normalize_app_password("abcd efgh ijkl mnop") == (
            "abcdefghijklmnop"
        )

    def test_app_password_hyphens_and_spaces_stripped(self):
        assert normalize_app_password(" abcd-efgh ijkl-mnop ") == (
            "abcdefghijklmnop"
        )

    def test_app_password_none_and_empty(self):
        assert normalize_app_password(None) == ""
        assert normalize_app_password("") == ""

    def test_owner_address_whitespace_stripped(self):
        assert normalize_owner_address("  owner@example.com \n") == (
            "owner@example.com"
        )
        assert normalize_owner_address(None) == ""


class TestSmtpTlsFlow:
    @patch("smtplib.SMTP")
    def test_gmail_tls_flow_uses_normalized_credentials(self, smtp_mock):
        mock_instance = MagicMock()
        mock_server = MagicMock()
        smtp_mock.return_value = mock_instance
        mock_instance.__enter__.return_value = mock_server
        mock_server.starttls.return_value = (None, None)
        mock_server.login.return_value = None
        mock_server.send_message.return_value = None
        env = {
            "OWNER_GMAIL_ADDRESS": " owner@example.com ",
            "GMAIL_SMTP_APP_PASSWORD": "abcd efgh ijkl mnop",
        }
        with patch.dict(os.environ, env, clear=True):
            res = gmail_dispatch(
                to_address=None,
                subject="[SASK_CORE_LOOP] Gmail SMTP Connectivity Check",
                body="synthetic check",
                dry_run=False,
            )
        assert res["sent"] is True
        assert res["mode"] == "smtp_tls"
        smtp_mock.assert_called_once_with("smtp.gmail.com", 587, timeout=30)
        assert mock_server.ehlo.call_count == 2
        mock_server.starttls.assert_called_once()
        mock_server.login.assert_called_once_with(
            "owner@example.com", "abcdefghijklmnop"
        )
        mock_server.send_message.assert_called_once()
        assert "abcdefghijklmnop" not in json.dumps(res)
        assert " owner@example.com " not in json.dumps(res)


class TestFallbacksAndSanitizedErrors:
    def test_dry_run_with_credentials_does_not_call_smtp(self):
        env = {
            "OWNER_GMAIL_ADDRESS": "owner@example.com",
            "GMAIL_SMTP_APP_PASSWORD": "abcd efgh ijkl mnop",
        }
        with patch.dict(os.environ, env, clear=True), patch(
            "smtplib.SMTP"
        ) as smtp_mock:
            res = gmail_dispatch(
                to_address=None,
                subject="check",
                body="body",
                dry_run=True,
            )
            smtp_mock.assert_not_called()
        assert res["sent"] is False
        assert res["mode"] == "dry_run"
        assert "abcd" not in json.dumps(res)

    def test_missing_env_returns_queued_no_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            res = gmail_dispatch(
                to_address=None,
                subject="check",
                body="body",
                dry_run=False,
            )
        assert res["sent"] is False
        assert res["mode"] == "queued_no_credentials"

    @patch("smtplib.SMTP")
    def test_smtp_error_is_sanitized_and_packet_stays_pending(self, smtp_mock):
        _reset_staging()
        try:
            info = approval_queue.write_packet(
                pillar_id="marketing",
                current_version="1.0.0",
                target_version="1.1.0",
                classification="HUMAN_APPROVAL_REQUIRED",
                reasons=["test"],
                param_diff={},
                risk_summary="test",
                recommended_action="test",
                root=_TEST_ROOT,
            )
            message_id = str(info["message_id"])
            sample_pw = "testpassword1234"
            mock_instance = MagicMock()
            smtp_mock.return_value = mock_instance
            leaky = (
                f"auth failed for owner@example.com using {sample_pw} on TLS"
            )
            mock_instance.__enter__.side_effect = smtplib.SMTPException(leaky)
            env = {
                "OWNER_GMAIL_ADDRESS": "owner@example.com",
                "GMAIL_SMTP_APP_PASSWORD": sample_pw,
            }
            with patch.dict(os.environ, env, clear=True):
                res = gmail_dispatch(
                    to_address=None,
                    subject="check",
                    body="body",
                    dry_run=False,
                    message_id=message_id,
                    root=_TEST_ROOT,
                )
            assert res["sent"] is False
            assert res["mode"] == "smtp_error"
            assert isinstance(res["error"], str) and res["error"]
            serialized = json.dumps(res)
            assert "owner@example.com" not in serialized
            assert sample_pw not in serialized
            packets = {
                p["message_id"]: p
                for p in approval_queue.list_pending(_TEST_ROOT)
            }
            assert packets[message_id]["status"] == (
                approval_queue.STATUS_PENDING
            )
        finally:
            _reset_staging()


class TestSmokeTestCli:
    def test_parser_exposes_send_smtp_smoke_test(self):
        parser = build_parser()
        args = parser.parse_args(["--send-smtp-smoke-test"])
        assert args.send_smtp_smoke_test is True
        assert "--send-smtp-smoke-test" in parser.format_help()

    def test_smoke_test_dry_run_exits_zero_and_leaks_nothing(self):
        env = dict(os.environ)
        env["OWNER_GMAIL_ADDRESS"] = "owner@example.com"
        env["GMAIL_SMTP_APP_PASSWORD"] = "abcd efgh ijkl mnop"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.orchestrator",
                "--send-smtp-smoke-test",
                "--dry-run",
            ],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["dry_run"] is True
        smoke = payload["smtp_smoke_test"]
        assert smoke["sent"] is False
        assert smoke["mode"] == "dry_run"
        assert smoke["subject"] == (
            "[SASK_CORE_LOOP] Gmail SMTP Connectivity Check"
        )
        combined = proc.stdout + proc.stderr
        assert "owner@example.com" not in combined
        assert "abcd" not in combined


class TestTelemetryAndInvariants:
    def test_config_email_delivery_stays_disabled_by_default(self):
        config = yaml.safe_load(
            (_ROOT / "config" / "pillars.yaml").read_text(encoding="utf-8")
        )
        email_delivery = config["hybrid_upgrade_policy"]["email_delivery"]
        assert email_delivery["enabled"] is False
        assert email_delivery["smtp_host"] == "smtp.gmail.com"
        assert email_delivery["smtp_port"] == 587

    def test_system_invariants_stay_false_and_owner_vault_isolated(self):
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
