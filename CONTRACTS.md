# Mnesis 跨仓契约登记簿（CONTRACTS.md）

## C1 显式非视觉关节录制（2026-10-05，0.6.1 本地 additive 候选）

- 新 `robot_nonvisual_v1` 必须显式选择；旧三个 profile、默认 ego_v1、robot_v2 图像必需门与 C2b schema 不变。
- 必须有真实已注册 `embodiment_id`；state/action 按该条目的 `joint_names` 完整顺序与长度，有限数且不接受 bool/null。head 保留 7 项，episode 不混 profile/embodiment，既有 frame_index 单调规则不变。
- 禁止所有 `observation.images.*` 键，不以空图像或占位路径伪造视觉数据。action 是 `current_control_setpoint`，不是实际运动/执行许可。
- 规范详见 SPEC 对应 profile；JSON Schema 只检结构，动态 registry 长度和 episode 规则须实际 Python `validate_frame(s)`。
- canonical 固定生产输入/负例测试：`tests/test_nonvisual_profile.py`。ED 原 597B 的 robot_v2 仍应拒绝；只有显式换成新 profile 才可通过新源码合同。
- 本批仅 canonical 源码候选；没有发布、消费依赖升级或跨仓 ingest 通过声明。ED/AM 后继须同步固定源码/包摘要及各自 lock，再用真实生产输入复验；录制 subset 身份沿既有 C2b scalar 扩展保留，operation_route 不由录制推断。
- 非视觉接受不自动授予训练、recon、现场控制或 Unity 运行资格；本批没有这些执行证据。

## C2b 录制清单（#164 集成，保留 #163 冻结）

- `schema_version: "c2/1.0"`，canonical 定义，Iris/Eidolon 生产，Ambrosia 消费。C2b 只描述 C2 上传清单，不改变 C1 图像要求或 C3 控制语义。
- 包内 schema：`mnesis_canonical/contracts/c2_recording_manifest.schema.json`；顶层 API 仅新增 `load_recording_manifest`、`load_recording_manifest_schema`、`validate_recording_manifest`。已冻结模块仍只可按完整子模块路径导入。
- 字段为实际生效的 `resolved_capture_options`、`stream_confirmations`、`tracker_runtime`、`media`、`timebase`、`device`。未知或缺失不等于停用；停用流必须明确 `enabled:false` 且 `fps:0, frame_count:0`。
- 校验器依赖可选 `jsonschema`，一次返回全部字段路径错误；拒绝非法日历时间、重复/不对应流、重复媒体路径、非有限数及控制字符。清单路径必须相对且不能含盘符、反斜线或 `..`。
- 手机/头显示例在 `examples/recording_manifest/`，是契约金样，不是设备录制、媒体完整性或上传成功证据。
- schema 随 wheel 分发；`contracts/contracts.lock` 以仓库相对路径钉住其 SHA256。`contracts_check` 的生成和校验均覆盖包内 `contracts/*.schema.json`；既有四项锁值保持不变。
- 本次一致候选不实施 #168 零相机策略，不声明消费者已安装本包或端到端 MR/SIM 验收。

## C14 云边 WSS mTLS 隧道信令包络（`CLD-CAN-1`）

- Draft 2020-12 Schema：`contracts/c14-edge-tunnel-envelope.schema.json`（包内同步镜像 `mnesis_canonical/contracts/c14-edge-tunnel-envelope.schema.json`）；参考实现：`mnesis_canonical/contracts.py`（`validate_edge_tunnel_envelope`、`load_c14_schema`）。
- 所有消息强制携带 `tenant_id`、`site_id`、`seq`（非 bool 非负整数）、`ts_ns`（非 bool 纳秒整数）、`type`、`payload`，支持 7 类隧道消息：`hello`、`manifest_sync`（携带 `SiteDeviceManifest`，强制零 SSRF `local_authority`：仅环回/RFC1918 私网或本地域名，禁公网与云元数据地址）、`rpc_req`（相对路径禁 `://` 与 `..`）、`rpc_resp`、`telemetry_batch`、`estop_broadcast`（`priority: "L0"`、`latch: true`、`hold_on_end: true`，`scope: "device"` 必填 `device_id`）、`canary_rollback`（`sla_limit_s <= 30.0`，`phase: "ack"` 必填 `elapsed_s`、`within_sla_30s`、`ack_token`）。

## C15 签名技能计划 `skill_plan_v1`（`CLD-CAN-2`）

- Draft 2020-12 Schema：`contracts/c15-skill-plan-v1.schema.json`（包内同步镜像 `mnesis_canonical/contracts/c15-skill-plan-v1.schema.json`）；参考实现：`mnesis_canonical/contracts.py`（`validate_skill_plan`、`compute_canonical_payload_sha256`、`load_c15_schema`）。
- Cloud Skill Hub 签发给 Daedalus / Eidolon 的 `Ed25519` 签名执行计划：强制携带 `crn_receipt_sha256`、`requires_human_approval`、`human_approved`、`authorizes_motion`、`steps[]`、`safety_bounds`（`cmd_timeout_ms <= 150`、`hold_on_end: true`、`right_wrist_pitch_min_rad >= -0.20`）。
- 跨字段安全不变量：`mode == "hardware"` 强制 64 位小写 hex `crn_receipt_sha256` 且 `requires_human_approval: true`；待审批（`requires_human_approval: true` 且 `human_approved: false`）禁止 `authorizes_motion: true`；受控工位（`c2`/`station_c2`/`titrator`/`lc_msms`/`icp_ms`/`q_tof`）抓取前必须有前置 `equipment_interlock`；`hardware` 下 `crn_gate` 强制 `episodes >= 200`、`safe_pass == 1.0`、`vetoes == 0`、`gate_passed == true`；`loop` 迭代上限 `<= 20`。

## C16 北向合作伙伴任务与 `X-Mnesis-Signature` 异步回调（`CLD-CAN-2`）

- Draft 2020-12 Schema：`contracts/c16-partner-task-webhook-v1.schema.json`（包内同步镜像 `mnesis_canonical/contracts/c16-partner-task-webhook-v1.schema.json`）；参考实现：`mnesis_canonical/contracts.py`（`validate_partner_task_webhook`、`sign_mnesis_webhook_payload`、`verify_mnesis_signature_header`、`load_c16_schema`）。
- `oneOf` 覆盖三类互不歧义的载荷：① `partner_task_submit`（`POST /api/v1/tasks` UUID `idempotency_key` + INESA R1 v2.0 + iPad v2 演示流，严格校验 `http(s)://` `callback_url`）；② `partner_webhook_event`（`c2_placed_rod_ready`、`task_completed`、`recovery_required` 及 INESA v2 `task_failed`/`task_aborted`/`c2_lift_raised_trigger_pickup`，支持可选内嵌 `rsi_case_bundle`）；③ `r1_rsi_case_bundle_v1`（完整保留 11 项必填顶层字段与 `additionalProperties: false` 向后兼容）。

> **规则**：任何跨仓接口，先在这里登记/改版本，再改代码；两侧仓库各自持有钉死该契约的测试。改契约的 PR 必须在描述里链接两侧测试。本文件由 Tech Lead（Claude Code）守门。
> 仓库：**Iris**=手机采集 · **Eidolon**=Quest VR 前端 · **Daedalus**=机器人执行/训练 · **Ambrosia**=数据平台/控制台 · **canonical**=本仓（数据标准）。

| # | 契约 | 版本 | Owner（定义方） | 消费方 | 两侧测试 |
|---|---|---|---|---|---|
| C1 | **Canonical Frame Schema**（JSONL 帧格式：字段/向量长/双时间戳/词表） | v0.1 | canonical（`SPEC.md` + `canonical_frame.schema.json`） | Iris·Eidolon·Daedalus·Ambrosia | canonical `tests/` · Iris `CanonicalSchemaContractTest` · Ambrosia ingest 校验 |
| C2 | **Episodes Ingest HTTP**（`POST /api/episodes` multipart：`manifest`+`jsonl`+`video?`+`frames?`；`X-App-Token?`） | v1.1 | Ambrosia（`docs/SPRINT_S4_CLINE.md` 契约节 + `docs/HANDOFF_S4.md`） | Iris·Eidolon·Daedalus | Ambrosia `tests/test_iris_contract.py`（Ct-1..11） · Iris `EpisodeUploaderHeaderTest`+S4 D2 |
| C2a | frames.zip 规范：根目录 `%06d.jpg`（与 `frame_index` 对齐，1fps）；包≤200MB/帧≤5MB/≤3600 帧。服务端宽容收 png/jpg/jpeg/webp/bmp，规范名以 jpg 为准 | v1.1 | Ambrosia | Iris（Eidolon/Daedalus 后续） | 同上 |
| C3 | **xr_bridge WS**（VR↔机器人实时遥操作：帧协议/急停闩锁/重连再锚定/看门狗/双臂数组信封/PlanGate/相机控制协商/视频能力声明/WebRTC 信令） | v1.7 | Daedalus（`docs/integration/XR_ROBOT_CONTRACT.md`） | Eidolon | Daedalus harness + 坐标真值 fixture · Eidolon PH-2/PH-3 测试 |
| C4 | **Robot-Bridge API**（平台↔真机：状态/底盘/急停/相机/臂），目的=把硬件控制留在 Daedalus、Ambrosia 只经 API 消费 | **v0 草案已出**（2026-08-27，现状钉扎：端点 stable/beta/draft 三档 + deadman/急停闩锁/闲置卸力安全语义版本化） | **Daedalus `docs/C4-ROBOT-BRIDGE-API.md`** | Ambrosia（`bridge/hw_bridge.py` 迁移需求单 = ambrosia#258）、Eidolon xr_bridge、web_console、joy_teleop | Daedalus#528（契约冒烟测试,建设中） |
| C5 | **MJCF 仿真资产**（机器人/场景模型单一事实源） | **草案 TBD** | Daedalus（`simulation/mujoco/` = 物理事实源） | Ambrosia（网页 MuJoCo-WASM 查看器只做展示/回放） | 待建（资产版本号 + 校验和） |
| C12 | **双端语义契约 PS0**（`ObservationLabel` / `scene_graph` + 三个 8442 WS 消息 `semantic_label` / `scene_graph` / `colocalization`；`class_id` 取值域 = `taxonomies/object_class_v1.json`） | v1 · **vNext 草案 v1.1**（2026-09-02，`colocalization` 登记头显生产者 + `source` 判别 + `quality.method`，additive，见下「C12 vNext 草案 v1.1」；**未生效**） | canonical（`SPEC.md` §Dual-endpoint semantic perception + `mnesis_canonical/semantic.schema.json`） | Daedalus（融合，ADR-004）·Eidolon（头显消费；**v1.1 草案起兼 `colocalization` 上行生产者**） | canonical `tests/test_semantic.py` + `examples/semantic/` golden · Daedalus PS1/PS2a/PS3 · Eidolon PS2b（`Tests/EditMode/ColocalizationSolverTests.cs` / `ColocalizationSessionTests.cs` / `ColocalizationDriftTests.cs`） |
| C13 | **objects.jsonl 侧信道**（frames_dir 旁路文件，非 episode `sidecars[]`：`header` + 逐帧 `object` 观测；核心是 `pose_dof` 诚实字段——单视角 2D 框+深度只观测得到位置，`pose_dof:3` ⟺ `quat_wxyz:null`，禁止用占位四元数假装 6-DoF；`quat_wxyz` 为 `[w,x,y,z]` 标量在前，与本仓 C12 `pose.q` 标量在后刻意不同——两个生产方各自的既有约定，如实记录分歧而非悄悄改历史；`class_id` 开放词表，暂不对齐 `taxonomies/object_class_v1.json`） | v1 | canonical（`SPEC.md` §objects.jsonl side channel + `mnesis_canonical/objects_jsonl.schema.json`） | Daedalus（`scene/object_track.py` 生产者）·Ambrosia（`real2sim/augment.py` S32 消费，在途） | canonical `tests/test_objects_jsonl.py` · Daedalus `tests/scene/test_object_track.py`（Parthenon#764 / Daedalus#443；**frozen (slim-1, #163)**：不再从包顶层导出，schema 文件不变） |
| C14 | **云边 WSS mTLS 隧道信令包络**（`hello`/`manifest_sync`/`rpc_req`/`rpc_resp`/`telemetry_batch`/`estop_broadcast`/`canary_rollback`；强制 `tenant_id`/`site_id`/`seq`/`ts_ns`；零 SSRF `SiteDeviceManifest`；G7 `<30s` 回滚） | v1.0 | canonical（`contracts/c14-edge-tunnel-envelope.schema.json` + `mnesis_canonical/contracts.py`） | Ambrosia（`cloud_relay` / `transport_router`）·Daedalus（`mnesis-edge-agent`） | canonical `tests/test_cld_contracts.py` · Ambrosia / Daedalus `CLD-AMB-2` / `CLD-DAE-3` |
| C15 | **签名技能计划 `skill_plan_v1`**（Cloud Skill Hub `Ed25519` 签名、`crn_receipt_sha256`、`requires_human_approval`、受控工位前置互锁、`cmd_timeout_ms<=150`） | v1.0 | canonical（`contracts/c15-skill-plan-v1.schema.json` + `mnesis_canonical/contracts.py`） | Ambrosia（`skill_hub` / `ai_gateway`）·Daedalus（Skill Executor）·Eidolon（`robotics_skill_registry`） | canonical `tests/test_cld_contracts.py` · Ambrosia / Daedalus / Eidolon `CLD-AMB-4` / `CLD-EID-3` |
| C16 | **北向合作伙伴任务与 `X-Mnesis-Signature` Webhook**（`POST /api/v1/tasks`、`c2_placed_rod_ready`/`task_completed`/`recovery_required`、向后兼容 `r1_rsi_case_bundle_v1` 与 INESA v2） | v1.0 | canonical（`contracts/c16-partner-task-webhook-v1.schema.json` + `mnesis_canonical/contracts.py`） | Ambrosia（`partner_api`）·INESA（R1 Gateway / iPad v2 / RSI Bundle） | canonical `tests/test_cld_contracts.py` · Ambrosia / INESA `CLD-AMB-3` / `CLD-INE-3` |

## 消费方怎么装 / 升 `mnesis-canonical`（装法唯一真值）

> ⚠️ **`pip install mnesis-canonical` 会 404。本包不在 PyPI 上，一次都没发过。**
> 本节以下各契约段（C1 / C12 / C13 …）里说的「升 `mnesis-canonical`」，指的**全部**是本节这一种装法，
> 不是 `pip install mnesis-canonical`、也不是 `pip install -U mnesis-canonical`。

**为什么不在 PyPI**：不是漏发，是明确拍板的状态。

- **2026-07-04**：owner 定「发 PyPI 暂不发」（Parthenon `departments/4-rnd/4a-logos-software.md`）。
- **2026-08-20**：Muso 原话「PyPI直接冷冻，现阶段都不考虑发布」——见 `docs/RELEASE_CHECKLIST_v1.0.md` §7 的冷冻批注。
  该文件 §0 还列着首发所需的三项**仓外人工前置**（占名、`PYPI_TOKEN`、runner 出口），至今一项未做。

**当前唯一可用的装法 —— git+https 钉 40 位 commit sha**：

```
# requirements.txt / requirements-dev.txt
mnesis-canonical @ git+https://github.com/Mnesis-Labs/mnesis-canonical@<40位commit sha>
```

```
# 本地开发（同级目录检出时）
pip install -e ../mnesis-canonical
```

**为什么钉 sha，而不是 `@main`**：浮在 `@main` 上等于每次 canonical 合并都在**静默重定义**消费方的契约。
2026-07-27（T4 契约收权）实测过一次：canonical #47/#55（`spatial_anchor_id` 唯一性）合入后，
`mnesis-ambrosia` 自己一行没改，`tests/test_s6fix_review2.py` 直接红。升版从此是**刻意动作**：
① 改 sha → ② 重装依赖 → ③ 重算 `contracts.lock`（`python -m mnesis_canonical.contracts_check --generate`，
ambrosia 侧是 `python scripts/update_contracts_lock.py`）→ ④ 两者一起提交，CI 的 `verify_contracts_lock` 会比对。
现行样板见 `mnesis-ambrosia/requirements.txt`。

**为什么现在别钉 tag**：仓里目前只有 **`v0.5.0`** 一个版本 tag（打在 2026-07-28 的提交上），
而它**早于 C13**——`v0.5.0` 的树里根本没有 `mnesis_canonical/objects_jsonl.py`。
也就是说，钉 `@v0.5.0` 的 C13 消费方会拿到一个 `import mnesis_canonical.objects_jsonl` 直接 ImportError 的包。
在下一个 tag 打出来之前，**sha 是唯一能拿到本登记簿所述契约的钉法**。

**将来解冻后怎么切回版本钉**：按 `docs/RELEASE_CHECKLIST_v1.0.md` §0/§7/§8 走完首发（需 Muso 拍板解冻 + 有 PyPI 账号权限的人做仓外那步），
包真的能 `pip install mnesis-canonical==<version>` 装上之后，消费方再把上面那行整体换成：

```
mnesis-canonical==X.Y.Z
```

切换那一刻请一并回来把本节改掉 —— 本节说的是**当下真实可执行**的装法，不是理想状态。

## 扩展登记表（Extension Registry）

> **问题**：Iris 的四个手部字段能在库里躺半个月没人发现，根因是「扩展的成本高于隐瞒的成本」。
> **解法**：把扩展设计成一等公民、合法且可见。保留 `x-<vendor>.` 命名空间，校验器对越界未知键发警告（不是错误），
> 生产方发一个不需要跨仓协调的 PR 就能登记。

### 登记流程

1. 生产方在 `extensions/registry.json` 的 `extensions` 数组里加一条记录，包含 `name`（`x-<vendor>.<field>`）、
   `owner_repo`、`since`、`description`、`promotion_status`。
2. 开一个**只改本文件**的 PR——不需要跨仓协调，不需要契约变更流程。
3. 校验器不认扩展名（标准字段名唯一），但扩展名因 `x-<vendor>.` 前缀不触发未知键警告。
4. 晋升路径：登记扩展 → 标准字段（改名 + 迁移函数 + 弃用窗口）。见 `extensions/registry.json` 中
   `promotion_status: promoted` 的样板（Iris 四个旧字段）。

### 登记表 schema

`extensions/registry.schema.json` 定义登记表格式。`extensions/registry.json` 是当前登记表。

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `name` | str | ✅ | `x-<vendor>.<field>` 格式，如 `x-iris.hand_left_kpts3d` |
| `owner_repo` | str | ✅ | 拥有该扩展的仓库，如 `Mnesis-Labs/Mnesis-Iris` |
| `since` | str | ✅ | 首次引入日期（YYYY-MM-DD） |
| `description` | str | ✅ | 扩展字段含义 |
| `promotion_status` | enum | ✅ | `registered`（仍为扩展）、`promoted`（已晋升为标准字段）、`deprecated`（正被淘汰） |
| `promoted_to` | str | 条件 | 晋升后的标准字段名（`promotion_status=promoted` 时必填） |
| `promoted_in_issue` | str | 条件 | 晋升的 issue 链接（`promotion_status=promoted/deprecated` 时推荐） |
| `type` | str | 否 | 字段的 JSON 类型，如 `float[63]`、`string` |

### C1 变更记录（additive-only；老数据零破坏）
- **2026-12-30（重基于 main `d239d35`，替代 #167；原 2026-09-30）· embodiment registry 增 `dual_so_arm101`（双臂 SO-ARM101，12 关节；issue #165）**：登记双臂 SO-ARM101——`arms:2`、`dof_per_arm:5`（与单臂 `so_arm101` 同口径：5 个转动关节 + Jaw）、`joint_names` 12 个（先左后右：`left/{Rotation,Pitch,Elbow,Wrist_Pitch,Wrist_Roll,Jaw}` + 右侧同名）。`joint_limits`（弧度）**取自 SIM 实际运行的 MJCF**（Daedalus `simulation/mujoco/so_arm101.xml` @ `c7bd96f7` 的 default class range，左右相同）：Rotation `[-1.92,1.92]` · Pitch `[-0.1,3.14158]` · Elbow `[-0.18621,3.12779]` · Wrist_Pitch `[-1.66,1.66]` · Wrist_Roll `[-2.79,2.79]` · Jaw `[-0.174,1.75]`。这就是头显录制时 `observation.state` 的口径——SIM 回报的 qpos（模型系），**与单臂 `so_arm101` 条目的 Pitch `[-3.32,0.174]` / Elbow `[-0.174,3.14]` 不同**（那一份是 menagerie so_arm100 MJCF 口径，`assets.mjcf` 也指向 `so_arm100`）。这是已知分歧，本卡**不去统一**；在对齐之前，头显按 SIM 的模型系原样记录、不做换算，单臂 `so_arm101` 是否跟着改由 canonical 另行决定。`assets.mjcf` 写 `""`（源文件为 Daedalus `simulation/mujoco/so_arm101.xml` @ `c7bd96f7`，**不拷进本仓**）；`gripper_range [0.0,1.0]`、`base_frame "world"`；`capture` / `capture_profiles` 不写（无真值来源）。文件：`embodiments/dual_so_arm101.json` + `mnesis_canonical/embodiments/dual_so_arm101.json`（root+package 双份逐字节相同）；`tests/test_embodiment.py` 增 loader 按 id 取条目（`len(joint_names)==12`、左右各 6、顺序如上）+ 一条 `profile:"robot_v2"` / `embodiment_id:"dual_so_arm101"` / state 与 action 各 12 / `observation.images.head` 的帧过 `validate_frame`；同步更新 `tests/test_embodiment_package_resources.py` 与 `tests/test_wheel_install.py`。**不改 schema / `validate.py` / 单臂 `so_arm101.json` / 冻结导出**；现有 `robot_v2` 校验器不按 registry 检查 state 长度（`robot_nonvisual_v1` 另行检查）。
- **2026-08-18 · C6 草案转正：manifest 加可选 `clock` 时钟同步段（issue #118 · C6 生效）**：episode `manifest.json` 新增可选 `clock` 块，把「已同步」从口头承诺变成**落盘的实测量**。字段（camelCase）：`source`（**块内必填**，受控枚举 `ptp` / `tsf` / `ntp` / `none` —— 三种来源精度差两个数量级，下游信任阈值必须按来源区分；`none`=未同步，**明写好过留空让人以为同步了**）、`refDeviceId`（多机会话里谁持参考钟，与 `provenance.deviceId` 同命名空间；参考钟不是录制设备之一时省略）、`offsetNs`（相对参考钟的**有符号**偏移，定义为 `t_reference = t_device + offsetNs`）、`estErrorNs`（该偏移的 1σ 估计误差，≥0）。**比草案原文多的两项各有原因**：① `estErrorNs` —— 「偏移 123μs ± 0.5ms」和「± 50ms」是两种数据，只给偏移不给不确定度，下游照样判断不了可融合性，故 **`offsetNs` 与 `estErrorNs` 成对出现，缺一即报错**；② `source` —— 见上。**`source: "none"` 禁带 `offsetNs`/`estErrorNs`**：未同步是真实状态、`0` 是真实偏移，把前者编码成后者正是 2026-07-28 升为铁律的「缺失 = 未知，禁带内哨兵」。**与 #113 配套**：多机同录靠 `provenance.sessionId` 归组、靠各自 `clock` 校正到同一时间轴，两张卡合起来才构成完整多机融合能力。全块 optional → 现存 manifest 一份都不失效，纯 additive；**块缺失 ≠ 偏移为零**，消费方不得据此假定已同步。规则在 Python 侧（`clock_errors`，无 `jsonschema` 也生效）与 JSON Schema 侧（`required`/`dependentRequired`/`if-then`）**双份钉死**，测试禁止两者漂移。`SPEC.md` §Clock synchronisation / `manifest.schema.json` / `mnesis_canonical.manifest`（`build_manifest` / `manifest_for_episode` / `write_manifest` 收 `clock=` kwarg，新增 `CLOCK_SOURCES` + `clock_errors`）/ `tests/test_manifest.py` 同步。**Owner：canonical 定义字段，各设备端各自测量并填写**（草案「Owner 待定」一项一并请拍）。**消费方**：Argus / 龙旗 DatCap 多机融合（P3 验收判据「2 台同录、事后对齐残差实测 <1ms」直接读本块）、Daedalus 机器人端（C6 原点名项）、Ambrosia ingest（按 `source` + `estErrorNs` 设可融合性门）。
- **2026-08-11 · manifest 加可选 `provenance` 溯源段（issue #113 · C1-vNext · Muso 拍板）**：episode `manifest.json` 新增可选 `provenance` 块，回答「这段数据是谁产的、用哪次构建产的、属于哪次会话」——现有 manifest 字段全是形状与大小，无法回答这三个问题。字段（camelCase，随 manifest 既有风格）：`schemaVersion`（产出时 canonical 版本）、`captureApp`（采集面标识 `"iris"`/`"argus"`，与 `source.device` 正交）、`appVersion`（采集端 semver）、`gitSha`（采集端构建 commit SHA，溯源真正有用的那一个）、`deviceId`（**匿名化**设备标识 `hex(sha256(salt || raw_id))[:16]`，salt 由采集端保管且不随数据走）、`sessionId`（多机同录共用的会话标识，事后归组唯一键）。全部 optional、`provenance` 块本身也 optional → 现存 manifest 一份都不失效，纯 additive。不动 `canonical_frame.schema.json`（溯源是 episode 级属性，逐帧重复存是浪费）。**消费方**：Iris（N4 唯一阻塞项，字段全部现成：`git_sha`/`app_version` 从 `BuildConfig`、`device_id` 端上哈希、`session_id` 端上生成）、Argus / 龙旗 DatCap（`record.json` 已按这套字段设计）。`SPEC.md` §Manifest provenance / `manifest.schema.json` / `mnesis_canonical.manifest` / `tests/test_manifest.py` 同步。
- **2026-07-28 · 升两条通则：「缺失 = 未知，禁带内哨兵」+ 字段级 status（issue #70；来源 Parthenon#47 评审）**：两条都是本仓已临时拍过、但从未升成通则的规范，此前每加一个字段都要重新吵一遍。① 升 `SPEC.md` §Conventions 为铁律：「缺失 = 未知，禁带内哨兵」—— 任何情况下不得用 `0`、零向量、`-1`、`NaN`、`""`、存在标志位等带内哨兵值编码「未知/不适用」，不知道就省略该键；消费方 MUST NOT 给缺失可选字段填默认值。回指两次既有拍板：2026-07-21 `action.gripper` 缺失 ≠ `0.0`、2026-07-27 `spatial_anchor_pose_SE3` 缺失 ⇒ 跳过一致性校验（不回退 `head_pose_SE3`），并自动出局 #47 里 `hand_pose`（标志位 + 63 个零）一类带内哨兵方案。② 升字段级 `status`（`experimental` / `stable` / `deprecated`）为 `SPEC.md` §Versioning 正式定义：`experimental` = 已收编可产可校验但 stable 前可改名/改形、不算破坏性；`stable` = 冻结、仅 additive、改名需 major；`deprecated` = 将移除、须附 `deprecated_since` + 迁移指引。`canonical_frame.schema.json` 每个 property 标 `x-status`（现有字段一律 `stable`，`observation.hand.*` 七字段标 `experimental`），`SPEC.md` 字段表加 Status 列并删除一份重复的「C8」夹爪行。③ `mnesis_canonical.schema` 新增 `FIELD_STATUS` + `EXPERIMENTAL_KEYS` 常量；`validate.{validate_frame,validate_frames}` 新增 `strict_stable` 参数、CLI `validate --strict-stable` 拒收含 experimental 字段的帧（下游「只吃冻结字段」的开关）。**老数据零破坏**：`strict_stable` 默认关闭，不加 flag 时 experimental 字段照常校验通过。SPEC.md / `canonical_frame.schema.json` / `mnesis_canonical.{schema,validate,__main__}` 同步。
- **2026-07-27 · 手部关键点 `observation.hand.*`（C11 结案；Parthenon#47 / 本仓 #68；Muso 拍板）**：帧新增 7 个**可选 / additive** 字段，把骨架级手部数据收进单一标准，取代 Iris 私产的 `hand_left_kpts3d` / `hand_right_kpts3d` / `hand_kpts_source` / `hand_pose`。① `observation.hand.left` / `.right`：关节**位置**，展平 `[x,y,z,…]`（米），**变长** —— 长度 = `3 × K`，`K` 由 `observation.hand.layout` 经**骨架登记表**（新增 `skeletons/<id>.json`）解析，与 `embodiment_id` 的 `joint_names` 定义 `observation.state` 长度是同一机制。**不定长 63**：定长会把 MediaPipe 的 21 点拓扑冻进开放标准，而 Eidolon C2（WebXR 25 关节 / OpenXR 26，且带逐关节朝向）与 xMimic 类骨架 retargeting 吃的正是朝向。② `.rot`：关节**朝向**，展平四元数 `{x,y,z,w}`，长度 `4 × K`，仅原生提供朝向的来源填。③ `observation.hand.layout` + `observation.hand.frame`（`world` / `head_anchored` / `hand_local`）—— **有关键点时两者必填**：`frame` 是「2.5D 近似而非真 3D」这条警告的**机器可读形式**，消费方按 `frame == "world"` 过滤，而不是去认某个 source 字符串。④ `observation.hand.source` 只当溯源标签（开放集），不承载几何语义。**手不在场时整键省略**（不发零向量、不许 null）。**`hand_pose`（128 floats）不进 wire**：它是前两者的派生投影，且用标志位 + 补零编码缺席，与本次同时升为铁律的「缺失 = 未知，禁带内哨兵」冲突 —— 归 LeRobot 导出期投影。字段标 **`experimental`**（`SPEC.md` §Versioning 新增字段级 status）：已在产的数据当天进标准，同时保留 stable 前改名的权利。已注册布局：`mediapipe_hand_21`（stable）、`webxr_hand_25` / `openxr_hand_26`（experimental，**待 Eidolon 按真机实现核对**）。`SPEC.md` §Hand keypoints / `canonical_frame.schema.json` / `mnesis_canonical.{schema,validate,skeleton_registry,migrate}` / `skeletons/`（root+package 双份）/ `contracts/canonical_frame_schema_REFERENCE.md` 同步。**消费方对齐**：Iris 按新名改 `CanonicalFrame.toJsonLine`、补 `layout=mediapipe_hand_21` + `frame=head_anchored`、摘掉 `hand_pose`、重新 vendor schema 并从 `contracts.lock` 的 `local_extensions` 摘掉这四个字段；存量数据跑 `python -m mnesis_canonical migrate <data.jsonl> --out <data.jsonl>`。**校验器只认新名，不认双名** —— 标准里的别名从来不会死。
- **2026-07-24 · embodiment registry 增 `capture` 段 + `capture_profiles` 预设（issue #41，Muso 站会直派 2026-07-22）**：embodiment registry（`embodiments/<id>.json` + `embodiment.schema.json`）新增两个**可选/additive**结构，把"换型即配好采集参数"收进契约单一真值——设备端换 embodiment id 即拿到帧率/相机组合/夹爪语义/示教模式/标定要求，无需各消费端硬编码。① `capture`：`default_fps`、`max_duration_s`、`cameras[{name,resolution,fps?}]`、`gripper_capture{mode∈continuous|binary|none, normalized_range?}`（物理行程仍在 `gripper_range`，不在此）、`demonstration_modes⊆{kinesthetic,leader_follower,teleop_only}`（消费端据此切采集 UI）、`calibration{hand_eye_required}`。② `capture_profiles`：命名预设数组 `{name,task?,fps?,cameras?,annotation_template?}`，一机可挂多套。两机型真值：`so_arm101`=leader_follower / front+wrist@640×480 / 30fps / 免手眼标定；`airbot_play`=kinesthetic（重力补偿拖动示教）/ wrist@640×480+front@1280×720 / 30fps / 免手眼标定。**老 registry 条目无这两段仍校验通过**（既有测试零改动）。SPEC.md（§Embodiment registry — capture section，含消费端升版路径）/ `embodiment.schema.json`（root+package 双份同步）/ conformance `tests/test_capture.py` 同步。消费方（Ambrosia 采集/控制台、AIRBOT 采集端）按 additive 惰性接入：换型时读 `capture` 配帧率/相机/时长，按 `gripper_capture.mode` 与 `demonstration_modes` 切 UI，`hand_eye_required` 为真则标定前禁录，`capture_profiles` 按 `name` 供选。
- **2026-07-21 · `action.gripper`（Parthenon#16 问题二 = A，Muso 拍板）**：帧新增可选字段 `action.gripper`，类型 `float`，**归一化 `[0.0, 1.0]`**（`0.0`=完全张开，`1.0`=完全闭合）。字段缺失 = 该数据源不提供夹爪信息（**≠ `0.0`**）；越界/非数值报错，缺失不报错。`action` 向量长度不变（夹爪是独立可选字段，非把 action 扩成 7 维）。物理行程由 embodiment registry 描述，不进逐帧数据。SPEC.md / `canonical_frame.schema.json` / `mnesis_canonical.validate` 同步。消费方（Iris/Eidolon/Daedalus/Ambrosia）按 additive 各自接入，缺失即按无夹爪处理。
- **2026-07-22 · `observation.gripper[.left|.right]`（Parthenon#20 拍板 A，Muso）**：帧新增可选**观测侧**夹爪字段，类型 `float`，**闭合程度归一化 `[0.0, 1.0]`**（`0.0`=完全张开，`1.0`=完全闭合）——**方向与 `action.gripper` 一字不差一致**。`observation.gripper`=单/主夹爪（任意 profile）；`.left` / `.right`=双臂 `robot_v2`。缺失 = 无夹爪观测（**≠ `0.0`**）；越界/非有限报错。语义与 C3 `arms[].gripper` 对齐。SPEC.md / `canonical_frame.schema.json` / `mnesis_canonical.{schema,validate}` / `contracts/canonical_frame_schema_REFERENCE.md` 同步。**背景**：原 PR#39 曾误把观测侧定义为 `0`=闭合（与 `action.gripper` 相反），本次统一改向。

### C3 说明记录（端点补明确 → v1.6 additive 字段新增 → v1.7 WebRTC 信令 additive）
- **2026-09-26 · 发现层登记：`EIDOLON-DISC/1` UDP 定位 + `GET /xr-bridge` 元数据 v2（Daedalus#950 · Eidolon ED-H3 · 不属于 C3 消息集，登记以防两端再各说各话）**：发现 ≠ 授权，只回答「这里有个 xr_bridge、哪个协议版本、哪些端口」，真实连接仍走 C3 `hello` 握手 + TLS。UDP 段：头显广播 `EIDOLON-DISC/1 PROBE nonce=<8hex>` 到 `<发现端口>/udp`（缺省与 WS 端口同号，线上 8442），桥**单播回源地址** `EIDOLON-DISC/1 BRIDGE nonce=<回显> port=<ws> ver=<C3 PROTOCOL_VERSION> [model=<robot_model>] [video=<视频 WS 端口>] [amb=<Ambrosia 端口>]`——硬限制：≤160 B、≤8 token、值 ≤48 字符、字符集 `[0-9A-Za-z._+-]`、未知键忽略、超预算按 `model → video → amb` 顺序丢可选项；**host 只取 UDP 源地址，载荷永不带主机**（带主机就把发现变成了重定向）。HTTP 段：`GET /xr-bridge`（仅此路径，**不能占 `/`**——WS 握手默认路径就是 `/`）返回 `discovery_version=2` JSON：`service="xr_bridge"`、`protocol_version`、`ports.{ws,video_http,video_ws}`（`ports.video` 为 `video_http` 的过渡别名，保留一版）、`robot_model`、`mode`、`model.{revision,nq}`、`ambrosia.port`（可选）、`discovery.{udp,udp_port}`、`started_at`、`hostname`。跨仓金样（两仓测试共用同一串）：`EIDOLON-DISC/1 BRIDGE nonce=0a1b2c3d port=8452 ver=<PROTOCOL_VERSION> model=so_arm101 video=8455 amb=8800`。真值：Daedalus `src/lerobot/xr_bridge/discovery.py` + `docs/integration/XR_BRIDGE_DISCOVERY.md` §6；头显 Eidolon `Logic/BridgeDiscoveryProtocol.cs`。`ver` 就是 C3 `PROTOCOL_VERSION`，C3 升版时随之变化，**发现层不另起版本号**；`discovery_version` 只管 HTTP blob 字段集。mDNS 明确**不做**（Pi/systemd 与 host/launchd 多播权限不一致）。
- **2026-07-28 · WebRTC 信令三消息（issue #60，C1 架构拍板后落卡）**：C3 v1.7 新增三条 WebRTC 信令消息——`video_offer`（消费端 → 机器人侧，SDP offer）、`video_answer`（机器人侧 → 消费端，SDP answer）、`video_ice`（双向，ICE candidate 交换）。**多订阅者字段**：`stream_id`（目标视频流标识）+ `subscriber_id`（订阅者标识）——机器人侧通过此字段区分「这条 answer 是回给 Web 还是回给 Quest」。**QoS 提示**：`qos_hint`（可选枚举，`low_latency` / `stable`），各订阅者 ABR/缓冲策略凭此区分，编码侧一路编码不分裂。**V2 预留**：`codec` / `width` / `height` 字段已定义但暂不实现 360° 全景。**additive 声明**：≤v1.6 客户端忽略三消息，视频退回到 MJPEG 线，遥操作核心功能零破坏。**JSON Schema**：`contracts/webrtc_signaling.schema.json` 附正例+反例测试。**消费方升版路径**：见本节末。**两侧测试**：Daedalus 侧 harness 需新增 `video_offer`/`video_answer`/`video_ice` 信令回合；Eidolon 侧 webapp `protocol.js` 需新增三条消息处理。
- **2026-07-22 · `arms[].gripper` 端点定义补明确（Parthenon#20 拍板 A，Muso）**：C3 wire 的 `arms[].gripper` 原仅写「夹爪开度 [0.0, 1.0]」**未定义端点**（本次分歧根源）。补明确为「夹爪**闭合程度** [0.0, 1.0]：`0.0` = 完全张开，`1.0` = 完全闭合」，方向与 canonical `action.gripper` / `observation.gripper` 一致。**这是把既有模糊补明确，wire 版本不变（仍 v1.5）**，`XR_ROBOT_CONTRACT.md` / `xr_bridge_SPEC.md` 同步并附消费方核对提示。既有实现（Daedalus xr_bridge / Eidolon / airbot webapp）在此定义明确前可能按相反方向理解，接入前须各自核对——各仓核对属后续独立卡。
- **2026-07-25 · `HandGoal` 新增 confidence/axes/buttons（Daedalus PR#157，Muso 拍板）**：C3 `HandGoal` 新增三个可选字段——`confidence`（float，缺省 1.0，<0.3 视同 `tracking:false` 做安全降级）、`axes`（float 数组，缺省空）、`buttons`（bool 数组，缺省空）。三字段全部可选且向后兼容：不带这些字段的老帧行为完全不变。**动机**：`confidence` 支持渐进降级（追踪中逐步丢失而非二值丢失），`axes`/`buttons` 给 PICO 适配器（#152）映射 XRoboToolkit 全量手柄输入用。本次为 additive 变更，并入 **v1.6**（与同期 PR#39「相机控制协商/视频能力声明」additive 变更同属该 v1.5→v1.6 版本窗口，两者共享同一次 minor 升版，互不冲突）。**两侧测试**：Daedalus 侧 `tests/xr_bridge/test_frame_schema.py` + `test_safety.py`（已随 #157 合并）；Eidolon 侧 webapp `protocol.js` 补发仍在做（#155 T3，标注 pending）。

## C12 双端语义契约（PS0 · 契约先行 · canonical 定义，两端只读消费）

> 来源：Muso 2026-07-28 拍板新增 **PS 轨（双端识别与共定位）**。设计全文 Parthenon `research/25-dual-endpoint-perception-and-colocalization_2026-07-28.md`（Parthenon#58）；决策落点 Daedalus ADR-004（Daedalus#238）；排期 Parthenon `ROADMAP.md` T2-percep。本仓 issue #77。
> **契约先行的理由**：机器人端（Daedalus）与头显端（Eidolon）产出的是**同一种东西**。两端各自定义 schema，融合器第一天就要写适配层，`class_id` 立刻漂移。照 C1 视频信令先例：canonical 先行，两端只读消费。
> **边界**：本仓**只定契约不写实现**。融合逻辑归 Daedalus（ADR-004），头显侧消费归 Eidolon。

**定稿件**：`SPEC.md` §Dual-endpoint semantic perception（权威定义）· `mnesis_canonical/semantic.schema.json`（JSON Schema，供非 Python 端校验）· `mnesis_canonical/semantic.py`（参考校验器）· `taxonomies/object_class_v1.json` + `taxonomy.schema.json` + `mnesis_canonical/taxonomy_registry.py`（`class_id` 取值域）· `examples/semantic/`（golden 样本）· `tests/test_semantic.py`（本侧测试）。

三层，故意分开：**`ObservationLabel`**（某一端的单次观测，本身不权威）→ **`scene_graph`**（融合产物，机器人端权威，label = ObservationLabel + `state`/`witnesses`/`dispute`）→ **三个 8442 消息**（信封 v1 = C3 公共头 `{type,seq,ts,body}` 原样，因为与 30 Hz teleop 共用同一条 socket）。

### 本仓定稿对草案的三处收紧（以本仓定稿为准）

1. **时间戳统一纳秒整数**：草案的 `observed_at`（浮点秒）定为 **`observed_at_ns`（int64 Unix 纳秒）**。标准里已有且仅有一种时间单位——`t_ns` / `t_hw_ns` / `events.jsonl` 的 `t_ns` / C3 信封 `ts` 全是整数纳秒；一个 wire 格式里放两种单位，边界转换出 bug 只是时间问题。单位写进字段名。同理 `updated_at_ns` / `computed_at_ns`。PS0 是 PS 轨第一张卡、两端尚无实现，此时统一成本最低。
2. **`frame_id` 收成闭集 `{map}`**：草案写「必须是共同参考系，不接受局部系」，本仓把它变成**可校验事实**——`cam_overhead` / `headset` / `base_link` 一律拒收。头显端先用 `colocalization` 外参把点变换到 `map` 再发；不可融合的标签宁可被拒，不可被静默错融。
3. **`confidence` 必填**：没写置信度的输入没法参与融合。人裁决标签填 `1.0`。

### 关键设计（消费方按此实现，勿自行发挥）

- **`source` 枚举第一天就含 `headset` / `human`**，尽管头显侧识别（PS4）与人裁决尚在 backlog。后补枚举值是契约变更，每个硬编码二值分支的消费方都得回头改一遍；现在加进去零成本。**上行 `semantic_label` 只收 `headset` / `human`**——`robot` 标签本来就在权威侧，不上行。
- **`class_id` 取值域 = `taxonomies/object_class_v1.json`，消费方不得自造**。经**分类登记表**（`mnesis_canonical.taxonomy_registry`）解析，与 `skeletons/` 定义 `observation.hand.layout`、`embodiments/` 定义 `observation.state` 是同一机制——标准里只保留一种「取值域在别处声明」的做法。缺类别 = 对该文件开 PR。`unknown` 是「几何观测到了但类别未定」的**真实观测**，不是缺登记项的兜底。JSON Schema 内的 enum 由该文件生成，`tests/test_semantic.py` 钉死两者一致（头显端用 JS 校 schema，漂移即两端松紧不一）。
- **`stale` 标签不从图里删**：「我不再看见它」和「它不在了」是两个断言，只有产出方分得清。消费方降级渲染，不当作消失。
- **`dispute` 与 `state == "disputed"` 严格互为充要**，键 ⊆ `witnesses`，值取自同一分类表且必须真的不同。缺了它，图只记录「有过分歧」而不记录分歧内容，而人裁决恰恰只需要后者。
- **`witnesses` 必须含标签自身的 `source`**；`label_id` 图内唯一；空 `labels` 合法（空地图是真实状态）。
- **`colocalization_stale` 不是第四种消息**：它就是 `colocalization` 消息带非 `ok` 状态，共定位健康度只有一处可读。`state == "lost"` 时 **`T_map_headset` 必须整键省略**——拿单位阵顶替会把所有头显标签静默堆到地图原点（同「缺失 = 未知，禁带内哨兵」铁律）。`state == "ok"` 时 `T_map_headset` + `quality` 必填。
- **低频是硬要求，不是建议**：`scene_graph` 1–5 Hz 变更驱动、`colocalization` ≤1 Hz + 事件、`semantic_label` 事件驱动 ≤5 Hz，天花板由 `PS_MAX_HZ` + `validate_ps_stream` 实测校验。有多条观测要发就**批进一条 `semantic_label`**（body 收数组），不要连发。**变更驱动 = 没变更就该静默**，1 Hz 是标称下限不是心跳，消费方不要照它实现 keep-alive。

### 消费方解阻塞（PS0 已定稿，以下可开工）

- **Daedalus（PS1 机器人端识别 / PS2a 融合 / PS3 桥接，C12 消费方 + ADR-004 Owner）**：把 `mnesis-canonical` 的 sha 钉推进到含本契约的提交（装法见上文「消费方怎么装 / 升 `mnesis-canonical`」——**不是** `pip install mnesis-canonical`，该包不在 PyPI），随后 `from mnesis_canonical import validate_observation_label, validate_scene_graph, validate_ps_message`；识别输出按 `ObservationLabel` 发，融合产物按 `scene_graph` 发（`revision` 每次变更递增），`class_id` 只用本仓分类表。8442 上按 `type` 分派三个新消息，与既有 `C3_*` 消息同信封共存。
- **Eidolon（PS2b 头显消费，C12 消费方）**：vendor `mnesis_canonical/semantic.schema.json` 走 JS 侧 Draft 2020-12 校验；下行按 `scene_graph.revision` 判断是否重绘（不变则不重绘）；共定位健康度只读 `colocalization.state`；头显侧标注上行走 `semantic_label`（`source: "headset"`，人裁决 `source: "human"`），发前先用 `T_map_headset` 变换到 `map`。**头显侧识别（PS4）落地时不需要改契约**——枚举已就位。
- **两端共用**：`examples/semantic/` 四个 golden 样本（含 `disputed` / `stale` / `source:"headset"` 三个边界样本）直接当 fixture 用。
- **未动 `contracts/`**：PS 消息不改 C1 帧、不改 C3 既有消息，故 `contracts/*.md` 与 `contracts.lock` 本次零改动（本仓契约只读纪律）。C3 侧若要把这三个消息一并镜像进 `XR_ROBOT_CONTRACT.md`，属 Daedalus（C3 Owner）的独立卡。

### C12 vNext 草案 v1.1 · `colocalization` 登记头显生产者（2026-09-02 · **提案，未生效** · 走「变更流程」第 1 步）

> 来源：Eidolon PS2b 已合并 #225（手动 3 点 AprilTag 对齐 → `T_map←headset`）+ #230（漂移监测）；提案全文 Eidolon `docs/integration/PS2B_COLOCALIZATION.md` §4；登记卡 Eidolon#226 Part 2。设计依据 Parthenon `research/25` §5 D2（「头显端：手动 3 点戳 tag 角点 → 解 `T_map←headset`」）与 Daedalus ADR-004 §3.2（方案 A 采纳：两端各自锚定同一物理 tag）。
> **性质**：additive-only（C12 v1 → v1.1，DEV_GUIDE §7「additive = minor」）。现有两份 golden（`colocalization.json` / `colocalization_stale.json`）在 v1.1 下**逐字节仍然合法**。本节只登记形状与规则，**不改 `semantic.schema.json` / `semantic.py` / 测试**——那是「变更流程」第 2 步（Owner 仓落地卡），待 Tech Lead 拍板后另开；包版本号（0.6.0 → 0.7.0）随落地卡升，不随本提案。

**要解决的缺口（一句话）**：C12 v1 把 Eidolon 登记成 `colocalization` 的**纯消费方**（上文「消费方解阻塞」：「共定位健康度只读 `colocalization.state`」），SPEC 只写「bidirectional」却没说哪一向由谁产出什么；而 PS2b 实际落地的正是**头显自己解出 `T_map_headset`**（research/25 D2 从第一天就是这么设计的）。两端都能产出同一个量、契约里没有生产者判别位 → 头显侧按仓规不得单方面发明线格式，上行链路因此卡住。

#### 1. 方向登记（本提案唯一的阻塞项）

| 向 | 生产者 | `source` | 携带什么 | 频率 |
|---|---|---|---|---|
| **上行** headset → bridge | Eidolon PS2b | `"headset"` | 头显自己解出的 `T_map_headset`（手动 3 点）+ 方法感知的 `quality` + 状态/事件 | 变更驱动：状态转移（solved / stale / lost）必发；`ok` 期间可选 ≤1 Hz 刷新漂移读数；**没变更就静默** |
| **下行** bridge → headset | Daedalus PS2a | `"robot"` | 机器人侧对共定位健康度的判断（`state` / `event` / `reason`）；`T_map_headset` 仅在机器人侧确有该量时携带 | ≤1 Hz + 事件（v1 既有约束不变） |

- **`body.source`（新增，可选，枚举 `headset` \| `robot`）**：与 `ObservationLabel.source` 同一枚举的子集（不含 `human`——人不产出外参），做法照 `semantic_label` 上行把枚举收窄到 `{headset, human}` 的先例。**v1.1 起任何新生产者 MUST 填 `source`**；schema 层保持可选只为不破坏 v1 已发出的消息。**缺失 = 未知，禁止消费方默认成任一端**（SPEC §Conventions 铁律）：融合器收到无 `source` 却带 `T_map_headset` 的消息，按「来源未知、不得参与融合」处理，可记警告。是否在下一个 major 转为必填，见 §4 待定 Q-A。
- **谁是融合 owner 不变**：仍是机器人端（ADR-004）。头显上行的 `T_map_headset` 是**一次观测**，不是权威值——与 `ObservationLabel` 之于 `scene_graph` 同一层级关系。机器人侧收到头显外参后怎么用（直接采信 / 与自身 `T_map←tag` 交叉校验 / 只做健康度参考）归 Daedalus PS3，不进本契约。
- **同一 `map_id` 是前提**：两端锚定的是同一张物理 tag，`map_id` 必须一致（v1 既有要求）。头显侧当前**没有** `map_id` 来源——见 §4 待定 Q-E。

#### 2. `quality` 方法感知（additive）

v1 的 `quality{rmse_m, inlier_ratio, match_count}` 是特征/点云配准的度量。对手动 3 点解，`inlier_ratio` 恒 1.0、`match_count` 恒 3——3 个对应点是刚体位姿的**最小集**，没有外点剔除这一步，剔掉任何一点就解不出来。照填等于往契约里塞两个常量，对融合器零信息量还会被误当作置信度。因此：

```jsonc
"quality": {
  "method":        "manual_3pt",   // 新增·可选·枚举 manual_3pt | tag_detect；缺失 = v1 语义（下列 v1 三字段照旧）
  "rmse_m":        0.012,          // v1 既有·仍必填。manual_3pt 下定义为 3 个角点 Horn 解后的残差 RMS（米）
                                   //   —— 不另起 residual_m：同一个量一个名字（SPEC「one convention per standard」）
  "facing_ok":     true,           // 新增·manual_3pt 必填·bool。解出的 tag 正面朝向操作员——3 点共面解的
                                   //   镜像歧义（绕面内轴翻 180° 是真旋转，残差为 0）唯一的防线；false 不应出现在 state:"ok"
  "drift_state":   "within",       // 新增·manual_3pt 必填·枚举 unmonitored | within | exceeded
                                   //   unmonitored = 拿不到空间锚、根本没在监测（Editor / 纯 VR 兜底 / 锚子系统未起）
                                   //   —— 「没漂」与「没在监测」必须分得开，这是三值而非 bool 的原因；
                                   //   exceeded 与 state:"ok" 矛盾（此时头显侧已把外参清成单位量，只会以 state:"lost" 上报）
  "drift_trans_m": 0.007,          // 新增·可选·仅 drift_state != unmonitored 时携带；平移漂移读数（米）
  "drift_rot_deg": 1.2,            // 新增·可选·同上；旋转漂移读数（度）
  "inlier_ratio":  0.91,           // v1 既有 → method == manual_3pt 时**可省略**（退化量，见上）；其它情况仍必填
  "match_count":   428             // v1 既有·可选不变；manual_3pt 时省略
}
```

- **`method == "tag_detect"` 只预留枚举值、不定义字段**——照 `source` 枚举第一天就留 `headset` 位的先例（后补枚举值是每个硬编码分支消费方都要回头改的契约变更）。机器人侧（Daedalus PS2a）真实产出的度量是 `continuous_frames` / `drift_m` / `age_s`（见 §4 Q-H），该方法下的 `quality` 字段由 Daedalus 作为生产者另提。
- **`inlier_ratio` 由「必填」改为「`method == manual_3pt` 时可省略」是放宽而非收紧**：所有 v1 合法消息在 v1.1 下仍合法；反向（v1.1 的 manual_3pt 消息被 v1 校验器拒收）只影响尚不存在的 v1 消费实现（Daedalus 融合器目前不消费 canonical 形状的 `colocalization`，见 Q-H）。

#### 3. `state` 语义保持兼容 · 头显五态 → canonical 三态映射（登记为规范映射）

| 头显侧（`ColocalizationStatus`） | `state` | 带 `T_map_headset`？ | `event` / `reason` | 说明 |
|---|---|---|---|---|
| `Solved` | `ok` | 是 | — | 唯一开叠加的状态；`quality` 必填（v1 规则） |
| `Stale`（超龄 / AR 追踪掉过） | `stale` | 是（last-known，仅供对端判陈旧程度，**不得渲染**） | `colocalization_stale` + reason | v1 既有语义 |
| `NeedsRealign`（漂移超阈值，#230） | `lost` | **否，整键省略** | `colocalization_stale` + reason=`"drift exceeded …"` | 头显侧已把外参清成单位量——「拿不到已作废外参」与 v1「`lost` 禁带外参」**天然同构**；`lost` 在 SPEC 的定义是「no usable extrinsic」，本提案认为已覆盖此情形，**不加第四态**（待拍板，Q-B） |
| `Failed`（解算被拒） | `lost` | 否 | `colocalization_stale` + reason=拒收原因（`collinear` / `size mismatch` / …） | 从来没有过有效外参 |
| `Idle` / `Marking` | **不发** | — | — | 没有可上报内容；变更驱动 = 没变更就该静默 |

`state == "ok"` ⇒ `T_map_headset` + `quality` 必填、`quality.facing_ok == true`、`quality.drift_state != "exceeded"`；`state == "lost"` ⇒ 禁带 `T_map_headset`（v1 规则原样）。

#### 4. 待定（**需 Tech Lead / Muso 拍板，本提案只登记不决策**）

- **Q-A · `source` 何时转必填。** 本提案：schema 可选、v1.1 起生产者 MUST 填、消费方对缺失按「未知」处理。备选：直接必填（破坏两份 v1 golden → major）。倾向前者。
- **Q-B · `NeedsRealign → lost` 要不要第四态。** 本提案：不加，`lost` = 「无可用外参」已覆盖，原因走 `reason`。若 Tech Lead 认为「锚显式丢失」与「外参因漂移作废、需人工重对齐」对融合器有不同处置价值，则加 `realign` 态（additive），并同步 `COLOCALIZATION_STATES`。
- **Q-C · `computed_at_ns` 的时基换算约定。** 头显侧只有单调钟（`Time.unscaledTimeAsDouble`），canonical 要 int64 Unix 纳秒。本提案建议登记一条规则而非一种算法：**`computed_at_ns` MUST 与同一发送者信封 `ts` 同一时钟**——这样对端算 `age = ts − computed_at_ns` 永远在一个时钟内完成，不跨钟。「启动时刻墙钟锚 + 单调增量」是各生产者自己的落地方式（C3 `ts` 已是同一个问题，Eidolon 现有 C3 发送端怎么填 `ts` 就怎么填这个）。是否要把换算方式本身写死进契约，待拍。
- **Q-D · `tag_id`。** v1 body 无此字段，**当前不阻塞**。机器人侧自动识别给得出（Daedalus `reference_tag_id: int`），头显侧手动 3 点无解码过程给不出。若多 tag 场景要求，建议加 **可选** `body.tag_id`（integer，与 Daedalus 现有类型一致），头显来源可省略或由面板人工选择；**本提案不加**。
- **Q-E · `map_id` 的来源。** v1 必填且两端必须一致，但头显侧当前没有任何地方持有它。选项：① `robot.cfg` 加 `COLOC_MAP_ID=`；② 从下行 `scene_graph.map_id` / 机器人侧 `colocalization.map_id` 学到（单一真值在机器人侧）。倾向 ②，但这意味着**收到第一条下行之前头显不能上行**（没有合法 `map_id` 就不发，不许编）。待拍。
- **Q-F · 漂移阈值要不要进契约。** 头显 `MaxDriftMeters=0.06 m` / `MaxDriftDegrees=6°`（推导见 Eidolon 文档 §2）；机器人侧 `MAX_DRIFT_M=0.15`（Daedalus `apriltag.py`）。两端能力差一个量级，倾向**不进契约**、各端在自己 SPEC/能力说明里写明；但两端阈值不一致会出现「一端 ok 一端 stale」的对不齐，融合器须以更保守者为准。待拍。
- **Q-G · `facing_ok` 与 `drift_state` 是放 `quality` 还是 body 顶层。** 本提案放 `quality`（它们是「这个外参可不可信」的度量，与 `rmse_m` 同一层）；反对意见是 `drift_state` 描述的是解出**之后**的状态而非解算质量。待拍。
- **Q-H · 机器人侧（PS2a）形状对齐 —— 已由 Daedalus 自行解决（2026-09-03 复核订正）。** 本提案初稿（09-02）记「`ColocalizationStatus.to_dict()` 形状与 C12 不符、`COLOCALIZATION_HZ = 2.0` 超 ≤1 Hz 上限」。**这两条现已不成立**：Daedalus 于 [#611](https://github.com/Mnesis-Labs/Mnesis-Daedalus/issues/611) / [PR#635](https://github.com/Mnesis-Labs/Mnesis-Daedalus/pull/635) 完成对齐 —— `state` 经 `C12_STATE_MAP` 映射到 C12 三态、`COLOCALIZATION_HZ = 1.0`（实测源码，合规）、`quality` 仅 `state == "ok"` 时携带。「机器人不观测头显、结构上给不出 `T_map_headset`」这一条仍然成立，选项 ① 亦已被 Daedalus 采纳：它现在**已经在发**可选键 `body.T_map_tag`（源码注释自述「canonical#148 §4 Q-H 选项 ①，本仓作为生产者提议」）。
  ⚠️ **也就是说实现跑在了批准前面**：`T_map_tag` 此刻只存在于本提案里，尚未进入任何已生效的契约版本，严格讲 Daedalus 当前产出不在 C12 v1 范围内。这不是指责 —— 缺口是真的、方向也对 —— 但它把「先契约后实现」的次序破了一次，**处置是让本提案尽快落地把它接住**，而不是让 Daedalus 回退。落地卡须把 `body.T_map_tag`（可选 pose，additive）一并登记，否则批准了提案、契约里仍然没有这个键。

#### 5. 落地卡（拍板后，**不在本 PR**）

canonical：`SPEC.md` §colocalization body 补方向表 + `source` + `quality.method` 分支 → `semantic.schema.json`（`source` enum、`quality` 的 `if method == manual_3pt then required [facing_ok, drift_state], inlier_ratio 可选`、`state:"ok"` ⇒ `drift_state != exceeded`）→ `semantic.py`（`COLOCALIZATION_SOURCES` / `COLOCALIZATION_METHODS` / `COLOCALIZATION_DRIFT_STATES` 常量 + 校验分支）→ `examples/semantic/` 加 `colocalization_headset.json`（`source:"headset"` + `manual_3pt`）与 `colocalization_headset_lost.json`（drift exceeded → `lost`）两份 golden → `tests/test_semantic.py` → `CHANGELOG.md` 0.7.0。**两侧测试**：canonical `tests/test_semantic.py`（新增 manual_3pt / source 用例）· Eidolon `ColocalizationSessionTests` / `ColocalizationDriftTests`（既有，五态语义）+ 落地卡新增序列化对拍 golden 的测试（PR #222 曾对 v1 两份 golden 逐字节对拍，可复用）· Daedalus PS3 融合器按 `source` 分派的测试。

## C13 objects.jsonl 侧信道（Video2Robo 轨迹侧 · canonical 定义，Daedalus 生产）

> **状态：frozen (slim-1, #163)** —— `objects_jsonl` 模块移出包顶层导出与 slim CI 门禁，子模块路径 `mnesis_canonical.objects_jsonl.*` 仍可用；`objects_jsonl.schema.json` 不变、版本 `v1` 不变。不删文件。

> 来源：Parthenon research/31 §2.1（Video2Robo 复现）· CODE-DISPATCH-2026-08-19 D-26② · Daedalus#443（`scene/object_track.py`，PR#453）· 登记单 Parthenon#764。
> **边界**：`frames_dir` 的旁路文件，**不是** `episodes/ep_<n>/` 的 `sidecars[]`——没有 `t_hw_ns` 对齐字段，按 `frames_dir` 帧号索引，产在导出 LeRobotDataset **之前**。additive-only：不知道本文件的消费方原样读 `frames_dir`，行为不变。

**定稿件**：`SPEC.md` §objects.jsonl side channel（权威定义）· `mnesis_canonical/objects_jsonl.schema.json`（JSON Schema）· `mnesis_canonical/objects_jsonl.py`（参考校验器：`validate_header` / `validate_object_record` / `validate_objects_jsonl_stream` / `validate_line_jsonschema`）· `tests/test_objects_jsonl.py`（本侧测试）。

**这张契约唯一要守住的东西**：`pose_dof`。单视角 2-D 框 + 深度反投影**结构上只观测得到位置**（3 自由度），观测不到朝向。`pose_dof: 3` ⟺ `quat_wxyz: null`——严格双向：3 配非 null 是「用占位四元数假装 6-DoF」，本契约把这个组合钉成非法而非仅仅不鼓励（与 C12 `ObservationLabel` 拒收非 `map` 帧、`colocalization.state:"lost"` 时禁带外参同一条纪律）。真有朝向估计器产出时才允许 `pose_dof: 6` + 单位四元数。

**两处刻意的不统一，如实记录**：
1. **`quat_wxyz` 是 `[w,x,y,z]`（标量在前）**，与本仓 C12 `pose.q`（标量在后 `[x,y,z,w]`）方向相反——跟随 Daedalus 自己 `scene/types.py` 的 MuJoCo 惯例。两个生产方在这条侧信道登记前各自已有内部一致的约定，如实记两套比悄悄定一个赢家、让 Daedalus 重发历史数据更诚实。
2. **`class_id` 开放词表，不对齐 `taxonomies/object_class_v1.json`**（C12）——来自可换后端的 2-D 检测器（`lerobot.perception.detector.Detector`），两套词表暂不假定一致；未来对齐是自然的后续工作，不是 v1 要求。

**跨行不变量**（单行 JSON Schema 表达不了，`validate_objects_jsonl_stream` 兜底）：唯一一条 `header` 且在开头；每条 `object` 的 `pose_dof` 与 header 一致；`frame` 全文件非递减；`track_id` 去重计数 == `header.num_tracks`。

**消费方**：
- **Daedalus（生产者）**：`scene/object_track.py` 已实现并合并（PR#453）；产物按本契约校验，把 `mnesis-canonical` 的 sha 钉推进到含 C13 的提交后（装法见上文「消费方怎么装 / 升 `mnesis-canonical`」；**特别注意本条**：现存唯一 tag `v0.5.0` 早于 C13，钉它会 `ImportError`）可用 `mnesis_canonical.objects_jsonl.validate_objects_jsonl_stream` 做落盘前自检。
- **Ambrosia（`real2sim/augment.py`，S32 位姿维增强，在途）**：读 `objects.jsonl` 取物体位置做高斯子集裁剪与重渲染；`pose_dof` 恒 3 意味着 v1 只能做位置维增强，朝向维增强要等 6-DoF 记录出现。
- **未动 `contracts/`**：本次不改 C1 帧、不改 C3/C12 既有消息，`contracts/*.md` 与 `contracts.lock` 零改动。

## C2 幂等语义（重复上传去重）

> 来源：**Parthenon#18**（Muso 拍板方案 A）。依据：Ambrosia main `app/main.py:825-826` 的 dedup 实现。这是把既有行为写成文，不是变更契约；三个采集面（Iris 手机 / Daedalus 机器人 / Eidolon Quest）统一参照。

服务端去重键的构造（Ambrosia `app/main.py:825-826`）：

```python
dedup_key = f"{episode_index}|{device}|{hashlib.sha256(jsonl_bytes).hexdigest()}"
content_hash = hashlib.sha256(dedup_key.encode()).hexdigest()
```

1. **幂等键 = 内容哈希**：由 `episode_index | source.device | sha256(data.jsonl 字节)` 三元组构成。重复 POST **同一内容** → 返回**同一 episode id**，库中只存一条。
2. **不是 header 幂等**：服务端**不消费 `Idempotency-Key` 请求头**。客户端发不发该头都不影响去重结果——去重完全由上述内容哈希决定。
3. **客户端约束（关键）**：**重试必须复用同一份已序列化的字节，不得重新打包**。若重试前重新生成 `data.jsonl`（时间戳 / 字段序变化）或重新压缩，`sha256(jsonl_bytes)` 即变，服务端会把它当作**新 episode** 入库，产生重复。
4. **实践指引**：客户端应在**首次序列化后缓存字节**，整个重试链路复用该缓存，而不是每次从源数据重新构建。这样才能保证网络抖动 / 超时重试下的端到端幂等。

## D-18 契约 vNext 落地（第五批 · C8 夹爪 + 相机控制协商 + 视频能力声明）

> 来源：mnesis-canonical#38（D-18 / 4a S21）。三件全部 **additive**，v1.3/v0.3 既有测试零改动全绿。canonical lane 先做本张。

三处补齐：
1. **C8 夹爪通道**（帧侧，C1）：canonical 帧新增可选 `observation.gripper` / `observation.gripper.left` / `observation.gripper.right`，连续量 `[0,1]`（0=闭合，1=张开），语义对齐 C3 `arms[].gripper`。定义见 `SPEC.md` §Gripper channel + `contracts/canonical_frame_schema_REFERENCE.md`。**原 C8「夹爪/末端执行通道」议题**（登记于本文 Tech Lead 提案区，单独立卡 #31）在此落地帧侧表示。
2. **相机控制协商**（线侧，C3 → v1.6）：新增 `C3_CameraControl`（头显 → 机器，`{camera_id,width,height,fps,bitrate,codec}`）+ `C3_CameraStatus`（机器 → VR，实际生效参数）。语义对齐业界 `OPEN_CAMERA` 式协议，走既有 WS 信封。
3. **视频传输能力声明**（线侧，C3 → v1.6）：`C3_Info.video_capabilities`（`transports: webrtc|mjpeg` 等），为已拍板 WebRTC 线（[DQ-1]）预留，消费端 YC 后接入。

### 消费端 `contracts.lock` 升版路径（各消费方对齐步骤）

canonical 侧 `contracts/contracts.lock` 已随本次改动重算（`XR_ROBOT_CONTRACT.md`、`xr_bridge_SPEC.md`、`canonical_frame_schema_REFERENCE.md` 三文件哈希更新）。各仓持有 C3 镜像 / C1 校验的消费方按下述升版：

- **Daedalus**（C3 Owner，xr_bridge 服务端）：将 `docs/integration/XR_ROBOT_CONTRACT.md` 镜像同步到 v1.6；在 `C3_Info` 增发 `video_capabilities`；实现 `C3_CameraControl` 接收 + `C3_CameraStatus` 应答（clamp 到硬件能力）。harness 增加相机协商用例。**旧客户端零改动**：未实现方忽略新消息即可。
- **Eidolon**（C3 消费方，Quest 前端）：升到 v1.6 后可读 `video_capabilities` 选择视频线、下发 `C3_CameraControl`；未升版时忽略新消息，遥操作核心不受影响。采 gripper 时按 `observation.gripper*` 写入 canonical 帧。
- **airbot 仓 / Daedalus（C1 消费方，机器人采集面）**：`observation.gripper*` 为可选 additive——把 `mnesis-canonical` 的 sha 钉推进后（装法见上文「消费方怎么装 / 升 `mnesis-canonical`」）即可产出/校验带夹爪的帧；不升版的旧数据仍全绿。
- **Ambrosia**（C1 消费方，ingest）：把 `requirements.txt` 里 `mnesis-canonical` 的 sha 钉推进（装法见上文「消费方怎么装 / 升 `mnesis-canonical`」），ingest 校验自动接受 `observation.gripper*`（可选，范围 `[0,1]`）；无需改 schema 门。WebRTC 线 YC 后按 `video_capabilities` 接入。

### 消费端升版路径（C3 v1.7 · WebRTC 信令三消息，issue #60）

- **所有消费方**：`contracts.lock` 已重算，执行 `python -m mnesis_canonical.contracts_check --generate` 更新本地锁。`webrtc_signaling.schema.json` 为新增文件，首次加入 `contracts.lock` 跟踪范围。
- **Daedalus**（C3 Owner，xr_bridge 服务端）：将 `docs/integration/XR_ROBOT_CONTRACT.md` 镜像同步到 v1.7；在 WS 信令处理器中新增 `video_offer` 接收 → `video_answer` 应答 → `video_ice` 双向中继（**信令流走 8442 WS 信封，媒体流走 WebRTC DTLS/SRTP 直连，不经过 8442**）。多订阅者场景：`stream_id` 关联编码器，`subscriber_id` 区分各 peer 的 PeerConnection。harness 新增 WebRTC 信令回合测试。**≤v1.6 客户端零改动**：未实现 `video_offer`/`video_answer`/`video_ice` 的旧客户端，视频退回到 MJPEG 线，行为不变。
- **Eidolon**（C3 消费方，Quest 前端 + Web 前端）：升到 v1.7 后，Web 端常开（建图/3DGS 采集）和 Quest 端按需接入（精细操作）均可通过 `video_offer` 发起 WebRTC 协商。`subscriber_id` 区分两端——`"web_dashboard_1"` 与 `"quest_2"` 可同时订阅同一路 `stream_id`。`qos_hint` 按场景设置：Quest 端 → `"low_latency"`，Web 端 → `"stable"`。未升版时忽略 `video_*` 消息，视频退回到 MJPEG，遥操作核心不受影响。
- **Ambrosia**（Web 控制台消费方，YC 后接入）：虽然 `video_*` 消息是 C3 线侧信令（不经过 C2 上传），但 Ambrosia 控制台的 Web 版视频预览需要消费 `video_offer`/`video_answer`/`video_ice` 建立 WebRTC 流。升版后按 `C3_Info.video_capabilities` 发现 `webrtc` 线，通过 `video_offer` 发起协商。`C3_CameraControl` 协商的 `codec`/`width`/`height`/`fps` 参数在 WebRTC 线中通过 SDP 传递，两套协商机制互补（`C3_CameraControl` 定参数 → `video_offer` 传 SDP）。

升版校验：`python -m mnesis_canonical.contracts_check`（哈希一致）+ `pytest -q`（既有测试零改动全绿）。

## 职责分界（防重复建设）
- **物理/控制/训练归 Daedalus**：真机驱动、LeRobot 数据/训练、物理精确 MuJoCo、xr_bridge。
- **数据/展示/评测归 Ambrosia**：ingest→校验→质量门→标注→数据集/评测、控制台（含浏览器内 MuJoCo-WASM **回放与演示**）。
- Ambrosia 不长硬件驱动（现有 `bridge/hw_bridge.py` 为过渡，迁 C4）；Daedalus 不长数据平台 UI。
- 采集面（Iris/Eidolon）只产 Canonical 数据 + 消费 C2 上传，不 fork schema。

## 变更流程
1. 提案：在本文件对应行加「vNext 草案」+ 说明 → PR 到本仓。
2. 实现：Owner 仓先落 + 测试绿 → 消费方仓对齐 + 测试绿。
3. 收尾：本文件版本号定稿，两侧 PR 互链。

---

# Tech Lead 战略提案（2026-07-10）— 各仓自行决策,勿越权代改

> 以下是 Claude Code(Tech Lead·跨仓 CI)从数据飞轮全局给出的**建议**,写在这里供各仓 Cline/负责人阅读并**自行决定是否采纳**。契约类提案走上面「变更流程」;产品类由对应仓自行排期。

## A. 契约 vNext 提案(canonical 定义,各消费方对齐)

### C1-vNext · 帧加 `schema_version` + 溯源字段(强烈建议,外部采用/复现前必须)
现状 C1 帧无版本号、无溯源。建议每帧(或每 episode manifest)加:`schema_version`(如 `"1.0"`)、`capture_app`(iris/eidolon/daedalus)+ `app_version` + `git_sha`、`device_id`(匿名化)、`session_id`、`calibration_ref`(内参/外参版本)。
**价值**:① 数据格式演进可迁移(没版本号将来改字段=灾难);② 复现性/可追溯(数据公司的命脉——买家要知道每条数据"哪台设备、哪版 App、什么标定"出的);③ 调试跨设备问题的唯一抓手。**建议放 manifest 层(不涨每帧体积)+ 帧层只加 `schema_version`。**

### C6 · 跨设备时间同步(**已转正,见上方 C1 变更记录 2026-08-18 / issue #118**)
`t_hw_ns` 是 pose↔video↔多设备的 join key,但**手机/机器人/Quest 三个时钟互相不对齐**——遥操作里"人手→机器人"的因果延迟、多视角融合全靠它。建议:每 session 记录一次**时钟偏移**(设备 vs 一个参考钟,NTP 或采集开始的握手)写进 manifest(`clock_offset_ns`),下游对齐时可校正。**Owner 待定(canonical 定义字段,各设备端各自测量);优先级:做多设备融合/遥操作因果分析前必须。**

**状态：已转正（2026-08-18，issue #118）**，落成 manifest 可选 `clock` 段 —— `source`（`ptp`/`tsf`/`ntp`/`none`）+ `refDeviceId` + `offsetNs` + `estErrorNs`，权威定义见 `SPEC.md` §Clock synchronisation。触发点是龙旗 DatCap 设备把「多设备融合」从假设变成产品指标，其不可让步要求第二条即「`clock.offset_ns` 数值必须落盘，不能只承诺『已同步』」。**落地对草案原文的两处加码**：字段名收成 camelCase `clock.offsetNs`（随 manifest 既有风格，草案的 `clock_offset_ns` 不进 wire），并强制配 `estErrorNs`（不确定度）与 `source`（同步来源）—— 光有偏移值下游仍判断不了可融合性。**Owner：canonical 定义字段，各设备端各自测量并填写。**

### C7(新草案)· 数据集导出格式(Ambrosia S6-3 落地时定契约)
Ambrosia 的 LeRobot/Isaac 导出应成为**稳定契约**,让 Daedalus/外部训练直接消费,不各写各的。Owner=Ambrosia(复用 canonical `to_lerobot`),消费方=Daedalus 训练 + 外部。

### C8(新草案)· `space_id` 跨引擎同空间对齐(来源:Eidolon TL IR-a · Iris TL 背书)
现状 `spatial_anchor_id` 是各引擎私有 id(Iris=ARCore anchor、Eidolon=OpenXR anchor),**两命名空间不可关联,同房间的手机面+Quest 面数据 merge 不了**。建议 canonical 加 `space_id`(房间 UUID 或共享 fiducial 原点标识)+ 约定 anchor 位姿表示为**在该 space 系下**的 SE(3)。**这是 Ambrosia「同空间多面视图」/多视角 4DGS 的钥匙**。消费方=Iris·Eidolon·Ambrosia。

### C9(新草案)· `camera_intrinsics` 一等字段(来源:Eidolon TL IR-b · Iris TL 背书)
相机内参(fx,fy,cx,cy,畸变,分辨率)应是 **canonical 一等字段**,不塞各仓私有 sidecar。两采集面同表示后,**4DGS/重构才能同吃手机+Quest 帧**。Owner=canonical 定义;消费方=Iris·Eidolon 产出、Ambrosia/重构消费。

> **C8-C11 编号说明**：Eidolon/Tech-Lead 2026-07-10 曾在 PR#2 提出 C8-C11 四项跨仓建议，但 main 上 C8 已分配给 `space_id`、C9 已分配给 `camera_intrinsics`(后者主题已采纳落地)，造成编号撞车 → PR#2 长期 CONFLICTING。Muso 拍板（Parthenon#16 问题一 = A）关闭 PR#2，其中仍有效两项以新编号 **C10 / C11** 重新登记(见下)；原 C8「夹爪/末端执行通道」已单独立卡 mnesis-canonical#31。以下两条**仅为草案登记，待 Muso 拍板，不视为已生效契约**。

### C10(新草案)· Isaac 三 open item 冻结截止日(来源:Eidolon TL 2026-07-10;原 PR#2 重登记)
现状:canonical↔Isaac/GR00T 三处坐标/旋转表示悬而未决(`SPEC.md` §Compatibility 已标 ⚠️),需一个**冻结截止日**避免长期悬空:
1. **四元数序**:wire 用 `xyzw`,Isaac 原生 `wxyz`。
2. **世界系 up-axis 与手性**:Eidolon 为 Unity 左手系,发帧前必须知道目标系(Y-up / 右手 vs 左手)。
3. **action 旋转表示**:canonical 为 axis-angle (rad),Isaac/GR00T 期望待确认。
TL 建议裁决方向(**方向为建议,待 Muso 拍板,勿写成已决**):wire 保持 `xyzw` / Y-up,Isaac 侧走 adapter 转换,并给三项定一个决策日期。Owner=canonical 定义;消费方=Eidolon·Daedalus(Isaac/GR00T 侧)。**状态:草案/待拍板。**

### C11 · `hand_skeleton` / body-pose 可选字段(来源:Eidolon TL 2026-07-10;原 PR#2 重登记;xMimic 门槛日 2026-07-31)
原始现状:Eidolon 只采 `head_pose` + `action`,无骨架;xMimic 类工作需要**骨架级 teleop 数据**。要点:该由 **canonical 统一定义**,而非各采集面私造;且**决策优先于实现**。Owner=canonical 定义;消费方=Eidolon 产出、Ambrosia/训练消费。

**状态：手部一半已结案（2026-07-27，Muso 拍板 · Parthenon#47 / 本仓 #68）**，落成 `observation.hand.*` 七字段 + `skeletons/` 骨架登记表，见上方 C1 变更记录。触发点是 Iris 已在产四个非标字段而 Eidolon C2 即将产同类数据 —— 正是本条草案预判的场景。

**body-pose 一半仍为草案**：机制已经现成 —— `skeletons/` 的 `kind` 字段已预留 `"body"`，一个 body 布局（如 SMPL 系）加进登记表即可复用同一套变长向量 + layout id + 参考系的校验；剩下要拍的只是布局选型与是否需要独立的 `observation.body.*` 键。**待 Eidolon/训练侧提出真实需求再立卡。**

## B. 各仓产品建议(对应仓自行排期,非契约)

| 仓 | 建议 | 为什么(飞轮/商业价值) |
|---|---|---|
| **Ambrosia** | **① 数据集"价值分"**:Themis 质量 → 每数据集一个可解释评分,直接当**对外定价信号**。② **覆盖缺口分析**:控制台告诉你"缺什么数据"(按任务/物体/光照/设备分布)→ 指挥下一步采集,这是飞轮的大脑。③ **回放即评测**:用 MuJoCo 回放算"录制动作是否物理可行/自洽"→ 自动质量门(物理对齐=护城河)。④ **PII 脱敏层**:ego 相机拍到人脸/屏幕/证件,卖数据前的脱敏+同意 = 法律必需 + 差异化。 | 把"质量"接到"商业化"与"采集指挥",而不止是存储看板 |
| **Daedalus** | **① 时间同步(见 C6)** 机器人端记录 `clock_offset_ns`。② **T3 上传带 `frames.zip`**(现在只 manifest+jsonl):机器人前视/腕视图打包,平台回放才有画面。③ **C5 MJCF 发版**:给模型加 `version+sha256` 发布,让 Ambrosia 忠实回放(S6-2 依赖)。 | 让机器人 episode 在平台"可回放、可对齐、有画面" |
| **Eidolon** | **① MI-1 Quest→Canonical 导出器 = 三采集面里唯一还缺的一面**,优先级应最高(手机✅/机器人✅ 都通了)。② 遥操作 episode 带手部/头显位姿 → `source.device=quest`,直接喂飞轮。 | 补齐第三条数据流,飞轮才"三面齐" |
| **Iris** | 见本仓 `docs/ROADMAP_IRIS.md`(GL 流畅度→溯源字段→离线可靠投递→端上回看→AR 眼镜形态)。 | — |

## C. 关键洞察:飞轮的"三面齐"已在临界点
手机(Iris)✅ 真机验过 · 机器人(Daedalus T3)✅ 上传器已做 · Quest(Eidolon MI-1)⛔ 唯一缺口。**建议把 Eidolon MI-1 + Ambrosia S6(收 3 面 + 忠实回放)+ Daedalus C5 发版 作为下一个跨仓"会师点"**,一次联测三面同屏 = 可对投资人演示的"真实数据飞轮"。

---

# Tech Lead 复盘 + 新增建议(2026-07-10 晚)— 各仓自行决策

> 依据:本轮各仓夜班后的实地巡查 + Ambrosia 首次真机联通。仍是**建议**,勿越权代改。

## D. 状态刷新(飞轮体检)

| 采集面 | 仓 | 到平台的链路 | 状态 |
|---|---|---|---|
| 手机 ego | Iris | `POST /api/episodes`(manifest+jsonl+**MP4 video** N4) | ✅ 真机验过 |
| 机器人 robot_replay | Daedalus | `xr_bridge/mnesis_export.py` → `/api/episodes` | ✅ 上传器已做;⚠️ **仍缺 frames.zip**(回放无画面) |
| Quest 遥操作/ego | Eidolon | MI-1 Canonical 导出器 + MI-2 上传 | ⛔ **唯一缺口**(xr_bridge C3 已合规,但采集面到平台的 MI-1/MI-2 未做) |

- **Ambrosia**:S5 加固完成(**129 tests 绿**,Tech Lead 独立复跑;无测试被删);Cline 已起草 T1 路线图 + S6。**真机首次联通**:两只 SO-ARM101 主臂(COM3/COM4)经 `app/hw.py` RealDriver 读到物理正确的关节角(肩抬≈-1.7 / 肘≈+1.57 = home 位),tick→rad 换算经真机验证。
- **判断**:飞轮"三面齐"卡在 **Eidolon MI-1**。这条不通,S6"收三面真实入库"就只有两面。**建议把 Eidolon MI-1 提到全网最高优先级。**

## E. 新增战略建议(超出已列的,给各仓参考)

### E1 · Sim2real 差距度量 = Ambrosia 独有护城河(强烈建议 Ambrosia 排期)
Ambrosia 是全网**唯一同时握有**「真实 episode + 真机 MJCF(C5)+ 浏览器回放」的地方。据此可对每条 robot_replay episode 算一个 **sim2real 差距分**:把录制的 `action` 在 MuJoCo 里前向执行,与录制的 `observation.state` 逐帧比对(位姿残差/能量/是否穿模)。产出:①每条数据的"物理自洽度"自动质量门(脏数据——跳变/丢跟踪/非物理——自动降级);②对外可售的"物理已验证"质量档;③训练前就知道哪些 demo 值得学。竞品(Scale/光轮)给的是**未验证**数据。这比单纯 Themis 规则门高一个维度。

### E2 · Teleop = 免费的完美标注工厂(建议 Ambrosia + Daedalus 共识)
主臂→从臂遥操作,人手演示**天然产出高质量 action 标签**(不用事后标注)。建议把"遥操作录制"做成平台的**默认数据生产回路**,不只是一个演示页:每段遥操作 = 一条带完美 action 的 robot_replay episode。配合 E1 的物理门,这是**最便宜的高质量具身数据来源**。Daedalus 侧把 `mnesis_export` 的录制做成"一键录 30s→自动上传",Ambrosia 侧把 teleop 页的录制计数/质量即时反馈做足。

### E3 · 数据血缘 = 可审计 = 可卖(建议 canonical + Ambrosia)
在 C1-vNext 溯源之上再进一步:每条数据从原始采集到成品数据集的**每一步变换**(标注/去重/质量门/脱敏)都记一条血缘(who/when/what/version)。买家买的是**信任**——"这个数据集 = 这些原始采集 + 这些处理步,可审计"。这是把数据从"字节"变成"可溢价商品"的关键,Neuracore/Scale 在具身数据上都没做透。Ambrosia 落地成本低(数据集对象上挂一个 lineage 列表),但商业价值高。

## F. 各仓下一步优先级(建议,自行排期)

- **Eidolon** ⇒ **MI-1 Quest→Canonical 导出器**(最高优先,补齐第三面)。手部/头显位姿→`head_pose_SE3`,`source.device=quest`;录一段遥操作→平台出 `quest` 卡。这条是全网飞轮闭环的最后一块。
- **Daedalus** ⇒ ① `mnesis_export` 加 **frames.zip**(前视/腕视,C2a `%06d.jpg`),否则平台回放无画面;② **C5 MJCF 发版**(`@version + sha256`),Ambrosia S6-2 忠实回放依赖它;③(可选)`clock_offset_ns`(C6)。
- **Iris** ⇒ 已很成熟;建议补 **C1-vNext 溯源字段**(manifest 层 `schema_version/capture_app/app_version/git_sha/device_id/session_id`),为"可售数据"打底。
- **canonical(本仓)** ⇒ 把 **C1-vNext 溯源** + **C6 时间同步** 从提案定为 v1(定字段),给各端对齐目标;C5/C4 待 Daedalus 定义后登记。

## G. 建议的下一个跨仓"会师点"(投资人可演示)
Eidolon MI-1 ✅ + Ambrosia S6(收 3 面 + robot 忠实回放 + LeRobot 导出)✅ + Daedalus(frames.zip + C5 发版)✅ → **一次联测:手机/Quest/机器人三面同屏入库 → 数据集 → 忠实回放 → 一键导出 LeRobot**。这就是"真实数据飞轮"的可演示形态,也是融资 Demo 的核心画面。
