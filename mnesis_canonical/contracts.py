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

Pure Python standard library at import time (``dependencies = []``). Both
:func:`validate_edge_tunnel_envelope`, :func:`validate_skill_plan`, and
:func:`validate_partner_task_webhook` validate structure and semantics in pure
stdlib even when the optional ``jsonschema`` dependency is not installed (using
``jsonschema.Draft202012Validator`` when available and a built-in Draft 2020-12
structural validator otherwise). Explicit ``validate_*_jsonschema`` helpers are
also provided when ``jsonschema`` is specifically requested.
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
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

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
_DISALLOWED_TEXT_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}\Z")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z"
)
_RFC3339_RE = re.compile(
    r"^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[Tt]([01]\d|2[0-3]):([0-5]\d):([0-5]\d)"
    r"(\.\d+)?([Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)\Z"
)
_CST_TIMESTAMP_RE = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2}) ([0-9]{2}):([0-9]{2}):([0-9]{2})\Z"
)
_SINGLE_LABEL_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_NUMERIC_SINGLE_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|[0-9]+)\Z")
_ASCII_INT_RE = re.compile(r"^-?[0-9]+\Z")
_METADATA_HOSTS = frozenset({"metadata", "metadata.google.internal"})
_LOCAL_SUFFIXES = (".local", ".lan")
_SITE_LOCAL_V4_NETS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("172.10.20.0/24"),  # Jetson Orin Wi-Fi / MNESIS_EDGE_FALLBACK_ORIN (.54)
    ipaddress.IPv4Network("172.10.30.0/24"),  # INESA R1-A7-D physical lab VLAN (.14/.15/.111-.114)
)
_ULA_V6_NET = ipaddress.IPv6Network("fc00::/7")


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


def _scalar_errors(
    node: object,
    path: list[str | int],
    errors: list[str],
    *,
    allow_multiline: Callable[[list[str | int]], bool] | None = None,
) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and _CONTROL_CHAR_RE.search(key):
                errors.append(
                    f"{_json_path([*path, key])}: control characters are not allowed in key {key!r}"
                )
            _scalar_errors(value, [*path, str(key)], errors, allow_multiline=allow_multiline)
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            _scalar_errors(value, [*path, idx], errors, allow_multiline=allow_multiline)
    elif isinstance(node, float) and not math.isfinite(node):
        errors.append(f"{_json_path(path)}: non-finite number {node!r} is not allowed")
    elif isinstance(node, str):
        pattern = (
            _DISALLOWED_TEXT_CONTROL_CHAR_RE
            if allow_multiline is not None and allow_multiline(path)
            else _CONTROL_CHAR_RE
        )
        if pattern.search(node):
            errors.append(f"{_json_path(path)}: control characters are not allowed in {node!r}")


def _is_c14_multiline_text_path(path: list[str | int], msg_type: object) -> bool:
    if len(path) >= 2 and path[0] == "payload" and path[1] == "body":
        return msg_type in ("rpc_req", "rpc_resp")
    return path == ["payload", "error"] and msg_type in ("rpc_resp", "canary_rollback")


def _is_c15_multiline_text_path(path: list[str | int]) -> bool:
    if path == ["goal"]:
        return True
    return (
        len(path) == 3
        and path[0] == "steps"
        and _is_non_bool_int(path[1])
        and path[2] == "summary"
    )


_C16_RSI_MULTILINE_PATHS = frozenset(
    {
        ("agent_repair_prompt",),
        ("human_feedback", "operator_notes"),
        ("repair_routing", "rationale"),
        ("run_snapshot", "reliability", "error_summary"),
    }
)


def _is_c16_multiline_text_path(
    path: list[str | int], *, has_event: bool, is_rsi_bundle: bool
) -> bool:
    key = tuple(path)
    if has_event:
        if key in {("error",), ("fault",)}:
            return True
        if key and key[0] == "rsi_case_bundle":
            return key[1:] in _C16_RSI_MULTILINE_PATHS
        return False
    if is_rsi_bundle:
        return key in _C16_RSI_MULTILINE_PATHS
    return False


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


def _check_strict_int(value: Any, path: str, errors: list[str]) -> None:
    if isinstance(value, float):
        errors.append(f"{path}: {value!r} must be an integer (float is not allowed)")


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _json_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    return bool(a == b)


def _matches_json_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        if isinstance(value, float):
            return math.isfinite(value) and value.is_integer()
        return False
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _resolve_json_pointer(ref: str, root: dict[str, Any]) -> dict[str, Any] | bool:
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported $ref in pure-stdlib validator: {ref!r}")
    node: Any = root
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        node = node[part]
    return node


def _collect_schema_errors(
    value: Any, schema: dict[str, Any] | bool, root: dict[str, Any], path: list[str | int]
) -> list[str]:
    sub_errors: list[str] = []
    _validate_schema_node(value, schema, root, path, sub_errors)
    return sub_errors


def _validate_schema_node(
    value: Any,
    schema: dict[str, Any] | bool,
    root: dict[str, Any],
    path: list[str | int],
    errors: list[str],
) -> None:
    if schema is True:
        return
    if schema is False:
        errors.append(f"{_json_path(path)}: {value!r} is not allowed")
        return

    ref = schema.get("$ref")
    if isinstance(ref, str):
        _validate_schema_node(value, _resolve_json_pointer(ref, root), root, path, errors)

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = [expected_type] if isinstance(expected_type, str) else list(expected_type)
        if not any(_matches_json_type(value, t) for t in allowed):
            errors.append(f"{_json_path(path)}: {value!r} is not of type {expected_type!r}")

    if "const" in schema and not _json_equal(value, schema["const"]):
        errors.append(f"{_json_path(path)}: {schema['const']!r} was expected")

    if "enum" in schema and not any(_json_equal(value, item) for item in schema["enum"]):
        errors.append(f"{_json_path(path)}: {value!r} is not one of {schema['enum']!r}")

    if isinstance(value, str):
        min_len = schema.get("minLength")
        if min_len is not None and len(value) < min_len:
            errors.append(f"{_json_path(path)}: {value!r} is too short (minLength={min_len})")
        max_len = schema.get("maxLength")
        if max_len is not None and len(value) > max_len:
            errors.append(f"{_json_path(path)}: {value!r} is too long (maxLength={max_len})")
        pattern = schema.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, value) is None:
            errors.append(f"{_json_path(path)}: {value!r} does not match {pattern!r}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(
                f"{_json_path(path)}: {value} is less than the minimum of {schema['minimum']}"
            )
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(
                f"{_json_path(path)}: {value} is greater than "
                f"the maximum of {schema['maximum']}"
            )
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(
                f"{_json_path(path)}: {value} must be > {schema['exclusiveMinimum']}"
            )
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(
                f"{_json_path(path)}: {value} must be < {schema['exclusiveMaximum']}"
            )

    if isinstance(value, dict):
        for req_key in schema.get("required", ()):
            if req_key not in value:
                errors.append(f"{_json_path(path)}: {req_key!r} is a required property")
        props = schema.get("properties", {})
        for prop_key, subschema in props.items():
            if prop_key in value:
                _validate_schema_node(value[prop_key], subschema, root, [*path, prop_key], errors)
        if "additionalProperties" in schema:
            addl = schema["additionalProperties"]
            known = set(props.keys())
            if addl is False:
                extra = sorted(str(k) for k in value if k not in known)
                if extra:
                    errors.append(
                        f"{_json_path(path)}: Additional properties are not allowed "
                        f"({', '.join(extra)} were unexpected)"
                    )
            elif isinstance(addl, dict):
                for k, v in value.items():
                    if k not in known:
                        _validate_schema_node(v, addl, root, [*path, str(k)], errors)

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(
                f"{_json_path(path)}: array has too few items (minItems={schema['minItems']})"
            )
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(
                f"{_json_path(path)}: array has too many items (maxItems={schema['maxItems']})"
            )
        if schema.get("uniqueItems") is True:
            for i in range(len(value)):
                if any(_json_equal(value[i], value[j]) for j in range(i + 1, len(value))):
                    errors.append(f"{_json_path(path)}: array items must be unique")
                    break
        items_schema = schema.get("items")
        if isinstance(items_schema, dict):
            for idx, item in enumerate(value):
                _validate_schema_node(item, items_schema, root, [*path, idx], errors)
        contains_schema = schema.get("contains")
        if isinstance(contains_schema, dict):
            if not any(
                not _collect_schema_errors(item, contains_schema, root, [*path, idx])
                for idx, item in enumerate(value)
            ):
                errors.append(f"{_json_path(path)}: array does not contain a matching item")

    for sub in schema.get("allOf", ()):
        _validate_schema_node(value, sub, root, path, errors)

    if "anyOf" in schema:
        if not any(not _collect_schema_errors(value, sub, root, path) for sub in schema["anyOf"]):
            errors.append(
                f"{_json_path(path)}: {value!r} is not valid under any of the given schemas"
            )

    if "oneOf" in schema:
        matched = sum(
            1 for sub in schema["oneOf"] if not _collect_schema_errors(value, sub, root, path)
        )
        if matched != 1:
            errors.append(
                f"{_json_path(path)}: {value!r} must match exactly one schema (matched {matched})"
            )

    if "not" in schema:
        if not _collect_schema_errors(value, schema["not"], root, path):
            errors.append(f"{_json_path(path)}: {value!r} matches forbidden 'not' schema")

    if "if" in schema:
        if not _collect_schema_errors(value, schema["if"], root, path):
            if "then" in schema:
                _validate_schema_node(value, schema["then"], root, path, errors)
        elif "else" in schema:
            _validate_schema_node(value, schema["else"], root, path, errors)


def _pure_stdlib_schema_errors(obj: Any, schema: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    _validate_schema_node(obj, schema, schema, [], errors)
    return errors


def _jsonschema_errors(obj: Any, schema_filename: str, caller_name: str) -> list[str]:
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


def _schema_errors(obj: Any, schema_filename: str, caller_name: str) -> list[str]:
    try:
        return _jsonschema_errors(obj, schema_filename, caller_name)
    except RuntimeError:
        return _pure_stdlib_schema_errors(obj, _load_schema_cached(schema_filename))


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
        if not (port_str.isascii() and port_str.isdigit()):
            return f"local_authority {authority!r} has non-numeric port {port_str!r}"
        try:
            port = int(port_str)
        except ValueError:
            return f"local_authority {authority!r} has invalid port {port_str!r}"
        if not (1 <= port <= 65535):
            return f"local_authority {authority!r} port {port} is outside 1..65535"

    if not host:
        return f"local_authority {authority!r} has empty host"

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        lowered = host.lower()
        if lowered in _METADATA_HOSTS:
            return (
                f"local_authority {authority!r} must resolve to loopback, RFC1918 LAN IP, "
                "localhost, or .local/.lan hostname (public/metadata hosts forbidden)"
            )
        if lowered == "localhost":
            return None
        if any(
            lowered.endswith(suffix) and len(lowered) > len(suffix) for suffix in _LOCAL_SUFFIXES
        ):
            labels = lowered.split(".")
            if all(_SINGLE_LABEL_HOST_RE.match(lbl) for lbl in labels):
                return None
        if _SINGLE_LABEL_HOST_RE.match(lowered) and not _NUMERIC_SINGLE_LABEL_RE.match(lowered):
            return None
        return (
            f"local_authority {authority!r} must resolve to loopback, RFC1918 LAN IP, "
            "localhost, or .local/.lan hostname (public/metadata hosts forbidden)"
        )

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return f"local_authority {authority!r} forbids link-local, multicast, or unspecified IPs"
    if ip.is_loopback:
        return None
    if ip.is_reserved:
        return f"local_authority {authority!r} forbids reserved IPs"
    if isinstance(ip, ipaddress.IPv4Address) and any(ip in net for net in _SITE_LOCAL_V4_NETS):
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip in _ULA_V6_NET:
        return None
    return f"local_authority {authority!r} must be loopback or RFC1918 LAN IP"


def _is_bad_rpc_path(req_path: str) -> bool:
    def _check_candidate(candidate: str) -> bool:
        if (
            not candidate.startswith("/")
            or candidate.startswith("//")
            or "://" in candidate
            or "\\" in candidate
            or bool(_CONTROL_CHAR_RE.search(candidate))
        ):
            return True
        path_part = candidate.split("#", 1)[0].split("?", 1)[0]
        return any(seg in ("..", ".") for seg in re.split(r"[;/]", path_part))

    if _check_candidate(req_path):
        return True
    candidate = req_path
    for _ in range(8):
        next_candidate = unquote(candidate)
        if _check_candidate(next_candidate):
            return True
        if next_candidate == candidate:
            return False
        candidate = next_candidate
    return unquote(candidate) != candidate


def _c14_semantic_errors(obj: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    msg_type = obj.get("type")
    _scalar_errors(
        obj,
        [],
        errors,
        allow_multiline=lambda p: _is_c14_multiline_text_path(p, msg_type),
    )

    _check_strict_int(obj.get("seq"), "seq", errors)
    _check_strict_int(obj.get("ts_ns"), "ts_ns", errors)

    payload = obj.get("payload")
    if not isinstance(payload, dict):
        return errors

    if msg_type == "manifest_sync":
        _check_strict_int(payload.get("manifest_version"), "payload.manifest_version", errors)
        _check_strict_int(payload.get("generated_at_ns"), "payload.generated_at_ns", errors)
        devices = payload.get("devices")
        if isinstance(devices, list):
            seen_ids: set[str] = set()
            for idx, entry in enumerate(devices):
                if not isinstance(entry, dict):
                    continue
                _check_strict_int(entry.get("port"), f"payload.devices[{idx}].port", errors)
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
        _check_strict_int(payload.get("timeout_ms"), "payload.timeout_ms", errors)
        req_path = payload.get("path")
        if isinstance(req_path, str) and _is_bad_rpc_path(req_path):
            errors.append(
                f"payload.path: {req_path!r} must be a relative path starting with '/' "
                "without '//', '://', '\\\\', or '.'/'..' traversal segments"
            )

    elif msg_type == "rpc_resp":
        _check_strict_int(payload.get("status"), "payload.status", errors)

    elif msg_type == "telemetry_batch":
        _check_strict_int(payload.get("dropped_count"), "payload.dropped_count", errors)
        wal_first = payload.get("wal_first_seq")
        wal_last = payload.get("wal_last_seq")
        _check_strict_int(wal_first, "payload.wal_first_seq", errors)
        _check_strict_int(wal_last, "payload.wal_last_seq", errors)
        if (
            _is_finite_number(wal_first)
            and _is_finite_number(wal_last)
            and wal_first > wal_last
        ):
            errors.append(
                f"payload.wal_last_seq: {wal_last} must be >= wal_first_seq ({wal_first})"
            )
        records = payload.get("records")
        if isinstance(records, list):
            for idx, rec in enumerate(records):
                if isinstance(rec, dict):
                    _check_strict_int(
                        rec.get("recorded_at_ns"),
                        f"payload.records[{idx}].recorded_at_ns",
                        errors,
                    )

    elif msg_type == "estop_broadcast":
        _check_strict_int(payload.get("issued_at_ns"), "payload.issued_at_ns", errors)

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
            expected_within = elapsed <= sla_limit
            if within_sla is not expected_within:
                errors.append(
                    f"payload.within_sla_30s: expected {expected_within} for "
                    f"elapsed_s={elapsed} vs sla_limit_s={sla_limit}"
                )

    return errors


def validate_edge_tunnel_envelope(obj: dict[str, Any]) -> list[str]:
    """Validate one C14 cloud-edge WSS mTLS tunnel envelope.

    Returns ALL validation errors (empty list = valid), each prefixed with the
    offending JSON path. Works with pure Python stdlib when ``jsonschema`` is
    not installed.
    """
    errors = _schema_errors(obj, C14_SCHEMA_FILENAME, "validate_edge_tunnel_envelope")
    if isinstance(obj, dict):
        errors.extend(_c14_semantic_errors(obj))
    return errors


def validate_edge_tunnel_envelope_jsonschema(obj: dict[str, Any]) -> list[str]:
    """Validate one C14 envelope via the optional ``jsonschema`` dependency.

    Raises ``RuntimeError`` if ``jsonschema`` is not installed.
    """
    errors = _jsonschema_errors(
        obj, C14_SCHEMA_FILENAME, "validate_edge_tunnel_envelope_jsonschema"
    )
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
    _scalar_errors(obj, [], errors, allow_multiline=_is_c15_multiline_text_path)

    created = obj.get("created_at_ns")
    expires = obj.get("expires_at_ns")
    _check_strict_int(created, "created_at_ns", errors)
    _check_strict_int(expires, "expires_at_ns", errors)
    if (
        _is_finite_number(created)
        and _is_finite_number(expires)
        and expires <= created
    ):
        errors.append(
            f"expires_at_ns: {expires} must be strictly greater than created_at_ns ({created})"
        )

    sig = obj.get("signature")
    if isinstance(sig, dict):
        _check_strict_int(sig.get("signed_at_ns"), "signature.signed_at_ns", errors)
        signed_at = sig.get("signed_at")
        if isinstance(signed_at, str):
            why = _rfc3339_calendar_error(signed_at)
            if why is not None:
                errors.append(
                    f"signature.signed_at: {signed_at!r} is not a valid RFC 3339 date-time ({why})"
                )
        if verify_canonical_hash:
            declared_hash = sig.get("canonical_payload_sha256")
            try:
                expected_hash = compute_canonical_payload_sha256(obj)
            except (TypeError, ValueError) as exc:
                errors.append(
                    f"signature.canonical_payload_sha256: cannot compute canonical payload "
                    f"digest ({exc})"
                )
            else:
                if isinstance(declared_hash, str) and declared_hash != expected_hash:
                    errors.append(
                        f"signature.canonical_payload_sha256: {declared_hash!r} does not match "
                        f"computed canonical payload digest {expected_hash!r}"
                    )

    if obj.get("mode") == "dry_run" and obj.get("authorizes_motion") is True:
        errors.append("authorizes_motion: mode 'dry_run' cannot set authorizes_motion=true")

    plan_station = obj.get("target_station")
    plan_station_stripped = ""
    if isinstance(plan_station, str):
        plan_station_stripped = plan_station.strip()
        if plan_station != plan_station_stripped:
            errors.append(
                f"target_station: {plan_station!r} must not have leading or trailing whitespace"
            )
    plan_station_norm = plan_station_stripped.lower()

    steps = obj.get("steps")
    if isinstance(steps, list):
        interlocked_stations: set[str] = set()
        any_interlock_seen = False
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            if "max_iterations" in step:
                _check_strict_int(step["max_iterations"], f"steps[{idx}].max_iterations", errors)

            node_type = step.get("node_type")
            skill_id = step.get("skill_id")
            raw_station = step.get("target_station")
            raw_station_stripped = ""
            if isinstance(raw_station, str):
                raw_station_stripped = raw_station.strip()
                if raw_station != raw_station_stripped:
                    errors.append(
                        f"steps[{idx}].target_station: {raw_station!r} must not have "
                        "leading or trailing whitespace"
                    )
            effective_station = (
                raw_station_stripped
                if raw_station_stripped
                else (plan_station_stripped if plan_station_stripped else None)
            )
            station_norm = (
                effective_station.lower()
                if isinstance(effective_station, str)
                else plan_station_norm
            )

            if node_type == "equipment_interlock" or skill_id == "equipment_interlock":
                any_interlock_seen = True
                if station_norm:
                    interlocked_stations.add(station_norm)

            interlock_flag = step.get("interlock_required") is True
            needs_interlock = interlock_flag or (
                station_norm in C15_CONTROLLED_STATIONS
                and (node_type == "manip_grasp" or skill_id == "pick-and-place")
            )
            if needs_interlock:
                if station_norm and station_norm not in interlocked_stations:
                    errors.append(
                        f"steps[{idx}]: controlled station {effective_station!r} "
                        "grasp/pick-and-place or interlock_required=true step "
                        "requires a preceding equipment_interlock step for that station"
                    )
                elif not station_norm and not any_interlock_seen:
                    errors.append(
                        f"steps[{idx}]: step with interlock_required=true "
                        "requires a preceding equipment_interlock step"
                    )

            if node_type == "loop":
                has_step_iters = "max_iterations" in step
                params = step.get("params")
                has_param_iters = isinstance(params, dict) and "max_iterations" in params
                if not has_step_iters and not has_param_iters:
                    errors.append(
                        f"steps[{idx}].max_iterations: loop step requires integer "
                        f"max_iterations in 1..{C15_MAX_LOOP_ITERATIONS}"
                    )
                if has_step_iters:
                    step_iters = step["max_iterations"]
                    if not _is_non_bool_int(step_iters) or not (
                        1 <= step_iters <= C15_MAX_LOOP_ITERATIONS
                    ):
                        errors.append(
                            f"steps[{idx}].max_iterations: {step_iters!r} must be an integer "
                            f"in 1..{C15_MAX_LOOP_ITERATIONS}"
                        )
                if has_param_iters:
                    param_iters = params["max_iterations"]
                    if not _is_non_bool_int(param_iters) or not (
                        1 <= param_iters <= C15_MAX_LOOP_ITERATIONS
                    ):
                        errors.append(
                            f"steps[{idx}].params.max_iterations: {param_iters!r} must be an "
                            f"integer in 1..{C15_MAX_LOOP_ITERATIONS}"
                        )

    safety_bounds = obj.get("safety_bounds")
    if isinstance(safety_bounds, dict):
        _check_strict_int(
            safety_bounds.get("cmd_timeout_ms"), "safety_bounds.cmd_timeout_ms", errors
        )

    crn_gate = obj.get("crn_gate")
    if obj.get("mode") == "hardware" and not isinstance(crn_gate, dict):
        errors.append("crn_gate: required object when mode is 'hardware'")
    if isinstance(crn_gate, dict):
        episodes = crn_gate.get("episodes")
        vetoes = crn_gate.get("vetoes")
        _check_strict_int(episodes, "crn_gate.episodes", errors)
        _check_strict_int(vetoes, "crn_gate.vetoes", errors)
        if obj.get("authorizes_motion") is True:
            safe_pass = crn_gate.get("safe_pass")
            gate_passed = crn_gate.get("gate_passed")
            if (
                (_is_finite_number(vetoes) and vetoes > 0)
                or (_is_finite_number(safe_pass) and safe_pass < 1.0)
                or gate_passed is False
            ):
                errors.append(
                    "authorizes_motion: cannot authorize motion when crn_gate failed "
                    "or has vetoes"
                )

    flow_validation = obj.get("flow_validation")
    if isinstance(flow_validation, dict):
        _check_strict_int(
            flow_validation.get("max_loop_iterations"),
            "flow_validation.max_loop_iterations",
            errors,
        )

    return errors


def validate_skill_plan(
    obj: dict[str, Any], *, verify_canonical_hash: bool = False
) -> list[str]:
    """Validate one C15 ``skill_plan_v1`` contract payload.

    Works with pure Python stdlib when ``jsonschema`` is not installed.
    Set ``verify_canonical_hash=True`` to also assert that
    ``signature.canonical_payload_sha256`` equals
    :func:`compute_canonical_payload_sha256`.
    """
    errors = _schema_errors(obj, C15_SCHEMA_FILENAME, "validate_skill_plan")
    if isinstance(obj, dict):
        errors.extend(_c15_semantic_errors(obj, verify_canonical_hash=verify_canonical_hash))
    return errors


def validate_skill_plan_jsonschema(
    obj: dict[str, Any], *, verify_canonical_hash: bool = False
) -> list[str]:
    """Validate one C15 ``skill_plan_v1`` payload via the optional ``jsonschema`` dependency.

    Raises ``RuntimeError`` if ``jsonschema`` is not installed.
    """
    errors = _jsonschema_errors(obj, C15_SCHEMA_FILENAME, "validate_skill_plan_jsonschema")
    if isinstance(obj, dict):
        errors.extend(_c15_semantic_errors(obj, verify_canonical_hash=verify_canonical_hash))
    return errors


def _callback_url_error(url: str) -> str | None:
    if len(url) > 512:
        return f"callback_url exceeds 512 characters ({len(url)})"
    if _CONTROL_CHAR_RE.search(url) or any(c.isspace() for c in url):
        return "callback_url must not contain whitespace or control characters"
    try:
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        return f"callback_url {url!r} is malformed ({exc})"
    if scheme not in ("http", "https"):
        return f"callback_url scheme {parsed.scheme!r} must be 'http' or 'https'"
    if not netloc or not hostname:
        return f"callback_url {url!r} must include a valid host"
    host_port = netloc.rsplit("@", 1)[-1]
    has_colon_after_host = (
        ":" in host_port.split("]", 1)[1]
        if host_port.startswith("[") and "]" in host_port
        else ":" in host_port
    )
    if port is not None:
        if not (1 <= port <= 65535):
            return f"callback_url {url!r} port {port} is outside 1..65535"
    elif has_colon_after_host:
        return f"callback_url {url!r} has an empty or invalid port"
    return None


def _check_c16_rsi_bundle_ints(
    bundle: dict[str, Any], prefix: str, errors: list[str]
) -> None:
    snap = bundle.get("run_snapshot")
    if isinstance(snap, dict):
        _check_strict_int(snap.get("seq_no"), f"{prefix}run_snapshot.seq_no", errors)
        rel = snap.get("reliability")
        if isinstance(rel, dict):
            _check_strict_int(
                rel.get("watchdog_stall_20s_count"),
                f"{prefix}run_snapshot.reliability.watchdog_stall_20s_count",
                errors,
            )
            _check_strict_int(
                rel.get("auto_recover_count"),
                f"{prefix}run_snapshot.reliability.auto_recover_count",
                errors,
            )
    media = bundle.get("media_attachments")
    if isinstance(media, list):
        for idx, item in enumerate(media):
            if isinstance(item, dict):
                _check_strict_int(
                    item.get("size_bytes"), f"{prefix}media_attachments[{idx}].size_bytes", errors
                )
    seed = bundle.get("sim_counterfactual_seed")
    if isinstance(seed, dict):
        _check_strict_int(
            seed.get("crn_episodes"), f"{prefix}sim_counterfactual_seed.crn_episodes", errors
        )
        gate = seed.get("gate")
        if isinstance(gate, dict):
            _check_strict_int(
                gate.get("vetoes_max"), f"{prefix}sim_counterfactual_seed.gate.vetoes_max", errors
            )


def _c16_semantic_errors(obj: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    has_event = "event" in obj
    is_rsi_bundle = obj.get("schema") == "r1_rsi_case_bundle_v1"
    _scalar_errors(
        obj,
        [],
        errors,
        allow_multiline=lambda p: _is_c16_multiline_text_path(
            p, has_event=has_event, is_rsi_bundle=is_rsi_bundle
        ),
    )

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
        _check_strict_int(obj.get("ts_ns"), "ts_ns", errors)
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
        if event == "task_completed":
            if obj.get("task_state") not in ("completed", "SUCCEEDED"):
                errors.append(
                    "task_state: task_completed requires task_state in ('completed', 'SUCCEEDED')"
                )
            if "recovery_required" in obj and obj.get("recovery_required") is not False:
                errors.append(
                    "recovery_required: task_completed requires "
                    "recovery_required=false when present"
                )
            if "error_code" in obj and obj.get("error_code") is not None:
                errors.append("error_code: task_completed requires error_code=null when present")
        if event == "recovery_required":
            if obj.get("rod_ready") is True:
                errors.append("rod_ready: recovery_required cannot report rod_ready=true")
            if obj.get("task_state") in ("completed", "SUCCEEDED"):
                errors.append(
                    "task_state: recovery_required cannot report completed or SUCCEEDED task_state"
                )
        embedded = obj.get("rsi_case_bundle")
        if isinstance(embedded, dict):
            _check_c16_rsi_bundle_ints(embedded, "rsi_case_bundle.", errors)
            if isinstance(embedded.get("created_cst"), str):
                why = _cst_calendar_error(embedded["created_cst"])
                if why is not None:
                    errors.append(
                        f"rsi_case_bundle.created_cst: {embedded['created_cst']!r} "
                        f"is invalid ({why})"
                    )

    # Branch 3: standalone r1_rsi_case_bundle_v1
    if obj.get("schema") == "r1_rsi_case_bundle_v1":
        _check_c16_rsi_bundle_ints(obj, "", errors)
        created_cst = obj.get("created_cst")
        if isinstance(created_cst, str):
            why = _cst_calendar_error(created_cst)
            if why is not None:
                errors.append(f"created_cst: {created_cst!r} is not a valid date-time ({why})")

    return errors


def validate_partner_task_webhook(obj: dict[str, Any]) -> list[str]:
    """Validate one C16 partner task submit, webhook event, or ``r1_rsi_case_bundle_v1``.

    Works with pure Python stdlib when ``jsonschema`` is not installed.
    """
    errors = _schema_errors(obj, C16_SCHEMA_FILENAME, "validate_partner_task_webhook")
    if isinstance(obj, dict):
        errors.extend(_c16_semantic_errors(obj))
    return errors


def validate_partner_task_webhook_jsonschema(obj: dict[str, Any]) -> list[str]:
    """Validate one C16 payload via the optional ``jsonschema`` dependency.

    Raises ``RuntimeError`` if ``jsonschema`` is not installed.
    """
    errors = _jsonschema_errors(
        obj, C16_SCHEMA_FILENAME, "validate_partner_task_webhook_jsonschema"
    )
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
    secret_bytes = _to_bytes(secret)
    if not secret_bytes:
        raise ValueError("secret must not be empty")
    if isinstance(timestamp, bool):
        raise ValueError("timestamp must be an int, not bool")
    ts = int(time.time()) if timestamp is None else int(timestamp)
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

    Supports ``t=<unix_s>,v1=<64-hex>`` (recommended timestamped format) and
    untimestamped ``sha256=<64-hex>`` (allowed only when ``tolerance_s is None``).
    Returns ``False`` on empty secrets, malformed headers, expired timestamps
    (when ``tolerance_s`` is set), or mismatched digests.
    """
    if not isinstance(header_value, str) or not header_value.strip():
        return False
    if _CONTROL_CHAR_RE.search(header_value):
        return False
    secret_bytes = _to_bytes(secret)
    if not secret_bytes:
        return False
    body_bytes = _to_bytes(body)
    stripped = header_value.strip()

    if stripped.startswith("sha256="):
        if tolerance_s is not None:
            return False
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
    if ts_str is None or not _ASCII_INT_RE.fullmatch(ts_str) or not _SHA256_HEX_RE.match(v1_hex):
        return False

    try:
        ts = int(ts_str)
    except ValueError:
        return False

    if tolerance_s is not None:
        current = int(time.time()) if now is None else int(now)
        if abs(current - ts) > tolerance_s:
            return False

    signed_payload = f"{ts}.".encode() + body_bytes
    expected = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(v1_hex, expected)
