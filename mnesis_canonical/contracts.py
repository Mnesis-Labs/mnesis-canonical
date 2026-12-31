"""Cloud-Edge Hybrid & Partner Contracts (C14, C15, C16) — loaders, validators & signing helpers.

Covers three Draft 2020-12 contracts shared across ``mnesis-canonical``,
``mnesis-ambrosia``, ``Mnesis-Daedalus``, ``Mnesis-Eidolon``, ``Mnesis-Iris``,
and ``INESA-RobotIntelligence``:

* **C14** (``c14-edge-tunnel-envelope.schema.json``) — Outbound WSS mTLS ``:443``
  signaling and control envelope (``hello``, ``manifest_sync``, ``rpc_req``,
  ``rpc_resp``, ``telemetry_batch``, ``estop_broadcast``, ``canary_rollback``)
  with mandatory ``tenant_id``, ``site_id``, ``seq``, ``ts_ns``, zero-SSRF
  ``SiteDeviceManifest`` authority checks, L0 E-STOP latching, and G7 ``<=30s``
  canary rollback SLA enforcement.
* **C15** (``c15-skill-plan-v1.schema.json``) — Ed25519-signed ``skill_plan_v1``
  issued by Cloud Skill Hub with ``crn_receipt_sha256``,
  ``requires_human_approval``, controlled-station ``equipment_interlock``
  ordering, bounded loops (``<=20``), and hard safety bounds.
* **C16** (``c16-partner-task-webhook-v1.schema.json``) — Northbound partner task
  submission (``POST /api/v1/tasks``), ``X-Mnesis-Signature`` async webhook
  callbacks (``c2_placed_rod_ready``, ``task_completed``, ``recovery_required``,
  and INESA R1 v2.0 events), and verbatim backward compatibility with
  ``r1_rsi_case_bundle_v1``.

Pure Python standard library at import time (``dependencies = []``); JSON Schema
structural validation uses the optional ``jsonschema`` dependency lazily, matching
:mod:`mnesis_canonical.recording_manifest`.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.resources as importlib_resources
import ipaddress
import json
import math
import re
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

C14_SCHEMA_FILENAME = "c14-edge-tunnel-envelope.schema.json"
C15_SCHEMA_FILENAME = "c15-skill-plan-v1.schema.json"
C16_SCHEMA_FILENAME = "c16-partner-task-webhook-v1.schema.json"

C14_MESSAGE_TYPES = (
    "hello",
    "manifest_sync",
    "rpc_req",
    "rpc_resp",
    "telemetry_batch",
    "estop_broadcast",
    "canary_rollback",
)
C14_REQUIRED_ENVELOPE_KEYS = ("tenant_id", "site_id", "seq", "ts_ns", "type", "payload")

C15_SCHEMA_VERSION = "skill_plan_v1"
C15_MODES = ("dry_run", "sim", "hardware")
C15_CONTROLLED_STATIONS = ("c2", "station_c2", "titrator", "lc_msms", "icp_ms", "q_tof")
C15_MAX_LOOP_ITERATIONS = 20
C15_MAX_CMD_TIMEOUT_MS = 150
C15_MIN_RIGHT_WRIST_PITCH_RAD = -0.20

C16_WEBHOOK_EVENTS = (
    "c2_placed_rod_ready",
    "task_completed",
    "recovery_required",
    "task_failed",
    "task_aborted",
    "c2_lift_raised_trigger_pickup",
)
C16_TASK_STATUSES = (
    "QUEUED",
    "RUNNING",
    "WAITING_DEVICE",
    "PAUSING",
    "PAUSED",
    "STOPPING",
    "STOPPED",
    "SUCCEEDED",
    "FAILED",
)
R1_RSI_BUNDLE_REQUIRED_KEYS = (
    "schema",
    "case_id",
    "run_id",
    "created_cst",
    "run_snapshot",
    "human_feedback",
    "media_attachments",
    "repair_routing",
    "sim_counterfactual_seed",
    "agent_repair_prompt",
    "status",
)

_SCHEMA_ALIASES: dict[str, str] = {
    "c14": C14_SCHEMA_FILENAME,
    "c14-edge-tunnel-envelope": C14_SCHEMA_FILENAME,
    C14_SCHEMA_FILENAME: C14_SCHEMA_FILENAME,
    "c15": C15_SCHEMA_FILENAME,
    "c15-skill-plan-v1": C15_SCHEMA_FILENAME,
    C15_SCHEMA_FILENAME: C15_SCHEMA_FILENAME,
    "c16": C16_SCHEMA_FILENAME,
    "c16-partner-task-webhook-v1": C16_SCHEMA_FILENAME,
    C16_SCHEMA_FILENAME: C16_SCHEMA_FILENAME,
}

_REPO_CONTRACTS_DIR = Path(__file__).resolve().parent.parent / "contracts"

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}\Z")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z"
)
_RFC3339_RE = re.compile(
    r"^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[Tt]([01]\d|2[0-3]):([0-5]\d):([0-5]\d)"
    r"(\.\d+)?([Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)\Z"
)
_CST_TIMESTAMP_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})\Z")
_SINGLE_LABEL_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_LOCAL_SUFFIXES = (".local", ".lan")
_SITE_LOCAL_V4_NETS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("172.10.30.0/24"),  # INESA R1-A7-D physical lab VLAN (.14/.15/.111-.114)
)


def _read_packaged_schema_text(filename: str) -> str:
    pkg_resource = importlib_resources.files("mnesis_canonical").joinpath("contracts", filename)
    if pkg_resource.is_file():
        return pkg_resource.read_text(encoding="utf-8")
    fallback = _REPO_CONTRACTS_DIR / filename
    if fallback.is_file():
        return fallback.read_text(encoding="utf-8")
    raise FileNotFoundError(f"Contract schema not found in package or repo contracts/: {filename}")


@lru_cache(maxsize=8)
def _load_schema_cached(filename: str) -> dict[str, Any]:
    return json.loads(_read_packaged_schema_text(filename))


def load_contract_schema(name: str) -> dict[str, Any]:
    """Load a bundled C14/C15/C16 JSON Schema by short alias or filename.

    Raises ``ValueError`` for unknown contract names and returns a fresh dict copy.
    """
    filename = _SCHEMA_ALIASES.get(name)
    if filename is None:
        raise ValueError(
            f"Unknown contract schema {name!r}; expected one of: c14, c15, c16 or .schema.json name"
        )
    return json.loads(json.dumps(_load_schema_cached(filename)))


def load_c14_schema() -> dict[str, Any]:
    """Load the bundled C14 edge-tunnel envelope JSON Schema (Draft 2020-12)."""
    return load_contract_schema(C14_SCHEMA_FILENAME)


def load_c15_schema() -> dict[str, Any]:
    """Load the bundled C15 skill-plan-v1 JSON Schema (Draft 2020-12)."""
    return load_contract_schema(C15_SCHEMA_FILENAME)


def load_c16_schema() -> dict[str, Any]:
    """Load the bundled C16 partner-task-webhook-v1 JSON Schema (Draft 2020-12)."""
    return load_contract_schema(C16_SCHEMA_FILENAME)


def _json_path(parts: Iterable[str | int]) -> str:
    out = ""
    for part in parts:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out or "<root>"


def _scalar_errors(node: object, path: list[str | int], errors: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and _CONTROL_CHAR_RE.search(key):
                errors.append(
                    f"{_json_path([*path, key])}: control characters are not allowed in key {key!r}"
                )
            _scalar_errors(value, [*path, str(key)], errors)
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            _scalar_errors(value, [*path, idx], errors)
    elif isinstance(node, float) and not math.isfinite(node):
        errors.append(f"{_json_path(path)}: non-finite number {node!r} is not allowed")
    elif isinstance(node, str) and _CONTROL_CHAR_RE.search(node):
        errors.append(f"{_json_path(path)}: control characters are not allowed in {node!r}")


def _rfc3339_calendar_error(value: str) -> str | None:
    m = _RFC3339_RE.match(value)
    if m is None:
        return None
    year, month, day, hour, minute, second = (int(g) for g in m.groups()[:6])
    try:
        datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    except ValueError as exc:
        return str(exc)
    return None


def _cst_calendar_error(value: str) -> str | None:
    m = _CST_TIMESTAMP_RE.match(value)
    if m is None:
        return None
    year, month, day, hour, minute, second = (int(g) for g in m.groups())
    try:
        datetime(year, month, day, hour, minute, second)
    except ValueError as exc:
        return str(exc)
    return None


def _is_non_bool_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _schema_errors(obj: Any, schema_filename: str, caller_name: str) -> list[str]:
    try:
        import jsonschema
    except ImportError as exc:  # pragma: no cover - exercised only without optional extra
        raise RuntimeError(
            f"{caller_name} requires the optional 'jsonschema' dependency; "
            "install with: pip install mnesis-canonical[jsonschema]"
        ) from exc

    validator = jsonschema.Draft202012Validator(_load_schema_cached(schema_filename))
    errors = sorted(
        validator.iter_errors(obj),
        key=lambda err: ([str(p) for p in err.absolute_path], err.message),
    )
    return [f"{_json_path(err.absolute_path)}: {err.message}" for err in errors]


def _local_authority_error(authority: str) -> str | None:
    """Enforce zero-SSRF site-local authority rules (loopback or RFC1918 LAN only)."""
    if not authority or _CONTROL_CHAR_RE.search(authority):
        return "local_authority must be a non-empty host or host:port without control characters"
    if (
        "://" in authority
        or "/" in authority
        or "@" in authority
        or any(c.isspace() for c in authority)
    ):
        return (
            f"local_authority {authority!r} must be host or host:port without scheme, path, "
            "userinfo, or whitespace"
        )

    host = authority
    port_str: str | None = None
    if authority.startswith("["):
        end = authority.find("]")
        if end == -1:
            return f"local_authority {authority!r} has unclosed IPv6 bracket"
        host = authority[1:end]
        rest = authority[end + 1 :]
        if rest:
            if not rest.startswith(":"):
                return f"local_authority {authority!r} has invalid suffix after ']'"
            port_str = rest[1:]
    elif ":" in authority:
        if authority.count(":") > 1:
            return f"local_authority {authority!r} must bracket IPv6 literals"
        host, port_str = authority.split(":", 1)

    if port_str is not None:
        if not port_str.isdigit():
            return f"local_authority {authority!r} has non-numeric port {port_str!r}"
        port = int(port_str)
        if not (1 <= port <= 65535):
            return f"local_authority {authority!r} port {port} is outside 1..65535"

    if not host:
        return f"local_authority {authority!r} has empty host"

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        lowered = host.lower()
        if lowered == "localhost":
            return None
        if lowered.endswith(_LOCAL_SUFFIXES) and len(lowered) > 6:
            labels = lowered.split(".")
            if all(_SINGLE_LABEL_HOST_RE.match(lbl) for lbl in labels):
                return None
        if _SINGLE_LABEL_HOST_RE.match(lowered) and lowered != "metadata":
            return None
        return (
            f"local_authority {authority!r} must resolve to loopback, RFC1918 LAN IP, "
            "localhost, or .local/.lan hostname (public/metadata hosts forbidden)"
        )

    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return f"local_authority {authority!r} forbids link-local, multicast, or unspecified IPs"
    if ip.is_loopback:
        return None
    if isinstance(ip, ipaddress.IPv4Address) and any(ip in net for net in _SITE_LOCAL_V4_NETS):
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.is_private:
        return None
    return f"local_authority {authority!r} must be loopback or RFC1918 LAN IP"


def _c14_semantic_errors(obj: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    _scalar_errors(obj, [], errors)

    msg_type = obj.get("type")
    payload = obj.get("payload")
    if not isinstance(payload, dict):
        return errors

    if msg_type == "manifest_sync":
        devices = payload.get("devices")
        if isinstance(devices, list):
            seen_ids: set[str] = set()
            for idx, entry in enumerate(devices):
                if not isinstance(entry, dict):
                    continue
                dev_id = entry.get("device_id")
                if isinstance(dev_id, str):
                    if dev_id in seen_ids:
                        errors.append(
                            f"payload.devices[{idx}].device_id: duplicate device_id {dev_id!r}"
                        )
                    seen_ids.add(dev_id)
                authority = entry.get("local_authority")
                if isinstance(authority, str):
                    err = _local_authority_error(authority)
                    if err is not None:
                        errors.append(f"payload.devices[{idx}].local_authority: {err}")

    elif msg_type == "rpc_req":
        req_path = payload.get("path")
        if isinstance(req_path, str):
            if "://" in req_path or ".." in req_path.split("/"):
                errors.append(
                    f"payload.path: {req_path!r} must be a relative path without '://' or '..'"
                )

    elif msg_type == "canary_rollback":
        phase = payload.get("phase")
        sla_limit = payload.get("sla_limit_s")
        elapsed = payload.get("elapsed_s")
        within_sla = payload.get("within_sla_30s")
        if (
            phase == "ack"
            and _is_finite_number(sla_limit)
            and _is_finite_number(elapsed)
            and isinstance(within_sla, bool)
        ):
            expected_within = float(elapsed) <= float(sla_limit)
            if within_sla is not expected_within:
                errors.append(
                    f"payload.within_sla_30s: expected {expected_within} for "
                    f"elapsed_s={elapsed} vs sla_limit_s={sla_limit}"
                )

    return errors


def validate_edge_tunnel_envelope(obj: dict[str, Any]) -> list[str]:
    """Validate one C14 cloud-edge WSS mTLS tunnel envelope.

    Returns ALL validation errors (empty list = valid), each prefixed with the
    offending JSON path. Raises ``RuntimeError`` if ``jsonschema`` is missing.
    """
    errors = _schema_errors(obj, C14_SCHEMA_FILENAME, "validate_edge_tunnel_envelope")
    if isinstance(obj, dict):
        errors.extend(_c14_semantic_errors(obj))
    return errors


def compute_canonical_payload_sha256(plan: dict[str, Any]) -> str:
    """Compute the SHA-256 hex digest of a C15 skill plan excluding ``signature``."""
    unsigned = {k: v for k, v in plan.items() if k != "signature"}
    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _c15_semantic_errors(
    obj: dict[str, Any], *, verify_canonical_hash: bool = False
) -> list[str]:
    errors: list[str] = []
    _scalar_errors(obj, [], errors)

    created = obj.get("created_at_ns")
    expires = obj.get("expires_at_ns")
    if _is_non_bool_int(created) and _is_non_bool_int(expires) and expires <= created:
        errors.append(
            f"expires_at_ns: {expires} must be strictly greater than created_at_ns ({created})"
        )

    sig = obj.get("signature")
    if isinstance(sig, dict):
        signed_at = sig.get("signed_at")
        if isinstance(signed_at, str):
            why = _rfc3339_calendar_error(signed_at)
            if why is not None:
                errors.append(
                    f"signature.signed_at: {signed_at!r} is not a valid RFC 3339 date-time ({why})"
                )
        if verify_canonical_hash:
            declared_hash = sig.get("canonical_payload_sha256")
            expected_hash = compute_canonical_payload_sha256(obj)
            if isinstance(declared_hash, str) and declared_hash != expected_hash:
                errors.append(
                    f"signature.canonical_payload_sha256: {declared_hash!r} does not match "
                    f"computed canonical payload digest {expected_hash!r}"
                )

    steps = obj.get("steps")
    if isinstance(steps, list):
        interlock_seen = False
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            node_type = step.get("node_type")
            skill_id = step.get("skill_id")
            if node_type == "equipment_interlock" or skill_id == "equipment_interlock":
                interlock_seen = True

            station = step.get("target_station")
            station_norm = station.lower() if isinstance(station, str) else ""
            needs_interlock = (
                station_norm in C15_CONTROLLED_STATIONS
                and (
                    node_type == "manip_grasp"
                    or skill_id == "pick-and-place"
                    or step.get("interlock_required") is True
                )
            )
            if needs_interlock and not interlock_seen:
                errors.append(
                    f"steps[{idx}]: controlled station {station!r} grasp/pick-and-place "
                    "requires a preceding equipment_interlock step"
                )

            if node_type == "loop":
                params = step.get("params")
                param_iters = params.get("max_iterations") if isinstance(params, dict) else None
                if _is_non_bool_int(param_iters) and not (
                    1 <= param_iters <= C15_MAX_LOOP_ITERATIONS
                ):
                    errors.append(
                        f"steps[{idx}].params.max_iterations: {param_iters} must be in "
                        f"1..{C15_MAX_LOOP_ITERATIONS}"
                    )

    crn_gate = obj.get("crn_gate")
    if isinstance(crn_gate, dict) and obj.get("authorizes_motion") is True:
        vetoes = crn_gate.get("vetoes")
        safe_pass = crn_gate.get("safe_pass")
        gate_passed = crn_gate.get("gate_passed")
        if (
            (_is_non_bool_int(vetoes) and vetoes > 0)
            or (_is_finite_number(safe_pass) and float(safe_pass) < 1.0)
            or gate_passed is False
        ):
            errors.append(
                "authorizes_motion: cannot authorize motion when crn_gate failed or has vetoes"
            )

    return errors


def validate_skill_plan(
    obj: dict[str, Any], *, verify_canonical_hash: bool = False
) -> list[str]:
    """Validate one C15 ``skill_plan_v1`` contract payload.

    Set ``verify_canonical_hash=True`` to also assert that
    ``signature.canonical_payload_sha256`` equals
    :func:`compute_canonical_payload_sha256`.
    """
    errors = _schema_errors(obj, C15_SCHEMA_FILENAME, "validate_skill_plan")
    if isinstance(obj, dict):
        errors.extend(_c15_semantic_errors(obj, verify_canonical_hash=verify_canonical_hash))
    return errors


def _callback_url_error(url: str) -> str | None:
    if len(url) > 512:
        return f"callback_url exceeds 512 characters ({len(url)})"
    if _CONTROL_CHAR_RE.search(url) or any(c.isspace() for c in url):
        return "callback_url must not contain whitespace or control characters"
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        return f"callback_url scheme {parsed.scheme!r} must be 'http' or 'https'"
    if not parsed.netloc or not parsed.hostname:
        return f"callback_url {url!r} must include a valid host"
    return None


def _c16_semantic_errors(obj: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    _scalar_errors(obj, [], errors)

    # Branch 1: partner_task_submit
    if "event" not in obj and obj.get("schema") != "r1_rsi_case_bundle_v1":
        cb_url = obj.get("callback_url")
        if isinstance(cb_url, str):
            err = _callback_url_error(cb_url)
            if err is not None:
                errors.append(f"callback_url: {err}")
        idem = obj.get("idempotency_key")
        if isinstance(idem, str) and not _UUID_RE.match(idem):
            errors.append(f"idempotency_key: {idem!r} must be a valid RFC 4122 UUID")

    # Branch 2: partner_webhook_event
    if "event" in obj:
        occurred_at = obj.get("occurred_at")
        if isinstance(occurred_at, str):
            why = _rfc3339_calendar_error(occurred_at)
            if why is not None:
                errors.append(
                    f"occurred_at: {occurred_at!r} is not a valid RFC 3339 date-time ({why})"
                )
        event = obj.get("event")
        if event == "c2_placed_rod_ready" and obj.get("recovery_required") is True:
            errors.append(
                "recovery_required: c2_placed_rod_ready cannot set recovery_required=true"
            )
        if event == "recovery_required" and obj.get("rod_ready") is True:
            errors.append("rod_ready: recovery_required cannot report rod_ready=true")
        embedded = obj.get("rsi_case_bundle")
        if isinstance(embedded, dict) and isinstance(embedded.get("created_cst"), str):
            why = _cst_calendar_error(embedded["created_cst"])
            if why is not None:
                errors.append(
                    f"rsi_case_bundle.created_cst: {embedded['created_cst']!r} is invalid ({why})"
                )

    # Branch 3: standalone r1_rsi_case_bundle_v1
    if obj.get("schema") == "r1_rsi_case_bundle_v1":
        created_cst = obj.get("created_cst")
        if isinstance(created_cst, str):
            why = _cst_calendar_error(created_cst)
            if why is not None:
                errors.append(f"created_cst: {created_cst!r} is not a valid date-time ({why})")

    return errors


def validate_partner_task_webhook(obj: dict[str, Any]) -> list[str]:
    """Validate one C16 partner task submit, webhook event, or ``r1_rsi_case_bundle_v1``."""
    errors = _schema_errors(obj, C16_SCHEMA_FILENAME, "validate_partner_task_webhook")
    if isinstance(obj, dict):
        errors.extend(_c16_semantic_errors(obj))
    return errors


def _to_bytes(value: bytes | str) -> bytes:
    return value if isinstance(value, bytes) else value.encode("utf-8")


def sign_mnesis_webhook_payload(
    body: bytes | str,
    secret: bytes | str,
    *,
    timestamp: int | None = None,
) -> str:
    """Create an ``X-Mnesis-Signature`` header value (``t=<unix_s>,v1=<hmac_sha256>``)."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    secret_bytes = _to_bytes(secret)
    body_bytes = _to_bytes(body)
    signed_payload = f"{ts}.".encode() + body_bytes
    digest = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def verify_mnesis_signature_header(
    body: bytes | str,
    header_value: str,
    secret: bytes | str,
    *,
    tolerance_s: int | None = None,
    now: int | None = None,
) -> bool:
    """Verify an ``X-Mnesis-Signature`` header in constant time.

    Supports both ``t=<unix_s>,v1=<64-hex>`` (recommended timestamped format) and
    ``sha256=<64-hex>`` (raw body HMAC). Returns ``False`` on malformed headers,
    expired timestamps (when ``tolerance_s`` is set), or mismatched digests.
    """
    if not isinstance(header_value, str) or not header_value.strip():
        return False
    secret_bytes = _to_bytes(secret)
    body_bytes = _to_bytes(body)
    stripped = header_value.strip()

    if stripped.startswith("sha256="):
        provided = stripped[len("sha256=") :].strip().lower()
        if not _SHA256_HEX_RE.match(provided):
            return False
        expected = hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()
        return hmac.compare_digest(provided, expected)

    parts: dict[str, str] = {}
    for item in stripped.split(","):
        if "=" not in item:
            return False
        k, v = item.split("=", 1)
        parts[k.strip()] = v.strip()

    ts_str = parts.get("t")
    v1_hex = parts.get("v1", "").lower()
    if ts_str is None or not ts_str.lstrip("-").isdigit() or not _SHA256_HEX_RE.match(v1_hex):
        return False

    ts = int(ts_str)
    if tolerance_s is not None:
        current = int(time.time()) if now is None else int(now)
        if abs(current - ts) > tolerance_s:
            return False

    signed_payload = f"{ts}.".encode() + body_bytes
    expected = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(v1_hex, expected)
