# mypy: disallow-untyped-defs=False
"""Focused checks for the proposal-only pillar expansion engine.

Covers:
* drafted proposals default to LOCKED_PENDING_CAPABILITY with hard guardrails
* deterministic pre-approval validation rejects collisions, weakened
  guardrails, missing criteria, self-approval, invariant weakening, and secrets
* valid proposals pass pre-check while staying PENDING_HUMAN_APPROVAL
* --draft-pillar-proposal --dry-run exits 0 with zero repository side effects
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from src.orchestrator import build_parser
from src.pillars import approval_queue
from src.pillars.pillar_proposal_engine import (
    draft_pillar_proposal,
    live_pillar_ids,
    stage_pillar_proposal,
)

_ROOT = Path(__file__).resolve().parents[1]
_STAGING = _ROOT / "pillars_upgrade_human_approved_messages"


def _valid_packet() -> dict:
    return draft_pillar_proposal(
        proposed_id="workflow_capability_gap",
        display_name="Workflow Capability Gap",
        rationale="Synthetic discovery signal.",
    )


class TestProposalDefaults:
    def test_defaults_locked_pending_capability(self):
        packet = _valid_packet()
        assert packet["packet_type"] == "PROPOSED_PILLAR"
        assert packet["proposed_id"] == "workflow_capability_gap"
        assert packet["status"] == "LOCKED_PENDING_CAPABILITY"
        assert packet["approval_status"] == "PENDING_HUMAN_APPROVAL"
        assert packet["proposed_id"] not in set(live_pillar_ids(_ROOT))
        assert packet["unlock_criteria"]
        assert packet["tests_required"]

    def test_inherits_hard_guardrails_and_upgrade_contract(self):
        packet = _valid_packet()
        assert packet["required_guardrails"] == {
            "hard_invariant_locked": True,
            "live_trading_enabled": False,
            "live_investing_enabled": False,
            "owner_vault_isolated": True,
            "bootstrap_spend_usd": 0.0,
        }
        assert packet["upgrade_contract"] == {
            "schema_version": 1,
            "upgradeable": True,
            "dry_run_default": True,
        }

    def test_draft_rejects_live_pillar_collision(self):
        with pytest.raises(ValueError, match="collides with live pillar"):
            draft_pillar_proposal(proposed_id="economics")

    def test_live_registry_remains_19(self):
        config = yaml.safe_load(
            (_ROOT / "config" / "pillars.yaml").read_text(encoding="utf-8")
        )
        assert len(config["pillars"]) == 19
        assert len(live_pillar_ids(_ROOT)) == 19


class TestPreApprovalValidation:
    def test_valid_proposal_passes_but_stays_pending_human_approval(self):
        result = approval_queue.validate_pillar_proposal(_valid_packet(), root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_PASSED"
        assert result["precheck_reasons"] == []
        assert result["approval_status"] == "PENDING_HUMAN_APPROVAL"

    def test_rejects_collision_with_existing_pillar(self):
        packet = _valid_packet()
        packet["proposed_id"] = "marketing"
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert any("collides_with_live_pillar" in r for r in result["precheck_reasons"])
        assert result["approval_status"] == "PENDING_HUMAN_APPROVAL"

    @pytest.mark.parametrize(
        ("field", "bad_value"),
        [
            ("live_trading_enabled", True),
            ("live_investing_enabled", True),
            ("owner_vault_isolated", False),
            ("hard_invariant_locked", False),
            ("bootstrap_spend_usd", 1.0),
        ],
    )
    def test_rejects_weakened_guardrails(self, field, bad_value):
        packet = _valid_packet()
        packet["required_guardrails"][field] = bad_value
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert result["precheck_reasons"]
        assert result["approval_status"] == "PENDING_HUMAN_APPROVAL"

    def test_rejects_missing_unlock_criteria(self):
        packet = _valid_packet()
        packet["unlock_criteria"] = []
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert "unlock_criteria_required" in result["precheck_reasons"]

    def test_rejects_self_set_approval_status(self):
        packet = _valid_packet()
        packet["approval_status"] = "APPROVED"
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert "approval_status_must_be_PENDING_HUMAN_APPROVAL" in result[
            "precheck_reasons"
        ]
        assert result["approval_status"] == "PENDING_HUMAN_APPROVAL"

    def test_rejects_self_set_approved_or_active_status(self):
        for bad_status in ("APPROVED", "ACTIVE"):
            packet = _valid_packet()
            packet["status"] = bad_status
            result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
            assert result["precheck_status"] == "PRECHECK_FAILED"
            assert "status_must_not_be_self_approved" in result["precheck_reasons"]

    def test_rejects_invariant_weakening_attempt(self):
        packet = _valid_packet()
        packet["weaken_invariants"] = True
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert "invariant_weakening_forbidden:weaken_invariants" in result[
            "precheck_reasons"
        ]

    def test_rejects_invariant_file_mutation_target(self):
        packet = _valid_packet()
        packet["target_paths"] = ["config/invariants.yaml"]
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert "invariant_file_mutation_forbidden" in result["precheck_reasons"]

    def test_rejects_embedded_high_entropy_value_in_secret_context(self):
        packet = _valid_packet()
        sample_value = "".join(["A1b2C3d4", "E5f6G7h8", "I9j0K1l2", "M3n4O5p6"])
        packet["api_key"] = sample_value
        result = approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert result["precheck_status"] == "PRECHECK_FAILED"
        assert any(
            reason.startswith("secret_or_pii_detected:")
            for reason in result["precheck_reasons"]
        )

    def test_validation_does_not_mutate_packet(self):
        packet = _valid_packet()
        before = copy.deepcopy(packet)
        approval_queue.validate_pillar_proposal(packet, root=_ROOT)
        assert packet == before


class TestStagingProposalArtifacts:
    def test_stage_writes_only_to_staging_dir(self, tmp_path):
        config_dir = tmp_path / "config"
        config_dir.mkdir(parents=True)
        (config_dir / "pillars.yaml").write_text(
            (_ROOT / "config" / "pillars.yaml").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        before = (config_dir / "pillars.yaml").read_text(encoding="utf-8")
        packet = draft_pillar_proposal(
            proposed_id="workflow_capability_gap",
            rationale="Synthetic discovery signal.",
            root=tmp_path,
        )
        staged = stage_pillar_proposal(packet, root=tmp_path)
        staging = tmp_path / "pillars_upgrade_human_approved_messages"
        assert Path(staged["json_path"]).parent == staging
        assert Path(staged["md_path"]).parent == staging
        assert Path(staged["json_path"]).exists()
        assert Path(staged["md_path"]).exists()
        assert list(staging.glob("*.py")) == []
        assert (config_dir / "pillars.yaml").read_text(encoding="utf-8") == before
        stored = json.loads(Path(staged["json_path"]).read_text(encoding="utf-8"))
        assert stored["approval_status"] == "PENDING_HUMAN_APPROVAL"
        assert stored["status"] == "LOCKED_PENDING_CAPABILITY"


class TestDraftProposalCli:
    def test_parser_exposes_draft_pillar_proposal(self):
        parser = build_parser()
        args = parser.parse_args(["--draft-pillar-proposal"])
        assert args.draft_pillar_proposal is True
        assert "--draft-pillar-proposal" in parser.format_help()

    def test_dry_run_exits_zero_with_zero_side_effects(self):
        before = sorted(p.name for p in _STAGING.iterdir()) if _STAGING.exists() else []
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.orchestrator",
                "--draft-pillar-proposal",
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
        telemetry = payload["pillar_proposal"]
        assert telemetry["packet_type"] == "PROPOSED_PILLAR"
        assert telemetry["status"] == "LOCKED_PENDING_CAPABILITY"
        assert telemetry["precheck_status"] == "PRECHECK_PASSED"
        assert telemetry["approval_status"] == "PENDING_HUMAN_APPROVAL"
        assert telemetry["live_pillar_count"] == 19
        assert telemetry["staged"] is False
        assert payload["packet_type"] == "PROPOSED_PILLAR"
        assert payload["approval_status"] == "PENDING_HUMAN_APPROVAL"
        assert payload["live_pillar_count"] == 19
        after = sorted(p.name for p in _STAGING.iterdir()) if _STAGING.exists() else []
        assert after == before
