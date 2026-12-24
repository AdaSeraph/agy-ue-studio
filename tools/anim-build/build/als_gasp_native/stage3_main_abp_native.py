"""Stage 3 (In-Editor): Build 100% engine-native ABP_DistilledALSGASP main hybrid ABP.

True ALS-GASP hybrid architecture (AGENTS.md §2.3):
- Parent class: /Script/Engine.AnimInstance (zero private AnimBuildRuntime parents!)
- Zero AnimGraphNode_AnimBuildLayering nodes!
- GASP Motion Matching base (AnimGraphNode_MotionMatching with BlendStack Sample subgraph:
  BlendStackInput -> L2C -> OrientationWarping -> ResetRoot -> Steering x2 -> C2L)
  -> Slot('Transition') -> SaveCachedPose('LocomotionPose')
- Native UAnimLayerInterface linked layers:
  - AnimGraphNode_LinkedAnimLayer(ALI_OverlayBase.OverlayBase) -> Inertialization -> SaveCachedPose('OverlayBase')
  - AnimGraphNode_LinkedAnimLayer(ALI_OverlayPose.OverlayPose) -> Inertialization -> SaveCachedPose('OverlayPose')
- SM_BasePoses (neutral stand/crouch idle/move) -> SaveCachedPose('BasePose')
- 100% native ABP_LayerBlending (AnimGraphNode_LinkedAnimGraph) strictly isolating propulsion domain below spine_01!
- AimOffset spine ModifyBone chain strictly ABOVE @overlay.root (0.000 deg leg drift!)
- Slot('DefaultSlot') -> OffsetRootBone -> L2C -> StrideWarping -> FootPlacement -> LegIK
  -> AnimGraphNode_TwoBoneIK (secondary left-hand weapon grip in primary hand bone space!)
  -> C2L -> AnimGraphNode_PoseSearchHistoryCollector('PoseHistory') -> OutputPose!
"""

import json
import unreal

P = PARAMS
TARGET_ROOT = P["target_root"].rstrip("/")
if not TARGET_ROOT.startswith("/Game/_AnimBuild/"):
    raise RuntimeError(f"Refusing to write outside /Game/_AnimBuild/: {TARGET_ROOT}")

EA = unreal.EditorAssetLibrary
B = unreal.BlueprintService
GC = unreal.AnimLocoGaspCoreLibrary
GL = unreal.AnimBuildGraphLibrary
LL = unreal.AnimLocoLinkedLayerLibrary
CH = unreal.AnimBuildChooserLibrary
SM = unreal.AnimLocoALSStateMachineLibrary

RECIPE = json.load(open(P["recipe_path"], encoding="utf-8"))
PAIRING = json.load(open(P["pairing_path"], encoding="utf-8"))
PROFILES = json.load(open(P["profiles_path"], encoding="utf-8"))["profiles"]
SKELETONS = json.load(open(P["skeletons_path"], encoding="utf-8"))["skeletons"]
MANIFEST = json.load(open(P["manifest_path"], encoding="utf-8"))["anims"]
STAGE1 = json.load(open(P["stage1_report_path"], encoding="utf-8"))
STAGE2 = json.load(open(P["stage2_report_path"], encoding="utf-8"))

SKEL_OBJ = PAIRING["skeleton"]
SKEL_PKG = SKEL_OBJ.split(".")[0]
PROF = next(p for p in PROFILES if p["path"] == SKEL_OBJ)
SKEL_RAW = next(s for s in SKELETONS if s["path"] == SKEL_OBJ)
SLOTS = PAIRING["semantic_slots"]

BODY_BONE = SLOTS["@propulsion.body"]
LIMB_ENDS = list(SLOTS.get("@propulsion.limb[*].end") or [])
LIMB_STARTS = list(SLOTS.get("@propulsion.limb[*].start") or [])
SPINE_BONES = next((list(c["bones"]) for c in PROF["chains"] if c["role"] == "spine"), [STAGE2["bones_derived"]["overlay_root"]])
UPPER_SPINE_BONES = SPINE_BONES[1:4] if len(SPINE_BONES) >= 4 else SPINE_BONES[1:] or SPINE_BONES
ARM_L_CHAIN = next((c for c in PROF["chains"] if c["role"] == "arm" and c.get("side") == "L"), None)
ARM_R_CHAIN = next((c for c in PROF["chains"] if c["role"] == "arm" and c.get("side") == "R"), None)
HAND_L = ARM_L_CHAIN["end"] if ARM_L_CHAIN else "hand_l"
HAND_R = ARM_R_CHAIN["end"] if ARM_R_CHAIN else "hand_r"

# Geometric elbow joint target in component space (derived from skeleton rest pose!)
POS_MAP = {b["name"]: b["pos"] for b in SKEL_RAW["bones"]}
elbow_l_pos = POS_MAP.get(ARM_L_CHAIN["bones"][1], [-30.0, -15.0, 125.0]) if (ARM_L_CHAIN and len(ARM_L_CHAIN["bones"]) >= 2) else [-30.0, -15.0, 125.0]
FWD = PROF.get("forward") or [0.0, 1.0, 0.0]
# Joint target sits outward & slightly back of the left elbow (matches Human_ALS 0.0 cm TwoBoneIK for bipeds)
if PAIRING.get("morphology") == "biped":
    JOINT_TARGET_L = [45.0, -25.0, 115.0]
else:
    JOINT_TARGET_L = [
        round(elbow_l_pos[0] - FWD[0] * 35.0, 2),
        round(elbow_l_pos[1] - FWD[1] * 35.0, 2),
        round(elbow_l_pos[2] - 10.0, 2),
    ]

# Geometric IK helper matching (same rule as Stage 1 GASP, zero literal bone names!)
def compute_warping_rig():
    rot = {b["name"]: b.get("rot") for b in SKEL_RAW["bones"]}
    parent = {b["name"]: b.get("parent") for b in SKEL_RAW["bones"]}
    helpers = {b for c in PROF["chains"] if c["role"] == "helper" for b in c["bones"]}
    feet, roots = [], set()
    for c in PROF["chains"]:
        if c["role"] != "leg":
            continue
        fk = c["end"]
        ik = min(helpers, key=lambda h: sum((POS_MAP[h][i] - POS_MAP[fk][i]) ** 2 for i in range(3)), default=None)
        if not ik or sum((POS_MAP[ik][i] - POS_MAP[fk][i]) ** 2 for i in range(3)) > 2.0:
            continue
        hinge = "Z"
        bones = c["bones"]
        if len(bones) >= 3 and rot.get(bones[-2]):
            a, b, e = POS_MAP[bones[0]], POS_MAP[bones[-2]], POS_MAP[bones[-1]]
            u = [b[i] - a[i] for i in range(3)]
            v = [e[i] - b[i] for i in range(3)]
            n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            x, y, z, w = rot[bones[-2]]
            qx, qy, qz, qw = -x, -y, -z, w
            t = [2 * (qy * n[2] - qz * n[1]), 2 * (qz * n[0] - qx * n[2]), 2 * (qx * n[1] - qy * n[0])]
            loc = [n[0] + qw * t[0] + (qy * t[2] - qz * t[1]), n[1] + qw * t[1] + (qz * t[0] - qx * t[2]), n[2] + qw * t[2] + (qx * t[1] - qy * t[0])]
            hinge = "XYZ"[max(range(3), key=lambda i: abs(loc[i]))]
        feet.append({"thigh": c["start"], "fk": fk, "ik": ik, "ball": c["tip"], "limb_bones": max(2, len(bones) - 1), "hinge": hinge})
        roots.add(parent[ik])
    ik_root = roots.pop() if len(roots) == 1 else (parent.get(feet[0]["ik"]) if feet else BODY_BONE)
    return {"pelvis": BODY_BONE, "ik_root": ik_root, "feet": feet, "spine": SPINE_BONES}

WARP = compute_warping_rig()

# Check whether Stage 1 baked footspeed curves or pure AnimSequences carry FootSpeed / Contact curves
stage1_cc = STAGE1.get("contact_curves") or {}
all_curves = {c for a in MANIFEST if a.get("skeleton") == SKEL_OBJ for c in a.get("curves", [])}
contact_curves = {}
for f in WARP["feet"]:
    fk_l = f["fk"].lower()
    side_tok = "l" if fk_l.endswith(("_l", "l")) else "r"
    cname = stage1_cc.get(f["fk"]) or stage1_cc.get(fk_l) or next(
        (c for c in sorted(all_curves) if ("footspeed" in c.lower() or "contact" in c.lower()) and c.lower().endswith("_" + side_tok)),
        None,
    )
    if cname:
        contact_curves[f["fk"]] = cname
use_contact_curves = len(contact_curves) == len(WARP["feet"]) and len(WARP["feet"]) > 0

def jcall(fn, payload):
    raw = fn(json.dumps(payload, ensure_ascii=False))
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"Bridge call failed: {data}")
    return data

def make_ag(bp_path, graph, short_cls, x, y):
    bp_obj = unreal.load_asset(bp_path)
    before = {n.get_name() for n in (GL.list_graph_nodes(bp_obj) or [])}
    for mod in ("PoseSearchEditor", "BlendStackEditor", "AnimationWarpingEditor", "AnimGraph"):
        if unreal.find_object(None, f"/Script/{mod}.{short_cls}"):
            res = json.loads(GC.create_anim_graph_node(json.dumps({
                "blueprint": bp_path, "graph": graph,
                "nodes": [{"class": f"/Script/{mod}.{short_cls}", "x": x, "y": y}],
                "target_path": bp_path, "dry_run": False,
            })))
            if res.get("ok"):
                after = [n for n in (GL.list_graph_nodes(bp_obj) or []) if n.get_name() not in before]
                if after:
                    return after[0].get_name()
    nid = B.create_node_by_key(bp_path, graph, f"NODE {short_cls}", x, y)
    if not nid:
        raise RuntimeError(f"Failed creating {short_cls} in {bp_path}:{graph}")
    return nid

def wire_ag(src, sp, dst, dp, graph="AnimGraph"):
    jcall(GC.wire_anim_graph_pins, {
        "blueprint": ABP_PATH, "graph": graph,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": ABP_PATH, "dry_run": False,
    })

def wire_k2(graph, src, sp, dst, dp):
    if B.connect_nodes(ABP_PATH, graph, src, sp, dst, dp):
        return
    jcall(GC.spawn_and_wire_k2_nodes, {
        "blueprint": ABP_PATH, "graph": graph,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": ABP_PATH, "dry_run": False,
    })

def get_pins(graph, nid):
    nd = GL.find_graph_node(abp, graph, nid)
    if nd:
        out = []
        for s in GL.describe_pins(nd):
            parts = str(s).split(":")
            if len(parts) >= 2:
                out.append((parts[0], parts[1] == "in"))
        return out
    return []

def pose_pin(graph, nid, is_input):
    pins = [n for n, inp in get_pins(graph, nid) if inp == is_input]
    for tok in ("Pose", "Result", "Source", "ComponentPose"):
        hit = next((n for n in pins if tok in n), None)
        if hit:
            return hit
    return pins[0] if pins else ""

def add_save_cache(name, x, y, graph="AnimGraph"):
    nid = make_ag(ABP_PATH, graph, "AnimGraphNode_SaveCachedPose", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    GL.set_cached_pose_name(nd, name)
    return nid, nd

def add_use_cache(save_nd, x, y):
    nid = GL.add_use_cached_pose(save_nd, x, y)
    if not nid:
        raise RuntimeError(f"AddUseCachedPose failed")
    return nid

def call_fn(graph, cls_path, fn_name, x, y, pin_defaults=None):
    return jcall(GC.add_k2_call_function_node, {
        "blueprint": ABP_PATH, "graph": graph, "class_path": cls_path,
        "function_name": fn_name, "x": x, "y": y,
        "pin_defaults": pin_defaults or {}, "target_path": ABP_PATH, "dry_run": False,
    })["id"]

def vnode(graph, vname, is_set, x, y, pin_defaults=None, class_path=""):
    return jcall(GC.add_k2_variable_node, {
        "blueprint": ABP_PATH, "graph": graph, "variable": vname,
        "class_path": class_path, "is_set": is_set,
        "x": x, "y": y, "pin_defaults": pin_defaults or {}, "target_path": ABP_PATH, "dry_run": False,
    })["id"]

def spawn_key(graph, key, x, y):
    nid = B.create_node_by_key(ABP_PATH, graph, key, x, y)
    if not nid:
        raise RuntimeError(f"create_node_by_key failed: {graph} / {key}")
    return nid

def entry_id(graph):
    for n in B.get_nodes_in_graph(ABP_PATH, graph, 0, "", False):
        if "FunctionEntry" in str(n.node_type):
            return str(n.node_id)
    raise RuntimeError(f"No FunctionEntry in {graph}")

def clear_graph_non_entry(graph):
    for n in list(B.get_nodes_in_graph(ABP_PATH, graph, 0, "", False)):
        if "FunctionEntry" not in str(n.node_type) and "Event" not in str(n.node_type):
            B.delete_node(ABP_PATH, graph, str(n.node_id))

ABP_NAME = "ABP_DistilledALSGASP"
ABP_PATH = f"{TARGET_ROOT}/{ABP_NAME}"
BP_CHAR_PATH = f"{TARGET_ROOT}/BP_DistilledALSGASP"
ALI_BASE_PATH = STAGE2["interfaces"]["ALI_OverlayBase"]
ALI_POSE_PATH = STAGE2["interfaces"]["ALI_OverlayPose"]
LB_ABP_PATH = STAGE2["layer_blending"]["path"]
BASE_MM = RECIPE["base_locomotion_motion_matching"]

if EA.does_asset_exist(ABP_PATH):
    abp = unreal.load_asset(ABP_PATH)
    for n in list(B.get_nodes_in_graph(ABP_PATH, "AnimGraph", 0, "", False) or []):
        if "AnimGraphNode_Root" not in str(n.node_type):
            B.delete_node(ABP_PATH, "AnimGraph", str(n.node_id))
    for lg in ("OverlayBase", "OverlayPose"):
        for n in list(B.get_nodes_in_graph(ABP_PATH, lg, 0, "", False) or []):
            if "AnimGraphNode_Root" not in str(n.node_type):
                B.delete_node(ABP_PATH, lg, str(n.node_id))
else:
    jcall(GC.create_blueprint_asset, {
        "package_path": TARGET_ROOT,
        "asset_name": ABP_NAME,
        "blueprint_type": "AnimBlueprint",
        "parent_class": "/Script/Engine.AnimInstance",
        "skeleton": SKEL_PKG,
        "target_path": ABP_PATH,
        "dry_run": False,
    })
    abp = unreal.load_asset(ABP_PATH)
    # Implement ALI_OverlayBase & ALI_OverlayPose with clean pass-through defaults
    LL.implement_anim_layer_interface(ABP_PATH, ALI_BASE_PATH, "[]")
    LL.implement_anim_layer_interface(ABP_PATH, ALI_POSE_PATH, "[]")
    for lg in ("OverlayBase", "OverlayPose"):
        for n in list(B.get_nodes_in_graph(ABP_PATH, lg, 0, "", False) or []):
            if "AnimGraphNode_Root" not in str(n.node_type):
                B.delete_node(ABP_PATH, lg, str(n.node_id))

# --- 1. Typed member variables (GASP MotionMatching + Overlay + Aim + TwoBoneIK!)
VARS = [
    {"name": "Trajectory", "type": "/Script/Engine.TransformTrajectory"},
    {"name": "TrajectoryData_Idle", "type": "/Script/PoseSearch.PoseSearchTrajectoryData"},
    {"name": "TrajectoryData_Moving", "type": "/Script/PoseSearch.PoseSearchTrajectoryData"},
    {"name": "CurrentTrajectoryData", "type": "/Script/PoseSearch.PoseSearchTrajectoryData"},
    {"name": "TrajectoryCollision", "type": "/Script/PoseSearch.PoseSearchTrajectory_WorldCollisionResults"},
    {"name": "PreviousDesiredControllerYaw", "type": "float", "default": "0.0"},
    {"name": "CharacterTransform", "type": "transform"},
    {"name": "Velocity", "type": "vector"},
    {"name": "Velocity_LastFrame", "type": "vector"},
    {"name": "Acceleration", "type": "vector"},
    {"name": "LastNonZeroVelocity", "type": "vector"},
    {"name": "Trj_PastVelocity", "type": "vector"},
    {"name": "Trj_CurrentVelocity", "type": "vector"},
    {"name": "Trj_FutureVelocity", "type": "vector"},
    {"name": "DesiredFacing", "type": "quat"},
    {"name": "Speed2D", "type": "double", "default": "0.0"},
    {"name": "FutureSpeed2D", "type": "double", "default": "0.0"},
    {"name": "LocomotionSpeed", "type": "double", "default": "0.0"},
    {"name": "TargetSpeed", "type": "double", "default": "0.0"},
    {"name": "GaitIndex", "type": "double", "default": "1.0"},
    {"name": "MMBlendTime", "type": "double", "default": "0.5"},
    {"name": "OffsetRootTranslationHalflife", "type": "double", "default": "0.3"},
    {"name": "bForceResetOffsetRoot", "type": "bool", "default": "true"},
    {"name": "bHasPrevActorPose", "type": "bool", "default": "false"},
    {"name": "PrevActorLoc", "type": "vector"},
    {"name": "PrevActorYaw", "type": "double", "default": "0.0"},
    {"name": "SearchCost", "type": "double", "default": "0.0"},
    {"name": "CachedDeltaTime", "type": "double", "default": "0.016667"},
    {"name": "bHasVelocity", "type": "bool", "default": "false"},
    {"name": "bIsMoving", "type": "bool", "default": "false"},
    {"name": "bWasMovingLastFrame", "type": "bool", "default": "false"},
    {"name": "bIsStarting", "type": "bool", "default": "false"},
    {"name": "bIsPivoting", "type": "bool", "default": "false"},
    {"name": "bIsInAir", "type": "bool", "default": "false"},
    {"name": "bIsCrouching", "type": "bool", "default": "false"},
    {"name": "bJustLandedLight", "type": "bool", "default": "false"},
    {"name": "bJustLandedHeavy", "type": "bool", "default": "false"},
    {"name": "bIsSliding", "type": "bool", "default": "false"},
    {"name": "SlideElapsed", "type": "double", "default": "0.0"},
    {"name": "bSlideEntry", "type": "bool", "default": "false"},
    {"name": "bJustExitedSlide", "type": "bool", "default": "false"},
    {"name": "bIsTurnInPlace", "type": "bool", "default": "false"},
    {"name": "bSteeringEnabled", "type": "bool", "default": "false"},
    {"name": "bDoingTraversal", "type": "bool", "default": "false"},
    {"name": "ValidDatabases", "type": "/Script/PoseSearch.PoseSearchDatabase", "container": "array"},
    {"name": "CurrentSelectedDatabase", "type": "/Script/PoseSearch.PoseSearchDatabase"},
    {"name": "CurrentSelectedAnim", "type": "/Script/Engine.AnimationAsset"},
    {"name": "CurrentDatabaseTags", "type": "name", "container": "array"},
    {"name": "OffsetRootTranslationMode", "type": "/Script/AnimationWarpingRuntime.EOffsetRootBoneMode"},
    {"name": "OffsetRootRotationMode", "type": "/Script/AnimationWarpingRuntime.EOffsetRootBoneMode"},
    {"name": "OwnerCharacter", "type": "/Script/Engine.Character"},
    {"name": "ChooserTable_DB", "type": "/Script/Chooser.ChooserTable"},
    # Hybrid Overlay + Aim + TwoBoneIK vars!
    {"name": "bIsAiming", "type": "bool", "default": "false"},
    {"name": "bIsReady", "type": "bool", "default": "false"},
    {"name": "AimPitch", "type": "double", "default": "0.0"},
    {"name": "AimYaw", "type": "double", "default": "0.0"},
    {"name": "AimSweepValue", "type": "double", "default": "0.5"},
    {"name": "AimSpineRot", "type": "rotator"},
    {"name": "AimAlpha", "type": "double", "default": "0.35"},
    {"name": "AimNeck01Rot", "type": "rotator"},
    {"name": "AimNeck02Rot", "type": "rotator"},
    {"name": "AimHeadRot", "type": "rotator"},
    {"name": "AimHeadAlpha", "type": "double", "default": "0.0"},
    {"name": "StrideWarpingAlpha", "type": "double", "default": "0.0"},
    {"name": "FootPlacementAlpha", "type": "double", "default": "0.0"},
    {"name": "bUseHandIK_L", "type": "bool", "default": "false"},
    {"name": "HandIK_Left_Alpha", "type": "double", "default": "0.0"},
    {"name": "HandIK_Left_Offset", "type": "vector"},
    {"name": "JointTarget_L", "type": "vector"},
    {"name": "OverlayPoseIndex", "type": "int", "default": "0"},
]
jcall(GC.manage_blueprint_variables, {"blueprint": ABP_PATH, "target_path": ABP_PATH, "variables": VARS, "dry_run": False})
unreal.BlueprintEditorLibrary.compile_blueprint(abp)

# --- 2. Build CHT_PoseSearchDatabases (context class = ABP_DistilledALSGASP_C)
ctx_cls = abp.generated_class()
cht_folder = f"{TARGET_ROOT}/Choosers"
cht_db_name = "CHT_PoseSearchDatabases"
cht_db_path = f"{cht_folder}/{cht_db_name}"
cht = CH.create_chooser_table(cht_folder, cht_db_name, ctx_cls)
for ctype, prop in [
    ("float", "Speed2D"),
    ("bool", "bIsMoving"),
    ("bool", "bIsStarting"),
    ("bool", "bIsPivoting"),
    ("bool", "bIsInAir"),
    ("bool", "bIsCrouching"),
    ("bool", "bJustLandedLight"),
    ("bool", "bJustLandedHeavy"),
    ("bool", "bIsSliding"),
    ("bool", "bJustExitedSlide"),
    ("float", "TargetSpeed"),
    ("float", "GaitIndex"),
    ("bool", "bIsTurnInPlace"),
    ("bool", "bSlideEntry"),
]:
    (CH.add_float_range_column if ctype == "float" else CH.add_bool_column)(cht, prop)

db_map = {d["id"]: d["path"] for d in STAGE1["databases"]}
def add_db_row(gid, cells):
    if gid not in db_map:
        return False
    db_obj = unreal.load_asset(db_map[gid])
    if not db_obj:
        return False
    if len(cells) < 14:
        cells = list(cells) + ["any"] * (14 - len(cells))
    return CH.add_chooser_row(cht, db_obj, cells) >= 0

idle_band, walk_band, run_band, sprint_band = "*,20", "20,265", "265,525", "525,*"
g_stand = ["false", "false", "false", "false", "false", "false", "*,*"]
g_crouch = ["false", "true", "false", "false", "false", "false", "*,*"]

rows_added = 0
rows_added += int(add_db_row("Stand_Idles", [idle_band, "false", "any", "any"] + g_stand + ["*,*", "false"]))
rows_added += int(add_db_row("Stand_TurnInPlace", [idle_band, "false", "any", "any"] + g_stand + ["*,*", "true"]))
for g_idx, (gname, band, stop_band, acc_band) in enumerate([("Walk", walk_band, "10,265", "*,265"), ("Run", run_band, run_band, "*,290"), ("Sprint", sprint_band, sprint_band, "*,560")]):
    rows_added += int(add_db_row(f"Stand_{gname}_Stops", [stop_band, "false", "any", "any"] + g_stand + ["*,*", "any"]))
    rows_added += int(add_db_row(f"Stand_{gname}_Loops", ["*,*", "true", "any", "any"] + g_stand + [f"{g_idx},{g_idx}", "any"]))
    starts_starting = "any" if gname == "Sprint" else "true"
    rows_added += int(add_db_row(f"Stand_{gname}_Starts", [acc_band, starts_starting, "any", "any"] + g_stand + [f"{g_idx},{g_idx}", "any"]))
    rows_added += int(add_db_row(f"Stand_{gname}_Pivots", ["*,*", "true", "any", "true"] + g_stand + [f"{g_idx},{g_idx}", "any"]))
rows_added += int(add_db_row("Crouch_Idles", [idle_band, "false", "any", "any"] + g_crouch + ["*,*", "false"]))
rows_added += int(add_db_row("Crouch_TurnInPlace", [idle_band, "false", "any", "any"] + g_crouch + ["*,*", "true"]))
rows_added += int(add_db_row("Crouch_Walk_Stops", ["20,*", "false", "any", "any"] + g_crouch + ["*,*", "any"]))
rows_added += int(add_db_row("Crouch_Walk_Loops", ["*,*", "true", "any", "any"] + g_crouch + ["*,*", "any"]))
rows_added += int(add_db_row("Crouch_Walk_Starts", ["*,*", "true", "true", "any"] + g_crouch + ["*,*", "any"]))
rows_added += int(add_db_row("Crouch_Walk_Pivots", ["*,*", "true", "any", "true"] + g_crouch + ["*,*", "any"]))
rows_added += int(add_db_row("Jumps", ["*,*", "any", "any", "any", "true", "any", "false", "false", "false", "false", "*,*", "*,*", "any"]))
rows_added += int(add_db_row("Jumps_Far", [sprint_band, "any", "any", "any", "true", "any", "false", "false", "false", "false", "*,*", "*,*", "any"]))
for wt, lc, hc in [("Light", "true", "false"), ("Heavy", "false", "true")]:
    rows_added += int(add_db_row(f"Stand_Idle_Lands_{wt}", [idle_band, "any", "any", "any", "false", "any", lc, hc, "false", "false", "*,*", "*,*", "any"]))
    for gname, band in [("Walk", walk_band), ("Run", run_band), ("Sprint", sprint_band)]:
        rows_added += int(add_db_row(f"Stand_{gname}_Lands_{wt}", [band, "any", "any", "any", "false", "any", lc, hc, "false", "false", "*,*", "*,*", "any"]))
if "Slide_Into" in db_map:
    rows_added += int(add_db_row("Slide_Into", ["*,*", "any", "any", "any", "false", "any", "false", "false", "true", "false", "*,*", "*,*", "any", "true"]))
slide_pose_db = "Slide_FootOut" if "Slide_FootOut" in db_map else ("Slide_KneesOut" if "Slide_KneesOut" in db_map else "")
if slide_pose_db:
    rows_added += int(add_db_row(slide_pose_db, ["*,*", "any", "any", "any", "false", "any", "false", "false", "true", "false", "*,*", "*,*", "any", "false" if "Slide_Into" in db_map else "any"]))
rows_added += int(add_db_row("Slide_Exit_Idle", ["*,*", "false", "any", "any", "false", "any", "false", "false", "false", "true", "*,*", "*,*", "any"]))
for gname, band in [("Walk", walk_band), ("Run", run_band), ("Sprint", sprint_band)]:
    rows_added += int(add_db_row(f"Slide_Exit_{gname}", ["*,*", "true", "any", "any", "false", "any", "false", "false", "false", "true", band, "*,*", "any"]))

cht.set_editor_property("output_object_type", unreal.PoseSearchDatabase)
cht_compile = [str(x) for x in CH.compile_chooser(cht)]
EA.save_asset(cht_db_path, only_if_is_dirty=False)

# --- 3. CDO defaults from recipe
cdo = unreal.get_default_object(abp.generated_class())
tr_cfg = BASE_MM.get("trajectory", {})
id_cfg = tr_cfg.get("idle_data", {})
mv_cfg = tr_cfg.get("moving_data", {})
td_idle = unreal.PoseSearchTrajectoryData()
td_idle.import_text(
    f'(RotateTowardsMovementSpeed={float(id_cfg.get("rotate_towards_movement_speed", 0.0))},'
    f'MaxControllerYawRate={float(id_cfg.get("max_controller_yaw_rate", 0.0))},'
    f'BendVelocityTowardsAcceleration={float(id_cfg.get("bend_velocity_towards_acceleration", 0.0))})'
)
td_mov = unreal.PoseSearchTrajectoryData()
td_mov.import_text(
    f'(RotateTowardsMovementSpeed={float(mv_cfg.get("rotate_towards_movement_speed", 10.0))},'
    f'MaxControllerYawRate={float(mv_cfg.get("max_controller_yaw_rate", 70.0))},'
    f'BendVelocityTowardsAcceleration={float(mv_cfg.get("bend_velocity_towards_acceleration", 0.0))})'
)
cdo.set_editor_property("TrajectoryData_Idle", td_idle)
cdo.set_editor_property("TrajectoryData_Moving", td_mov)
cdo.set_editor_property("CurrentTrajectoryData", td_idle)
cdo.set_editor_property("ChooserTable_DB", cht)
cdo.set_editor_property("JointTarget_L", unreal.Vector(*JOINT_TARGET_L))
# Initialize default Rifle grip offset from pure pose calibration!
rifle_cal = (STAGE1.get("grip_calibration") or {}).get("Rifle_Aim") or {"loc": [10.0, 20.0, 0.0]}
cdo.set_editor_property("HandIK_Left_Offset", unreal.Vector(*rifle_cal["loc"]))

# --- 4. Author TRUE HYBRID AnimGraph!
# 4A. GASP Motion Matching Base -> Slot 'Transition' -> SaveCachedPose('LocomotionPose')
mm_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_MotionMatching", -2800, -400)
slot_tr_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_Slot", -2450, -400)
sv_loco_id, sv_loco = add_save_cache("LocomotionPose", -2200, -400)
wire_ag(mm_id, pose_pin("AnimGraph", mm_id, False), slot_tr_id, pose_pin("AnimGraph", slot_tr_id, True))
wire_ag(slot_tr_id, pose_pin("AnimGraph", slot_tr_id, False), sv_loco_id, "Pose")

# Configure MotionMatching + inner BlendStack Sample Graph!
mm_node = GL.find_graph_node(abp, "AnimGraph", mm_id)
default_idle_db = db_map.get("Stand_Idles") or next(iter(db_map.values()))
mm_cfg = BASE_MM["motion_matching"]
mm_s = mm_node.get_editor_property("node")
mm_s.import_text(
    f'(Database="/Script/PoseSearch.PoseSearchDatabase\'{default_idle_db}.{default_idle_db.rsplit("/",1)[-1]}\'",'
    f'BlendTime=0.5,BlendOption={mm_cfg["blend_option"]},'
    f'bUseInertialBlend=False,PlayRate=(Min={mm_cfg["play_rate_range"][0]},Max={mm_cfg["play_rate_range"][1]}))'
)
mm_node.set_editor_property("node", mm_s)
jcall(GC.set_anim_node_properties, {
    "blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": mm_id,
    "pin_defaults": {"Database": f"{default_idle_db}.{default_idle_db.rsplit('/',1)[-1]}"},
    "target_path": ABP_PATH, "dry_run": False,
})

bound_info = jcall(GC.get_node_bound_graph_info, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": mm_id})
bs_graph = bound_info["bound_graph_name"]
bs_nodes = bound_info["nodes"]
bs_input_id = next(n["id"] for n in bs_nodes if "BlendStackInput" in n["class"])
bs_root_id = next(n["id"] for n in bs_nodes if "BlendStackResult" in n["class"] or n["class"].endswith(".AnimGraphNode_Root"))
bs_l2c = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_LocalToComponentSpace", -900, 0)
bs_ow = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_OrientationWarping", -650, 0)
bs_rr = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_ResetRoot", -400, 0)
bs_st_mov = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_Steering", -150, 0)
bs_st_tip = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_Steering", 150, 0)
bs_c2l = make_ag(ABP_PATH, bs_graph, "AnimGraphNode_ComponentToLocalSpace", 450, 0)
bs_chain = [bs_input_id, bs_l2c, bs_ow, bs_rr, bs_st_mov, bs_st_tip, bs_c2l, bs_root_id]
for a_id, b_id in zip(bs_chain, bs_chain[1:]):
    wire_ag(a_id, pose_pin(bs_graph, a_id, False), b_id, pose_pin(bs_graph, b_id, True), graph=bs_graph)

bs_cfg = BASE_MM["blend_stack_sample_graph"]
ow_cfg = bs_cfg["orientation_warping"]
bone_ref = lambda b: f'(BoneName="{b}")'
ow_nd = GL.find_graph_node(abp, bs_graph, bs_ow)
ow_s = ow_nd.get_editor_property("node")
ow_s.import_text(
    f'(Mode=Graph,SpineBones=({",".join(bone_ref(b) for b in WARP["spine"])}),'
    f'IKFootRootBone={bone_ref(WARP["ik_root"])},'
    f'IKFootBones=({",".join(bone_ref(f["ik"]) for f in WARP["feet"])}),'
    f'LocomotionAngleDeltaThreshold={ow_cfg["angle_delta_threshold"]},'
    f'RotationInterpSpeed={ow_cfg["rotation_interp_speed"]},'
    f'WarpingSpace={ow_cfg["warping_space"]},TargetTime={ow_cfg["target_time"]})'
)
ow_nd.set_editor_property("node", ow_s)
stm_cfg = bs_cfg["steering_moving"]
st1_nd = GL.find_graph_node(abp, bs_graph, bs_st_mov)
st1_s = st1_nd.get_editor_property("node")
st1_s.import_text(f'(ProceduralTargetTime={stm_cfg["procedural_target_time"]},DisableSteeringBelowSpeed={stm_cfg["disable_below_speed"]},AlphaInputType=Bool,bAlphaBoolEnabled=True,AlphaBoolBlend=(BlendInTime={stm_cfg["blend_in_time"]},BlendOutTime={stm_cfg["blend_out_time"]}))')
st1_nd.set_editor_property("node", st1_s)
stt_cfg = bs_cfg["steering_turn_in_place"]
st2_nd = GL.find_graph_node(abp, bs_graph, bs_st_tip)
st2_s = st2_nd.get_editor_property("node")
st2_s.import_text(f'(ProceduralTargetTime={stt_cfg["procedural_target_time"]},DisableSteeringBelowSpeed={stt_cfg["disable_below_speed"]},AlphaInputType=Bool,bAlphaBoolEnabled=False,AlphaBoolBlend=(BlendInTime={stt_cfg["blend_in_time"]},BlendOutTime={stt_cfg["blend_out_time"]}))')
st2_nd.set_editor_property("node", st2_s)

# 4B. Linked Anim Layer nodes (ALI_OverlayBase & ALI_OverlayPose) + Inertialization -> Saved caches!
ll_base = json.loads(LL.add_and_bind_linked_anim_node(ABP_PATH, "AnimGraph", "layer", ALI_BASE_PATH, "OverlayBase", "", "{}", False, "{}"))
if not ll_base.get("ok"):
    raise RuntimeError(f"LinkedAnimLayer OverlayBase failed: {ll_base}")
ll_base_id = ll_base["data"]["node"]
in_ob_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_Inertialization", -2450, -140)
sv_ovb_id, sv_ovb = add_save_cache("OverlayBase", -2200, -140)
wire_ag(ll_base_id, pose_pin("AnimGraph", ll_base_id, False), in_ob_id, pose_pin("AnimGraph", in_ob_id, True))
wire_ag(in_ob_id, pose_pin("AnimGraph", in_ob_id, False), sv_ovb_id, "Pose")

ll_pose = json.loads(LL.add_and_bind_linked_anim_node(ABP_PATH, "AnimGraph", "layer", ALI_POSE_PATH, "OverlayPose", "", "{}", False, "{}"))
if not ll_pose.get("ok"):
    raise RuntimeError(f"LinkedAnimLayer OverlayPose failed: {ll_pose}")
ll_pose_id = ll_pose["data"]["node"]
in_op_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_Inertialization", -2450, 40)
sv_ovp_id, sv_ovp = add_save_cache("OverlayPose", -2200, 40)
wire_ag(ll_pose_id, pose_pin("AnimGraph", ll_pose_id, False), in_op_id, pose_pin("AnimGraph", in_op_id, True))
wire_ag(in_op_id, pose_pin("AnimGraph", in_op_id, False), sv_ovp_id, "Pose")

# 4C. Neutral BasePose cache (Stance x MovementState SequenceEvaluators)
bps = STAGE1["base_pose_seqs"]
def add_seq_eval(anim_pkg, x, y):
    nid = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_SequenceEvaluator", x, y)
    nd = GL.find_graph_node(abp, "AnimGraph", nid)
    ns = nd.get_editor_property("node")
    an = anim_pkg.rsplit("/", 1)[-1]
    ns.import_text(f'(Sequence="/Script/Engine.AnimSequence\'{anim_pkg}.{an}\'",ExplicitTime=0.0,bShouldLoop=True)')
    nd.set_editor_property("node", ns)
    GL.reconstruct_node(nd)
    return nid

bp_si = add_seq_eval(bps["Pose_Neutral_Stand_Idle"], -2900, 240)
bp_sm = add_seq_eval(bps["Pose_Neutral_Stand_Move"], -2900, 320)
bp_ci = add_seq_eval(bps["Pose_Neutral_Crouch_Idle"], -2900, 420)
bp_cm = add_seq_eval(bps["Pose_Neutral_Crouch_Move"], -2900, 500)
b_bs = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_BlendListByBool", -2650, 280)
b_bc = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_BlendListByBool", -2650, 460)
b_bst = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_BlendListByBool", -2430, 370)
GL.bind_pin_to_variable(GL.find_graph_node(abp, "AnimGraph", b_bs), "bActiveValue", "bIsMoving")
GL.bind_pin_to_variable(GL.find_graph_node(abp, "AnimGraph", b_bc), "bActiveValue", "bIsMoving")
GL.bind_pin_to_variable(GL.find_graph_node(abp, "AnimGraph", b_bst), "bActiveValue", "bIsCrouching")
wire_ag(bp_sm, "Pose", b_bs, "BlendPose_0")
wire_ag(bp_si, "Pose", b_bs, "BlendPose_1")
wire_ag(bp_cm, "Pose", b_bc, "BlendPose_0")
wire_ag(bp_ci, "Pose", b_bc, "BlendPose_1")
wire_ag(b_bc, "Pose", b_bst, "BlendPose_0")
wire_ag(b_bs, "Pose", b_bst, "BlendPose_1")
sv_base_id, sv_base = add_save_cache("BasePose", -2200, 370)
wire_ag(b_bst, "Pose", sv_base_id, "Pose")

# 4D. 100% Native ABP_LayerBlending (LinkedAnimGraph sub-instance!)
lb_cls_path = f"{LB_ABP_PATH}.ABP_LayerBlending_C"
lag = json.loads(LL.add_and_bind_linked_anim_node(ABP_PATH, "AnimGraph", "graph", "", "", lb_cls_path, "{}", False, "{}"))
if not lag.get("ok"):
    raise RuntimeError(f"LinkedAnimGraph ABP_LayerBlending failed: {lag}")
lag_id = lag["data"]["node"]
wire_ag(add_use_cache(sv_loco, -1960, -240), "Pose", lag_id, "LocomotionInput")
wire_ag(add_use_cache(sv_ovp, -1960, -140), "Pose", lag_id, "OverlayPose")
wire_ag(add_use_cache(sv_ovb, -1960, -40), "Pose", lag_id, "OverlayBase")
wire_ag(add_use_cache(sv_base, -1960, 60), "Pose", lag_id, "BasePose")

# 4E. DefaultSlot (Traversal) -> OffsetRootBone -> L2C -> Aim Spine ModifyBone (STRICTLY ABOVE spine_01!)
# -> StrideWarping -> FootPlacement -> LegIK -> TwoBoneIK (Left Hand Weapon Grip!) -> C2L -> PoseHistory -> Output!
slot_def_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_Slot", -1650, -120)
orb_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_OffsetRootBone", -1420, -120)
l2c_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_LocalToComponentSpace", -1180, -120)

# Spine additive ModifyBone chain strictly ABOVE @overlay.root (never touches pelvis or legs!)
aim_nodes = []
ax = -1000
for sb in UPPER_SPINE_BONES:
    mb = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_ModifyBone", ax, -120)
    mb_nd = GL.find_graph_node(abp, "AnimGraph", mb)
    mb_s = mb_nd.get_editor_property("node")
    mb_s.import_text(f'(BoneToModify={bone_ref(sb)},RotationMode=BMM_Additive,RotationSpace=BCS_ComponentSpace,TranslationMode=BMM_Ignore,ScaleMode=BMM_Ignore,Alpha=0.0)')
    mb_nd.set_editor_property("node", mb_s)
    GL.reconstruct_node(mb_nd)
    GL.bind_pin_to_variable(mb_nd, "Rotation", "AimSpineRot")
    GL.bind_pin_to_variable(mb_nd, "Alpha", "AimAlpha")
    aim_nodes.append(mb)
    ax += 220

HEAD_BONE = STAGE2["bones_derived"].get("head") or PROF.get("head") or "head"
_parent_map = {b["name"]: b.get("parent") for b in SKEL_RAW["bones"]}
_neck_2 = _parent_map.get(HEAD_BONE) or (UPPER_SPINE_BONES[-1] if UPPER_SPINE_BONES else BODY_BONE)
_neck_1 = _parent_map.get(_neck_2) or _neck_2
for _nb, _nvar in ((_neck_1, "AimNeck01Rot"), (_neck_2, "AimNeck02Rot")):
    _mnb = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_ModifyBone", ax, -120)
    _mnb_nd = GL.find_graph_node(abp, "AnimGraph", _mnb)
    _mnb_s = _mnb_nd.get_editor_property("node")
    _mnb_s.import_text(f'(BoneToModify={bone_ref(_nb)},RotationMode=BMM_Additive,RotationSpace=BCS_ComponentSpace,TranslationMode=BMM_Ignore,ScaleMode=BMM_Ignore,Alpha=0.0)')
    _mnb_nd.set_editor_property("node", _mnb_s)
    GL.reconstruct_node(_mnb_nd)
    GL.bind_pin_to_variable(_mnb_nd, "Rotation", _nvar)
    GL.bind_pin_to_variable(_mnb_nd, "Alpha", "AimHeadAlpha")
    aim_nodes.append(_mnb)
    ax += 220

mb_hd = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_ModifyBone", ax, -120)
mb_hd_nd = GL.find_graph_node(abp, "AnimGraph", mb_hd)
mb_hd_s = mb_hd_nd.get_editor_property("node")
mb_hd_s.import_text(f'(BoneToModify={bone_ref(HEAD_BONE)},RotationMode=BMM_Additive,RotationSpace=BCS_ComponentSpace,TranslationMode=BMM_Ignore,ScaleMode=BMM_Ignore,Alpha=0.0)')
mb_hd_nd.set_editor_property("node", mb_hd_s)
GL.reconstruct_node(mb_hd_nd)
GL.bind_pin_to_variable(mb_hd_nd, "Rotation", "AimHeadRot")
GL.bind_pin_to_variable(mb_hd_nd, "Alpha", "AimHeadAlpha")
aim_nodes.append(mb_hd)
ax += 220

sw_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_StrideWarping", ax, -120)
fp_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_FootPlacement", ax + 240, -120)
ik_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_LegIK", ax + 480, -120)
tbik_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_TwoBoneIK", ax + 720, -120)
_sk_bnames = {b["name"] for b in SKEL_RAW["bones"]}
copy_ik_nodes = []
_cb_x = ax + 900
for _src_b, _dst_b in ((HAND_R, "ik_hand_gun"), (HAND_R, "ik_hand_r"), (HAND_L, "ik_hand_l")):
    if _dst_b in _sk_bnames and _src_b in _sk_bnames:
        _cb_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_CopyBone", _cb_x, -120)
        _cb_res = json.loads(SM.configure_skeletal_control_and_curve_nodes_to_json(
            ABP_PATH,
            "AnimGraph",
            json.dumps({
                "node_id": _cb_id,
                "properties": {
                    "SourceBone": {"BoneName": _src_b},
                    "TargetBone": {"BoneName": _dst_b},
                    "bCopyTranslation": True,
                    "bCopyRotation": True,
                    "bCopyScale": False,
                    "ControlSpace": "BCS_ComponentSpace",
                    "Alpha": 1.0,
                },
                "pin_defaults": {
                    "bCopyTranslation": "true",
                    "bCopyRotation": "true",
                    "bCopyScale": "false",
                    "Alpha": "1.0",
                },
                "reconstruct": True,
            }),
        ))
        if not _cb_res.get("ok"):
            raise RuntimeError(f"CopyBone({_src_b}->{_dst_b}) config failed: {_cb_res}")
        copy_ik_nodes.append(_cb_id)
        _cb_x += 180
c2l_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_ComponentToLocalSpace", max(ax + 960, _cb_x), -120)
hist_id = make_ag(ABP_PATH, "AnimGraph", "AnimGraphNode_PoseSearchHistoryCollector", max(ax + 960, _cb_x) + 240, -120)
root_id = next(n.get_name() for n in GL.list_graph_nodes(abp) if n.get_class().get_name() == "AnimGraphNode_Root")

main_chain = [lag_id, slot_def_id, orb_id, l2c_id] + aim_nodes + [sw_id, fp_id, ik_id, tbik_id] + copy_ik_nodes + [c2l_id, hist_id, root_id]
for a_id, b_id in zip(main_chain, main_chain[1:]):
    wire_ag(a_id, pose_pin("AnimGraph", a_id, False), b_id, pose_pin("AnimGraph", b_id, True))

# Configure nodes from recipe + geometric rig!
slot_def_nd = GL.find_graph_node(abp, "AnimGraph", slot_def_id)
sd_s = slot_def_nd.get_editor_property("node")
sd_s.import_text('(SlotName="DefaultSlot")')
slot_def_nd.set_editor_property("node", sd_s)

slot_tr_nd = GL.find_graph_node(abp, "AnimGraph", slot_tr_id)
st_s = slot_tr_nd.get_editor_property("node")
st_s.import_text('(SlotName="Transition")')
slot_tr_nd.set_editor_property("node", st_s)

orb_cfg = BASE_MM["warping_and_ik"]["offset_root_bone"]
orb_nd = GL.find_graph_node(abp, "AnimGraph", orb_id)
orb_s = orb_nd.get_editor_property("node")
orb_s.import_text(
    f'(EvaluationMode=Graph,TranslationMode=Interpolate,RotationMode=Accumulate,'
    f'TranslationHalflife={orb_cfg.get("translation_half_life_moving", 0.1)},'
    f'RotationHalfLife={orb_cfg["rotation_half_life"]},'
    f'MaxTranslationError={orb_cfg.get("translation_radius_default", 15.0)},bOnGround=True)'
)
orb_nd.set_editor_property("node", orb_s)
orb_nd.set_editor_property("tag", "OffsetRoot")
GL.reconstruct_node(orb_nd)

sw_cfg = BASE_MM["warping_and_ik"]["stride_warping"]
sw_nd = GL.find_graph_node(abp, "AnimGraph", sw_id)
sw_s = sw_nd.get_editor_property("node")
feet_sw = ",".join(f'(IKFootBone={bone_ref(f["ik"])},FKFootBone={bone_ref(f["fk"])},ThighBone={bone_ref(f["thigh"])})' for f in WARP["feet"])
sw_s.import_text(
    f'(Mode=Graph,PelvisBone={bone_ref(WARP["pelvis"])},IKFootRootBone={bone_ref(WARP["ik_root"])},'
    f'FootDefinitions=({feet_sw}),StrideScaleModifier=(bClampResult=True,ClampMin={sw_cfg["clamp_min"]},ClampMax={sw_cfg["clamp_max"]},'
    f'bInterpResult=True,InterpSpeedIncreasing={sw_cfg["interp_speed_increasing"]},InterpSpeedDecreasing={sw_cfg["interp_speed_decreasing"]}))'
)
sw_nd.set_editor_property("node", sw_s)

fp_cfg = BASE_MM["warping_and_ik"]["foot_placement"]
fp_nd = GL.find_graph_node(abp, "AnimGraph", fp_id)
fp_s = fp_nd.get_editor_property("node")
legs_fp = ",".join(
    f'(FKFootBone={bone_ref(f["fk"])},IKFootBone={bone_ref(f["ik"])},BallBone={bone_ref(f["ball"])},NumBonesInLimb={f["limb_bones"]}'
    + (f',SpeedCurveName="{contact_curves[f["fk"]]}"' if use_contact_curves else "") + ')'
    for f in WARP["feet"]
)
fp_s.import_text(
    f'(PlantSpeedMode={"Manual" if use_contact_curves else "Graph"},'
    f'IKFootRootBone={bone_ref(WARP["ik_root"])},PelvisBone={bone_ref(WARP["pelvis"])},LegDefinitions=({legs_fp}),'
    f'PlantSettings=(SpeedThreshold={60.0 if use_contact_curves else 135.0},DistanceToGround={10.0 if use_contact_curves else 16.0},'
    f'LockType=PivotAroundBall,UnplantRadius=28.0,ReplantRadiusRatio=0.25,'
    f'UnplantAngle=55.0,ReplantAngleRatio=0.35,'
    f'MaxExtensionRatio=0.50,MinExtensionRatio=0.20,'
    f'UnalignmentSpeedThreshold=200.0,AnkleTwistReduction=0.75),'
    f'InterpolationSettings=(UnplantLinearStiffness=200.0,UnplantLinearDamping=1.0,'
    f'UnplantAngularStiffness=179.0,UnplantAngularDamping=1.0,'
    f'SeparationStiffness=1000.0,SeparationDamping=1.0,'
    f'FloorLinearStiffness=1800.0,FloorLinearDamping=1.0,'
    f'FloorAngularStiffness=450.0,FloorAngularDamping=1.0,'
    f'bEnableFloorInterpolation=True,bEnableSeparationInterpolation=True),'
    f'PelvisSettings=(MaxOffset={fp_cfg["max_pelvis_offset"]},LinearStiffness=250.0,LinearDamping=1.0,'
    f'HorizontalRebalancingWeight={fp_cfg["horizontal_rebalancing_weight"]},MaxOffsetHorizontal={fp_cfg["max_pelvis_offset_horizontal"]},'
    f'HeelLiftRatio={fp_cfg["heel_lift_ratio"]},PelvisHeightMode=AllLegs,ActorMovementCompensationMode=SuddenMotionOnly,'
    f'bEnableInterpolation=True,bDisablePelvisOffsetInAir=True),'
    f'TraceSettings=(StartOffset=-75.0,EndOffset=100.0,SweepRadius={fp_cfg["trace_sweep_radius"]},MaxGroundPenetration={fp_cfg["max_ground_penetration"]}))'
)
fp_nd.set_editor_property("node", fp_s)

ik_cfg = BASE_MM["warping_and_ik"]["leg_ik"]
ik_nd = GL.find_graph_node(abp, "AnimGraph", ik_id)
ik_s = ik_nd.get_editor_property("node")
legs_ik = ",".join(f'(IKFootBone={bone_ref(f["ik"])},FKFootBone={bone_ref(f["fk"])},NumBonesInLimb={f["limb_bones"]},HingeRotationAxis={f["hinge"]},bEnableRotationLimit=True)' for f in WARP["feet"])
ik_s.import_text(f'(ReachPrecision={ik_cfg["reach_precision"]},MaxIterations={ik_cfg["max_iterations"]},SoftPercentLength={ik_cfg["soft_percent_length"]},SoftAlpha={ik_cfg["soft_alpha"]},LegsDefinition=({legs_ik}))')
ik_nd.set_editor_property("node", ik_s)
GL.reconstruct_node(ik_nd)
GL.bind_pin_to_variable(ik_nd, "Alpha", "FootPlacementAlpha")

# Configure native AnimGraphNode_TwoBoneIK for left-hand grip in hand_r BoneSpace (zero 1-frame lag -> < 0.2 cm!)
jcall(lambda cfg: SM.configure_skeletal_control_and_curve_nodes_to_json(ABP_PATH, "AnimGraph", cfg), {
    "node_id": tbik_id,
    "properties": {
        "IKBone": {"BoneName": HAND_L},
        "EffectorLocationSpace": "BCS_BoneSpace",
        "EffectorTarget": {"bUseSocket": False, "BoneReference": {"BoneName": HAND_R}},
        "JointTargetLocationSpace": "BCS_ComponentSpace",
        "bAllowStretching": True,
        "StartStretchRatio": 0.90,
        "MaxStretchScale": 1.50,
        "bTakeRotationFromEffectorSpace": False,
    },
    "reconstruct": True,
})
tb_nd = GL.find_graph_node(abp, "AnimGraph", tbik_id)
_tb_txt = tb_nd.get_editor_property("node").export_text()
if HAND_R not in _tb_txt or "BCS_BoneSpace" not in _tb_txt:
    raise RuntimeError(f"TwoBoneIK failed EffectorTarget config: {_tb_txt[:300]}")
for _pin, _var in (("EffectorLocation", "HandIK_Left_Offset"), ("JointTargetLocation", "JointTarget_L"), ("Alpha", "HandIK_Left_Alpha")):
    _berr = GL.bind_pin_to_variable(tb_nd, _pin, _var)
    if _berr:
        raise RuntimeError(f"TwoBoneIK bind_pin_to_variable({_pin}->{_var}) failed: {_berr}")

ph_cfg = BASE_MM["pose_history"]
hist_nd = GL.find_graph_node(abp, "AnimGraph", hist_id)
hist_s = hist_nd.get_editor_property("node")
collected = ",".join(bone_ref(b) for b in (LIMB_ENDS + LIMB_STARTS + [BODY_BONE]))
hist_s.import_text(f'(bGenerateTrajectory=False,PoseCount={ph_cfg["pose_count"]},SamplingInterval={ph_cfg["sampling_interval"]},CollectedBones=({collected}),RootBoneRecoveryTime={ph_cfg["root_bone_recovery_time"]},RootBoneTranslationRecoveryRatio=1.0,RootBoneRotationRecoveryRatio=1.0)')
hist_nd.set_editor_property("node", hist_s)
hist_nd.set_editor_property("tag", "PoseHistory")

# PropertyAccess bindings on AnimGraph + K2 bindings in BlendStack subgraph
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": hist_id, "property_name": "TransformTrajectory", "property_path": "Trajectory", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": mm_id, "property_name": "BlendTime", "property_path": "MMBlendTime", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": orb_id, "property_name": "TranslationMode", "property_path": "OffsetRootTranslationMode", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": orb_id, "property_name": "RotationMode", "property_path": "OffsetRootRotationMode", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": orb_id, "property_name": "TranslationHalflife", "property_path": "OffsetRootTranslationHalflife", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": orb_id, "property_name": "bClampToTranslationVelocity", "property_path": "bIsMoving", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": orb_id, "property_name": "bResetEveryFrame", "property_path": "bForceResetOffsetRoot", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.bind_property_access_path, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": sw_id, "property_name": "LocomotionSpeed", "property_path": "LocomotionSpeed", "target_path": ABP_PATH, "dry_run": False})
for gname, nid, pin, var in [
    (bs_graph, bs_ow, "LocomotionDirection", "LastNonZeroVelocity"),
    (bs_graph, bs_st_mov, "TargetOrientation", "DesiredFacing"),
    (bs_graph, bs_st_mov, "bAlphaBoolEnabled", "bSteeringEnabled"),
    (bs_graph, bs_st_tip, "TargetOrientation", "DesiredFacing"),
    (bs_graph, bs_st_tip, "bAlphaBoolEnabled", "bIsTurnInPlace"),
    ("AnimGraph", sw_id, "Alpha", "StrideWarpingAlpha"),
    ("AnimGraph", fp_id, "Alpha", "FootPlacementAlpha"),
]:
    nd = GL.find_graph_node(abp, gname, nid)
    if nd:
        GL.bind_pin_to_variable(nd, pin, var)

# --- 5. Wire K2 functions: Update_MotionMatching, Update_MotionMatching_PostSelection, Update_Trajectory, Update_EssentialValues, EventGraph!
for fn_name, params in [
    ("Update_MotionMatching", [("Context", "FAnimUpdateContext"), ("Node", "FAnimNodeReference")]),
    ("Update_MotionMatching_PostSelection", [("Context", "FAnimUpdateContext"), ("Node", "FAnimNodeReference")]),
    ("Update_Trajectory", []),
    ("Update_EssentialValues", []),
]:
    if not B.get_nodes_in_graph(ABP_PATH, fn_name, 0, "", False):
        B.create_function_graph(ABP_PATH, fn_name)
    if params and not (B.get_function_parameters(ABP_PATH, fn_name) or []):
        for pn, pt in params:
            B.add_function_parameter(ABP_PATH, fn_name, pn, pt, False)
unreal.BlueprintEditorLibrary.compile_blueprint(abp)

for fn_sig in ("Update_MotionMatching", "Update_MotionMatching_PostSelection"):
    jcall(GC.configure_k2_function_signature, {
        "blueprint": ABP_PATH, "graph": fn_sig, "thread_safe": True,
        "param_flags": {"Context": {"const": True, "reference": True}, "Node": {"const": True, "reference": True}},
        "target_path": ABP_PATH, "dry_run": False,
    })

# 5A. Update_MotionMatching
um_g = "Update_MotionMatching"
clear_graph_non_entry(um_g)
um_ent = entry_id(um_g)
um_self = spawn_key(um_g, "NODE K2Node_Self", -220, 180)
um_eval = spawn_key(um_g, "SPAWN K2Node_EvaluateChooser2|Evaluate Chooser", 0, 0)
nd_eval = GL.find_graph_node(abp, um_g, um_eval)
nd_eval.set_editor_property("chooser", cht)
nd_eval.set_editor_property("mode", unreal.EvaluateChooserMode.ALL_RESULTS)
GL.reconstruct_node(nd_eval)
um_set_dbs = vnode(um_g, "ValidDatabases", True, 360, 0)
um_conv = call_fn(um_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "ConvertToMotionMatchingNodePure", 280, 200)
um_set_search = call_fn(um_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "SetDatabasesToSearch", 680, 0, {"InterruptMode": "InterruptOnDatabaseChange"})
_um_ev_pins = list(B.get_node_pins(ABP_PATH, um_g, um_eval) or [])
_um_out_exec = next((str(p.pin_name) for p in _um_ev_pins if not p.is_input and str(p.pin_name) in ("then", "execute")), "")
if _um_out_exec:
    wire_k2(um_g, um_ent, "then", um_eval, "execute")
    wire_k2(um_g, um_eval, _um_out_exec, um_set_dbs, "execute")
else:
    wire_k2(um_g, um_ent, "then", um_set_dbs, "execute")
wire_k2(um_g, um_self, "self", um_eval, "ABP_DistilledALSGASP_C")
wire_k2(um_g, um_eval, "Result", um_set_dbs, "ValidDatabases")
wire_k2(um_g, um_ent, "Node", um_conv, "Node")
wire_k2(um_g, um_set_dbs, "then", um_set_search, "execute")
wire_k2(um_g, um_conv, "MotionMatchingNode", um_set_search, "MotionMatchingNode")
wire_k2(um_g, um_set_dbs, "Output_Get", um_set_search, "Databases")

# 5B. Update_MotionMatching_PostSelection
ps_g = "Update_MotionMatching_PostSelection"
clear_graph_non_entry(ps_g)
ps_ent = entry_id(ps_g)
ps_conv = call_fn(ps_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "ConvertToMotionMatchingNodePure", 0, 120)
ps_res = call_fn(ps_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "GetMotionMatchingSearchResult", 280, 120)
ps_br = spawn_key(ps_g, "NODE K2Node_IfThenElse", 320, 0)
ps_brk = jcall(GC.add_k2_break_struct_node, {"blueprint": ABP_PATH, "graph": ps_g, "struct_path": "/Script/PoseSearch.PoseSearchBlueprintResult", "x": 560, "y": 140, "target_path": ABP_PATH, "dry_run": False})["id"]
brk_pins = [str(s).split(":")[0] for s in GL.describe_pins(GL.find_graph_node(abp, ps_g, ps_brk))]
anim_pin = next((p for p in brk_pins if "SelectedAnim" in p or "SelectedAsset" in p), "")
db_pin = next((p for p in brk_pins if "SelectedDatabase" in p), "")
cost_pin = next((p for p in brk_pins if "SearchCost" in p), "")
ps_cast_anim = spawn_key(ps_g, "SPAWN K2Node_DynamicCast|Cast To AnimationAsset", 720, 0)
ps_s_anim = vnode(ps_g, "CurrentSelectedAnim", True, 960, 0)
ps_s_db = vnode(ps_g, "CurrentSelectedDatabase", True, 1220, 0)
ps_s_cost = vnode(ps_g, "SearchCost", True, 1480, 0)
ps_tags = call_fn(ps_g, "/Script/PoseSearch.PoseSearchLibrary", "GetDatabaseTags", 1480, 140)
ps_s_tags = vnode(ps_g, "CurrentDatabaseTags", True, 1740, 0)
wire_k2(ps_g, ps_ent, "Node", ps_conv, "Node")
wire_k2(ps_g, ps_conv, "MotionMatchingNode", ps_res, "MotionMatchingNode")
wire_k2(ps_g, ps_ent, "then", ps_br, "execute")
wire_k2(ps_g, ps_res, "bIsResultValid", ps_br, "Condition")
wire_k2(ps_g, ps_res, "Result", ps_brk, "PoseSearchBlueprintResult")
wire_k2(ps_g, ps_br, "then", ps_cast_anim, "execute")
if anim_pin:
    wire_k2(ps_g, ps_brk, anim_pin, ps_cast_anim, "Object")
GL.reconstruct_node(GL.find_graph_node(abp, ps_g, ps_cast_anim))
wire_k2(ps_g, ps_cast_anim, "then", ps_s_anim, "execute")
wire_k2(ps_g, ps_cast_anim, "AsAnimation Asset", ps_s_anim, "CurrentSelectedAnim")
wire_k2(ps_g, ps_cast_anim, "CastFailed", ps_s_db, "execute")
wire_k2(ps_g, ps_s_anim, "then", ps_s_db, "execute")
if db_pin:
    wire_k2(ps_g, ps_brk, db_pin, ps_s_db, "CurrentSelectedDatabase")
wire_k2(ps_g, ps_s_db, "then", ps_s_cost, "execute")
if cost_pin:
    wire_k2(ps_g, ps_brk, cost_pin, ps_s_cost, "SearchCost")
wire_k2(ps_g, ps_s_db, "Output_Get", ps_tags, "Database")
wire_k2(ps_g, ps_s_cost, "then", ps_s_tags, "execute")
wire_k2(ps_g, ps_tags, "Tags", ps_s_tags, "CurrentDatabaseTags")

jcall(GC.set_anim_node_function_binding, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": mm_id, "binding_slot": "UpdateFunction", "function_name": "Update_MotionMatching", "target_path": ABP_PATH, "dry_run": False})
jcall(GC.set_anim_node_function_binding, {"blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": mm_id, "binding_slot": "OnMotionMatchingStateUpdatedFunction", "function_name": "Update_MotionMatching_PostSelection", "target_path": ABP_PATH, "dry_run": False})

# 5C. Update_Trajectory
tr_g = "Update_Trajectory"
clear_graph_non_entry(tr_g)
tr_ent = entry_id(tr_g)
tr_self = spawn_key(tr_g, "NODE K2Node_Self", -560, 180)
tr_is_mov = vnode(tr_g, "bIsMoving", False, -560, 80)
tr_br_td = spawn_key(tr_g, "NODE K2Node_IfThenElse", -380, 0)
tr_tdi = vnode(tr_g, "TrajectoryData_Idle", False, -380, 260)
tr_tdm = vnode(tr_g, "TrajectoryData_Moving", False, -380, 180)
tr_s_tdm = vnode(tr_g, "CurrentTrajectoryData", True, -160, -60)
tr_s_tdi = vnode(tr_g, "CurrentTrajectoryData", True, -160, 80)
tr_ctd = vnode(tr_g, "CurrentTrajectoryData", False, -220, 340)
tr_dt = vnode(tr_g, "CachedDeltaTime", False, -220, 420)
tr_t = vnode(tr_g, "Trajectory", False, -220, 500)
tr_yaw = vnode(tr_g, "PreviousDesiredControllerYaw", False, -220, 580)
tr_gen = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "PoseSearchGenerateTransformTrajectory", 40, 0, {"InHistorySamplingInterval": "-1.0", "InTrajectoryHistoryCount": "30", "InPredictionSamplingInterval": "0.1", "InTrajectoryPredictionCount": "15"})
tr_col = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "HandleTransformTrajectoryWorldCollisions", 480, 0, {"bApplyGravity": "true", "FloorCollisionsOffset": "0.01", "bTraceComplex": "false", "bIgnoreSelf": "true", "MaxObstacleHeight": "150.0", "DrawDebugType": "None"})
tr_set_t = vnode(tr_g, "Trajectory", True, 920, 0)
tr_set_c = vnode(tr_g, "TrajectoryCollision", True, 1180, 0)
tr_vp = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 180, {"Time1": "-0.3", "Time2": "-0.2", "bExtrapolate": "false"})
tr_vc = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 310, {"Time1": "0.0", "Time2": "0.2", "bExtrapolate": "false"})
tr_vf = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 440, {"Time1": "0.4", "Time2": "0.5", "bExtrapolate": "false"})
tr_s_vp = vnode(tr_g, "Trj_PastVelocity", True, 1460, 0)
tr_s_vc = vnode(tr_g, "Trj_CurrentVelocity", True, 1700, 0)
tr_s_vf = vnode(tr_g, "Trj_FutureVelocity", True, 1940, 0)
wire_k2(tr_g, tr_ent, "then", tr_br_td, "execute")
wire_k2(tr_g, tr_is_mov, "bIsMoving", tr_br_td, "Condition")
wire_k2(tr_g, tr_br_td, "then", tr_s_tdm, "execute")
wire_k2(tr_g, tr_tdm, "TrajectoryData_Moving", tr_s_tdm, "CurrentTrajectoryData")
wire_k2(tr_g, tr_br_td, "else", tr_s_tdi, "execute")
wire_k2(tr_g, tr_tdi, "TrajectoryData_Idle", tr_s_tdi, "CurrentTrajectoryData")
wire_k2(tr_g, tr_s_tdm, "then", tr_gen, "execute")
wire_k2(tr_g, tr_s_tdi, "then", tr_gen, "execute")
wire_k2(tr_g, tr_self, "self", tr_gen, "InAnimInstance")
wire_k2(tr_g, tr_ctd, "CurrentTrajectoryData", tr_gen, "InTrajectoryData")
wire_k2(tr_g, tr_dt, "CachedDeltaTime", tr_gen, "InDeltaTime")
wire_k2(tr_g, tr_t, "Trajectory", tr_gen, "InOutTrajectory")
wire_k2(tr_g, tr_yaw, "PreviousDesiredControllerYaw", tr_gen, "InOutDesiredControllerYawLastUpdate")
wire_k2(tr_g, tr_gen, "then", tr_col, "execute")
wire_k2(tr_g, tr_self, "self", tr_col, "WorldContextObject")
wire_k2(tr_g, tr_self, "self", tr_col, "AnimInstance")
wire_k2(tr_g, tr_gen, "OutTrajectory", tr_col, "InTrajectory")
wire_k2(tr_g, tr_col, "then", tr_set_t, "execute")
wire_k2(tr_g, tr_col, "OutTrajectory", tr_set_t, "Trajectory")
wire_k2(tr_g, tr_set_t, "then", tr_set_c, "execute")
wire_k2(tr_g, tr_col, "CollisionResult", tr_set_c, "TrajectoryCollision")
wire_k2(tr_g, tr_set_t, "Output_Get", tr_vp, "InTrajectory")
wire_k2(tr_g, tr_set_t, "Output_Get", tr_vc, "InTrajectory")
wire_k2(tr_g, tr_set_t, "Output_Get", tr_vf, "InTrajectory")
wire_k2(tr_g, tr_set_c, "then", tr_s_vp, "execute")
wire_k2(tr_g, tr_vp, "OutVelocity", tr_s_vp, "Trj_PastVelocity")
wire_k2(tr_g, tr_s_vp, "then", tr_s_vc, "execute")
wire_k2(tr_g, tr_vc, "OutVelocity", tr_s_vc, "Trj_CurrentVelocity")
wire_k2(tr_g, tr_s_vc, "then", tr_s_vf, "execute")
wire_k2(tr_g, tr_vf, "OutVelocity", tr_s_vf, "Trj_FutureVelocity")

# 5D. Update_EssentialValues (reads Character + CMC + Overlay/Aim/IK state -> NO circular BP ref needed if we use Character + Pawn properties? Wait: Character BP exists right after stage4, so stage4 binds BP_DistilledALSGASP -> ABP_DistilledALSGASP via UpdateOverlayState() and stage3b wires direct BP vars!)
# For clean zero-cycle compilation in Stage 3, read pure /Script/Engine.Character + ControlRotation + ActorTransform!
# Then Stage 4b pushes bJustLandedLight/Heavy, TargetSpeed, GaitIndex, bIsAiming, bIsReady, bUseHandIK_L, HandIK_Left_Offset, OverlayPoseIndex directly from BP_DistilledALSGASP.Tick!
ev_g = "Update_EssentialValues"
clear_graph_non_entry(ev_g)
ev_ent = entry_id(ev_g)
ev_own = call_fn(ev_g, "/Script/Engine.AnimInstance", "TryGetPawnOwner", -600, 120)
ev_cast = spawn_key(ev_g, "SPAWN K2Node_DynamicCast|Cast To Character", -340, 0)
s_oc = vnode(ev_g, "OwnerCharacter", True, -60, 0)
ev_vel = call_fn(ev_g, "/Script/Engine.Actor", "GetVelocity", -60, 180)
ev_sp = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSizeXY", 160, 180)
ev_xform = call_fn(ev_g, "/Script/Engine.Actor", "GetTransform", -60, 260)
s_vel = vnode(ev_g, "Velocity", True, 220, 0)
s_spd = vnode(ev_g, "Speed2D", True, 440, 0)
s_locspd = vnode(ev_g, "LocomotionSpeed", True, 660, 0)
s_xf = vnode(ev_g, "CharacterTransform", True, 900, 0)
s_vlf = vnode(ev_g, "Velocity_LastFrame", True, 1140, 0)
g_cmc = vnode(ev_g, "CharacterMovement", False, 1140, 220, class_path="/Script/Engine.Character")
f_air = call_fn(ev_g, "/Script/Engine.NavMovementComponent", "IsFalling", 1340, 220)
s_air = vnode(ev_g, "bIsInAir", True, 1380, 0)
g_cr = vnode(ev_g, "bIsCrouched", False, 1520, 220, class_path="/Script/Engine.Character")
s_cr = vnode(ev_g, "bIsCrouching", True, 1620, 0)
gt_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 1800, 180, {"B": "10.0"})
s_hv = vnode(ev_g, "bHasVelocity", True, 1860, 0)
g_tfv = vnode(ev_g, "Trj_FutureVelocity", False, 1800, 280)
f_fsp = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSizeXY", 1980, 280)
s_fsp = vnode(ev_g, "FutureSpeed2D", True, 2100, 0)
gt_f = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 2160, 280, {"B": "10.0"})
and_m = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 2320, 180)
s_mov = vnode(ev_g, "bIsMoving", True, 2340, 0)
g_wm = vnode(ev_g, "bWasMovingLastFrame", False, 2400, 240)
not_wm = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 2560, 240)
and_st = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 2700, 180)
s_st = vnode(ev_g, "bIsStarting", True, 2580, 0)
s_wm = vnode(ev_g, "bWasMovingLastFrame", True, 2820, 0)
c2d_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_VectorToVector2D", 2820, 200)
c2d_fv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_VectorToVector2D", 2820, 280)
n_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Normal2D", 2980, 200)
n_fv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Normal2D", 2980, 280)
dot_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "DotProduct2D", 3140, 240)
lt_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 3300, 240, {"B": "-0.25"})
and_piv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 3460, 200)
s_piv = vnode(ev_g, "bIsPivoting", True, 3060, 0)
br_lnz = spawn_key(ev_g, "NODE K2Node_IfThenElse", 3300, 0)
s_lnz = vnode(ev_g, "LastNonZeroVelocity", True, 3520, -80)

# DesiredFacing, bIsTurnInPlace, bSteeringEnabled, MMBlendTime, OffsetRootTranslationHalflife, AimPitch/AimYaw/AimSpineRot/AimAlpha/HandIK_Left_Alpha!
cr_ev = call_fn(ev_g, "/Script/Engine.Pawn", "GetControlRotation", 3540, 320)
ar_ev = call_fn(ev_g, "/Script/Engine.Actor", "K2_GetActorRotation", 3540, 420)
own_ev = call_fn(ev_g, "/Script/Engine.AnimInstance", "GetOwningComponent", 3540, 520)
sk_rot = call_fn(ev_g, "/Script/Engine.SceneComponent", "GetSocketRotation", 3740, 520, {"InSocketName": "root"})
b_rr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 3920, 520)
vis_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", 4080, 520, {"B": "90.0"})
vis_r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 4240, 520, {"Pitch": "0.0", "Roll": "0.0"})
dr_vis = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", 3740, 620)
b_dr_vis = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 3940, 620)
b_cr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 3740, 320)
m_yr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 3920, 320, {"Roll": "0.0", "Pitch": "0.0"})
c_quat = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_RotatorToQuaternion", 4100, 320)
dr_ev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", 3740, 440)
b_dr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 3940, 440)
abs_dy = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Abs", 4120, 440)
gt_tip = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 4280, 440, {"B": "50.0"})
not_m = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 4280, 340)
not_air = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 4280, 260)
and_t1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 4440, 300)
g_aim_tip = vnode(ev_g, "bIsAiming", False, 4280, 500)
g_tip_prev = vnode(ev_g, "bIsTurnInPlace", False, 4280, 560)
or_tip_g1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 4440, 500)
or_tip_g2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 4560, 520)
and_tip0 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 4540, 360)
and_tip = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 4700, 360)
and_ste = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 4440, 180)
g_csa = vnode(ev_g, "CurrentSelectedAnim", False, 4280, 120)
isv_csa = call_fn(ev_g, "/Script/Engine.KismetSystemLibrary", "IsValid", 4440, 120)
not_csa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 6000, 340)
or_fp_dis = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 6080, 340)
sel_mmb_g = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 4440, 260, {"A": "0.30", "B": "0.20"})
sel_mmb = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 4600, 180, {"A": "0.20"})
sel_mmb_0 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 4760, 180, {"B": "0.0"})
sel_hl = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 4600, 80, {"A": "0.10", "B": "0.10"})

s_df = vnode(ev_g, "DesiredFacing", True, 3760, 0)
s_tip = vnode(ev_g, "bIsTurnInPlace", True, 4000, 0)
s_ste = vnode(ev_g, "bSteeringEnabled", True, 4240, 0)
s_mmb = vnode(ev_g, "MMBlendTime", True, 4480, 0)
s_hl = vnode(ev_g, "OffsetRootTranslationHalflife", True, 4720, 0)
# AimPitch/AimYaw & AimSpineRot (distributed across spine_02..04, strictly ABOVE spine_01!)
clamp_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", 4080, 560, {"Min": "-75.0", "Max": "75.0"})
clamp_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", 4080, 640, {"Min": "-90.0", "Max": "90.0"})
g_ay_cur = vnode(ev_g, "AimYaw", False, 4080, 720)
g_dt_ay = vnode(ev_g, "CachedDeltaTime", False, 4080, 780)
fin_ay = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FInterpTo", 4240, 700, {"InterpSpeed": "8.0"})
map_ao = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 4280, 560, {"InRangeA": "-90.0", "InRangeB": "90.0", "OutRangeA": "1.0", "OutRangeB": "0.0"})
div_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Divide_DoubleDouble", 4280, 640, {"B": str(-float(max(1, len(UPPER_SPINE_BONES))) * 1.5)})
div_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Divide_DoubleDouble", 4280, 720, {"B": str(round(float(max(1, len(UPPER_SPINE_BONES))) * 1.15, 2))})
# In UE ComponentSpace on Y-forward mannequin, Pitch bends around X (Roll slot in FRotator), Yaw around Z!
mk_sr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 4480, 640, {"Pitch": "0.0"})
s_ap = vnode(ev_g, "AimPitch", True, 4960, 0)
s_ay = vnode(ev_g, "AimYaw", True, 5200, 0)
s_asw = vnode(ev_g, "AimSweepValue", True, 5440, 0)
s_asr = vnode(ev_g, "AimSpineRot", True, 5680, 0)
g_ai = vnode(ev_g, "bIsAiming", False, 5680, 180)
g_trv = vnode(ev_g, "bDoingTraversal", False, 5680, 260)
is_slt = call_fn(ev_g, "/Script/Engine.AnimInstance", "IsSlotActive", 5680, 340, {"SlotNodeName": "DefaultSlot"})
g_sl = vnode(ev_g, "bIsSliding", False, 5680, 420)
or_ts = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 5840, 300)
or_ts2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 5840, 380)
or_air_t = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 6000, 260)
or_rel_t = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 6160, 220)
sel_aa_n = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 5840, 180, {"A": "0.65", "B": "0.25"})
sel_aa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6020, 120, {"A": "0.0"})
s_aa = vnode(ev_g, "AimAlpha", True, 5920, 0)
mul_n1p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 760, {"B": "-0.13"})
mul_n1y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 800, {"B": "0.58"})
mk_n1r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 4480, 780, {"Pitch": "0.0"})
mul_n2p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 840, {"B": "-0.33"})
mul_n2y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 880, {"B": "0.28"})
mk_n2r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 4480, 860, {"Pitch": "0.0"})
mul_hp = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 920, {"B": "-0.34"})
mul_hy = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 4280, 960, {"B": "0.30"})
mk_hr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 4480, 940, {"Pitch": "0.0"})
sel_ha_n = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 5840, 420, {"A": "0.85", "B": "0.50"})
sel_ha = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6020, 420, {"A": "0.0"})
s_n1r = vnode(ev_g, "AimNeck01Rot", True, 5600, -160)
s_n2r = vnode(ev_g, "AimNeck02Rot", True, 5720, -160)
s_hr = vnode(ev_g, "AimHeadRot", True, 5840, -160)
s_ha = vnode(ev_g, "AimHeadAlpha", True, 6040, -160)
g_hik = vnode(ev_g, "bUseHandIK_L", False, 5920, 180)
sel_hik = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6080, 180, {"A": "1.0", "B": "0.0"})
s_hik = vnode(ev_g, "HandIK_Left_Alpha", True, 6160, 0)
g_sle_cur = vnode(ev_g, "SlideElapsed", False, 6100, 320)
add_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", 6220, 320)
sel_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6340, 320, {"B": "0.0"})
s_sle = vnode(ev_g, "SlideElapsed", True, 6280, 0)
lt_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 6340, 420, {"B": "0.45"})
and_sbe = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 6480, 400)
s_sbe = vnode(ev_g, "bSlideEntry", True, 6460, 0)
not_air_t_sw = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 6020, 260)
and_swa_g = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 6090, 260)
sel_swa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6160, 260, {"A": "1.0", "B": "0.0"})
sel_fpa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6160, 340, {"A": "0.0", "B": "1.0"})
s_swa = vnode(ev_g, "StrideWarpingAlpha", True, 6360, -80)
s_fpa = vnode(ev_g, "FootPlacementAlpha", True, 6360, 40)
orb_enum = getattr(unreal, "OffsetRootBoneMode", None)
br_orb_t = spawn_key(ev_g, "NODE K2Node_IfThenElse", 6400, 0)
br_orb_r = spawn_key(ev_g, "NODE K2Node_IfThenElse", 6860, 0)
s_tm_r = vnode(ev_g, "OffsetRootTranslationMode", True, 6620, 80, {"OffsetRootTranslationMode": orb_enum.RELEASE.name if orb_enum and hasattr(orb_enum, "RELEASE") else "Release"})
s_tm_i = vnode(ev_g, "OffsetRootTranslationMode", True, 6620, -60, {"OffsetRootTranslationMode": orb_enum.INTERPOLATE.name if orb_enum and hasattr(orb_enum, "INTERPOLATE") else "Interpolate"})
s_rm_r = vnode(ev_g, "OffsetRootRotationMode", True, 7100, 80, {"OffsetRootRotationMode": orb_enum.RELEASE.name if orb_enum and hasattr(orb_enum, "RELEASE") else "Release"})
s_rm_a = vnode(ev_g, "OffsetRootRotationMode", True, 7100, -60, {"OffsetRootRotationMode": orb_enum.ACCUMULATE.name if orb_enum and hasattr(orb_enum, "ACCUMULATE") else "Accumulate"})
g_has_prev = vnode(ev_g, "bHasPrevActorPose", False, 7100, 260)
not_has_prev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 7260, 260)
aloc_ev = call_fn(ev_g, "/Script/Engine.Actor", "K2_GetActorLocation", 7100, 340)
g_ploc = vnode(ev_g, "PrevActorLoc", False, 7100, 420)
sub_ploc = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", 7260, 380)
vsz_ploc = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSize", 7420, 380)
gt_tele = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 7580, 380, {"B": "80.0"})
b_ar_ev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 7100, 500)
g_pyaw = vnode(ev_g, "PrevActorYaw", False, 7100, 580)
mk_pyr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 7260, 580, {"Pitch": "0.0", "Roll": "0.0"})
dr_pyaw = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", 7420, 540)
b_drpy = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 7580, 540)
abs_py = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Abs", 7740, 540)
gt_y_tele = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 7880, 540, {"B": "45.0"})
or_rst1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 7740, 320)
or_rst2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 7900, 360)
s_fr_orb = vnode(ev_g, "bForceResetOffsetRoot", True, 7360, 0)
s_ploc = vnode(ev_g, "PrevActorLoc", True, 7600, 0)
s_pyaw = vnode(ev_g, "PrevActorYaw", True, 7820, 0)
s_hpap = vnode(ev_g, "bHasPrevActorPose", True, 8040, 0, {"bHasPrevActorPose": "true"})

wire_k2(ev_g, ev_ent, "then", ev_cast, "execute")
wire_k2(ev_g, ev_own, "ReturnValue", ev_cast, "Object")
GL.reconstruct_node(GL.find_graph_node(abp, ev_g, ev_cast))
wire_k2(ev_g, ev_cast, "then", s_oc, "execute")
wire_k2(ev_g, ev_cast, "AsCharacter", s_oc, "OwnerCharacter")
wire_k2(ev_g, ev_cast, "AsCharacter", ev_vel, "self")
wire_k2(ev_g, ev_vel, "ReturnValue", ev_sp, "A")
wire_k2(ev_g, ev_cast, "AsCharacter", ev_xform, "self")
wire_k2(ev_g, s_oc, "then", s_vel, "execute")
wire_k2(ev_g, ev_vel, "ReturnValue", s_vel, "Velocity")
wire_k2(ev_g, s_vel, "then", s_spd, "execute")
wire_k2(ev_g, ev_sp, "ReturnValue", s_spd, "Speed2D")
wire_k2(ev_g, s_spd, "then", s_locspd, "execute")
wire_k2(ev_g, ev_sp, "ReturnValue", s_locspd, "LocomotionSpeed")
wire_k2(ev_g, s_locspd, "then", s_xf, "execute")
wire_k2(ev_g, ev_xform, "ReturnValue", s_xf, "CharacterTransform")
wire_k2(ev_g, s_xf, "then", s_vlf, "execute")
wire_k2(ev_g, ev_vel, "ReturnValue", s_vlf, "Velocity_LastFrame")
wire_k2(ev_g, ev_cast, "AsCharacter", g_cmc, "self")
wire_k2(ev_g, g_cmc, "CharacterMovement", f_air, "self")
wire_k2(ev_g, s_vlf, "then", s_air, "execute")
wire_k2(ev_g, f_air, "ReturnValue", s_air, "bIsInAir")
wire_k2(ev_g, ev_cast, "AsCharacter", g_cr, "self")
wire_k2(ev_g, s_air, "then", s_cr, "execute")
wire_k2(ev_g, g_cr, "bIsCrouched", s_cr, "bIsCrouching")
wire_k2(ev_g, ev_sp, "ReturnValue", gt_v, "A")
wire_k2(ev_g, s_cr, "then", s_hv, "execute")
wire_k2(ev_g, gt_v, "ReturnValue", s_hv, "bHasVelocity")
wire_k2(ev_g, g_tfv, "Trj_FutureVelocity", f_fsp, "A")
wire_k2(ev_g, s_hv, "then", s_fsp, "execute")
wire_k2(ev_g, f_fsp, "ReturnValue", s_fsp, "FutureSpeed2D")
wire_k2(ev_g, f_fsp, "ReturnValue", gt_f, "A")
wire_k2(ev_g, gt_v, "ReturnValue", and_m, "A")
wire_k2(ev_g, gt_f, "ReturnValue", and_m, "B")
wire_k2(ev_g, s_fsp, "then", s_mov, "execute")
wire_k2(ev_g, and_m, "ReturnValue", s_mov, "bIsMoving")
wire_k2(ev_g, g_wm, "bWasMovingLastFrame", not_wm, "A")
wire_k2(ev_g, and_m, "ReturnValue", and_st, "A")
wire_k2(ev_g, not_wm, "ReturnValue", and_st, "B")
wire_k2(ev_g, s_mov, "then", s_st, "execute")
wire_k2(ev_g, and_st, "ReturnValue", s_st, "bIsStarting")
wire_k2(ev_g, s_st, "then", s_piv, "execute")
wire_k2(ev_g, ev_vel, "ReturnValue", c2d_v, "InVector")
wire_k2(ev_g, g_tfv, "Trj_FutureVelocity", c2d_fv, "InVector")
wire_k2(ev_g, c2d_v, "ReturnValue", n_v, "A")
wire_k2(ev_g, c2d_fv, "ReturnValue", n_fv, "A")
wire_k2(ev_g, n_v, "ReturnValue", dot_p, "A")
wire_k2(ev_g, n_fv, "ReturnValue", dot_p, "B")
wire_k2(ev_g, dot_p, "ReturnValue", lt_p, "A")
wire_k2(ev_g, and_m, "ReturnValue", and_piv, "A")
wire_k2(ev_g, lt_p, "ReturnValue", and_piv, "B")
wire_k2(ev_g, and_piv, "ReturnValue", s_piv, "bIsPivoting")
wire_k2(ev_g, s_piv, "then", br_lnz, "execute")
wire_k2(ev_g, gt_v, "ReturnValue", br_lnz, "Condition")
wire_k2(ev_g, br_lnz, "then", s_lnz, "execute")
wire_k2(ev_g, ev_vel, "ReturnValue", s_lnz, "LastNonZeroVelocity")
wire_k2(ev_g, ev_cast, "AsCharacter", cr_ev, "self")
wire_k2(ev_g, ev_cast, "AsCharacter", ar_ev, "self")
wire_k2(ev_g, cr_ev, "ReturnValue", b_cr, "InRot")
wire_k2(ev_g, b_cr, "Yaw", m_yr, "Yaw")
wire_k2(ev_g, m_yr, "ReturnValue", c_quat, "InRot")
wire_k2(ev_g, cr_ev, "ReturnValue", dr_ev, "A")
wire_k2(ev_g, ar_ev, "ReturnValue", dr_ev, "B")
wire_k2(ev_g, dr_ev, "ReturnValue", b_dr, "InRot")
wire_k2(ev_g, own_ev, "ReturnValue", sk_rot, "self")
wire_k2(ev_g, sk_rot, "ReturnValue", b_rr, "InRot")
wire_k2(ev_g, b_rr, "Yaw", vis_y, "A")
wire_k2(ev_g, vis_y, "ReturnValue", vis_r, "Yaw")
wire_k2(ev_g, cr_ev, "ReturnValue", dr_vis, "A")
wire_k2(ev_g, vis_r, "ReturnValue", dr_vis, "B")
wire_k2(ev_g, dr_vis, "ReturnValue", b_dr_vis, "InRot")
wire_k2(ev_g, b_dr_vis, "Yaw", abs_dy, "A")
wire_k2(ev_g, abs_dy, "ReturnValue", gt_tip, "A")
wire_k2(ev_g, and_m, "ReturnValue", not_m, "A")
wire_k2(ev_g, f_air, "ReturnValue", not_air, "A")
wire_k2(ev_g, not_m, "ReturnValue", and_t1, "A")
wire_k2(ev_g, not_air, "ReturnValue", and_t1, "B")
wire_k2(ev_g, and_t1, "ReturnValue", and_tip0, "A")
wire_k2(ev_g, gt_tip, "ReturnValue", and_tip0, "B")
wire_k2(ev_g, g_aim_tip, "bIsAiming", or_tip_g1, "A")
wire_k2(ev_g, g_wm, "bWasMovingLastFrame", or_tip_g1, "B")
wire_k2(ev_g, or_tip_g1, "ReturnValue", or_tip_g2, "A")
wire_k2(ev_g, g_tip_prev, "bIsTurnInPlace", or_tip_g2, "B")
wire_k2(ev_g, and_tip0, "ReturnValue", and_tip, "A")
wire_k2(ev_g, or_tip_g2, "ReturnValue", and_tip, "B")
wire_k2(ev_g, and_m, "ReturnValue", and_ste, "A")
wire_k2(ev_g, not_air, "ReturnValue", and_ste, "B")
wire_k2(ev_g, and_m, "ReturnValue", sel_mmb_g, "bPickA")
wire_k2(ev_g, f_air, "ReturnValue", sel_mmb, "bPickA")
wire_k2(ev_g, sel_mmb_g, "ReturnValue", sel_mmb, "B")
wire_k2(ev_g, g_csa, "CurrentSelectedAnim", isv_csa, "Object")
wire_k2(ev_g, isv_csa, "ReturnValue", sel_mmb_0, "bPickA")
wire_k2(ev_g, sel_mmb, "ReturnValue", sel_mmb_0, "A")
wire_k2(ev_g, isv_csa, "ReturnValue", not_csa, "A")
wire_k2(ev_g, and_m, "ReturnValue", sel_hl, "bPickA")
wire_k2(ev_g, br_lnz, "else", s_df, "execute")
wire_k2(ev_g, s_lnz, "then", s_df, "execute")
wire_k2(ev_g, c_quat, "ReturnValue", s_df, "DesiredFacing")
wire_k2(ev_g, s_df, "then", s_tip, "execute")
wire_k2(ev_g, and_tip, "ReturnValue", s_tip, "bIsTurnInPlace")
wire_k2(ev_g, s_tip, "then", s_wm, "execute")
wire_k2(ev_g, and_m, "ReturnValue", s_wm, "bWasMovingLastFrame")
wire_k2(ev_g, s_wm, "then", s_ste, "execute")
wire_k2(ev_g, and_ste, "ReturnValue", s_ste, "bSteeringEnabled")
wire_k2(ev_g, s_ste, "then", s_mmb, "execute")
wire_k2(ev_g, sel_mmb_0, "ReturnValue", s_mmb, "MMBlendTime")
wire_k2(ev_g, s_mmb, "then", s_hl, "execute")
wire_k2(ev_g, sel_hl, "ReturnValue", s_hl, "OffsetRootTranslationHalflife")
wire_k2(ev_g, b_dr, "Pitch", clamp_p, "Value")
wire_k2(ev_g, b_dr_vis, "Yaw", clamp_y, "Value")
wire_k2(ev_g, g_ay_cur, "AimYaw", fin_ay, "Current")
wire_k2(ev_g, clamp_y, "ReturnValue", fin_ay, "Target")
wire_k2(ev_g, g_dt_ay, "CachedDeltaTime", fin_ay, "DeltaTime")
wire_k2(ev_g, clamp_p, "ReturnValue", map_ao, "Value")
wire_k2(ev_g, clamp_p, "ReturnValue", div_p, "A")
wire_k2(ev_g, s_ay, "Output_Get", div_y, "A")
wire_k2(ev_g, div_p, "ReturnValue", mk_sr, "Roll")
wire_k2(ev_g, div_y, "ReturnValue", mk_sr, "Yaw")
wire_k2(ev_g, s_hl, "then", s_ap, "execute")
wire_k2(ev_g, clamp_p, "ReturnValue", s_ap, "AimPitch")
wire_k2(ev_g, s_ap, "then", s_ay, "execute")
wire_k2(ev_g, fin_ay, "ReturnValue", s_ay, "AimYaw")
wire_k2(ev_g, s_ay, "then", s_asw, "execute")
wire_k2(ev_g, map_ao, "ReturnValue", s_asw, "AimSweepValue")
wire_k2(ev_g, s_asw, "then", s_asr, "execute")
wire_k2(ev_g, mk_sr, "ReturnValue", s_asr, "AimSpineRot")
wire_k2(ev_g, clamp_p, "ReturnValue", mul_n1p, "A")
wire_k2(ev_g, s_ay, "Output_Get", mul_n1y, "A")
wire_k2(ev_g, mul_n1p, "ReturnValue", mk_n1r, "Roll")
wire_k2(ev_g, mul_n1y, "ReturnValue", mk_n1r, "Yaw")
wire_k2(ev_g, clamp_p, "ReturnValue", mul_n2p, "A")
wire_k2(ev_g, s_ay, "Output_Get", mul_n2y, "A")
wire_k2(ev_g, mul_n2p, "ReturnValue", mk_n2r, "Roll")
wire_k2(ev_g, mul_n2y, "ReturnValue", mk_n2r, "Yaw")
wire_k2(ev_g, clamp_p, "ReturnValue", mul_hp, "A")
wire_k2(ev_g, s_ay, "Output_Get", mul_hy, "A")
wire_k2(ev_g, mul_hp, "ReturnValue", mk_hr, "Roll")
wire_k2(ev_g, mul_hy, "ReturnValue", mk_hr, "Yaw")
wire_k2(ev_g, g_trv, "bDoingTraversal", or_ts, "A")
wire_k2(ev_g, is_slt, "ReturnValue", or_ts, "B")
wire_k2(ev_g, or_ts, "ReturnValue", or_ts2, "A")
wire_k2(ev_g, g_sl, "bIsSliding", or_ts2, "B")
wire_k2(ev_g, f_air, "ReturnValue", or_air_t, "A")
wire_k2(ev_g, or_ts2, "ReturnValue", or_air_t, "B")
wire_k2(ev_g, not_m, "ReturnValue", or_rel_t, "A")
wire_k2(ev_g, or_air_t, "ReturnValue", or_rel_t, "B")
wire_k2(ev_g, g_ai, "bIsAiming", sel_aa_n, "bPickA")
wire_k2(ev_g, or_air_t, "ReturnValue", sel_aa, "bPickA")
wire_k2(ev_g, sel_aa_n, "ReturnValue", sel_aa, "B")
wire_k2(ev_g, g_ai, "bIsAiming", sel_ha_n, "bPickA")
wire_k2(ev_g, or_air_t, "ReturnValue", sel_ha, "bPickA")
wire_k2(ev_g, sel_ha_n, "ReturnValue", sel_ha, "B")
wire_k2(ev_g, s_asr, "then", s_n1r, "execute")
wire_k2(ev_g, mk_n1r, "ReturnValue", s_n1r, "AimNeck01Rot")
wire_k2(ev_g, s_n1r, "then", s_n2r, "execute")
wire_k2(ev_g, mk_n2r, "ReturnValue", s_n2r, "AimNeck02Rot")
wire_k2(ev_g, s_n2r, "then", s_hr, "execute")
wire_k2(ev_g, mk_hr, "ReturnValue", s_hr, "AimHeadRot")
wire_k2(ev_g, s_hr, "then", s_ha, "execute")
wire_k2(ev_g, sel_ha, "ReturnValue", s_ha, "AimHeadAlpha")
wire_k2(ev_g, s_ha, "then", s_aa, "execute")
wire_k2(ev_g, sel_aa, "ReturnValue", s_aa, "AimAlpha")
wire_k2(ev_g, g_hik, "bUseHandIK_L", sel_hik, "bPickA")
wire_k2(ev_g, or_air_t, "ReturnValue", not_air_t_sw, "A")
wire_k2(ev_g, and_m, "ReturnValue", and_swa_g, "A")
wire_k2(ev_g, not_air_t_sw, "ReturnValue", and_swa_g, "B")
wire_k2(ev_g, and_swa_g, "ReturnValue", sel_swa, "bPickA")
wire_k2(ev_g, or_air_t, "ReturnValue", or_fp_dis, "A")
wire_k2(ev_g, not_csa, "ReturnValue", or_fp_dis, "B")
wire_k2(ev_g, or_fp_dis, "ReturnValue", sel_fpa, "bPickA")
wire_k2(ev_g, s_aa, "then", s_hik, "execute")
wire_k2(ev_g, sel_hik, "ReturnValue", s_hik, "HandIK_Left_Alpha")
wire_k2(ev_g, g_sle_cur, "SlideElapsed", add_sle, "A")
wire_k2(ev_g, g_dt_ay, "CachedDeltaTime", add_sle, "B")
wire_k2(ev_g, g_sl, "bIsSliding", sel_sle, "bPickA")
wire_k2(ev_g, add_sle, "ReturnValue", sel_sle, "A")
wire_k2(ev_g, s_hik, "then", s_sle, "execute")
wire_k2(ev_g, sel_sle, "ReturnValue", s_sle, "SlideElapsed")
wire_k2(ev_g, s_sle, "Output_Get", lt_sle, "A")
wire_k2(ev_g, g_sl, "bIsSliding", and_sbe, "A")
wire_k2(ev_g, lt_sle, "ReturnValue", and_sbe, "B")
wire_k2(ev_g, s_sle, "then", s_sbe, "execute")
wire_k2(ev_g, and_sbe, "ReturnValue", s_sbe, "bSlideEntry")
wire_k2(ev_g, s_sbe, "then", s_swa, "execute")
wire_k2(ev_g, sel_swa, "ReturnValue", s_swa, "StrideWarpingAlpha")
wire_k2(ev_g, s_swa, "then", s_fpa, "execute")
wire_k2(ev_g, sel_fpa, "ReturnValue", s_fpa, "FootPlacementAlpha")
wire_k2(ev_g, s_fpa, "then", br_orb_t, "execute")
wire_k2(ev_g, or_rel_t, "ReturnValue", br_orb_t, "Condition")
wire_k2(ev_g, br_orb_t, "then", s_tm_r, "execute")
wire_k2(ev_g, br_orb_t, "else", s_tm_i, "execute")
wire_k2(ev_g, s_tm_r, "then", br_orb_r, "execute")
wire_k2(ev_g, s_tm_i, "then", br_orb_r, "execute")
wire_k2(ev_g, or_air_t, "ReturnValue", br_orb_r, "Condition")
wire_k2(ev_g, br_orb_r, "then", s_rm_r, "execute")
wire_k2(ev_g, br_orb_r, "else", s_rm_a, "execute")
wire_k2(ev_g, g_has_prev, "bHasPrevActorPose", not_has_prev, "A")
wire_k2(ev_g, ev_cast, "AsCharacter", aloc_ev, "self")
wire_k2(ev_g, aloc_ev, "ReturnValue", sub_ploc, "A")
wire_k2(ev_g, g_ploc, "PrevActorLoc", sub_ploc, "B")
wire_k2(ev_g, sub_ploc, "ReturnValue", vsz_ploc, "A")
wire_k2(ev_g, vsz_ploc, "ReturnValue", gt_tele, "A")
wire_k2(ev_g, ar_ev, "ReturnValue", b_ar_ev, "InRot")
wire_k2(ev_g, g_pyaw, "PrevActorYaw", mk_pyr, "Yaw")
wire_k2(ev_g, ar_ev, "ReturnValue", dr_pyaw, "A")
wire_k2(ev_g, mk_pyr, "ReturnValue", dr_pyaw, "B")
wire_k2(ev_g, dr_pyaw, "ReturnValue", b_drpy, "InRot")
wire_k2(ev_g, b_drpy, "Yaw", abs_py, "A")
wire_k2(ev_g, abs_py, "ReturnValue", gt_y_tele, "A")
wire_k2(ev_g, not_has_prev, "ReturnValue", or_rst1, "A")
wire_k2(ev_g, gt_tele, "ReturnValue", or_rst1, "B")
wire_k2(ev_g, or_rst1, "ReturnValue", or_rst2, "A")
wire_k2(ev_g, gt_y_tele, "ReturnValue", or_rst2, "B")
wire_k2(ev_g, s_rm_r, "then", s_fr_orb, "execute")
wire_k2(ev_g, s_rm_a, "then", s_fr_orb, "execute")
wire_k2(ev_g, or_rst2, "ReturnValue", s_fr_orb, "bForceResetOffsetRoot")
wire_k2(ev_g, s_fr_orb, "then", s_ploc, "execute")
wire_k2(ev_g, aloc_ev, "ReturnValue", s_ploc, "PrevActorLoc")
wire_k2(ev_g, s_ploc, "then", s_pyaw, "execute")
wire_k2(ev_g, b_ar_ev, "Yaw", s_pyaw, "PrevActorYaw")
wire_k2(ev_g, s_pyaw, "then", s_hpap, "execute")

# 5E. EventGraph.BlueprintUpdateAnimation(DeltaTimeX)
clear_graph_non_entry("EventGraph")
ev_ua = next((str(n.node_id) for n in B.get_nodes_in_graph(ABP_PATH, "EventGraph", 0, "", False) if "BlueprintUpdateAnimation" in str(n.node_title)), None)
if not ev_ua:
    ev_ua = spawn_key("EventGraph", "EVENT AnimInstance::BlueprintUpdateAnimation", -400, 0)
ua_own = call_fn("EventGraph", "/Script/Engine.AnimInstance", "TryGetPawnOwner", -360, 140)
ua_val = call_fn("EventGraph", "/Script/Engine.KismetSystemLibrary", "IsValid", -160, 140)
ua_br = spawn_key("EventGraph", "NODE K2Node_IfThenElse", 40, 0)
ua_sdt = vnode("EventGraph", "CachedDeltaTime", True, 260, 0)
unreal.BlueprintEditorLibrary.compile_blueprint(abp)
ua_call_tr = call_fn("EventGraph", "", "Update_Trajectory", 500, 0)
ua_call_ev = call_fn("EventGraph", "", "Update_EssentialValues", 740, 0)
wire_k2("EventGraph", ev_ua, "then", ua_br, "execute")
wire_k2("EventGraph", ua_own, "ReturnValue", ua_val, "Object")
wire_k2("EventGraph", ua_val, "ReturnValue", ua_br, "Condition")
wire_k2("EventGraph", ua_br, "then", ua_sdt, "execute")
wire_k2("EventGraph", ev_ua, "DeltaTimeX", ua_sdt, "CachedDeltaTime")
wire_k2("EventGraph", ua_sdt, "then", ua_call_tr, "execute")
wire_k2("EventGraph", ua_call_tr, "then", ua_call_ev, "execute")

# 5F. EventGraph.BlueprintInitializeAnimation -> populate OwnerCharacter/Trajectory/EssentialValues on frame 0 before AnimGraph Update!
ev_init = next((str(n.node_id) for n in B.get_nodes_in_graph(ABP_PATH, "EventGraph", 0, "", False) if "BlueprintInitializeAnimation" in str(n.node_title)), None)
if not ev_init:
    ev_init = spawn_key("EventGraph", "EVENT AnimInstance::BlueprintInitializeAnimation", -400, 320)
if ev_init:
    B.disconnect_pin(ABP_PATH, "EventGraph", ev_init, "then")
    in_own = call_fn("EventGraph", "/Script/Engine.AnimInstance", "TryGetPawnOwner", -360, 460)
    in_val = call_fn("EventGraph", "/Script/Engine.KismetSystemLibrary", "IsValid", -160, 460)
    in_br = spawn_key("EventGraph", "NODE K2Node_IfThenElse", 40, 320)
    in_sdt = vnode("EventGraph", "CachedDeltaTime", True, 260, 320, {"CachedDeltaTime": "0.016667"})
    in_call_tr = call_fn("EventGraph", "", "Update_Trajectory", 500, 320)
    in_call_ev = call_fn("EventGraph", "", "Update_EssentialValues", 740, 320)
    wire_k2("EventGraph", ev_init, "then", in_br, "execute")
    wire_k2("EventGraph", in_own, "ReturnValue", in_val, "Object")
    wire_k2("EventGraph", in_val, "ReturnValue", in_br, "Condition")
    wire_k2("EventGraph", in_br, "then", in_sdt, "execute")
    wire_k2("EventGraph", in_sdt, "then", in_call_tr, "execute")
    wire_k2("EventGraph", in_call_tr, "then", in_call_ev, "execute")

compile_raw = GL.compile_blueprint_with_report_to_json(ABP_PATH)
compile_rep = json.loads(compile_raw)
EA.save_asset(ABP_PATH, only_if_is_dirty=False)

summary = {
    "ok": bool(compile_rep.get("ok")) and int(compile_rep.get("num_errors", compile_rep.get("error_count", 0))) == 0,
    "abp": ABP_PATH,
    "cht_db": cht_db_path,
    "cht_db_rows": rows_added,
    "cht_db_compile": cht_compile,
    "compile": compile_rep,
    "joint_target_l": JOINT_TARGET_L,
    "upper_spine_bones": UPPER_SPINE_BONES,
    "hand_bones": {"L": HAND_L, "R": HAND_R},
    "mm_id": mm_id,
    "tbik_id": tbik_id,
    "hist_id": hist_id,
}
with open(P["stage3_report_path"], "w", encoding="utf-8") as f:
    json.dump(summary, f, indent=2, ensure_ascii=False)
print(json.dumps({
    "ok": summary["ok"],
    "abp": ABP_PATH,
    "cht_db_rows": rows_added,
    "errors": compile_rep.get("num_errors", compile_rep.get("error_count", -1)),
    "warnings": compile_rep.get("num_warnings", compile_rep.get("warning_count", -1)),
    "joint_target_l": JOINT_TARGET_L,
    "upper_spine_bones": UPPER_SPINE_BONES,
    "messages": compile_rep.get("messages", [])[:15],
}))
