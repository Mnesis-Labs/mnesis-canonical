"""Tests for C14, C15, and C16 contracts (CLD-CAN-1 & CLD-CAN-2)."""

from __future__ import annotations

import copy
import hashlib
import importlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import tomllib

import mnesis_canonical as mc
from mnesis_canonical import contracts as mc_contracts
from mnesis_canonical import contracts_check
from mnesis_canonical.contracts import (
    C14_MESSAGE_TYPES,
    C14_SCHEMA_FILENAME,
    C15_CONTROLLED_STATIONS,
    C15_SCHEMA_FILENAME,
    C16_SCHEMA_FILENAME,
    R1_RSI_BUNDLE_REQUIRED_KEYS,
    compute_canonical_payload_sha256,
    load_c14_schema,
    load_c15_schema,
    load_c16_schema,
    load_contract_schema,
    sign_mnesis_webhook_payload,
    validate_edge_tunnel_envelope,
    validate_partner_task_webhook,
    validate_skill_plan,
    verify_mnesis_signature_header,
)

ROOT = Path(__file__).resolve().parent.parent
ROOT_CONTRACTS = ROOT / "contracts"
PKG_CONTRACTS = ROOT / "mnesis_canonical" / "contracts"
SAMPLE_SHA256 = "a" * 64
SAMPLE_SIG = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVowMTIzNDU2Nzg5QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo="


def _walk_schema_descriptions(node: object, where: str) -> None:
    if not isinstance(node, dict):
        return
    for name, sub in node.get("properties", {}).items():
        assert isinstance(sub, dict)
        assert sub.get("description"), f"{where}.{name} has no description"
        _walk_schema_descriptions(sub, f"{where}.{name}")
    for def_name, def_node in node.get("$defs", {}).items():
        _walk_schema_descriptions(def_node, f"{where}.$defs.{def_name}")
    items = node.get("items")
    if isinstance(items, dict):
        _walk_schema_descriptions(items, f"{where}[]")


def _make_c14_envelope(msg_type: str, payload: dict) -> dict:
    return {
        "schema_version": "c14/1.0",
        "tenant_id": "tenant-inesa",
        "site_id": "site-shanghai-lab-01",
        "seq": 42,
        "ts_ns": 1735632000000000000,
        "type": msg_type,
        "msg_id": "msg-001",
        "correlation_id": "corr-001",
        "trace_id": "trace-001",
        "payload": payload,
    }


def _make_valid_c15_plan(*, mode: str = "hardware") -> dict:
    is_hw = mode == "hardware"
    plan = {
        "schema": "skill_plan_v1",
        "plan_id": "plan-r1a7d-20261231-001",
        "tenant_id": "tenant-inesa",
        "site_id": "site-shanghai-lab-01",
        "embodiment_id": "unitree_r1_a7_d",
        "mode": mode,
        "goal": "Pick beaker from A2 and place onto C2 lift after interlock check",
        "created_at_ns": 1735632000000000000,
        "expires_at_ns": 1735632300000000000,
        "crn_receipt_sha256": SAMPLE_SHA256 if is_hw else None,
        "requires_human_approval": is_hw,
        "human_approved": is_hw,
        "authorizes_motion": is_hw,
        "steps": [
            {
                "step_id": "step-1",
                "skill_id": "equipment_interlock",
                "node_type": "equipment_interlock",
                "safety_class": "rt_guarded",
                "compute_tier": "orin_rt",
                "target_station": "c2",
                "params": {"modbus_host": "172.10.30.114", "reg": 4, "expected": 1},
            },
            {
                "step_id": "step-2",
                "skill_id": "pick-and-place",
                "node_type": "manip_grasp",
                "safety_class": "human_gated" if is_hw else "sim_gated",
                "compute_tier": "orin_rt",
                "target_station": "c2",
                "interlock_required": True,
                "mutex_zone": "zone_c2_titrator",
                "target_pose": {
                    "t": [0.42, -0.15, 0.88],
                    "q": [0.0, 0.0, 0.0, 1.0],
                },
                "params": {"object": "beaker_250ml"},
            },
        ],
        "safety_bounds": {
            "cmd_timeout_ms": 150,
            "hold_on_end": True,
            "min_clearance_m": 0.05,
            "right_wrist_pitch_min_rad": -0.20,
            "a2_column_min_mm": 626.0,
            "c2_slide_min_mm": 740.5,
            "tag51_clearance_min_mm": 90.0,
        },
        "crn_gate": {
            "receipt_id": "rcpt_2900e589425e4020",
            "episodes": 200,
            "safe_pass": 1.0,
            "vetoes": 0,
            "gate_passed": True,
        },
        "flow_validation": {
            "validate_flow_ok": True,
            "interlock_checked": True,
            "max_loop_iterations": 5,
            "mutex_zones": ["zone_c2_titrator"],
        },
        "waypoints_robot_frame": [[0.35, -0.10, 0.95], [0.42, -0.15, 0.88]],
        "risk_level": "medium",
        "source_backend": "cloud_skill_hub",
    }
    plan["signature"] = {
        "alg": "Ed25519",
        "key_id": "hub-key-2026-12",
        "signed_at": "2026-12-31T09:00:00Z",
        "signed_at_ns": 1735632000000000000,
        "canonical_payload_sha256": compute_canonical_payload_sha256(plan),
        "sig": SAMPLE_SIG,
    }
    return plan


def _make_valid_rsi_bundle() -> dict:
    return {
        "schema": "r1_rsi_case_bundle_v1",
        "case_id": "rsi_64449bb8_20261222_191500",
        "run_id": "64449bb8-0000-4000-8000-000000000000",
        "created_cst": "2026-12-22 19:15:00",
        "run_snapshot": {
            "schema": "r1_run_log_record_v1",
            "seq_no": 34,
            "run_id": "64449bb8-0000-4000-8000-000000000000",
            "short_id": "64449bb8",
            "task": "r1_a2_c2_1",
            "state": "failed",
            "overall_ok": False,
            "started_cst": "2026-12-22 18:04:57",
            "metrics": {
                "c2_dock_lateral_mm": -4.1,
                "c2_rod_offset_mm": 4.6,
            },
            "reliability": {
                "failed_stage": "c2_place",
                "error_code": "R1_COAXIAL_CHECK_FAILED",
                "error_summary": "c2_place_rod_coaxial_acceptance_failed",
            },
        },
        "human_feedback": {
            "verdict": "fail",
            "human_reward": -0.6,
            "scores": {
                "coaxial_score": 0.35,
                "touchdown_smoothness": 0.75,
                "liquid_stability": 0.9,
                "docking_accuracy": 0.85,
            },
            "blamed_stage": "c2_place",
            "symptom_tags": ["c2_not_coaxial", "retreat_snag"],
            "operator_notes": "Touchdown centered, retreat grazed beaker rim.",
            "video_timestamp_s": 54.2,
        },
        "media_attachments": [
            {
                "filename": "field_64449bb8.mp4",
                "mime_type": "video/mp4",
                "size_bytes": 4823190,
                "sha256": "0123456789abcdef" * 4,
                "uri": "/r1/feedback/media/64449bb8-0000-4000-8000-000000000000/field_64449bb8.mp4",
            }
        ],
        "repair_routing": {
            "tier": "L3_SIM_RL_REWARD",
            "rationale": "C2 retreat snag requires increased release clearance.",
            "target_files": [
                "tools/simulation/beaker_skill_rl_envs.py",
                "tools/manipulation/beaker_arm_executor.py",
            ],
            "requires_human_approval": False,
            "suggested_fm_id": "FM6_C2_MIDAIR_DROP_OR_RETREAT_SNAG",
        },
        "sim_counterfactual_seed": {
            "env_module": "tools.simulation.beaker_skill_rl_envs",
            "skill": "c2_place",
            "failure_mode_hint": "FM6_C2_MIDAIR_DROP_OR_RETREAT_SNAG",
            "dock_lat_mm": -4.1,
            "c2_rod_offset_mm": 4.6,
            "wrist_clipped_or_mismatch": False,
            "crn_episodes": 200,
            "gate": {
                "safe_pass_min": 1.0,
                "vetoes_max": 0,
            },
        },
        "agent_repair_prompt": "Reproduce run_id=64449bb8 in isolated worktree and run 200-ep CRN.",
        "status": "pending_triage",
    }


# --- Schema metadata, packaging, lock & top-level exports ----------------------


@pytest.mark.parametrize(
    ("alias", "filename"),
    [
        ("c14", C14_SCHEMA_FILENAME),
        ("c15", C15_SCHEMA_FILENAME),
        ("c16", C16_SCHEMA_FILENAME),
    ],
)
def test_schemas_draft_2020_12_documented_and_byte_identical(alias: str, filename: str):
    root_path = ROOT_CONTRACTS / filename
    pkg_path = PKG_CONTRACTS / filename
    assert root_path.is_file()
    assert pkg_path.is_file()
    assert root_path.read_bytes() == pkg_path.read_bytes()

    schema = load_contract_schema(alias)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == f"https://github.com/Mnesis-Labs/mnesis-canonical/blob/main/contracts/{filename}"
    assert schema.get("description")
    _walk_schema_descriptions(schema, f"<{alias}>")

    digest = hashlib.sha256(root_path.read_bytes()).hexdigest()
    lock = contracts_check._load_lock()
    assert lock is not None
    assert lock["files"].get(filename) == digest
    assert lock["files"].get(f"mnesis_canonical/contracts/{filename}") == digest


def test_contracts_lock_and_package_data():
    assert contracts_check.cmd_verify() == 0
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["dependencies"] == []
    patterns = config["tool"]["setuptools"]["package-data"]["mnesis_canonical"]
    for filename in (C14_SCHEMA_FILENAME, C15_SCHEMA_FILENAME, C16_SCHEMA_FILENAME):
        assert any(Path(f"contracts/{filename}").match(pat) for pat in patterns)


def test_top_level_exports():
    expected = (
        "C14_MESSAGE_TYPES",
        "C14_REQUIRED_ENVELOPE_KEYS",
        "C15_SCHEMA_VERSION",
        "C15_MODES",
        "C15_CONTROLLED_STATIONS",
        "C16_WEBHOOK_EVENTS",
        "C16_TASK_STATUSES",
        "R1_RSI_BUNDLE_REQUIRED_KEYS",
        "load_contract_schema",
        "load_c14_schema",
        "load_c15_schema",
        "load_c16_schema",
        "validate_edge_tunnel_envelope",
        "validate_edge_tunnel_envelope_jsonschema",
        "validate_skill_plan",
        "validate_skill_plan_jsonschema",
        "validate_partner_task_webhook",
        "validate_partner_task_webhook_jsonschema",
        "compute_canonical_payload_sha256",
        "sign_mnesis_webhook_payload",
        "verify_mnesis_signature_header",
    )
    for name in expected:
        assert hasattr(mc, name), f"{name} missing from mnesis_canonical"
        assert name in mc.__all__, f"{name} missing from __all__"


def test_unknown_contract_schema_raises():
    assert load_c14_schema()["$id"].endswith(C14_SCHEMA_FILENAME)
    assert load_c15_schema()["$id"].endswith(C15_SCHEMA_FILENAME)
    assert load_c16_schema()["$id"].endswith(C16_SCHEMA_FILENAME)
    with pytest.raises(ValueError, match="Unknown contract schema"):
        load_contract_schema("c99")


@pytest.mark.parametrize("layout", ["installed", "zip"])
def test_package_resources_load_without_repo_root_contracts(
    tmp_path: Path, monkeypatch, layout: str
):
    pkg_dir = ROOT / "mnesis_canonical"
    target = tmp_path / "pkg_root"
    shutil.copytree(
        pkg_dir, target / "mnesis_canonical", ignore=shutil.ignore_patterns("__pycache__")
    )
    assert not (target / "contracts").exists()

    import_path: Path = target
    if layout == "zip":
        import_path = tmp_path / "pkg_bundle.zip"
        with zipfile.ZipFile(import_path, "w") as bundle:
            for p in sorted(target.rglob("*")):
                if p.is_file():
                    bundle.write(p, p.relative_to(target).as_posix())

    saved = {n: m for n, m in sys.modules.items() if n.startswith("mnesis_canonical")}
    for name in saved:
        del sys.modules[name]
    monkeypatch.syspath_prepend(str(import_path))
    importlib.invalidate_caches()
    try:
        mod = importlib.import_module("mnesis_canonical.contracts")
        assert mod.__file__ is not None
        assert str(tmp_path) in mod.__file__
        assert mod.load_c14_schema()["$id"].endswith(C14_SCHEMA_FILENAME)
        assert mod.load_c15_schema()["$id"].endswith(C15_SCHEMA_FILENAME)
        assert mod.load_c16_schema()["$id"].endswith(C16_SCHEMA_FILENAME)
    finally:
        for name in list(sys.modules):
            if name.startswith("mnesis_canonical"):
                del sys.modules[name]
        sys.modules.update(saved)
        importlib.invalidate_caches()


# --- C14 Edge Tunnel Envelope -------------------------------------------------


def test_c14_all_seven_message_types_validate():
    samples = {
        "hello": {
            "agent_id": "edge-sh-01",
            "edge_role": "primary",
            "software_version": "0.6.1",
            "orin_connected": True,
            "libddsc_version": "0.10.2",
            "rtc_offset_s": 0.002,
            "embodiment_ids": ["unitree_r1_a7_d"],
            "capabilities": ["wss_tunnel", "wal_offline_queue", "estop_l0"],
            "uptime_s": 120.5,
            "protocol_version": "c14/1.0",
            "cert_fingerprint_sha256": SAMPLE_SHA256,
        },
        "manifest_sync": {
            "manifest_version": 3,
            "manifest_sha256": SAMPLE_SHA256,
            "edge_role": "primary",
            "generated_at_ns": 1735632000000000000,
            "devices": [
                {
                    "device_id": "r1d_orin",
                    "kind": "robot",
                    "protocol": "http",
                    "local_authority": "127.0.0.1:18150",
                    "allowed_methods": ["GET", "POST"],
                    "allowed_paths": ["/healthz", "/api/r1a7d/"],
                    "hardware_gated": True,
                    "online": True,
                    "port": 18150,
                },
                {
                    "device_id": "lift_114",
                    "kind": "modbus_lift",
                    "protocol": "modbus_tcp",
                    "local_authority": "172.10.30.114:50",
                    "hardware_gated": True,
                    "online": True,
                },
            ],
        },
        "rpc_req": {
            "request_id": "req-001",
            "device_id": "r1d_orin",
            "method": "POST",
            "path": "/api/r1a7d/execute",
            "query": {"dry_run": "false"},
            "headers": {"X-R1A7D-Confirm": "confirmed"},
            "body": {"plan_id": "plan-001"},
            "timeout_ms": 5000,
            "hardware_gate": {
                "confirmed": True,
                "allow_hardware": True,
                "confirm_header": "confirmed",
            },
        },
        "rpc_resp": {
            "request_id": "req-001",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": {"accepted": True},
            "error": None,
            "error_code": None,
            "latency_ms": 14.2,
        },
        "telemetry_batch": {
            "batch_id": "batch-001",
            "offline_buffered": True,
            "dropped_count": 0,
            "wal_first_seq": 100,
            "wal_last_seq": 101,
            "records": [
                {
                    "record_kind": "run_log",
                    "recorded_at_ns": 1735632000000000000,
                    "device_id": "r1d_orin",
                    "data": {"state": "running"},
                }
            ],
        },
        "estop_broadcast": {
            "estop_id": "estop-001",
            "priority": "L0",
            "reason": "operator_emergency_stop",
            "actor": "operator@inesa",
            "actor_role": "operator",
            "scope": "device",
            "device_id": "r1d_orin",
            "latch": True,
            "hold_on_end": True,
            "modbus_114_stop": True,
            "source_channel": "cloud_relay",
            "issued_at_ns": 1735632000000000000,
        },
        "canary_rollback": {
            "rollback_id": "rb-001",
            "phase": "ack",
            "reason": "g7_watchdog_stall",
            "trigger_source": "g7_canary_rollback",
            "from_version": "0.6.2-rc1",
            "to_version": "0.6.1",
            "from_sha": "abcdef1",
            "to_sha": "d239d35",
            "sla_limit_s": 30.0,
            "elapsed_s": 12.4,
            "within_sla_30s": True,
            "ack_token": "ack-edge-sh-01",
            "blackbox_slice_id": "bb-20s-001",
        },
    }
    assert set(samples.keys()) == set(C14_MESSAGE_TYPES)
    for msg_type, payload in samples.items():
        env = _make_c14_envelope(msg_type, payload)
        assert validate_edge_tunnel_envelope(env) == [], msg_type


@pytest.mark.parametrize("missing_key", ["tenant_id", "site_id", "seq", "ts_ns", "type", "payload"])
def test_c14_missing_mandatory_envelope_key_rejected(missing_key: str):
    env = _make_c14_envelope(
        "hello",
        {
            "agent_id": "edge-1",
            "edge_role": "standalone",
            "software_version": "0.6.1",
            "orin_connected": False,
        },
    )
    del env[missing_key]
    errors = validate_edge_tunnel_envelope(env)
    assert errors and any(missing_key in e for e in errors), errors


@pytest.mark.parametrize("field", ["seq", "ts_ns"])
def test_c14_bool_disguised_as_int_rejected(field: str):
    env = _make_c14_envelope(
        "hello",
        {
            "agent_id": "edge-1",
            "edge_role": "standalone",
            "software_version": "0.6.1",
            "orin_connected": False,
        },
    )
    env[field] = True
    errors = validate_edge_tunnel_envelope(env)
    assert any(field in e for e in errors), errors


@pytest.mark.parametrize(
    "bad_authority",
    [
        "https://169.254.169.254/latest/meta-data",
        "169.254.169.254:80",
        "8.8.8.8:8080",
        "evil.example.com:443",
        "metadata.google.internal:80",
        "http://127.0.0.1:8080",
        "127.0.0.1:99999",
        "0.0.0.0:8080",
        "[::ffff:169.254.169.254]:80",
        "[::ffff:0.0.0.0]:80",
        "[::ffff:8.8.8.8]:80",
        "2852039166:80",
        "0xa9fea9fe:80",
        "134744072:80",
        "2130706433:80",
        "0x7f000001:80",
        "0:80",
        "017700000001:80",
        "metadata:80",
        ".lan:80",
        "127.0.0.1:²",
        "127.0.0.1:¹",
        "127.0.0.1:٢",
        "127.0.0.1:0",
        "127.0.0.1:" + ("9" * 5000),
    ],
)
def test_c14_manifest_sync_zero_ssrf_rejects_non_local_authority(bad_authority: str):
    env = _make_c14_envelope(
        "manifest_sync",
        {
            "manifest_version": 1,
            "manifest_sha256": SAMPLE_SHA256,
            "devices": [
                {
                    "device_id": "bad_dev",
                    "kind": "camera",
                    "protocol": "http",
                    "local_authority": bad_authority,
                }
            ],
        },
    )
    errors = validate_edge_tunnel_envelope(env)
    assert any("local_authority" in e for e in errors), errors


@pytest.mark.parametrize(
    "good_authority",
    [
        "127.0.0.1:18150",
        "172.10.20.54:8775",
        "172.10.30.114:50",
        "192.168.1.50:8775",
        "10.0.0.15:18142",
        "[::1]:8000",
        "[::ffff:127.0.0.1]:8000",
        "[fd00::1]:8000",
        "localhost:8000",
        "orin.local:8775",
        "a.lan:80",
    ],
)
def test_c14_manifest_sync_accepts_site_local_authorities(good_authority: str):
    env = _make_c14_envelope(
        "manifest_sync",
        {
            "manifest_version": 1,
            "manifest_sha256": SAMPLE_SHA256,
            "devices": [
                {
                    "device_id": "ok_dev",
                    "kind": "gateway",
                    "protocol": "http",
                    "local_authority": good_authority,
                }
            ],
        },
    )
    assert validate_edge_tunnel_envelope(env) == []


@pytest.mark.parametrize(
    "bad_path",
    [
        "http://10.0.0.5/admin",
        "/r1/../etc/passwd",
        "no_slash",
        "/a b",
        "//evil.com/steal",
        "/\\evil.com",
        "/r1/..\\etc\\passwd",
        "/r1/%2e%2e/etc/passwd",
        "/r1/%2e%2e%2fsecret",
        "/r1/..%2fsecret",
        "/r1/%2e./secret",
        "/r1/.%2e/secret",
        "/r1/%2E%2E/secret",
        "/r1/%252e%252e/secret",
        "/r1/..?foo=1",
        "/r1/%2e%2e?foo=1",
        "/r1/%2e%2e#frag",
        "/r1/..;jsessionid=1/secret",
        "/r1/foo;../secret",
        "/r1/%25252e%25252e/secret",
        "/r1/./status",
        "/r1/.?foo=1",
        "/r1/%25" + ("25" * 9) + "2e%25" + ("25" * 9) + "2e/secret",
        "/r1/status%0a",
        "/r1/status%0d",
        "/r1/%2e%2e%00/secret",
        "/r1/status%00",
        "/r1/status%1f",
        "/r1/status%7f",
        "/r1/status%250a",
    ],
)
def test_c14_rpc_req_rejects_ssrf_or_traversal_path(bad_path: str):
    env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": bad_path,
        },
    )
    errors = validate_edge_tunnel_envelope(env)
    assert any("payload.path" in e for e in errors), errors


@pytest.mark.parametrize(
    "good_path",
    [
        "/r1/status",
        "/r1/..hidden",
        "/r1/a..b/status",
        "/r1/.well-known/healthz",
        "/r1/status?msg=100%25",
    ],
)
def test_c14_rpc_req_accepts_safe_paths(good_path: str):
    env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": good_path,
        },
    )
    assert validate_edge_tunnel_envelope(env) == []


@pytest.mark.parametrize(
    "delimiter_traversal_path",
    [
        "/r1/..?foo=1",
        "/r1/%2e%2e?foo=1",
        "/r1/%2e%2e#frag",
        "/r1/..;jsessionid=1/secret",
    ],
)
def test_c14_rpc_req_json_schema_rejects_delimiter_traversals(delimiter_traversal_path: str):
    env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": delimiter_traversal_path,
        },
    )
    schema = mc_contracts._load_schema_cached(C14_SCHEMA_FILENAME)
    assert mc_contracts._jsonschema_errors(env, C14_SCHEMA_FILENAME, "test")
    assert mc_contracts._pure_stdlib_schema_errors(env, schema)


@pytest.mark.parametrize(
    "traversal_path",
    [
        "/../admin",
        "/%2e%2e/admin",
        "/..",
        "/..?",
        "/..#x",
        "/..;x",
        "/%2e%2e",
        "/%2e./admin",
        "/.%2e/admin",
        "/./admin",
        "/api/./admin",
        "/%2e/admin",
        "/api/%2e/admin",
        "/api;../admin",
        "/;../admin",
        "/api/v1/a;../b",
        "/api/../../admin",
        "/api/../admin",
        "/api/v1/..%2fadmin",
        "/api/v1/..%5cadmin",
        "/.",
        "/%2e",
        "/api%3b../admin",
        "/api%3B../admin",
        "/%3b./admin",
    ],
)
def test_c14_rpc_req_rejects_root_and_delim_traversals_all_validators(
    traversal_path: str,
    monkeypatch: pytest.MonkeyPatch,
):
    from jsonschema import Draft202012Validator

    env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": traversal_path,
        },
    )
    schema = load_c14_schema()

    raw_errors = list(Draft202012Validator(schema).iter_errors(env))
    assert any(list(e.path) == ["payload", "path"] for e in raw_errors), raw_errors

    public_js_errors = validate_edge_tunnel_envelope(env)
    assert any("payload.path" in e for e in public_js_errors), public_js_errors

    assert mc_contracts._pure_stdlib_schema_errors(env, schema)
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    public_stdlib_errors = validate_edge_tunnel_envelope(env)
    assert any("payload.path" in e for e in public_stdlib_errors), public_stdlib_errors


@pytest.mark.parametrize(
    "safe_path",
    [
        "/api/v1/status",
        "/api/v1/devices/a..b",
        "/r1/..hidden",
        "/r1/.well-known/healthz",
        "/",
        "/api/v1/status?msg=100%25",
        "/a/b.c",
        "/a/.hidden",
        "/api/v1/status?a=b",
        "/api/v1/status;v=1",
    ],
)
def test_c14_rpc_req_accepts_safe_paths_all_validators(
    safe_path: str,
    monkeypatch: pytest.MonkeyPatch,
):
    from jsonschema import Draft202012Validator

    env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": safe_path,
        },
    )
    schema = load_c14_schema()

    assert list(Draft202012Validator(schema).iter_errors(env)) == []
    assert validate_edge_tunnel_envelope(env) == []

    monkeypatch.setitem(sys.modules, "jsonschema", None)
    assert validate_edge_tunnel_envelope(env) == []


def test_c14_telemetry_batch_rejects_inverted_wal_sequence():
    env = _make_c14_envelope(
        "telemetry_batch",
        {
            "batch_id": "batch-bad-wal",
            "offline_buffered": True,
            "wal_first_seq": 105,
            "wal_last_seq": 100,
            "records": [
                {
                    "record_kind": "heartbeat",
                    "recorded_at_ns": 1735632000000000000,
                    "data": {"ok": True},
                }
            ],
        },
    )
    errors = validate_edge_tunnel_envelope(env)
    assert any("wal_last_seq" in e for e in errors), errors


def test_c14_estop_and_canary_rollback_invariants():
    estop_bad = _make_c14_envelope(
        "estop_broadcast",
        {
            "estop_id": "e1",
            "priority": "L0",
            "reason": "test",
            "actor": "op",
            "scope": "device",
            "latch": False,
            "hold_on_end": True,
            "issued_at_ns": 1,
        },
    )
    errors = validate_edge_tunnel_envelope(estop_bad)
    assert any("latch" in e for e in errors)
    assert any("device_id" in e for e in errors)

    rb_bad = _make_c14_envelope(
        "canary_rollback",
        {
            "rollback_id": "rb-1",
            "phase": "ack",
            "reason": "timeout",
            "trigger_source": "g7_canary_rollback",
            "from_version": "0.6.2",
            "to_version": "0.6.1",
            "sla_limit_s": 45.0,
        },
    )
    rb_errors = validate_edge_tunnel_envelope(rb_bad)
    assert any("sla_limit_s" in e for e in rb_errors)
    assert any("ack_token" in e for e in rb_errors)


def test_c14_non_finite_and_control_char_rejected():
    env = _make_c14_envelope(
        "hello",
        {
            "agent_id": "edge-1\n",
            "edge_role": "primary",
            "software_version": "0.6.1",
            "orin_connected": True,
            "rtc_offset_s": float("nan"),
        },
    )
    errors = validate_edge_tunnel_envelope(env)
    assert any("agent_id" in e for e in errors)
    assert any("rtc_offset_s" in e for e in errors)


# --- C15 Skill Plan v1 --------------------------------------------------------


@pytest.mark.parametrize("mode", ["dry_run", "sim", "hardware"])
def test_c15_valid_plans_and_canonical_hash(mode: str):
    plan = _make_valid_c15_plan(mode=mode)
    assert validate_skill_plan(plan, verify_canonical_hash=True) == []


def test_c15_tampered_payload_fails_canonical_hash_verification():
    plan = _make_valid_c15_plan(mode="sim")
    plan["goal"] = "Tampered unauthorized motion"
    errors = validate_skill_plan(plan, verify_canonical_hash=True)
    assert any("canonical_payload_sha256" in e for e in errors), errors


def test_c15_hardware_mode_gates_enforced():
    plan = _make_valid_c15_plan(mode="hardware")
    plan["crn_receipt_sha256"] = None
    plan["requires_human_approval"] = False
    plan.pop("crn_gate", None)
    errors = validate_skill_plan(plan)
    assert any("crn_receipt_sha256" in e for e in errors), errors
    assert any("requires_human_approval" in e for e in errors), errors
    assert any("crn_gate" in e for e in errors), errors


def test_c15_unapproved_plan_cannot_authorize_motion():
    plan = _make_valid_c15_plan(mode="hardware")
    plan["human_approved"] = False
    plan["authorizes_motion"] = True
    errors = validate_skill_plan(plan)
    assert any("authorizes_motion" in e for e in errors), errors


def test_c15_human_gated_step_requires_human_approval():
    plan = _make_valid_c15_plan(mode="sim")
    plan["steps"][1]["safety_class"] = "human_gated"
    plan["requires_human_approval"] = False
    errors = validate_skill_plan(plan)
    assert any("requires_human_approval" in e for e in errors), errors


@pytest.mark.parametrize("station", C15_CONTROLLED_STATIONS)
def test_c15_controlled_station_requires_preceding_interlock(station: str):
    plan = _make_valid_c15_plan(mode="sim")
    plan["steps"] = [
        {
            "step_id": "step-grasp",
            "skill_id": "pick-and-place",
            "node_type": "manip_grasp",
            "safety_class": "sim_gated",
            "target_station": station,
            "params": {},
        }
    ]
    errors = validate_skill_plan(plan)
    assert any("equipment_interlock" in e for e in errors), errors


def test_c15_interlock_is_per_station_and_respects_plan_target_station():
    # Interlocking lc_msms must NOT unlock c2
    cross_station = _make_valid_c15_plan(mode="sim")
    cross_station["steps"] = [
        {
            "step_id": "step-1",
            "skill_id": "equipment_interlock",
            "node_type": "equipment_interlock",
            "safety_class": "rt_guarded",
            "target_station": "lc_msms",
            "params": {},
        },
        {
            "step_id": "step-2",
            "skill_id": "pick-and-place",
            "node_type": "manip_grasp",
            "safety_class": "sim_gated",
            "target_station": "c2",
            "params": {},
        },
    ]
    errors = validate_skill_plan(cross_station)
    assert any("equipment_interlock" in e for e in errors), errors

    # Plan-level target_station="c2" with step omitting target_station requires c2 interlock
    plan_level = _make_valid_c15_plan(mode="sim")
    plan_level["target_station"] = "c2"
    plan_level["steps"] = [
        {
            "step_id": "step-grasp",
            "skill_id": "pick-and-place",
            "node_type": "manip_grasp",
            "safety_class": "sim_gated",
            "params": {},
        }
    ]
    plan_errors = validate_skill_plan(plan_level)
    assert any("equipment_interlock" in e for e in plan_errors), plan_errors

    # Preceding c2 interlock unlocks step inheriting plan-level target_station="c2"
    plan_level["steps"].insert(
        0,
        {
            "step_id": "step-interlock",
            "skill_id": "equipment_interlock",
            "node_type": "equipment_interlock",
            "safety_class": "rt_guarded",
            "target_station": "c2",
            "params": {},
        },
    )
    assert validate_skill_plan(plan_level) == []


def test_c15_interlock_required_outside_controlled_stations_and_whitespace_station():
    # Explicit interlock_required=True on non-controlled station "a2" must require interlock
    a2_plan = _make_valid_c15_plan(mode="sim")
    a2_plan["steps"] = [
        {
            "step_id": "s1",
            "skill_id": "custom_actuate",
            "safety_class": "rt_guarded",
            "target_station": "a2",
            "interlock_required": True,
            "params": {},
        }
    ]
    a2_errors = validate_skill_plan(a2_plan)
    assert any("equipment_interlock" in e for e in a2_errors), a2_errors

    # Preceding equipment_interlock for "a2" satisfies interlock_required=True on "a2"
    a2_plan["steps"].insert(
        0,
        {
            "step_id": "s0",
            "skill_id": "equipment_interlock",
            "node_type": "equipment_interlock",
            "safety_class": "rt_guarded",
            "target_station": "a2",
            "params": {},
        },
    )
    assert validate_skill_plan(a2_plan) == []

    # Whitespace-padded controlled station " c2 " must not bypass interlock or pass clean
    ws_step_plan = _make_valid_c15_plan(mode="sim")
    ws_step_plan["steps"] = [
        {
            "step_id": "s1",
            "skill_id": "pick-and-place",
            "node_type": "manip_grasp",
            "safety_class": "sim_gated",
            "target_station": " c2 ",
            "params": {},
        }
    ]
    ws_step_errors = validate_skill_plan(ws_step_plan)
    assert any("whitespace" in e for e in ws_step_errors), ws_step_errors
    assert any("equipment_interlock" in e for e in ws_step_errors), ws_step_errors

    ws_plan_level = _make_valid_c15_plan(mode="sim")
    ws_plan_level["target_station"] = " c2 "
    ws_plan_level["steps"] = [
        {
            "step_id": "s1",
            "skill_id": "pick-and-place",
            "node_type": "manip_grasp",
            "safety_class": "sim_gated",
            "params": {},
        }
    ]
    ws_plan_errors = validate_skill_plan(ws_plan_level)
    assert any("target_station" in e and "whitespace" in e for e in ws_plan_errors), ws_plan_errors
    assert any("equipment_interlock" in e for e in ws_plan_errors), ws_plan_errors


def test_c15_dry_run_forbids_authorizes_motion():
    plan = _make_valid_c15_plan(mode="dry_run")
    plan["authorizes_motion"] = True
    errors = validate_skill_plan(plan)
    assert any("authorizes_motion" in e for e in errors), errors


@pytest.mark.parametrize(
    "bad_loop_step",
    [
        {
            "step_id": "loop-omitted",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {},
        },
        {
            "step_id": "loop-bool-params",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {"max_iterations": True},
        },
        {
            "step_id": "loop-float-over",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {"max_iterations": 25.0},
        },
        {
            "step_id": "loop-float-in-range",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {"max_iterations": 5.0},
        },
        {
            "step_id": "loop-zero",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {"max_iterations": 0},
        },
        {
            "step_id": "loop-bool-step",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "max_iterations": True,
            "params": {},
        },
    ],
)
def test_c15_loop_step_requires_bounded_non_bool_int_max_iterations(bad_loop_step: dict):
    plan = _make_valid_c15_plan(mode="sim")
    plan["steps"].append(bad_loop_step)
    errors = validate_skill_plan(plan)
    assert any("max_iterations" in e for e in errors), errors


def test_c15_crn_gate_loop_and_safety_bounds_violations():
    plan = _make_valid_c15_plan(mode="hardware")
    plan["crn_gate"] = {
        "receipt_id": "rcpt_bad",
        "episodes": 50,
        "safe_pass": 0.95,
        "vetoes": 2,
        "gate_passed": False,
    }
    plan["safety_bounds"]["cmd_timeout_ms"] = 200
    plan["safety_bounds"]["hold_on_end"] = False
    plan["safety_bounds"]["right_wrist_pitch_min_rad"] = -0.35
    plan["steps"].append(
        {
            "step_id": "step-loop",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "max_iterations": 25,
            "params": {"max_iterations": 25},
        }
    )
    plan["expires_at_ns"] = plan["created_at_ns"]
    plan["signature"]["signed_at"] = "2026-02-30T09:00:00Z"

    errors = validate_skill_plan(plan)
    for expected in (
        "crn_gate.episodes",
        "crn_gate.safe_pass",
        "crn_gate.vetoes",
        "crn_gate.gate_passed",
        "authorizes_motion",
        "safety_bounds.cmd_timeout_ms",
        "safety_bounds.hold_on_end",
        "safety_bounds.right_wrist_pitch_min_rad",
        "max_iterations",
        "expires_at_ns",
        "signature.signed_at",
    ):
        assert any(expected in e for e in errors), f"missing {expected} in {errors}"


# --- C16 Partner Task & Webhook v1 --------------------------------------------


def test_c16_partner_task_submits_and_webhooks_validate():
    submit_inesa = {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "task": "r1_a2_c2_1",
        "confirmed": True,
        "callback_url": "http://172.10.30.100:9000/r1_callback",
        "auto_reset_on_failure": None,
    }
    submit_ipad = {
        "request_id": "e01d6c95-52bf-4a77-a5f3-4465e8a19ad1",
        "idempotency_key": "e01d6c95-52bf-4a77-a5f3-4465e8a19ad1",
        "flow_id": "instrument_demo_01",
        "device_id": "instrument-01",
        "tenant_id": "tenant-inesa",
    }
    webhook_rod_ready = {
        "event": "c2_placed_rod_ready",
        "run_id": "550e8400-e29b-41d4-a716-446655440000",
        "task": "r1_a2_c2_1",
        "task_state": "running",
        "c2_placed": True,
        "c2_coaxial_ok": True,
        "rod_ready": True,
        "rod_state": "ready_to_lower",
        "rod_state_label": "placed_ok_ready_to_lower",
        "c2_placed_at": "2026-12-21T10:15:42+00:00",
        "retreat_m": 0.2206,
        "error_code": None,
        "error": None,
    }
    webhook_completed = {
        **webhook_rod_ready,
        "event": "task_completed",
        "task_state": "completed",
    }
    webhook_recovery = {
        "event": "recovery_required",
        "run_id": "64449bb8-0000-4000-8000-000000000000",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "status": "FAILED",
        "step": "c2_place",
        "holder": "R1-D",
        "resource_held": True,
        "recovery_required": True,
        "c2_placed": False,
        "c2_coaxial_ok": False,
        "rod_ready": False,
        "rod_state": "blocked",
        "rod_state_label": "placement_failed_blocked",
        "c2_placed_at": None,
        "retreat_m": 0.2206,
        "error_code": "R1_COAXIAL_CHECK_FAILED",
        "error": "c2_place_rod_coaxial_acceptance_failed",
        "fault": "c2_place_rod_coaxial_acceptance_failed",
        "rsi_case_bundle": _make_valid_rsi_bundle(),
    }

    for payload in (
        submit_inesa,
        submit_ipad,
        webhook_rod_ready,
        webhook_completed,
        webhook_recovery,
        _make_valid_rsi_bundle(),
    ):
        assert validate_partner_task_webhook(payload) == []


def test_c16_r1_rsi_case_bundle_v1_strict_fields_preserved():
    bundle = _make_valid_rsi_bundle()
    assert tuple(bundle.keys()) == R1_RSI_BUNDLE_REQUIRED_KEYS

    bundle_extra = copy.deepcopy(bundle)
    bundle_extra["extra_key"] = 1
    assert validate_partner_task_webhook(bundle_extra)

    bundle_missing = copy.deepcopy(bundle)
    del bundle_missing["agent_repair_prompt"]
    assert validate_partner_task_webhook(bundle_missing)


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://127.0.0.1/cb",
        "file:///etc/passwd",
        "http:///missing_host",
        "https://example.com/cb with space",
        "https://example.com/" + ("a" * 500),
        "http://[::1/hook",
        "http://[invalid]/hook",
        "http://evil.com:99999/hook",
        "http://evil.com:badport/hook",
        "http://evil.com:0/hook",
        "http://evil.com:/hook",
        "http://[::1]:99999/hook",
        "http://[::1]:/hook",
    ],
)
def test_c16_bad_callback_url_rejected(bad_url: str):
    submit = {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "task": "r1_a2_c2_1",
        "confirmed": True,
        "callback_url": bad_url,
    }
    errors = validate_partner_task_webhook(submit)
    assert any("callback_url" in e for e in errors), errors

    # Ensure untrusted partner_task_submit rejects bad callback_url cleanly without ValueError
    partner_submit = {
        "request_id": "r1",
        "flow_id": "instrument_demo_01",
        "callback_url": bad_url,
    }
    partner_errors = validate_partner_task_webhook(partner_submit)
    assert any("callback_url" in e for e in partner_errors), partner_errors


def test_c16_valid_ipv6_callback_url_accepted():
    for good_url in ("http://[::1]:8080/hook", "https://[::1]/hook", "https://example.com:8443/hook"):
        submit = {
            "request_id": "r1",
            "flow_id": "instrument_demo_01",
            "callback_url": good_url,
        }
        assert validate_partner_task_webhook(submit) == []


def test_c16_bad_idempotency_key_and_webhook_invariants():
    bad_submit = {
        "request_id": "req-1",
        "idempotency_key": "not-a-uuid",
        "flow_id": "instrument_demo_01",
    }
    assert any("idempotency_key" in e for e in validate_partner_task_webhook(bad_submit))

    bad_webhook = {
        "event": "c2_placed_rod_ready",
        "run_id": "550e8400-e29b-41d4-a716-446655440000",
        "task": "r1_a2_c2_1",
        "task_state": "running",
        "c2_placed": True,
        "c2_coaxial_ok": False,
        "rod_ready": False,
        "rod_state": "blocked",
    }
    assert validate_partner_task_webhook(bad_webhook)

    bad_recovery = {
        "event": "recovery_required",
        "run_id": "run-1",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "recovery_required": True,
        "rod_ready": True,
    }
    assert any("rod_ready" in e for e in validate_partner_task_webhook(bad_recovery))

    bad_completed_recovery = {
        "event": "task_completed",
        "run_id": "run-2",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "recovery_required": True,
    }
    assert any(
        "recovery_required" in e for e in validate_partner_task_webhook(bad_completed_recovery)
    )

    bad_completed_error = {
        "event": "task_completed",
        "run_id": "run-3",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "error_code": "R1_EXECUTION_FAILED",
    }
    assert any("error_code" in e for e in validate_partner_task_webhook(bad_completed_error))

    bad_recovery_completed_state = {
        "event": "recovery_required",
        "run_id": "run-4",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "recovery_required": True,
    }
    assert any(
        "task_state" in e for e in validate_partner_task_webhook(bad_recovery_completed_state)
    )

    good_succeeded = {
        "event": "task_completed",
        "run_id": "run-5",
        "task": "r1_a2_c2_1",
        "task_state": "SUCCEEDED",
        "recovery_required": False,
        "error_code": None,
    }
    assert validate_partner_task_webhook(good_succeeded) == []


def test_c16_x_mnesis_signature_sign_and_verify():
    secret = "whsec_test_secret_123"
    body = json.dumps(
        {
            "event": "task_completed",
            "run_id": "run-123",
            "task": "r1_a2_c2_1",
            "task_state": "completed",
        },
        separators=(",", ":"),
    ).encode("utf-8")

    sig_header = sign_mnesis_webhook_payload(body, secret, timestamp=1735632000)
    assert sig_header.startswith("t=1735632000,v1=")
    assert verify_mnesis_signature_header(body, sig_header, secret, tolerance_s=60, now=1735632030)

    # Tampered body, wrong secret, expired timestamp, malformed header
    assert not verify_mnesis_signature_header(body + b" ", sig_header, secret)
    assert not verify_mnesis_signature_header(body, sig_header, "wrong_secret")
    assert not verify_mnesis_signature_header(
        body, sig_header, secret, tolerance_s=10, now=1735632100
    )
    assert not verify_mnesis_signature_header(body, "invalid-header", secret)

    # Also supports raw sha256=<hex> format when tolerance_s is None
    raw_digest = mc_contracts.hmac.new(
        secret.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()
    assert verify_mnesis_signature_header(body, f"sha256={raw_digest}", secret)
    assert not verify_mnesis_signature_header(body, "sha256=not_hex", secret)
    # Untimestamped sha256= MUST NOT bypass replay enforcement when tolerance_s is set
    assert not verify_mnesis_signature_header(
        body, f"sha256={raw_digest}", secret, tolerance_s=300, now=1735632000
    )

    # Empty secret must fail closed
    with pytest.raises(ValueError, match="secret"):
        sign_mnesis_webhook_payload(body, "")
    with pytest.raises(ValueError, match="secret"):
        sign_mnesis_webhook_payload(body, b"")
    assert not verify_mnesis_signature_header(body, sig_header, "")
    assert not verify_mnesis_signature_header(body, f"sha256={raw_digest}", "")
    empty_hmac = mc_contracts.hmac.new(b"", b"100." + body, hashlib.sha256).hexdigest()
    assert not verify_mnesis_signature_header(body, f"t=100,v1={empty_hmac}", "")

    # Malformed timestamps (--123, Unicode superscript ², oversized int) must return False cleanly
    assert not verify_mnesis_signature_header(body, f"t=--123,v1={'a' * 64}", secret)
    assert not verify_mnesis_signature_header(body, f"t=²,v1={'a' * 64}", secret)
    assert not verify_mnesis_signature_header(body, f"t={'9' * 5000},v1={'a' * 64}", secret)

    # Bool timestamp must be rejected explicitly
    with pytest.raises(ValueError, match="timestamp must be an int, not bool"):
        sign_mnesis_webhook_payload(body, secret, timestamp=True)
    with pytest.raises(ValueError, match="timestamp must be an int, not bool"):
        sign_mnesis_webhook_payload(body, secret, timestamp=False)


def test_pure_stdlib_validate_works_without_jsonschema():
    """All three validate_* functions must work via pure stdlib when jsonschema is absent."""
    c14_ok = _make_c14_envelope(
        "manifest_sync",
        {
            "manifest_version": 1,
            "manifest_sha256": SAMPLE_SHA256,
            "devices": [
                {
                    "device_id": "orin_wifi",
                    "kind": "robot",
                    "protocol": "http",
                    "local_authority": "172.10.20.54:8775",
                }
            ],
        },
    )
    c14_bad_struct = _make_c14_envelope("hello", {"agent_id": "a", "unexpected_extra": 1})
    c15_ok = _make_valid_c15_plan(mode="hardware")
    c15_bad_dry = _make_valid_c15_plan(mode="dry_run")
    c15_bad_dry["authorizes_motion"] = True
    c16_ok = _make_valid_rsi_bundle()
    c16_bad_completed = {
        "event": "task_completed",
        "run_id": "run-1",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "recovery_required": True,
    }

    payload_json = json.dumps(
        {
            "c14_ok": c14_ok,
            "c14_bad_struct": c14_bad_struct,
            "c15_ok": c15_ok,
            "c15_bad_dry": c15_bad_dry,
            "c16_ok": c16_ok,
            "c16_bad_completed": c16_bad_completed,
        }
    )
    script = (
        "import json, sys\n"
        "sys.modules['jsonschema'] = None\n"
        "import mnesis_canonical as mc\n"
        "data = json.loads(sys.stdin.read())\n"
        "assert 'jsonschema' not in sys.modules or sys.modules['jsonschema'] is None\n"
        "assert mc.validate_edge_tunnel_envelope(data['c14_ok']) == []\n"
        "assert mc.validate_edge_tunnel_envelope(data['c14_bad_struct'])\n"
        "assert mc.validate_skill_plan(data['c15_ok'], verify_canonical_hash=True) == []\n"
        "assert mc.validate_skill_plan(data['c15_bad_dry'])\n"
        "assert mc.validate_partner_task_webhook(data['c16_ok']) == []\n"
        "assert mc.validate_partner_task_webhook(data['c16_bad_completed'])\n"
        "for fn, arg in (\n"
        "    (mc.validate_edge_tunnel_envelope_jsonschema, data['c14_ok']),\n"
        "    (mc.validate_skill_plan_jsonschema, data['c15_ok']),\n"
        "    (mc.validate_partner_task_webhook_jsonschema, data['c16_ok']),\n"
        "):\n"
        "    try:\n"
        "        fn(arg)\n"
        "    except RuntimeError:\n"
        "        pass\n"
        "    else:\n"
        "        raise AssertionError(f'{fn.__name__} did not raise RuntimeError')\n"
        "print('STDLIB_OK')\n"
    )
    run = subprocess.run(
        [sys.executable, "-c", script],
        input=payload_json,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "STDLIB_OK"


def test_jsonschema_and_pure_stdlib_agree_on_hardened_schema_rules(monkeypatch):
    """Ensure Draft202012Validator and pure-stdlib fallback agree on schema rejections."""
    c14_path_bad = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "r1",
            "device_id": "r1d_orin",
            "method": "GET",
            "path": "/r1/%2e%2e/secret",
        },
    )
    c15_dry_bad = _make_valid_c15_plan(mode="dry_run")
    c15_dry_bad["authorizes_motion"] = True
    c15_loop_omitted = _make_valid_c15_plan(mode="sim")
    c15_loop_omitted["steps"].append(
        {
            "step_id": "loop-1",
            "skill_id": "visual-servoing",
            "node_type": "loop",
            "safety_class": "sim_gated",
            "params": {},
        }
    )
    c16_completed_bad = {
        "event": "task_completed",
        "run_id": "run-1",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "error_code": "R1_EXECUTION_FAILED",
    }
    c16_recovery_bad = {
        "event": "recovery_required",
        "run_id": "run-2",
        "task": "r1_a2_c2_1",
        "task_state": "SUCCEEDED",
        "recovery_required": True,
    }

    cases = [
        (C14_SCHEMA_FILENAME, c14_path_bad),
        (C15_SCHEMA_FILENAME, c15_dry_bad),
        (C15_SCHEMA_FILENAME, c15_loop_omitted),
        (C16_SCHEMA_FILENAME, c16_completed_bad),
        (C16_SCHEMA_FILENAME, c16_recovery_bad),
    ]
    for schema_fn, payload in cases:
        schema = mc_contracts._load_schema_cached(schema_fn)
        js_errs = mc_contracts._jsonschema_errors(payload, schema_fn, "test")
        stdlib_errs = mc_contracts._pure_stdlib_schema_errors(payload, schema)
        assert js_errs, f"jsonschema unexpectedly accepted {schema_fn}: {payload}"
        assert stdlib_errs, f"pure-stdlib unexpectedly accepted {schema_fn}: {payload}"

    # Verify monkeypatching jsonschema out routes validate_* cleanly to pure-stdlib
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    assert validate_edge_tunnel_envelope(c14_path_bad)
    assert validate_skill_plan(c15_dry_bad)
    assert validate_partner_task_webhook(c16_completed_bad)


def test_whole_number_float_parity_and_semantic_strictness(monkeypatch):
    """Whole-number floats must have 0 schema divergence AND fail strict int semantic checks."""
    c14_seq_float = _make_c14_envelope(
        "hello",
        {
            "agent_id": "edge-1",
            "edge_role": "standalone",
            "software_version": "0.6.1",
            "orin_connected": False,
        },
    )
    c14_seq_float["seq"] = 1.0

    c14_wal_float = _make_c14_envelope(
        "telemetry_batch",
        {
            "batch_id": "batch-float-wal",
            "offline_buffered": True,
            "wal_first_seq": 10.0,
            "wal_last_seq": 5.0,
            "records": [
                {
                    "record_kind": "heartbeat",
                    "recorded_at_ns": 1.0,
                    "data": {"ok": True},
                }
            ],
        },
    )

    c15_ts_float = _make_valid_c15_plan(mode="sim")
    c15_ts_float["created_at_ns"] = 200.0
    c15_ts_float["expires_at_ns"] = 100.0

    c15_veto_float = _make_valid_c15_plan(mode="sim")
    c15_veto_float["authorizes_motion"] = True
    c15_veto_float["crn_gate"] = {
        "receipt_id": "rcpt_float",
        "episodes": 200.0,
        "safe_pass": 1.0,
        "vetoes": 1.0,
        "gate_passed": True,
    }

    c15_bounds_float = _make_valid_c15_plan(mode="sim")
    c15_bounds_float["safety_bounds"]["cmd_timeout_ms"] = 100.0

    c16_ts_float = {
        "event": "task_completed",
        "run_id": "run-float",
        "task": "r1_a2_c2_1",
        "task_state": "completed",
        "ts_ns": 1.0,
    }

    c16_bundle_float = _make_valid_rsi_bundle()
    c16_bundle_float["run_snapshot"]["seq_no"] = 34.0

    # 1) Pure JSON Schema structural parity: Draft202012Validator and _pure_stdlib_schema_errors
    #    must agree (both accept valid-range whole-number floats per Draft 2020-12)
    schema_parity_cases = [
        (C14_SCHEMA_FILENAME, c14_seq_float),
        (C14_SCHEMA_FILENAME, c14_wal_float),
        (C15_SCHEMA_FILENAME, c15_ts_float),
        (C15_SCHEMA_FILENAME, c15_veto_float),
        (C15_SCHEMA_FILENAME, c15_bounds_float),
        (C16_SCHEMA_FILENAME, c16_ts_float),
        (C16_SCHEMA_FILENAME, c16_bundle_float),
    ]
    for schema_fn, payload in schema_parity_cases:
        schema = mc_contracts._load_schema_cached(schema_fn)
        js_errs = mc_contracts._jsonschema_errors(payload, schema_fn, "test")
        stdlib_errs = mc_contracts._pure_stdlib_schema_errors(payload, schema)
        assert bool(js_errs) == bool(stdlib_errs), (schema_fn, js_errs, stdlib_errs)

    # 2) Public validate_* must reject ALL whole-number floats on integer fields both WITH
    #    and WITHOUT jsonschema installed
    public_cases = [
        (validate_edge_tunnel_envelope, c14_seq_float, "seq"),
        (validate_edge_tunnel_envelope, c14_wal_float, "wal_last_seq"),
        (validate_skill_plan, c15_ts_float, "expires_at_ns"),
        (validate_skill_plan, c15_veto_float, "crn_gate.vetoes"),
        (validate_skill_plan, c15_bounds_float, "safety_bounds.cmd_timeout_ms"),
        (validate_partner_task_webhook, c16_ts_float, "ts_ns"),
        (validate_partner_task_webhook, c16_bundle_float, "run_snapshot.seq_no"),
    ]
    for validator, payload, expected_substr in public_cases:
        errs_with_js = validator(payload)
        assert any(expected_substr in e for e in errs_with_js), errs_with_js

    monkeypatch.setitem(sys.modules, "jsonschema", None)
    for validator, payload, expected_substr in public_cases:
        errs_no_js = validator(payload)
        assert any(expected_substr in e for e in errs_no_js), errs_no_js


def test_large_400_digit_integers_do_not_overflow(monkeypatch):
    """400+ digit valid-JSON ints must not trigger OverflowError in validators or bounds checks."""
    huge = 10**400
    huge_neg = -(10**400)

    c14_rb_ok = _make_c14_envelope(
        "canary_rollback",
        {
            "rollback_id": "rb-huge",
            "phase": "ack",
            "reason": "timeout",
            "trigger_source": "g7_canary_rollback",
            "from_version": "0.6.2",
            "to_version": "0.6.1",
            "sla_limit_s": 30.0,
            "elapsed_s": huge,
            "within_sla_30s": False,
            "ack_token": "ack-huge",
        },
    )
    c14_rb_mismatch = copy.deepcopy(c14_rb_ok)
    c14_rb_mismatch["payload"]["within_sla_30s"] = True

    c14_wal_bad = _make_c14_envelope(
        "telemetry_batch",
        {
            "batch_id": "batch-huge-wal",
            "offline_buffered": True,
            "wal_first_seq": huge,
            "wal_last_seq": 10,
            "records": [
                {
                    "record_kind": "heartbeat",
                    "recorded_at_ns": 1735632000000000000,
                    "data": {"ok": True},
                }
            ],
        },
    )

    c15_ts_ok = _make_valid_c15_plan(mode="sim")
    c15_ts_ok["created_at_ns"] = huge
    c15_ts_ok["expires_at_ns"] = huge + 1

    c15_ts_bad = _make_valid_c15_plan(mode="sim")
    c15_ts_bad["created_at_ns"] = huge
    c15_ts_bad["expires_at_ns"] = huge

    c15_vetoes_bad = _make_valid_c15_plan(mode="sim")
    c15_vetoes_bad["authorizes_motion"] = True
    c15_vetoes_bad["crn_gate"] = {
        "receipt_id": "rcpt_huge",
        "episodes": 200,
        "safe_pass": 1.0,
        "vetoes": huge,
        "gate_passed": True,
    }

    c15_safepass_bad = _make_valid_c15_plan(mode="sim")
    c15_safepass_bad["crn_gate"]["safe_pass"] = huge

    # Verify _pure_stdlib_schema_errors handles huge ints across all 4 numeric bound keywords
    bounds_schema = {
        "type": "object",
        "properties": {
            "a": {"type": "number", "minimum": 0.5, "maximum": 10.5},
            "b": {"type": "number", "exclusiveMinimum": 0.0, "exclusiveMaximum": 10.0},
        },
    }
    assert mc_contracts._pure_stdlib_schema_errors({"a": huge, "b": huge_neg}, bounds_schema)
    assert mc_contracts._pure_stdlib_schema_errors({"a": huge_neg, "b": huge}, bounds_schema)

    for disable_js in (False, True):
        if disable_js:
            monkeypatch.setitem(sys.modules, "jsonschema", None)
        assert validate_edge_tunnel_envelope(c14_rb_ok) == []
        rb_errs = validate_edge_tunnel_envelope(c14_rb_mismatch)
        assert any("within_sla_30s" in e for e in rb_errs), rb_errs
        wal_errs = validate_edge_tunnel_envelope(c14_wal_bad)
        assert any("wal_last_seq" in e for e in wal_errs), wal_errs

        assert validate_skill_plan(c15_ts_ok) == []
        ts_errs = validate_skill_plan(c15_ts_bad)
        assert any("expires_at_ns" in e for e in ts_errs), ts_errs
        veto_errs = validate_skill_plan(c15_vetoes_bad)
        assert any("authorizes_motion" in e for e in veto_errs), veto_errs
        sp_errs = validate_skill_plan(c15_safepass_bad)
        assert any("safe_pass" in e for e in sp_errs), sp_errs


def test_c15_non_string_dict_key_with_verify_canonical_hash_returns_error(monkeypatch):
    """Non-string dict keys with verify_canonical_hash=True must return errors, not TypeError."""
    plan_top = {**_make_valid_c15_plan(mode="sim"), 1: "a"}
    plan_nested = _make_valid_c15_plan(mode="sim")
    plan_nested["steps"][0]["params"] = {1: "a"}

    for disable_js in (False, True):
        if disable_js:
            monkeypatch.setitem(sys.modules, "jsonschema", None)
        for plan in (plan_top, plan_nested):
            errs = validate_skill_plan(plan, verify_canonical_hash=True)
            assert errs
            assert any("canonical_payload_sha256" in e for e in errs), errs


def test_c16_created_cst_rejects_non_ascii_digits(monkeypatch):
    """created_cst must accept only ASCII [0-9] digits, rejecting Arabic-Indic digits."""
    arabic_cst = "٢٠٢٦-١٢-٢٢ ١٩:١٥:٠٠"
    assert mc_contracts._CST_TIMESTAMP_RE.match(arabic_cst) is None

    bundle = _make_valid_rsi_bundle()
    bundle["created_cst"] = arabic_cst

    webhook = {
        "event": "recovery_required",
        "run_id": "64449bb8-0000-4000-8000-000000000000",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "recovery_required": True,
        "rsi_case_bundle": copy.deepcopy(bundle),
    }

    for disable_js in (False, True):
        if disable_js:
            monkeypatch.setitem(sys.modules, "jsonschema", None)
        bundle_errs = validate_partner_task_webhook(bundle)
        assert any("created_cst" in e for e in bundle_errs), bundle_errs
        webhook_errs = validate_partner_task_webhook(webhook)
        assert any("created_cst" in e for e in webhook_errs), webhook_errs


@pytest.mark.parametrize("text", ["line one\nline two", "line one\r\nline two", "col1\tcol2"])
@pytest.mark.parametrize("disable_js", [False, True])
def test_multiline_whitespace_allowed_in_free_text_fields(monkeypatch, text: str, disable_js: bool):
    """Allow LF/CRLF/TAB in free-text payloads while staying in parity with JSON Schema."""
    if disable_js:
        monkeypatch.setitem(sys.modules, "jsonschema", None)

    rpc_resp = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": text,
            "error": text,
        },
    )
    assert validate_edge_tunnel_envelope(rpc_resp) == []

    rpc_resp_nested = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-2",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": {"stdout": text, "lines": [text]},
        },
    )
    assert validate_edge_tunnel_envelope(rpc_resp_nested) == []

    rpc_req = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-3",
            "device_id": "r1d_orin",
            "method": "POST",
            "path": "/api/r1a7d/note",
            "body": {"note": text},
        },
    )
    assert validate_edge_tunnel_envelope(rpc_req) == []

    rollback_failed = _make_c14_envelope(
        "canary_rollback",
        {
            "rollback_id": "rb-1",
            "phase": "failed",
            "reason": "healthcheck_failed",
            "trigger_source": "g7_canary_rollback",
            "from_version": "0.6.2",
            "to_version": "0.6.1",
            "sla_limit_s": 30.0,
            "error": text,
        },
    )
    assert validate_edge_tunnel_envelope(rollback_failed) == []

    plan = _make_valid_c15_plan(mode="sim")
    plan["goal"] = f"Goal:\n{text}"
    plan["steps"][0]["summary"] = text
    plan["signature"]["canonical_payload_sha256"] = compute_canonical_payload_sha256(plan)
    assert validate_skill_plan(plan, verify_canonical_hash=True) == []

    bundle = _make_valid_rsi_bundle()
    bundle["agent_repair_prompt"] = text
    bundle["human_feedback"]["operator_notes"] = text
    bundle["repair_routing"]["rationale"] = text
    bundle["run_snapshot"]["reliability"]["error_summary"] = text
    assert validate_partner_task_webhook(bundle) == []

    webhook = {
        "event": "recovery_required",
        "run_id": "64449bb8-0000-4000-8000-000000000000",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "recovery_required": True,
        "error": text,
        "fault": text,
        "rsi_case_bundle": copy.deepcopy(bundle),
    }
    assert validate_partner_task_webhook(webhook) == []


@pytest.mark.parametrize("bad_char", ["\x00", "\x07", "\x0b", "\x0c", "\x1b", "\x7f"])
@pytest.mark.parametrize("disable_js", [False, True])
def test_dangerous_control_chars_rejected_in_free_text_fields(
    monkeypatch, bad_char: str, disable_js: bool
):
    """NUL, BEL, VT, FF, ESC, DEL remain rejected even inside free-text fields."""
    if disable_js:
        monkeypatch.setitem(sys.modules, "jsonschema", None)

    bad_text = f"ok{bad_char}bad"

    rpc_resp = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-1",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": bad_text,
        },
    )
    rpc_resp_errs = validate_edge_tunnel_envelope(rpc_resp)
    assert any("payload.body" in e and "control" in e for e in rpc_resp_errs)

    rpc_resp_nested = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-2",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": {"lines": [bad_text]},
        },
    )
    assert any(
        "payload.body.lines[0]" in e and "control" in e
        for e in validate_edge_tunnel_envelope(rpc_resp_nested)
    )

    plan = _make_valid_c15_plan(mode="sim")
    plan["goal"] = bad_text
    plan["steps"][0]["summary"] = bad_text
    plan_errs = validate_skill_plan(plan)
    assert any("goal" in e and "control" in e for e in plan_errs)
    assert any("steps[0].summary" in e and "control" in e for e in plan_errs)

    bundle = _make_valid_rsi_bundle()
    bundle["agent_repair_prompt"] = bad_text
    bundle["human_feedback"]["operator_notes"] = bad_text
    bundle["repair_routing"]["rationale"] = bad_text
    bundle["run_snapshot"]["reliability"]["error_summary"] = bad_text
    bundle_errs = validate_partner_task_webhook(bundle)
    assert any("agent_repair_prompt" in e and "control" in e for e in bundle_errs)
    assert any("operator_notes" in e and "control" in e for e in bundle_errs)
    assert any("rationale" in e and "control" in e for e in bundle_errs)
    assert any("error_summary" in e and "control" in e for e in bundle_errs)

    webhook = {
        "event": "recovery_required",
        "run_id": "64449bb8-0000-4000-8000-000000000000",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "recovery_required": True,
        "error": bad_text,
        "fault": bad_text,
        "rsi_case_bundle": copy.deepcopy(bundle),
    }
    wh_errs = validate_partner_task_webhook(webhook)
    assert any("error:" in e and "control" in e for e in wh_errs)
    assert any("fault:" in e and "control" in e for e in wh_errs)
    assert any("rsi_case_bundle.agent_repair_prompt" in e and "control" in e for e in wh_errs)


@pytest.mark.parametrize("ws_ctrl", ["\n", "\r", "\t"])
@pytest.mark.parametrize("disable_js", [False, True])
def test_lf_cr_tab_still_rejected_in_keys_paths_ids_and_headers(
    monkeypatch, ws_ctrl: str, disable_js: bool
):
    """LF/CR/TAB remain strictly rejected in keys, paths, IDs, headers, and signatures."""
    if disable_js:
        monkeypatch.setitem(sys.modules, "jsonschema", None)

    # Nested dict key inside free-text body must still reject LF/CR/TAB
    key_env = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-k",
            "device_id": "r1d_orin",
            "status": 200,
            "ok": True,
            "body": {f"bad{ws_ctrl}key": "line1\nline2"},
        },
    )
    key_errs = validate_edge_tunnel_envelope(key_env)
    assert any("control characters are not allowed in key" in e for e in key_errs)

    # Unexpected payload.body on non-RPC envelope must remain strictly checked
    hello_body_env = _make_c14_envelope(
        "hello",
        {
            "agent_id": "edge-1",
            "edge_role": "primary",
            "software_version": "0.6.1",
            "orin_connected": True,
            "body": f"a{ws_ctrl}b",
        },
    )
    hello_errs = validate_edge_tunnel_envelope(hello_body_env)
    assert any("payload.body" in e and "control" in e for e in hello_errs), hello_errs

    # rpc_req.path, headers value/key, confirm_header
    req_env = _make_c14_envelope(
        "rpc_req",
        {
            "request_id": "req-p",
            "device_id": "r1d_orin",
            "method": "POST",
            "path": f"/api{ws_ctrl}/healthz",
            "headers": {"X-Test": f"ok{ws_ctrl}injected"},
            "hardware_gate": {
                "confirmed": True,
                "allow_hardware": True,
                "confirm_header": f"confirmed{ws_ctrl}x",
            },
        },
    )
    req_errs = validate_edge_tunnel_envelope(req_env)
    assert any("payload.path" in e for e in req_errs), req_errs
    assert any("payload.headers.X-Test" in e and "control" in e for e in req_errs), req_errs
    assert any("confirm_header" in e and "control" in e for e in req_errs), req_errs

    # tenant_id, site_id, device_id across C14
    id_env = _make_c14_envelope(
        "rpc_resp",
        {
            "request_id": "req-id",
            "device_id": f"r1d_orin{ws_ctrl}",
            "status": 200,
            "ok": True,
        },
    )
    id_env["tenant_id"] = f"tenant-inesa{ws_ctrl}"
    id_env["site_id"] = f"site-01{ws_ctrl}"
    id_errs = validate_edge_tunnel_envelope(id_env)
    assert any("tenant_id" in e and "control" in e for e in id_errs), id_errs
    assert any("site_id" in e and "control" in e for e in id_errs), id_errs
    assert any("payload.device_id" in e and "control" in e for e in id_errs), id_errs

    # C15 signature headers/metadata and tenant/site IDs
    plan = _make_valid_c15_plan(mode="sim")
    plan["tenant_id"] = f"tenant-inesa{ws_ctrl}"
    plan["site_id"] = f"site-01{ws_ctrl}"
    plan["signature"]["key_id"] = f"hub-key{ws_ctrl}1"
    plan["signature"]["sig"] = f"{SAMPLE_SIG}{ws_ctrl}"
    plan_errs = validate_skill_plan(plan)
    assert any("tenant_id" in e and "control" in e for e in plan_errs), plan_errs
    assert any("site_id" in e and "control" in e for e in plan_errs), plan_errs
    assert any("signature.key_id" in e and "control" in e for e in plan_errs), plan_errs
    assert any("signature.sig" in e and "control" in e for e in plan_errs), plan_errs

    # C16 IDs (including webhook identifiers) and unexpected top-level prompt
    wh = {
        "event": "recovery_required",
        "run_id": f"run-1{ws_ctrl}",
        "task": "r1_a2_c2_1",
        "task_state": "failed",
        "recovery_required": True,
        "tenant_id": f"tenant-1{ws_ctrl}",
        "site_id": f"site-1{ws_ctrl}",
        "device_id": f"dev-1{ws_ctrl}",
        "error_code": f"ERR{ws_ctrl}1",
        "agent_repair_prompt": f"a{ws_ctrl}b",
    }
    wh_errs = validate_partner_task_webhook(wh)
    for field in (
        "run_id",
        "tenant_id",
        "site_id",
        "device_id",
        "error_code",
        "agent_repair_prompt",
    ):
        assert any(f"{field}:" in e and "control" in e for e in wh_errs), (field, wh_errs)

    # verify_mnesis_signature_header must reject LF/CR/TAB anywhere in header
    body = b'{"ok":true}'
    secret = "whsec_test_secret_123"
    sig_header = sign_mnesis_webhook_payload(body, secret, timestamp=1735632000)
    assert not verify_mnesis_signature_header(body, f"{sig_header}{ws_ctrl}", secret)
    assert not verify_mnesis_signature_header(
        body, sig_header.replace(",", f",{ws_ctrl}", 1), secret
    )
    raw_digest = mc_contracts.hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    assert not verify_mnesis_signature_header(body, f"sha256={raw_digest}{ws_ctrl}", secret)
    assert not verify_mnesis_signature_header(body, f"sha256={ws_ctrl}{raw_digest}", secret)
    assert verify_mnesis_signature_header(body, sig_header.replace(",", ", "), secret)
    assert not verify_mnesis_signature_header(body, f"{sig_header}\x00", secret)


@pytest.mark.slow
def test_wheel_install_ships_c14_c15_c16(tmp_path: Path) -> None:
    """Built wheel must include C14/C15/C16 schemas and load them outside the source tree."""
    result = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps", str(ROOT)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode == 0, f"pip wheel failed:\n{result.stderr}"
    whls = list(tmp_path.glob("mnesis_canonical-*.whl"))
    assert len(whls) == 1, whls

    with zipfile.ZipFile(whls[0]) as zf:
        names = set(zf.namelist())
    for fn in (C14_SCHEMA_FILENAME, C15_SCHEMA_FILENAME, C16_SCHEMA_FILENAME):
        assert f"mnesis_canonical/contracts/{fn}" in names

    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)
    pip = venv / "bin" / "pip"
    if not pip.exists():
        pip = venv / "Scripts" / "pip.exe"
    subprocess.run([str(pip), "install", str(whls[0])], check=True, capture_output=True)

    python = venv / "bin" / "python"
    if not python.exists():
        python = venv / "Scripts" / "python.exe"
    probe = (
        "import mnesis_canonical as m; "
        "assert m.load_c14_schema()['$id'].endswith('c14-edge-tunnel-envelope.schema.json'); "
        "assert m.load_c15_schema()['$id'].endswith('c15-skill-plan-v1.schema.json'); "
        "assert m.load_c16_schema()['$id'].endswith('c16-partner-task-webhook-v1.schema.json'); "
        "sig = m.sign_mnesis_webhook_payload(b'{}', 'sec', timestamp=100); "
        "assert m.verify_mnesis_signature_header(b'{}', sig, 'sec'); "
        "print('OK')"
    )
    run = subprocess.run([str(python), "-c", probe], capture_output=True, text=True, cwd=tmp_path)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "OK"

