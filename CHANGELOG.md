# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [SemVer-of-the-schema](README.md#compatibility-commitment)
— the **package version** (this changelog) and the **schema version** (SPEC.md §Versioning)
are decoupled:

> **Package 0.6.1** is the current version — the same string as
> `mnesis_canonical.__version__` and `pyproject.toml` `[project] version`, kept in
> lockstep by `scripts/version_check.py`.
>
> The **profile mechanism** (v0.2 schema) for additive schema evolution landed in
> **0.3.0**: `ego_v1` = v0.1 backward-compatible default; `robot_v2` adds
> variable-length vectors, open camera keys, and optional `eef_pose`. All existing
> data and examples validate without modification.

## [0.6.1] — 2026-10-05

### Added

- Explicit `robot_nonvisual_v1` profile for registered embodiments with finite,
  registry-sized state/action joint vectors and no `observation.images.*` fields.
  Existing defaults and the `robot_v2` required-image gate remain unchanged.
  `current_control_setpoint` data is not proof of execution or permission to train
  or reconstruct.
- CI job-owned, fixed-SHA checkout directories, without cleaning the shared
  runner workspace.

### Fixed

- Embodiment and manifest schema resource loading for source checkouts, unpacked
  wheels, and direct wheel zip imports.
- Source `__version__` and this preamble now match the `0.6.1` package metadata;
  installed-metadata fallback behavior is unchanged.

These changes do not establish full MVP, Unity, device, or hardware acceptance.

## [0.6.0] — 2026-08-21

### Added

- **objects.jsonl 侧信道 C13（Parthenon research/31 §2.1 · CODE-DISPATCH-2026-08-19
  D-26② · Daedalus#443/PR#453 · 登记单 Parthenon#764）**。Video2Robo 轨迹复现的
  物体级运动提取产物：`scene/object_track.py`（Daedalus）为一次 `frames_dir`
  扫描输出的旁路文件，**不是** `episodes/ep_<n>/` 的 `sidecars[]`（无 `t_hw_ns`
  对齐、按 `frames_dir` 帧号索引、产在导出 LeRobotDataset 之前）。additive-only：
  不知道本文件的消费方原样读 `frames_dir`。

  - `header` 行 + 逐 `object` 观测行；`mnesis_canonical/objects_jsonl.schema.json`
    （JSON Schema）+ `mnesis_canonical/objects_jsonl.py`（参考校验器：
    `validate_header` / `validate_object_record` /
    `validate_objects_jsonl_stream` / `validate_line_jsonschema`）。
  - **`pose_dof` 诚实字段**（本契约唯一要守住的东西）：单视角 2-D 框 + 深度反投影
    结构上只观测得到位置，`pose_dof: 3` ⟺ `quat_wxyz: null` 严格双向——3 配非
    null 是「用占位四元数假装 6-DoF」，本契约把这个组合钉成非法。真有朝向估计器
    产出时才允许 `pose_dof: 6` + 单位四元数。
  - **`quat_wxyz` 是 `[w,x,y,z]`（标量在前）**，与 C12 `pose.q`（标量在后）方向
    相反——跟随 Daedalus 自己 `scene/types.py` 的 MuJoCo 惯例。两个生产方各自
    已有内部一致的约定，如实记录分歧，不悄悄定赢家逼 Daedalus 重发历史数据。
  - `class_id` 开放词表，暂不对齐 `taxonomies/object_class_v1.json`（C12）——来自
    可换后端的 2-D 检测器，两套词表暂不假定一致。
  - 跨行不变量（单行 JSON Schema 表达不了）：唯一 `header` 且在开头；每条
    `object.pose_dof` 与 header 一致；`frame` 全文件非递减；`track_id` 去重计数
    == `header.num_tracks`。
  - `tests/test_objects_jsonl.py`（36 例）。**未动 `contracts/`**：不改 C1 帧、
    不改 C3/C12 既有消息，`contracts/*.md` 与 `contracts.lock` 零改动。

## [0.5.0] — 2026-07-30

### Added

- **双端语义契约 C12 / PS0（Parthenon#58 · Daedalus ADR-004 · #77 · Muso 拍板）**。
  机器人端（Daedalus）与头显端（Eidolon）产出的是同一种东西，所以它在 canonical
  定义一次，两端只读消费（照 C1 视频信令先例）。**本仓只定契约不写实现**：融合归
  Daedalus，头显消费归 Eidolon。

  - `ObservationLabel` —— 两端产出的统一观测标签：`label_id` / `class_id` /
    `confidence` / `source` / `sensor?` / `frame_id` / `pose` / `extent?` /
    `observed_at_ns`。
  - `scene_graph` —— 融合产物（机器人端权威）：`map_id` / `revision` /
    `updated_at_ns` / `labels[]`，label = ObservationLabel + `state` /
    `witnesses` / `dispute?`。
  - 三个 8442 WS 消息，**信封 v1 = C3 公共头 `{type,seq,ts,body}` 原样**：
    `semantic_label`（上行，事件驱动）、`scene_graph`（下行，1–5 Hz 变更驱动）、
    `colocalization`（双向，低频 + 事件）。
  - `taxonomies/object_class_v1.json` + `taxonomy.schema.json` + **分类登记表
    加载 API**（`list_taxonomies` / `load_taxonomy` / `list_term_ids`，root +
    package 双份，与 `skeletons/` 同构）—— `class_id` 的唯一取值域。
  - 校验器 `validate_observation_label` / `validate_scene_graph` /
    `validate_ps_message` / `validate_ps_stream`，JSON Schema
    `mnesis_canonical/semantic.schema.json`（头显端 JS 侧校验用），golden 样本
    `examples/semantic/`（含 `disputed` / `stale` / `source:"headset"` 三个边界样本）。

  **`source` 枚举第一天就含 `headset` / `human`**，尽管头显识别（PS4）与人裁决是
  backlog —— 后补枚举值是契约变更，每个硬编码二值分支的消费方都要回头改。

  **对草案的三处收紧**：① `observed_at` 浮点秒 → **`observed_at_ns` 整数纳秒**，
  与 `t_ns` / `t_hw_ns` / C3 `ts` 统一（一个 wire 格式两种时间单位迟早出转换 bug）；
  ② `frame_id` 收成闭集 `{map}`，把「不接受局部系」从散文变成可校验事实；
  ③ `confidence` 必填 —— 没写置信度的输入没法融合。

  **低频是硬要求**：`PS_MAX_HZ` 天花板由 `validate_ps_stream` 实测校验，多条观测
  批进一条消息而不是连发 —— 这三个消息与 30 Hz teleop 帧共用同一条 socket。
  变更驱动 = 没变更就静默，1 Hz 是标称下限不是心跳。

  `contracts/` 与 `contracts.lock` **本次零改动**：PS 消息不改 C1 帧、不改 C3 既有
  消息。

- **手部关键点 `observation.hand.*`（C11 结案 · Parthenon#47 / #68 · Muso 拍板）**。
  七个**可选 / additive** 字段，把骨架级手部数据收进单一标准，取代 Iris 从 D-13 起
  私产的四个非标字段。老数据零破坏：不带这些键的帧校验行为完全不变。

  - `observation.hand.left` / `.right` —— 关节**位置**，展平 `[x,y,z,…]`（米）。
    **变长**：长度 = `3 × K`，`K` 由 `observation.hand.layout` 经新增的**骨架登记表**
    （`skeletons/<id>.json`）解析。这与 `embodiment_id` 的 `joint_names` 定义
    `observation.state` 长度是同一机制 —— 标准里只保留一种「长度在别处声明」的做法。
  - `observation.hand.left.rot` / `.right.rot` —— 关节**朝向**，展平四元数 `{x,y,z,w}`，
    长度 `4 × K`；仅原生提供朝向的来源填。
  - `observation.hand.layout` + `observation.hand.frame` —— **有关键点时必填**。
    `frame ∈ {world, head_anchored, hand_local}` 是「这是 2.5D 近似而非真 3D」
    这条警告的**机器可读形式**：消费方按 `frame == "world"` 过滤，而不是去认某个
    source 字符串。
  - `observation.hand.source` —— 溯源标签（开放集），**不承载几何语义**。

  **为什么不用定长 63**：`63 = 21 × 3` 只在所有人都是 MediaPipe 时成立。
  Eidolon C2 走 WebXR Hand Input（25 关节，OpenXR 侧 26）且带逐关节朝向，而
  C11 的立卡动机 —— xMimic 类骨架 retargeting —— 吃的正是朝向。定长会逼 XR 产出方
  要么降采样丢朝向、要么另造字段。

  **`hand_pose`（128 floats）不进 wire**：它是前两者的派生投影，且用
  `leftPresent` 标志位 + 补零编码「手不在」，与下面的铁律冲突。派生形状归导出器。

- **骨架登记表 `skeletons/`**（root + package 双份，与 `embodiments/` 同构）
  + 加载 API `list_skeletons` / `load_skeleton` / `joint_count`。
  已注册：`mediapipe_hand_21`（21 关节，无朝向，`stable`）、
  `webxr_hand_25` / `openxr_hand_26`（带朝向，`experimental` —— 待 Eidolon 按真机实现核对）。
  加一个布局是一次登记表 PR，不是 schema 变更。`kind` 已预留 `"body"` 给 C11 的另一半。

- **迁移 `mnesis_canonical.migrate_hand_v0[_frames]` + CLI `migrate` 子命令**。
  重写 Iris 存量数据：三个字段改名、丢弃派生的 `hand_pose`、补上
  `layout=mediapipe_hand_21` + `frame=head_anchored`（把原本只存在于
  `HandWorldTransform.kt` 类注释里的 2.5D 说明变成数据）。
  **校验器只认新名，不认双名** —— 标准里的别名从来不会死。

  ```bash
  python -m mnesis_canonical migrate episodes/ep_0/data.jsonl --out episodes/ep_0/data.jsonl
  ```

- **`SPEC.md` §Conventions 新增铁律：缺失 = 未知，禁带内哨兵**。
  不得用 `0` / 零向量 / `-1` / `NaN` / `""` 编码「未知 / 不适用」，不知道就省略该键；
  消费方不得给缺失的可选字段填默认值。这条本来就是 `action.gripper` 缺失 ≠ `0.0`
  和 `spatial_anchor_pose_SE3` 缺失即跳过校验背后的同一条原则，现在升成通则，
  以后加字段不必重新论证一遍。

- **`SPEC.md` §Versioning 新增字段级 status**（`experimental` / `stable`）。
  `experimental` 字段已标准化、已校验，但 **stable 前可改名/改形，且不算破坏性变更**。
  这让「已经在产的字段当天进标准」和「不仓促冻结形状」同时成立 —— 手部字段是第一个用例。

### Fixed

- **`spatial_anchor_id` 的身份来源改为 anchor 自己**（Parthenon#26 拍板 B；破坏性放宽）。
  0.4.0 引入的冲突校验（#47/PR#55）用 `head_pose_SE3` 的平移分量当 anchor 的身份，
  1mm 容差内不同即判 `conflicting spatial_anchor_id`。但 `spatial_anchor_id` 命名的是
  **世界系里的固定点**，`head_pose_SE3` 是**观察者的位姿** —— 后者在 ego 采集里必然移动，
  这正是 ego 采集的定义。两者绑定等于「只有操作者一动不动时才能引用某个 anchor」，
  **任何戴着头显走动并引用同一 anchor 的真实 episode 都会在 ingest 被拒**
  （mnesis-ambrosia `POST /api/episodes` → 422，实测）。

  现在：冲突只对新增的可选字段 `spatial_anchor_pose_SE3`（anchor 自身的世界系位姿）比较。
  该字段缺失时**跳过一致性检查**，不再回落到 `head_pose_SE3`。悬空/空串引用检测不变。

  迁移：采集端若能定位 anchor，请填 `spatial_anchor_pose_SE3`；填不了就不填 —— 只是失去
  这一项交叉校验，不影响其他任何校验。已入库数据无需改动。

### Added

- **`spatial_anchor_pose_SE3`（可选）** —— anchor 在世界系的位姿 `[tx,ty,tz, qx,qy,qz,qw]`。
  见上条。

### Added

- **Optional `observation.gripper` channel** (additive-only; Parthenon#20 拍板 A).
  Observation-side gripper **closedness** as a first-class `float` in `[0.0, 1.0]`,
  **`0.0` = 完全张开 (fully open), `1.0` = 完全闭合 (fully closed)** — direction
  **identical to `action.gripper`** and to the C3 xr_bridge wire field
  `arms[].gripper`. `observation.gripper` (single/main, any profile) and
  `observation.gripper.{left,right}` (bimanual `robot_v2`). Absence = no gripper
  observation (NOT `0.0`). Frames without a gripper key validate unchanged.
- **D-18 — C8 gripper channel** (v0.2 schema, additive-only). Optional
  first-class gripper opening as a continuous scalar in `[0, 1]` (0=closed,
  1=open): `observation.gripper` (single/main, any profile) and
  `observation.gripper.{left,right}` (bimanual robot_v2). Semantics align 1:1
  with the C3 xr_bridge wire field `arms[].gripper`. Frames without a gripper
  key validate unchanged.
  - `GRIPPER_KEYS`, `GRIPPER_MIN`, `GRIPPER_MAX` constants; `CanonicalFrame`
    extended with `gripper` / `gripper_left` / `gripper_right`.
  - JSON Schema `observation.gripper[.left|.right]` (`number`, `[0,1]`);
    validator range/finite check.
  - `examples/episode_gripper` — robot_v2 teleop example carrying a gripper.
  - `tests/test_gripper_observation.py` conformance + an `action`/`observation`
    same-frame co-existence (same direction) case.

### Changed

- **C3 xr_bridge — `arms[].gripper` endpoint definition made explicit** (contract
  clarification; wire version unchanged at v1.5). The wire field was documented
  only as 「夹爪开度 [0.0, 1.0]」 with **undefined endpoints**; it is now
  「夹爪**闭合程度** [0.0, 1.0]：`0.0` = 完全张开，`1.0` = 完全闭合」, aligned
  with canonical `action.gripper` / `observation.gripper`. A consumer note flags
  that existing implementations may have read the opposite direction before this
  clarification and must re-check on integration. `contracts.lock` regenerated.

- **Issue #41 — Embodiment registry `capture` section + `capture_profiles`
  presets** (additive-only; Muso 站会直派 2026-07-22). The embodiment registry
  now carries optional capture-side truth so a device reconfigures by embodiment
  id instead of each consumer hard-coding it. Existing registry entries without
  these keys validate unchanged (existing tests untouched).
  - `capture` (optional object): `default_fps`, `max_duration_s`,
    `cameras[{name, resolution, fps?}]`, `gripper_capture{mode, normalized_range?}`,
    `demonstration_modes` (⊆ `kinesthetic`/`leader_follower`/`teleop_only`),
    `calibration{hand_eye_required}`.
  - `capture_profiles` (optional array): named presets
    `{name, task?, fps?, cameras?, annotation_template?}`; a registry entry may
    carry several.
  - Real values for `so_arm101` (leader-follower, front+wrist @640×480) and
    `airbot_play` (kinesthetic gravity-comp drag, wrist @640×480 + front @1280×720).
  - `embodiment.schema.json` (root + package copies in sync); SPEC.md
    §"Embodiment registry — capture section" with the consumer upgrade path;
    conformance `tests/test_capture.py`.

## [0.4.0] — 2026-07-21

### Added

- **D-13 前置 — Optional `action.gripper` field** (additive-only; Parthenon#16
  问题二 = A). Frame-level optional `float` gripper channel, **normalized**
  `[0.0, 1.0]` (`0.0` = fully open, `1.0` = fully closed). Absence means the
  source provides no gripper info — semantically **distinct from `0.0`** — and
  consumers must handle a missing field as "no gripper". Out-of-range or
  non-numeric values are rejected with a clear error; the `action` vector length
  is unchanged (gripper is an independent field, not a widened `action`).
  - `CanonicalFrame.action_gripper` (`to_dict()` emits `"action.gripper"` only
    when non-None; `from_dict()` reads it, absent → None).
  - `validate_frame` range/type check; `canonical_frame.schema.json` optional
    `action.gripper` property (`0.0 ≤ x ≤ 1.0`).
  - SPEC.md field row + compatibility note; CONTRACTS.md C1 change record.
- Existing data without `action.gripper` validates unchanged (regression covered).
  - `tests/test_gripper.py` conformance cases.
- **D-18 — C3 xr_bridge v1.6** (contract, additive). Camera-control negotiation
  (`C3_CameraControl` headset→robot `{camera_id,width,height,fps,bitrate,codec}`,
  OPEN_CAMERA-style over our ws envelope + `C3_CameraStatus` reply) and video
  transport capability declaration (`C3_Info.video_capabilities`,
  `transports: webrtc|mjpeg`, reserved for the DQ-1 WebRTC line). `≤v1.5`
  clients ignore the new messages/field — wire format unchanged. Specified in
  `contracts/XR_ROBOT_CONTRACT.md` + `contracts/xr_bridge_SPEC.md`; consumer
  `contracts.lock` upgrade path documented in `CONTRACTS.md`.
  - `contracts.lock` regenerated; `tests/test_contracts.py` pins the spec.

## [0.3.0] — 2026-07-21

### Added

- **D-9a — Profile mechanism** (v0.2 schema, additive-only). Frame top-level
  optional `profile` (default `ego_v1`) and `embodiment_id` fields. v0.1 frames
  without these fields pass all validation unchanged (regression covered).
  - `PROFILES`, `DEFAULT_PROFILE`, `ROBOT_V2_VARIABLE_VECTORS` constants.
  - `required_keys_for_profile()` helper function.
- **D-9a — robot_v2 profile**: `observation.state` and `action` are
  variable-length float[N] (no fixed-size check); `observation.images.<cam>`
  open key set (at least one required, no single camera mandatory); optional
  `observation.eef_pose.{left,right}` (each float[7]).
- **D-9a — `examples/episode_dual_airbot`** — robot_v2 profile example with
  14-DoF dual-arm state/action, wrist_left/wrist_right cameras, and optional
  eef_pose left/right. Validates via `validate_frames` (strict).
- **SPEC v0.2** — rewritten with profile table, robot_v2 field documentation,
  backward-compatibility guarantee.
- **JSON Schema v0.2** — `$id` bumped to `v0.2.json`; conditional validation
  via `if/then/else` for profile-specific requirements.

### Changed

- `CanonicalFrame` dataclass extended with `profile`, `embodiment_id`,
  `observation_images` (extra camera keys), `eef_pose_left`, `eef_pose_right`.
- `REQUIRED_KEYS` split into `_REQUIRED_KEYS_EGO_V1` and `_REQUIRED_KEYS_ROBOT_V2`;
  base `REQUIRED_KEYS` constant kept as ego_v1 for backward compat.

## [0.2.0] — 2026-07-11

### Added

- **C1 — JSON Schema** (`canonical_frame.schema.json`, Draft 2020-12) with optional
  `jsonschema` backend (`validate_frame_jsonschema`). Bundled as a language-agnostic
  standard contract.
- **C2 — Validate CLI** (`python -m mnesis_canonical validate <path>`). Prints
  `total=.. valid=.. errors=..` summary, exit code 0 / 1 / 2 for CI gating.
- **C3 — LeRobot columnar adapter** (`to_lerobot` / `from_lerobot`). Pure transpose
  with no renaming or unit change; exact round-trip.
- **C4 — Multi-surface examples** (`examples/episode_quest`, `examples/episode_robot`)
  covering all three capture surfaces (phone, quest, robot). Strict-vocab validation
  guard against unknown `source.device` / `source.modality`.
- **C5 — Isaac / GR00T field mapping** documented in SPEC §Compatibility. Adapter
  does not change the wire format.
- **F1 — Episode manifest** (`build_manifest`, `manifest_for_episode`, `write_manifest`
  + `manifest` CLI subcommand). Produces `manifest.json` with `frameCount`,
  `episodeIndex`, `jsonlSizeBytes`, `videoPath`, `videoSizeBytes`, `durationMs`.
- **F2 — Isaac/GR00T export adapter** (`to_isaac` / `from_isaac`). Reorders
  quaternions scalar-last ↔ scalar-first; optional `world_transform` hook (defaults
  to identity). Exact round-trip. Adapter-only — wire format unchanged.
- **CONTRACTS.md** — cross-repo contract registry linking Mnesis-Iris / Eidolon /
  Daedalus / Ambrosia.
- **S2-1 — PEP 561 type distribution** (`py.typed` marker + `pyright` dev dependency).
  All public functions already annotated; zero pyright errors.

### Changed

- **Refactored to slim standard library** — removed demo/viz/synth machinery, keeping
  only the pure standard-library core: schema, validator, I/O, adapters, manifest,
  CLI. Zero runtime dependencies.
- LF-only `.gitattributes` for `*.jsonl`, `*.json`, `*.py`, `*.md`, `*.toml` to
  keep wire formats byte-stable across platforms.
- Version bumped from `0.1.0` → `0.2.0` (package); schema version stays `v0.1`.

### Fixed

- `write_jsonl` / `write_manifest` now write explicitly with `LF` newline
  (cross-platform determinism).

### Security

- No runtime dependencies in the core package (optional `jsonschema` in extras).

## [0.1.0] — 2026-06

### Added

- Initial scaffold: `CanonicalFrame` dataclass, `REQUIRED_KEYS`, `VECTOR_LENGTHS`,
  `validate_frame`, `validate_frames`, `read_jsonl`, `write_jsonl`.
- `examples/episode_0` (phone / ego_human).
- Dual-timestamp design, quaternion `{x,y,z,w}` scalar-last, relative-delta action.

## [Unreleased]

### Removed from top-level exports (frozen)

- **Frozen modules moved off the public top-level API (#163, sprint slim-1).**
  `isaac`, `migrate`, `skeleton_registry`, `objects_jsonl` (C13), `sdk`, and the
  `extensions/` data directory are **no longer re-exported from the
  `mnesis_canonical` package top level** (removed from `__init__` and `__all__`).
  Source files, their tests, and the submodule paths all remain in place — still
  importable via the full path:

  - `from mnesis_canonical.isaac import to_isaac, from_isaac, quat_*`
  - `from mnesis_canonical.migrate import migrate_hand_v0, migrate_hand_v0_frames`
  - `from mnesis_canonical.skeleton_registry import load_skeleton, joint_count, …`
  - `from mnesis_canonical.objects_jsonl import validate_object_record, …`
  - `from mnesis_canonical.sdk import DeviceAdapter, QuestAdapter, RobotAdapter`

  `extensions/` is a data directory (not a Python submodule); its `x-<vendor>.`
  convention still lives in `schema` via `VENDOR_EXTENSION_PREFIX` and JSON
  Schema patternProperties, which stay exported. The slim CI gate no longer runs
  the frozen submodules' dedicated tests; main-path tests (`schema` / `validate`
  / `io` / `lerobot` / `manifest` / `embodiment` / `importers`) and
  `tests/test_public_api_slim.py` continue to gate. Nothing is deleted —
  zero-cost rollback.

### Added

- **C1-vNext — Manifest provenance section (issue #113, additive-only).**
  The episode manifest now carries an optional `provenance` block answering
  **who produced the data, with which build, and in which session** — the three
  questions that the existing shape-and-size fields cannot answer:

  - `schemaVersion` — canonical schema version at production time.
  - `captureApp` — capture surface identifier (`"iris"` / `"argus"` / …),
    orthogonal to `source.device`.
  - `appVersion` — capture app version (semver).
  - `gitSha` — capture app build commit SHA. The one field that pins provenance.
  - `deviceId` — **anonymised** device identifier
    (`hex(sha256(salt || raw_id))[:16]`).
  - `sessionId` — shared session id for multi-device co-recording.

  All six fields are optional, and the `provenance` block itself is optional —
  existing manifests without it validate unchanged. Pure additive change.

  `manifest.schema.json`, `manifest.py` (`build_manifest` / `manifest_for_episode`
  / `write_manifest` accept a `provenance` kwarg), `SPEC.md` (§Manifest
  provenance), `tests/test_manifest.py` (provenance conformance tests) synced.

- **C6 promoted from draft — Manifest clock synchronisation block (issue #118,
  additive-only).** "Synchronised <1 ms" on a datasheet is a factory promise, not
  a measurement: clocks drift, re-synchronise, and lose lock in the field. The
  episode manifest now carries an optional `clock` block holding what was actually
  measured for the session, so a consumer can judge fusability per segment instead
  of trusting or distrusting a whole recording:

  - `source` — **required inside the block**; controlled vocabulary
    `ptp` | `tsf` | `ntp` | `none`. The three mechanisms differ by two orders of
    magnitude in accuracy, so trust thresholds are per-source. `none` = not
    synchronised, stated explicitly rather than left blank.
  - `refDeviceId` — which device holds the reference clock in a multi-device
    session (same namespace as `provenance.deviceId`).
  - `offsetNs` — signed offset against the reference:
    `t_reference = t_device + offsetNs`.
  - `estErrorNs` — 1σ uncertainty of `offsetNs`, in nanoseconds.

  **`offsetNs` and `estErrorNs` must appear together** — "123 µs ± 0.5 ms" and
  "123 µs ± 50 ms" are different data, and an offset alone leaves the consumer
  unable to decide anything. **`source: "none"` must not carry an offset**: that
  would be the in-band sentinel banned by SPEC §Conventions. The rules are pinned
  twice — in Python (`clock_errors`, so they hold without a `jsonschema` backend)
  and in the JSON Schema (`required` / `dependentRequired` / `if-then`) — with a
  test forbidding the two from drifting apart.

  Pairs with `provenance.sessionId` (#113): the session id groups co-recording
  devices, the clock block aligns them onto one timeline. The whole block is
  optional — existing manifests validate unchanged, and **its absence means the
  offset was never recorded, not that it is zero**.

  `manifest.schema.json`, `manifest.py` (`clock` kwarg on `build_manifest` /
  `manifest_for_episode` / `write_manifest`, new `CLOCK_SOURCES` +
  `clock_errors`), `SPEC.md` (§Clock synchronisation), `CONTRACTS.md` (C6 moved
  from draft to in-force), `tests/test_manifest.py` synced.

- **Embodiment registry — `dual_so_arm101` (dual SO-ARM101, 12 joints; issue
  #165, rebased atop `d239d35` superseding #167, additive-only).** Registers the
  bimanual SO-ARM101: `arms:2`, `dof_per_arm:5`, 12 `joint_names` (left then
  right). `joint_limits` (radians) are taken from the SIM MJCF actually run
  (Daedalus `simulation/mujoco/so_arm101.xml` @ `c7bd96f7`, default class range,
  left=right) — the `observation.state` calibration SIM reports (qpos, model
  frame) when head-recorded. This **differs from the single-arm `so_arm101`
  entry** (Pitch/Elbow there come from the menagerie `so_arm100` MJCF); the
  divergence is recorded in `CONTRACTS.md` and intentionally not unified by this
  card. `assets.mjcf` is `""` (source pinned to the Daedalus file/commit, not
  copied into this repo); no `capture`/`capture_profiles` (no ground-truth
  source). `embodiments/` + `mnesis_canonical/embodiments/` (byte-identical);
  `tests/test_embodiment.py` adds loader-by-id (12 joints, 6 per arm) and a
  passing `robot_v2` frame (`embodiment_id:"dual_so_arm101"`, 12 state + 12
  action, `observation.images.head`); `tests/test_embodiment_package_resources.py`
  and `tests/test_wheel_install.py` updated to 7 embodiments. No
  schema/`validate.py`/frozen-export change.

### Fixed

[0.5.0]: https://github.com/Mnesis-Labs/mnesis-canonical/releases/tag/v0.5.0
[0.4.0]: https://github.com/Mnesis-Labs/mnesis-canonical/releases/tag/v0.4.0
[0.3.0]: https://github.com/Mnesis-Labs/mnesis-canonical/releases/tag/v0.3.0
[0.2.0]: https://github.com/Mnesis-Labs/mnesis-canonical/releases/tag/v0.2.0
[0.1.0]: https://github.com/Mnesis-Labs/mnesis-canonical/releases/tag/v0.1.0
