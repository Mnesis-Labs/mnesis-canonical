# INESA Fixed-Station Execution, Interlock & Evidence Bundle Proposal (v0.7 Draft)

> **Status: PROPOSAL ONLY — NOT RATIFIED, NOT IN `contracts/contracts.lock`.**
>
> This document records a candidate `v0.7` contract design for cross-repo
> review (`Parthenon` `CONTRACT-CHANGE-920`). It does **not** alter any active
> schema, package export (`mnesis_canonical/__init__.py` slim-1 freeze, `#163`),
> `contracts/contracts.lock`, or package version (remains `0.6.1`). Implementation,
> JSON Schema additions, lock regeneration, consumer sync, and the `0.7.0` bump
> wait for formal ratification following [`CONTRACTS.md`](../CONTRACTS.md) §变更流程.

## Background & Prerequisite

Derived from the INESA (上海仪电科学仪器 / 雷磁 Leici) Phase 2 fixed-station
audit (`Parthenon` `research/orca-leici-phase2/`, `HARDWARE-OPERATIONS.md`
§6.7 / §6.7.1) and cross-repo failure modes:

- Command acceptance, physical execution, and post-release achievement were
  conflated (`preview_ok ≠ executed ≠ achieved`, `interlock_permitted ≠ outcome_achieved`).
- Video/trace replays (`qpos_replay`) were at risk of being mistaken for live
  physics experiments (`physics_sim`), and cumulative contact history falsely
  masked final loss of end-stop seating (`8,014` total / `7,430` longest / `0` final
  contiguous steps in the INESA docking counterexample).
- Hardware stage labels drifted between `H0→H4` and `H0→H6` across documents.
- **Prerequisite addressed on this local branch (pending push/merge to `origin/main`):** `mnesis-canonical#152` (`CONTRACTS.md` C8 section
  previously stated `0=闭合，1=张开`). Canonical gripper polarity is uniformly
  `0.0` = fully open, `1.0` = fully closed across `action.gripper`,
  `observation.gripper[.left|.right]`, and C3 `arms[].gripper`
  (`SPEC.md` §Gripper channel).

---

## Proposed Enums (Candidate `v0.7`)

### Core Lifecycle & Bundle Enums

| Enum | Values | Semantics |
|---|---|---|
| `ExecutionStage` | `preview_ok \| executed \| achieved` | Coarse monotonic milestone label; downstream gates MUST NOT promote `preview_ok` to `executed`, or `executed` to `achieved`, without backing fields below |
| `run_kind` | `physics_sim \| qpos_replay \| hw_readonly_h0 \| hw_motion_h1_h4` | Evidence bundle execution class. `qpos_replay` is non-authoritative replay; `hw_readonly_h0` is read-only preflight (`motion_authorized: false`); `hw_motion_h1_h4` requires explicit H1–H4 gate progression (mapping to `HardwareGateStage` below) |

### Orthogonal Accounting & Epistemic Enums

```json
{
  "EvidenceTier": ["source_fact", "vendor_claim", "design_assumption", "measured_sim", "measured_hw", "NOT_RUN"],
  "EvidenceKind": ["physics_sim", "qpos_replay", "analytical_model", "hw_telemetry", "hw_metrology"],
  "PreviewStatus": ["NOT_RUN", "OK", "FAILED"],
  "ExecStatus": ["NOT_RUN", "SKIPPED_NO_EXECUTOR", "DISPATCHED", "EXECUTED", "FAULTED"],
  "AchievedStatus": ["NOT_RUN", "UNKNOWN", "ACHIEVED", "FAILED_TOLERANCE", "FAILED_STABILITY", "FAILED_CONTACT"],
  "CapState": ["unknown", "open_no_cap", "open_verified", "capped", "septum_closed"],
  "TruthSource": ["external_metrology", "calibrated_camera_target", "laser_displacement", "total_station", "sim_truth_offline_only", "amr_odometry_non_authoritative"],
  "DockSource": ["plc_io", "amr_sdk", "sim_contact", "sim_oracle"],
  "HardwareGateStage": ["H0_READONLY", "H1_STOP_CHAIN", "H2_SINGLE_AXIS_JOG", "H3_STATION_METROLOGY", "H4_SINGLE_STATION_VESSEL", "H5_CHASSIS_SHORT_RANGE", "H6_MULTI_STATION_TASK"]
}
```

> **Stage numbering note:** `run_kind: "hw_motion_h1_h4"` groups the core
> fixed-station physical gates (`H1` stop-chain through `H4` single-station
> vessel task). When chassis short-range (`H5`) or multi-station task runs
> (`H6`) are ratified, `hardware_gate_stage` carries the exact stage ID so
> `H0→H4` and `H0→H6` schedules do not collide.

---

## Proposed Record Schemas

### 1. `ExecutionStage` & `TaskEventRecord` (`mnesis.task-event/v1`)

Decouples preview, online permission, execution, and independent post-release
verification so a missing executor or skipped observation can never report `PASS`.

| Field | Type / Constraint | Notes |
|---|---|---|
| `schema` | `const "mnesis.task-event/v1"` | Record discriminator |
| `run_id`, `sample_id`, `station_id` | `str` | Correlation IDs |
| `command_id` | `str` | Idempotency key; timeout queries status instead of re-starting work |
| `state` | `str` | `TaskSupervisor` FSM state |
| `execution_stage` | `ExecutionStage` | `preview_ok \| executed \| achieved` (derived cap; see C4) |
| `preview_status` | `PreviewStatus` | `NOT_RUN \| OK \| FAILED` |
| `interlock_permitted` | `bool` | Online observable inputs ONLY — never offline pose truth |
| `exec_status` | `ExecStatus` | `NOT_RUN \| SKIPPED_NO_EXECUTOR \| DISPATCHED \| EXECUTED \| FAULTED` |
| `achieved_status` | `AchievedStatus` | `NOT_RUN \| UNKNOWN \| ACHIEVED \| FAILED_TOLERANCE \| FAILED_STABILITY \| FAILED_CONTACT` |
| `timestamp_utc` | RFC 3339 `str` | Event timestamp |
| `source` | `DockSource \| "supervisor" \| "instrument_sim" \| "instrument_hw"` | Producer identity |
| `config_hash`, `model_hash` | hex SHA-256 `str` | Exact config & asset binding |
| `observation_age_s` | finite `float >= 0` | Loop input freshness |
| `max_observation_age_s` | finite `float > 0` | Hard freshness ceiling |
| `latched_stop` | `bool` | Fault latch; clearing requires explicit human reset + full re-preflight |
| `cap_state` | `CapState` | Gates pouring (`open_verified` required) |
| `units` | `{"length": "m", "angle": "rad"}` | Mandatory explicit SI units |
| `failure_reason` | `str \| null` | Machine-readable failure code when not passing |

Separate cycle booleans (never rolled up into `all_client_operations_complete`
when any required branch is simulated or unimplemented): `transport_pass`,
`contact_valid`, `pour_verified`, `instrument_verified`,
`all_client_operations_complete`.

### 2. `EvidenceBundleManifest` (`mnesis.evidence-manifest/v1`)

Reproducible single-command bundle manifest covering `scene.xml` / USD ref,
controller/config snapshot, `result.json`, `trace.json.gz`, and file hashes.

| Field | Type / Constraint | Notes |
|---|---|---|
| `schema` | `const "mnesis.evidence-manifest/v1"` | Manifest discriminator |
| `run_id` | `str` | Unique bundle ID |
| `code_commit` | `^[0-9a-f]{7,40}$` | Primary execution repo commit SHA |
| `git_commits` | `{parthenon, ambrosia, daedalus, canonical}` | Pinned commit SHAs (`null` when unattached/unknown) |
| `config_hash` | hex SHA-256 `str` | Non-empty config digest |
| `run_kind` | `physics_sim \| qpos_replay \| hw_readonly_h0 \| hw_motion_h1_h4` | Execution class |
| `hardware_gate_stage` | `HardwareGateStage \| null` | Exact `H0`–`H6` gate when `run_kind` starts with `hw_` |
| `evidence_tier` | `EvidenceTier` | Epistemic classification (`NOT_RUN` stays `NOT_RUN`) |
| `evidence_kind` | `EvidenceKind` | Artifact class (`physics_sim \| qpos_replay \| analytical_model \| hw_telemetry \| hw_metrology`) |
| `execution_stage` | `ExecutionStage` | Constrained by anti-promotion guards (see C2–C4, C11) |
| `replay_source_run_id` | `str \| null` | **Required non-null** iff `evidence_kind == "qpos_replay"` (or `run_kind == "qpos_replay"`) |
| `negative_controls[]` | `list[object]` | Non-empty counterfactual fault runs retained alongside positives: `{name, expected_fail, actual_passed, exit_code, rejection_reason}` (optional failure-code metadata such as `case_id` / `expected_failure_code` / `actual_failure_code` may be added on ratification) |
| `runtime_versions` | `dict[str, str]` | e.g., `mujoco`, `python` |
| `seed` | `int \| str \| null` | Perturbation seed (plus description if used) |
| `files_sha256` | `dict[relpath, sha256]` | Integrity map for every bundle artifact |
| `physics_invariants` | `{neq, nmocap, collision_masks_unchanged, collision_toggled, floor_dynamic, private_ik_isolated}` | Required for `physics_sim` (`neq == 0`, `nmocap == 0`, `collision_masks_unchanged == true`, `collision_toggled == false`, `floor_dynamic == false`) |
| `outcome_gates` | `{transport_pass, contact_valid, pour_verified, instrument_verified, all_client_operations_complete}` | Independent orthogonal booleans |
| `pour_tracer_only` | `bool` (optional) | When `true`, `liquid_simulated` MUST be `false` |
| `liquid_simulated` | `bool` (optional) | Rigid tracer particles ≠ CFD liquid simulation |
| `splat_metrics` | `object` (optional) | For 3DGS/reconstruction bundles: `{in_front_of_camera_ratio, fov_fallback_silent, gaussians_total}` (`ratio >= 0.5`, `fov_fallback_silent == false`, `gaussians_total > 0`) |
| `assumptions[]`, `scope_exclusions[]` | `list[str]` | Explicit non-claims (e.g., `liquid_simulated=false`) |
| `motion_authorized` | `bool` | **MUST be `false`** for `hw_readonly_h0`, `physics_sim`, and `qpos_replay` |

### 3. `StationDockingInterlock` (`mnesis.dock-interlock/v1`)

Fail-closed online docking & manipulation permission snapshot.

| Field | Type / Constraint | Notes |
|---|---|---|
| `schema` | `const "mnesis.dock-interlock/v1"` | Snapshot discriminator |
| `station_id`, `datum_version`, `calibration_hash` | `str` | Station & calibration binding |
| `initial_capture_permitted` | `bool` | Within mechanical capture envelope |
| `preload_active` | `bool` | Axial seating preload actively retained |
| `seat_contact_current` | `bool` | End-stop seat contact active on current tick |
| `final_contiguous_seat_ms` | `int >= 0` | Trailing contiguous contact duration ending at current tick (**never** cumulative historical ticks) |
| `min_contiguous_seat_ms` | `int > 0` | Threshold (default `200` ms per INESA docking bench) |
| `lock_seat_sensor` | `bool` | Independent physical seat/lock sensor |
| `chassis_stationary` | `bool` | Zero-velocity check before manipulation |
| `estop_armed` | `bool` | Must be `false` to permit motion |
| `observation_age_s`, `max_observation_age_s` | finite floats | `0 <= observation_age_s <= max_observation_age_s` |
| `source` | `DockSource` | `plc_io \| amr_sdk \| sim_contact \| sim_oracle` |
| `interlock_permitted` | `bool` | Evaluated strictly from online observables above |
| `offline_score_excluded_from_permission` | `const true` | Invariant excluding offline pose error / simulator truth from online permission |

Hard fail-closed gate equations (evaluated every tick; `None`, `NaN`, `Inf`, or
stale input denies permission):

- `permit_drive = arm_stowed ∧ dock_unlocked ∧ (not estop_armed) ∧ deadman_ok ∧ depth_guard_enabled ∧ (observation_age_s <= max_observation_age_s) ∧ (not latched_stop)`
- `permit_manipulate = chassis_stationary ∧ (station_id == expected_station_id) ∧ initial_capture_permitted ∧ preload_active ∧ (final_contiguous_seat_ms >= min_contiguous_seat_ms) ∧ lock_seat_sensor ∧ (not estop_armed) ∧ (observation_age_s <= max_observation_age_s) ∧ overcurrent_guard_ok ∧ (not latched_stop)`
- `permit_pour = permit_manipulate ∧ (cap_state == "open_verified") ∧ sink_target_available ∧ waste_capacity_ok`

Companion records tracked in the same `Parthenon` proposal for follow-up
ratification: `PlacementOutcome` (`mnesis.placement-outcome/v1`, recording
independent `truth_source` vs `estimator_source`, `stable_seconds >= 2.0`,
`pad_sides_after_release == 0`, and derived `permitted_but_out_of_tol`) and
`ReadonlyPreflightReport` (`mnesis.alohamini.readonly-preflight/v1`, hard
`motion_authorized: false`).

---

## 11 Mandatory Negative Contract Test Cases

Every test case below **MUST fail validation red** when the ratified `v0.7`
validators and JSON Schemas land:

| # | Invariant | Negative Contract Test (MUST REJECT) |
|---|---|---|
| C1 | `interlock_permitted` uses online observables only, never offline pose error | `StationDockingInterlock` sets `interlock_permitted=true` with `final_contiguous_seat_ms < min_contiguous_seat_ms` (including cumulative-high / final-zero bounce), `lock_seat_sensor=false`, `preload_active=false`, `estop_armed=true`, or `observation_age_s > max_observation_age_s` → REJECT |
| C2 | `motion_authorized` is always `false` on `hw_readonly_h0`, `physics_sim`, and `qpos_replay` | `motion_authorized=true` on `run_kind="hw_readonly_h0"`, `"physics_sim"`, or `"qpos_replay"` (or `ReadonlyPreflightReport`) → REJECT |
| C3 | `qpos_replay` cannot certify `physics_sim` acceptance | `run_kind="qpos_replay"` with `replay_source_run_id=null`, or referenced as `contact_acceptance_run_id` → REJECT |
| C4 | `ExecutionStage="achieved"` / `achieved_status="ACHIEVED"` requires `exec_status="EXECUTED"`, `interlock_permitted=true`, and independent post-observation | `preview_status="OK"` + `exec_status="SKIPPED_NO_EXECUTOR"` + `execution_stage="achieved"` (or `achieved_status="ACHIEVED"`) → REJECT |
| C5 | `pour_verified=true` forbidden unless `cap_state=="open_verified"` | `cap_state="capped"` or `"septum_closed"` with `pour_verified=true` → REJECT |
| C6 | `all_client_operations_complete=true` forbidden when any required branch is emulated or missing | `instrument_verified=false` (or `source="instrument_sim"`) with `all_client_operations_complete=true` → REJECT |
| C7 | Self-certification banned on `hw_metrology` acceptance | `truth_source == "amr_odometry_non_authoritative"` or `truth_source == estimator_source` on an acceptance record → REJECT |
| C8 | Non-finite or negative timings banned | `observation_age_s = NaN \| Inf \| -0.1` or `deadman_s <= 0` → REJECT |
| C9 | Conditional rate division-by-zero guarded | `permitted_count == 0` with `conditional_pass_rate = 1.0` (must be `null`) → REJECT |
| C10 | Explicit units & gripper polarity (`#152`) | Angle/heading payload missing `units` or mixing `deg` in a `rad` field; inverted gripper polarity (`0` = closed / `1` = open instead of `0.0` = fully open / `1.0` = fully closed) → REJECT |
| C11 | `physics_sim` fixed-topology invariants & negative controls | `run_kind="physics_sim"` with `contact_valid=true` or `execution_stage="achieved"` when `neq > 0`, `nmocap > 0`, `collision_masks_unchanged=false`, `collision_toggled=true`, `floor_dynamic=true`, or `negative_controls` is empty / has an `expected_fail: true` entry with `actual_passed: true` or missing non-zero `exit_code` / `rejection_reason` → REJECT |

> **Additional guards prototyped in `Parthenon/cockpit/scripts/inesa_iteration_gate.py`:**
> when `splat_metrics` is present, reject `in_front_of_camera_ratio < 0.5`,
> `fov_fallback_silent == true`, or `gaussians_total <= 0`; reject
> `pour_tracer_only == true` with `liquid_simulated == true`; reject any
> `negative_controls[]` entry with `expected_fail: true` and `actual_passed: true`
> or missing non-zero `exit_code` / `rejection_reason`.

---

## Ratification Path (Not Executed Here)

1. Cross-repo review and sign-off on `Parthenon` `CONTRACT-CHANGE-920` (reconciling
   `ExecutionStage`, `run_kind` vs `HardwareGateStage`, and `H0→H4` / `H0→H6` labels).
2. Add schemas under `mnesis_canonical/contracts/`, reference validators in dedicated
   submodules (keeping `#163` slim-1 top-level API untouched unless explicitly approved),
   and golden positive + all 11 negative fixtures (C1–C11).
3. Regenerate `contracts/contracts.lock` via `python -m mnesis_canonical.contracts_check --generate`.
4. Bump `mnesis_canonical/__init__.py`, `pyproject.toml`, and `CHANGELOG.md` together
   to `0.7.0` and verify `scripts/version_check.py` and `scripts/release_check.py`.
5. Sync consumer repos (`Parthenon`, `Mnesis-Daedalus`, `mnesis-ambrosia`) by pinning
   the new 40-char commit SHA per [`CONTRACTS.md`](../CONTRACTS.md).
