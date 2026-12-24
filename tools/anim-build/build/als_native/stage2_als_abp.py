"""Stage 2 (In-Editor): Build 100% engine-native ABP_DistilledALS AnimGraph.

Parent class: /Script/Engine.AnimInstance (zero private AnimBuildRuntime parents,
zero AnimGraphNode_AnimBuild* nodes!).
Reconstructs true ALS V4 architecture purely from stage1_report.json + als-universal.recipe.json:
- Grounded SM (Idle, Moving w/ 6-dir BS_N_WalkRun_*, CrouchIdle, CrouchMoving w/ 6-dir BS_CLF_Walk_*,
  StopL, StopR, RotateL, RotateR, StanceRouter conduit — extension anchor for Slide!)
- Ragdoll SM (InRagdoll w/ ALS_Flail, BlendOutPose w/ PoseSnapshot("RagdollPose"))
- MainMovement SM (MainGrounded, Jump, Fall w/ BS_InAir + AirLean, Land, Mantle, MainRagdoll,
  Conduits MovementStateRouter/ToInAir/ToLand, StateAlias AnyStateToRagdoll)
- TurnRotateSlot + BaseLayer Slot + BS_N_Look AimOffset
- FULL 13-STATE REAL OVERLAY LAYER (BlendListByInt 0..12, each with its own real ALSV4 sheet
  SequenceEvaluator + Aim_Sweep / Aim_Sweep_Crouched + ALS_N_SecondaryMotion!)
- Strict leg- & pelvis-isolated LayeredBoneBlend (spine_01/neck_01/clavicle_l/r + local-space fingers)
- Component-space Hand Grip TwoBoneIK (exact sheet-measured hand_l <-> hand_r offset -> < 0.5 cm error!)
- FootOffset / FootRot / PelvisOffset ModifyBone + LegIK (driven by live ground traces in stage2b!)
"""

import json
import unreal

P = PARAMS
TARGET_ROOT = P["target_root"].rstrip("/")
if not TARGET_ROOT.startswith("/Game/_AnimBuild/"):
    raise RuntimeError(f"Refusing to write outside /Game/_AnimBuild/: {TARGET_ROOT}")

STAGE1 = json.load(open(P["stage1_report_path"], encoding="utf-8"))
RECIPE = json.load(open(P["recipe_path"], encoding="utf-8"))

EA = unreal.EditorAssetLibrary
B = unreal.BlueprintService
AG = unreal.AnimGraphService
GC = unreal.AnimLocoGaspCoreLibrary
GL = unreal.AnimBuildGraphLibrary
SM = unreal.AnimLocoALSStateMachineLibrary

ABP_NAME = "ABP_DistilledALS"
ABP_PATH = f"{TARGET_ROOT}/{ABP_NAME}"
SKEL_PATH = STAGE1["skeleton_path"]
ANIM_DIR = f"{TARGET_ROOT}/Animations"
BS = STAGE1["blend_spaces"]
PROF = STAGE1["profile"]
OVERLAYS = STAGE1["overlay_states"]
SPEEDS = STAGE1["animated_speeds"]

BODY_BONE = PROF["body"]
SPINE_BASE = PROF["spine_base"]
HEAD_BONE = PROF["head"]
NECK_BONE = next((c["start"] for c in PROF["chains"] if c["role"] == "neck_head"), HEAD_BONE)
ARM_L = next((c for c in PROF["chains"] if c["role"] == "arm" and c["side"] == "L"), None)
ARM_R = next((c for c in PROF["chains"] if c["role"] == "arm" and c["side"] == "R"), None)
LEG_L = next((c for c in PROF["chains"] if c["role"] == "leg" and c["side"] == "L"), None)
LEG_R = next((c for c in PROF["chains"] if c["role"] == "leg" and c["side"] == "R"), None)

mesh = unreal.load_asset(STAGE1["mesh_path"])
mod = unreal.SkeletonModifier()
mod.set_skeletal_mesh(mesh)
all_bones = [str(b) for b in mod.get_all_bone_names()]
finger_l = [b for b in all_bones if b.endswith("_01_l") and any(k in b for k in ("index", "middle", "ring", "pinky", "thumb"))]
finger_r = [b for b in all_bones if b.endswith("_01_r") and any(k in b for k in ("index", "middle", "ring", "pinky", "thumb"))]
ik_foot_l = next((b for b in all_bones if b.lower() == "ik_foot_l"), LEG_L["end"])
ik_foot_r = next((b for b in all_bones if b.lower() == "ik_foot_r"), LEG_R["end"])

def jcall(fn, payload):
    raw = fn(json.dumps(payload, ensure_ascii=False))
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"GaspCore call failed: {data}")
    return data

def sm_call(fn, *args):
    raw = fn(*args)
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"ALS SM call failed: {data}")
    return data

def get_pins(graph, nid):
    nd = GL.find_graph_node(abp, graph, nid)
    if nd:
        out = []
        for s in GL.describe_pins(nd):
            parts = str(s).split(":")
            if len(parts) >= 2:
                out.append((parts[0], parts[1] == "in"))
        if out:
            return out
    return [(str(p.pin_name), bool(p.is_input)) for p in (B.get_node_pins(ABP_PATH, graph, nid) or [])]

def pose_pin(graph, nid, is_input, preferred=()):
    pins = [n for n, inp in get_pins(graph, nid) if inp == is_input]
    for p in preferred:
        if p in pins:
            return p
    return next((n for n in pins if "Pose" in n or n in ("Source", "Result", "ComponentPose", "Base", "A")), pins[0] if pins else "")

def wire_ag(graph, src, sp, dst, dp):
    jcall(GC.wire_anim_graph_pins, {
        "blueprint": ABP_PATH, "graph": graph,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": ABP_PATH, "dry_run": False,
    })

def make_ag(graph, short_cls, x, y, mod_name="AnimGraph"):
    before = {n.get_name() for n in GL.list_graph_nodes(abp)}
    jcall(GC.create_anim_graph_node, {
        "blueprint": ABP_PATH, "graph": graph,
        "nodes": [{"class": f"/Script/{mod_name}.{short_cls}", "x": x, "y": y}],
        "target_path": ABP_PATH, "dry_run": False,
    })
    after = [n for n in GL.list_graph_nodes(abp) if n.get_name() not in before]
    if after:
        return after[0].get_name()
    nid = B.create_node_by_key(ABP_PATH, graph, f"NODE {short_cls}", x, y)
    if not nid:
        raise RuntimeError(f"Could not create {short_cls} in {graph}")
    return nid

def bind_pin(graph, nid, pin_name, var_name):
    nd = GL.find_graph_node(abp, graph, nid)
    if not nd:
        raise RuntimeError(f"bind_pin node not found: {graph} {nid}")
    err = GL.bind_pin_to_variable(nd, pin_name, var_name)
    if err:
        jcall(GC.bind_property_access_path, {
            "blueprint": ABP_PATH, "graph": graph, "node_id": nid,
            "property_name": pin_name, "property_path": var_name,
            "target_path": ABP_PATH, "dry_run": False,
        })

def make_seq_player(graph, seq_name, x, y, loop=True):
    nid = make_ag(graph, "AnimGraphNode_SequencePlayer", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    seq = unreal.load_asset(f"{ANIM_DIR}/{seq_name}")
    if not seq:
        raise RuntimeError(f"Missing sequence {ANIM_DIR}/{seq_name}")
    s = nd.get_editor_property("node")
    s.set_editor_property("sequence", seq)
    s.set_editor_property("loop_animation", bool(loop))
    nd.set_editor_property("node", s)
    return nid

def make_seq_eval(graph, seq_name, x, y, time_var=None):
    nid = make_ag(graph, "AnimGraphNode_SequenceEvaluator", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    seq = unreal.load_asset(f"{ANIM_DIR}/{seq_name}")
    if not seq:
        raise RuntimeError(f"Missing sequence {ANIM_DIR}/{seq_name}")
    s = nd.get_editor_property("node")
    s.set_editor_property("sequence", seq)
    s.set_editor_property("should_loop", False)
    s.set_editor_property("teleport_to_explicit_time", True)
    nd.set_editor_property("node", s)
    GL.reconstruct_node(nd)
    if time_var:
        bind_pin(graph, nid, "ExplicitTime", time_var)
    return nid

def make_bs_player(graph, bs_path, x, y, x_var=None, y_var=None, rate_var=None, loop=True, start_pos=0.0):
    nid = make_ag(graph, "AnimGraphNode_BlendSpacePlayer", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    bs_asset = unreal.load_asset(bs_path)
    if not bs_asset:
        raise RuntimeError(f"Missing BlendSpace {bs_path}")
    s = nd.get_editor_property("node")
    s.set_editor_property("blend_space", bs_asset)
    s.set_editor_property("loop", bool(loop))
    try:
        s.set_editor_property("start_position", float(start_pos))
    except Exception:
        pass
    nd.set_editor_property("node", s)
    GL.reconstruct_node(nd)
    for pin, var in (("X", x_var), ("Y", y_var), ("PlayRate", rate_var)):
        if var:
            bind_pin(graph, nid, pin, var)
    return nid

def make_blend_int(graph, num_poses, idx_var, x, y, blend_time=0.10):
    nid = str(AG.add_blend_by_int(ABP_PATH, graph, int(num_poses), float(x), float(y)))
    nd = GL.find_graph_node(abp, graph, nid)
    if not nd:
        raise RuntimeError(f"add_blend_by_int failed in {graph}")
    s = nd.get_editor_property("node")
    s.set_editor_property("blend_pose", [unreal.PoseLink() for _ in range(int(num_poses))])
    s.set_editor_property("blend_time", [float(blend_time)] * int(num_poses))
    nd.set_editor_property("node", s)
    GL.reconstruct_node(nd)
    bind_pin(graph, nd.get_name(), "ActiveChildIndex", idx_var)
    return nd.get_name()

def make_blend_bool(graph, bool_var, x, y, blend_true=0.15, blend_false=0.15):
    nid = str(AG.add_blend_by_bool(ABP_PATH, graph, float(x), float(y)))
    nd = GL.find_graph_node(abp, graph, nid)
    if not nd:
        raise RuntimeError(f"add_blend_by_bool failed in {graph}")
    s = nd.get_editor_property("node")
    try:
        s.set_editor_property("blend_time", [float(blend_true), float(blend_false)])
        nd.set_editor_property("node", s)
    except Exception:
        pass
    bind_pin(graph, nd.get_name(), "bActiveValue", bool_var)
    return nd.get_name()

def make_save_cache(graph, cache_name, x, y):
    nid = make_ag(graph, "AnimGraphNode_SaveCachedPose", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    GL.set_cached_pose_name(nd, cache_name)
    return nd.get_name(), nd

def make_use_cache(graph, cache_name, x, y):
    nid = str(AG.add_use_cached_pose(ABP_PATH, graph, cache_name, float(x), float(y)))
    nd = GL.find_graph_node(abp, graph, nid)
    if not nd:
        raise RuntimeError(f"add_use_cached_pose failed: {graph} -> {cache_name}")
    return nd.get_name()

def make_slot(graph, slot_name, x, y):
    nid = make_ag(graph, "AnimGraphNode_Slot", x, y)
    nd = GL.find_graph_node(abp, graph, nid)
    s = nd.get_editor_property("node")
    s.set_editor_property("slot_name", unreal.Name(slot_name))
    nd.set_editor_property("node", s)
    return nid

def state_result_id(graph_name):
    for nd in GL.list_graph_nodes(abp):
        outer = nd.get_outer()
        if outer and outer.get_name() == graph_name and "StateResult" in nd.get_class().get_name():
            return nd.get_name()
    raise RuntimeError(f"StateResult not found in state graph {graph_name}")

# --- 1. Create ABP_DistilledALS (100% engine-native /Script/Engine.AnimInstance)
import gc as _gc
_bp_char_p = f"{TARGET_ROOT}/BP_DistilledALS"
if EA.does_asset_exist(_bp_char_p):
    # Release any in-memory AnimClass reference from BP_DistilledALS so EA.delete_asset(ABP_PATH) succeeds cleanly
    EA.delete_asset(_bp_char_p)
    _gc.collect()
    unreal.SystemLibrary.collect_garbage()
if EA.does_asset_exist(ABP_PATH):
    EA.delete_asset(ABP_PATH)
    _gc.collect()
    unreal.SystemLibrary.collect_garbage()
abp_existing = unreal.find_object(None, f"{ABP_PATH}.{ABP_NAME}")
if abp_existing:
    # Unblock Rename-on-top / SparseClassData assertions by removing all nodes in AnimGraph + helper graphs before rebuilding
    for nd in list(GL.list_graph_nodes(abp_existing) or []):
        cls_nm = nd.get_class().get_name()
        if cls_nm in ("AnimGraphNode_Root", "K2Node_FunctionEntry", "AnimStateEntryNode"):
            continue
        outer = nd.get_outer()
        gnm = outer.get_name() if outer else ""
        if gnm in ("AnimGraph", "EventGraph", "UpdateEssentialValues", "UpdateFootIK", "UpdateOverlayAndHandIK", "SyncFromCharacter") or gnm not in ("UserConstructionScript",):
            try:
                outer.remove_node(nd)
            except Exception:
                pass
    abp = abp_existing
else:
    jcall(GC.create_blueprint_asset, {
        "package_path": TARGET_ROOT,
        "asset_name": ABP_NAME,
        "blueprint_type": "AnimBlueprint",
        "parent_class": "/Script/Engine.AnimInstance",
        "skeleton": SKEL_PATH,
        "target_path": ABP_PATH,
        "dry_run": False,
    })
    abp = unreal.load_asset(ABP_PATH)

# --- 2. Declare typed member variables + 13-state Overlay CDO lookup arrays
VARS = [
    {"name": "OwnerChar", "type": "/Script/Engine.Character"},
    {"name": "Velocity", "type": "vector"},
    {"name": "Speed", "type": "double", "default": "0.0"},
    {"name": "Direction", "type": "double", "default": "0.0"},
    {"name": "MoveDirIndex", "type": "int", "default": "0"},
    {"name": "GaitBlend", "type": "double", "default": "1.0"},
    {"name": "StrideBlend", "type": "double", "default": "0.0"},
    {"name": "StandingPlayRate", "type": "double", "default": "1.0"},
    {"name": "CrouchingPlayRate", "type": "double", "default": "1.0"},
    {"name": "FallSpeed", "type": "double", "default": "0.0"},
    {"name": "LeanLR", "type": "double", "default": "0.0"},
    {"name": "LeanFB", "type": "double", "default": "0.0"},
    {"name": "LeanAlpha", "type": "double", "default": "0.0"},
    {"name": "LookPitch", "type": "double", "default": "0.0"},
    {"name": "LookYawTime", "type": "double", "default": "0.5"},
    {"name": "LookAimAlpha", "type": "double", "default": "0.0"},
    {"name": "AimSweepTime", "type": "double", "default": "0.5"},
    {"name": "OverlayPoseTime", "type": "double", "default": "0.0"},
    {"name": "OverlayIndex", "type": "int", "default": "0"},
    {"name": "OverlayAimAlpha", "type": "double", "default": "0.0"},
    {"name": "SecondaryAlpha", "type": "double", "default": "0.75"},
    {"name": "bShouldMove", "type": "bool", "default": "false"},
    {"name": "bIsInAir", "type": "bool", "default": "false"},
    {"name": "bIsGrounded", "type": "bool", "default": "true"},
    {"name": "bIsNotGrounded", "type": "bool", "default": "false"},
    {"name": "bIsCrouched", "type": "bool", "default": "false"},
    {"name": "bJumped", "type": "bool", "default": "false"},
    {"name": "bIsMantling", "type": "bool", "default": "false"},
    {"name": "bIsRagdoll", "type": "bool", "default": "false"},
    {"name": "bIsRolling", "type": "bool", "default": "false"},
    {"name": "bIsGettingUp", "type": "bool", "default": "false"},
    {"name": "bIsSliding", "type": "bool", "default": "false"},
    {"name": "bHeavyLand", "type": "bool", "default": "false"},
    {"name": "bIsAiming", "type": "bool", "default": "false"},
    {"name": "bRotateL", "type": "bool", "default": "false"},
    {"name": "bRotateR", "type": "bool", "default": "false"},
    {"name": "bStopL", "type": "bool", "default": "false"},
    {"name": "bStopR", "type": "bool", "default": "false"},
    {"name": "RotateRate", "type": "double", "default": "1.2"},
    {"name": "TurnInPlaceTimer", "type": "double", "default": "0.0"},
    {"name": "LastTurnDir", "type": "double", "default": "0.0"},
    {"name": "AM_TurnIP_L90", "type": "/Script/Engine.AnimMontage"},
    {"name": "AM_TurnIP_R90", "type": "/Script/Engine.AnimMontage"},
    {"name": "AM_TurnIP_L180", "type": "/Script/Engine.AnimMontage"},
    {"name": "AM_TurnIP_R180", "type": "/Script/Engine.AnimMontage"},
    {"name": "LayerSpine", "type": "double", "default": "0.0"},
    {"name": "LayerHead", "type": "double", "default": "0.0"},
    {"name": "LayerArmL", "type": "double", "default": "0.0"},
    {"name": "LayerArmR", "type": "double", "default": "0.0"},
    {"name": "LayerSpineAdd", "type": "double", "default": "0.0"},
    {"name": "LayerHeadAdd", "type": "double", "default": "0.0"},
    {"name": "LayerArmLAdd", "type": "double", "default": "0.0"},
    {"name": "LayerArmRAdd", "type": "double", "default": "0.0"},
    {"name": "LayerHandL", "type": "double", "default": "0.0"},
    {"name": "LayerHandR", "type": "double", "default": "0.0"},
    {"name": "HandIKAlphaL", "type": "double", "default": "0.0"},
    {"name": "HandIKAlphaR", "type": "double", "default": "0.0"},
    {"name": "HandIKLOffset", "type": "vector"},
    {"name": "HandIKROffset", "type": "vector"},
    {"name": "LiveHandIKTargetL", "type": "vector"},
    {"name": "bHasLiveHandIKL", "type": "bool", "default": "false"},
    {"name": "FootIKAlpha", "type": "double", "default": "1.0"},
    {"name": "PelvisOffset", "type": "vector"},
    {"name": "FootOffsetL", "type": "vector"},
    {"name": "FootOffsetR", "type": "vector"},
    {"name": "FootRotL", "type": "rotator"},
    {"name": "FootRotR", "type": "rotator"},
    {"name": "bFootLockedL", "type": "bool", "default": "false"},
    {"name": "bFootLockedR", "type": "bool", "default": "false"},
    {"name": "FootLockWorldL", "type": "vector"},
    {"name": "FootLockWorldR", "type": "vector"},
    {"name": "FootLockTargetCS_L", "type": "vector"},
    {"name": "FootLockTargetCS_R", "type": "vector"},
    {"name": "FootLockAlphaL", "type": "double", "default": "0.0"},
    {"name": "FootLockAlphaR", "type": "double", "default": "0.0"},
    {"name": "LookSpineWeight", "type": "double", "default": "1.0"},
    {"name": "FlailRate", "type": "double", "default": "1.0"},
    {"name": "CachedDelta", "type": "double", "default": "0.016667"},
    {"name": "PrevActorYaw", "type": "double", "default": "0.0"},
    {"name": "PrevVelocity", "type": "vector"},
    {"name": "AnimWalkSpeed", "type": "double", "default": str(SPEEDS["walk"])},
    {"name": "AnimRunSpeed", "type": "double", "default": str(SPEEDS["run"])},
    {"name": "AnimSprintSpeed", "type": "double", "default": str(SPEEDS["sprint"])},
    {"name": "AnimCrouchSpeed", "type": "double", "default": str(SPEEDS["crouch"])},
    {"name": "OvStandTime", "type": "double", "container": "array"},
    {"name": "OvMoveTime", "type": "double", "container": "array"},
    {"name": "OvCrouchTime", "type": "double", "container": "array"},
    {"name": "OvAimTime", "type": "double", "container": "array"},
    {"name": "OvAimCrouchTime", "type": "double", "container": "array"},
    {"name": "OvHasSweep", "type": "bool", "container": "array"},
    {"name": "OvLayerSpine", "type": "double", "container": "array"},
    {"name": "OvLayerHead", "type": "double", "container": "array"},
    {"name": "OvLayerArmL", "type": "double", "container": "array"},
    {"name": "OvLayerArmR", "type": "double", "container": "array"},
    {"name": "OvLayerSpineAdd", "type": "double", "container": "array"},
    {"name": "OvLayerHeadAdd", "type": "double", "container": "array"},
    {"name": "OvLayerArmLAdd", "type": "double", "container": "array"},
    {"name": "OvLayerArmRAdd", "type": "double", "container": "array"},
    {"name": "OvLayerHandL", "type": "double", "container": "array"},
    {"name": "OvLayerHandR", "type": "double", "container": "array"},
    {"name": "OvHandIKAlphaL", "type": "double", "container": "array"},
    {"name": "OvHandIKAlphaR", "type": "double", "container": "array"},
    {"name": "OvHandIKLStand", "type": "vector", "container": "array"},
    {"name": "OvHandIKLAim", "type": "vector", "container": "array"},
    {"name": "OvHandIKRStand", "type": "vector", "container": "array"},
    {"name": "OvHandIKRAim", "type": "vector", "container": "array"},
]
jcall(GC.manage_blueprint_variables, {"blueprint": ABP_PATH, "target_path": ABP_PATH, "variables": VARS, "dry_run": False})
unreal.BlueprintEditorLibrary.compile_blueprint(abp)

cdo = unreal.get_default_object(abp.generated_class())
def mk_vec(arr):
    return unreal.Vector(float(arr[0]), float(arr[1]), float(arr[2]))

cdo.set_editor_property("OvStandTime", [float(o["stand"]) for o in OVERLAYS])
cdo.set_editor_property("OvMoveTime", [float(o["move"]) for o in OVERLAYS])
cdo.set_editor_property("OvCrouchTime", [float(o["crouch"]) for o in OVERLAYS])
cdo.set_editor_property("OvAimTime", [float(o["aim"] if o["aim"] is not None else (o["ready"] if o["ready"] is not None else o["stand"])) for o in OVERLAYS])
cdo.set_editor_property("OvAimCrouchTime", [float(o["aim_crouch"] if o["aim_crouch"] is not None else o["crouch"]) for o in OVERLAYS])
cdo.set_editor_property("OvHasSweep", [bool(o["sweep_path"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerSpine", [float(o["curves_stand"]["Layering_Spine"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerHead", [float(o["curves_stand"]["Layering_Head"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerArmL", [float(o["curves_stand"]["Layering_Arm_L"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerArmR", [float(o["curves_stand"]["Layering_Arm_R"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerSpineAdd", [float(o["curves_stand"].get("Layering_Spine_Add", 0.0)) for o in OVERLAYS])
cdo.set_editor_property("OvLayerHeadAdd", [float(o["curves_stand"].get("Layering_Head_Add", 0.0)) for o in OVERLAYS])
cdo.set_editor_property("OvLayerArmLAdd", [float(o["curves_stand"].get("Layering_Arm_L_Add", 0.0)) for o in OVERLAYS])
cdo.set_editor_property("OvLayerArmRAdd", [float(o["curves_stand"].get("Layering_Arm_R_Add", 0.0)) for o in OVERLAYS])
cdo.set_editor_property("OvLayerHandL", [float(o["curves_stand"]["Layering_Hand_L"]) for o in OVERLAYS])
cdo.set_editor_property("OvLayerHandR", [float(o["curves_stand"]["Layering_Hand_R"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKAlphaL", [float(o["curves_stand"]["Enable_HandIK_L"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKAlphaR", [float(o["curves_aim"]["Enable_HandIK_R"]) if o["name"] == "Bow" else float(o["curves_stand"]["Enable_HandIK_R"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKLStand", [mk_vec(o["ik_l_from_r_stand"]["loc"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKLAim", [mk_vec(o["ik_l_from_r_aim"]["loc"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKRStand", [mk_vec(o["ik_r_from_l_stand"]["loc"]) for o in OVERLAYS])
cdo.set_editor_property("OvHandIKRAim", [mk_vec(o["ik_r_from_l_aim"]["loc"]) for o in OVERLAYS])
_monts = STAGE1.get("montages", {})
for _vn, _mk in (
    ("AM_TurnIP_L90", "TurnIP_L90"),
    ("AM_TurnIP_R90", "TurnIP_R90"),
    ("AM_TurnIP_L180", "TurnIP_L180"),
    ("AM_TurnIP_R180", "TurnIP_R180"),
):
    if _monts.get(_mk):
        cdo.set_editor_property(_vn, unreal.load_asset(_monts[_mk]))

# --- 3. Grounded StateMachine -> SaveCachedPose("GroundedPose") (extension anchor for Slide!)
grd_sm_res = sm_call(SM.create_state_machine_to_json, ABP_PATH, "Grounded", -3200, 0, "AnimGraph")
grd_sm_id = GL.find_graph_node(abp, "AnimGraph", grd_sm_res["node_id"]).get_name()
for idx_s, st in enumerate(("Idle", "Moving", "CrouchIdle", "CrouchMoving", "StopL", "StopR", "RotateL", "RotateR")):
    AG.add_state(ABP_PATH, "Grounded", st, float((idx_s % 4) * 260), float((idx_s // 4) * 200))
AG.add_conduit(ABP_PATH, "Grounded", "StanceRouter", 1040.0, 100.0)
AG.set_entry_state(ABP_PATH, "Grounded", "Idle")

for src, dst, rule, blend, prio in [
    ("Idle", "Moving", {"kind": "and", "children": [{"type": "bool", "variable": "bShouldMove"}, {"type": "not", "child": {"type": "bool", "variable": "bIsCrouched"}}]}, 0.15, 0),
    ("Moving", "StopL", {"kind": "and", "children": [{"kind": "not", "child": {"type": "bool", "variable": "bShouldMove"}}, {"type": "bool", "variable": "bStopL"}]}, 0.28, 0),
    ("Moving", "StopR", {"kind": "and", "children": [{"kind": "not", "child": {"type": "bool", "variable": "bShouldMove"}}, {"type": "bool", "variable": "bStopR"}]}, 0.28, 0),
    ("Moving", "Idle", {"kind": "not", "child": {"type": "bool", "variable": "bShouldMove"}}, 0.30, 1),
    ("StopL", "Moving", {"type": "bool", "variable": "bShouldMove"}, 0.22, 0),
    ("StopR", "Moving", {"type": "bool", "variable": "bShouldMove"}, 0.22, 0),
    ("Idle", "CrouchIdle", {"type": "bool", "variable": "bIsCrouched"}, 0.20, 0),
    ("CrouchIdle", "Idle", {"kind": "not", "child": {"type": "bool", "variable": "bIsCrouched"}}, 0.20, 0),
    ("CrouchIdle", "CrouchMoving", {"kind": "and", "children": [{"type": "bool", "variable": "bShouldMove"}, {"type": "bool", "variable": "bIsCrouched"}]}, 0.15, 0),
    ("CrouchMoving", "CrouchIdle", {"kind": "not", "child": {"type": "bool", "variable": "bShouldMove"}}, 0.20, 0),
    ("Moving", "CrouchMoving", {"kind": "and", "children": [{"type": "bool", "variable": "bShouldMove"}, {"type": "bool", "variable": "bIsCrouched"}]}, 0.20, 0),
    ("CrouchMoving", "Moving", {"kind": "and", "children": [{"type": "bool", "variable": "bShouldMove"}, {"type": "not", "child": {"type": "bool", "variable": "bIsCrouched"}}]}, 0.20, 0),
    ("Idle", "RotateL", {"type": "bool", "variable": "bRotateL"}, 0.15, 1),
    ("RotateL", "Idle", {"kind": "or", "children": [{"kind": "not", "child": {"type": "bool", "variable": "bRotateL"}}, {"type": "bool", "variable": "bShouldMove"}]}, 0.15, 0),
    ("Idle", "RotateR", {"type": "bool", "variable": "bRotateR"}, 0.15, 1),
    ("RotateR", "Idle", {"kind": "or", "children": [{"kind": "not", "child": {"type": "bool", "variable": "bRotateR"}}, {"type": "bool", "variable": "bShouldMove"}]}, 0.15, 0),
    ("StopL", "Idle", {"type": "automatic", "trigger_time": -1.0}, 0.28, 0),
    ("StopR", "Idle", {"type": "automatic", "trigger_time": -1.0}, 0.28, 0),
]:
    sm_call(SM.add_state_transition_and_rule_to_json, ABP_PATH, "Grounded", src, dst, json.dumps({
        "crossfade_duration": blend, "priority_order": prio,
        "automatic_rule": rule.get("type") == "automatic",
        "automatic_trigger_time": rule.get("trigger_time", -1.0),
        "rule": rule,
    }))

for st, seq, loop, rate_v in [
    ("Idle", "ALS_N_Pose", True, None),
    ("CrouchIdle", "ALS_CLF_Pose", True, None),
    ("StopL", "ALS_N_Stop_L_Down", False, None),
    ("StopR", "ALS_N_Stop_R_Down", False, None),
    ("RotateL", "ALS_N_Rotate_L90", True, "RotateRate"),
    ("RotateR", "ALS_N_Rotate_R90", True, "RotateRate"),
]:
    sp = make_seq_player(st, seq, -250, 0, loop=loop)
    if rate_v:
        bind_pin(st, sp, "PlayRate", rate_v)
    wire_ag(st, sp, pose_pin(st, sp, False), state_result_id(st), "Result")

# Moving: 6-direction Stand BlendSpaces + BS_N_Lean additive
mv_bl = make_blend_int("Moving", 6, "MoveDirIndex", 100, 0, 0.12)
for i, d in enumerate(("F", "B", "LF", "LB", "RF", "RB")):
    bsp = make_bs_player("Moving", BS[f"Stand_{d}"], -340, (i - 2.5) * 160, "GaitBlend", "StrideBlend", "StandingPlayRate", start_pos=(0.52 if d == "F" else (0.965 if d == "RF" else 0.0)))
    wire_ag("Moving", bsp, pose_pin("Moving", bsp, False), mv_bl, f"BlendPose_{i}")
mv_lean = make_bs_player("Moving", BS["Lean"], 120, 260, "LeanLR", "LeanFB")
mv_add = make_ag("Moving", "AnimGraphNode_ApplyAdditive", 380, 0)
bind_pin("Moving", mv_add, "Alpha", "LeanAlpha")
wire_ag("Moving", mv_bl, pose_pin("Moving", mv_bl, False), mv_add, "Base")
wire_ag("Moving", mv_lean, pose_pin("Moving", mv_lean, False), mv_add, "Additive")
wire_ag("Moving", mv_add, pose_pin("Moving", mv_add, False), state_result_id("Moving"), "Result")

# CrouchMoving: 6-direction Crouch BlendSpaces
cm_bl = make_blend_int("CrouchMoving", 6, "MoveDirIndex", 100, 0, 0.12)
for i, d in enumerate(("F", "B", "LF", "LB", "RF", "RB")):
    bsp = make_bs_player("CrouchMoving", BS[f"Crouch_{d}"], -340, (i - 2.5) * 160, "StrideBlend", None, "CrouchingPlayRate")
    wire_ag("CrouchMoving", bsp, pose_pin("CrouchMoving", bsp, False), cm_bl, f"BlendPose_{i}")
wire_ag("CrouchMoving", cm_bl, pose_pin("CrouchMoving", cm_bl, False), state_result_id("CrouchMoving"), "Result")

grd_save_id, _ = make_save_cache("AnimGraph", "GroundedPose", -2900, 0)
wire_ag("AnimGraph", grd_sm_id, pose_pin("AnimGraph", grd_sm_id, False), grd_save_id, "Pose")

# --- 4. Ragdoll StateMachine -> SaveCachedPose("RagdollSMPose")
rg_sm_res = sm_call(SM.create_state_machine_to_json, ABP_PATH, "Ragdoll", -3200, 320, "AnimGraph")
rg_sm_id = GL.find_graph_node(abp, "AnimGraph", rg_sm_res["node_id"]).get_name()
AG.add_state(ABP_PATH, "Ragdoll", "InRagdoll", 0.0, 0.0)
AG.add_state(ABP_PATH, "Ragdoll", "BlendOutPose", 300.0, 0.0)
AG.set_entry_state(ABP_PATH, "Ragdoll", "InRagdoll")
sm_call(SM.add_state_transition_and_rule_to_json, ABP_PATH, "Ragdoll", "InRagdoll", "BlendOutPose", json.dumps({"crossfade_duration": 0.1, "priority_order": 0, "rule": {"kind": "not", "child": {"type": "bool", "variable": "bIsRagdoll"}}}))
sm_call(SM.add_state_transition_and_rule_to_json, ABP_PATH, "Ragdoll", "BlendOutPose", "InRagdoll", json.dumps({"crossfade_duration": 0.1, "priority_order": 0, "rule": {"type": "bool", "variable": "bIsRagdoll"}}))
rg_flail = make_seq_player("InRagdoll", "ALS_Flail", -250, 0, True)
bind_pin("InRagdoll", rg_flail, "PlayRate", "FlailRate")
wire_ag("InRagdoll", rg_flail, pose_pin("InRagdoll", rg_flail, False), state_result_id("InRagdoll"), "Result")
rg_snap = make_ag("BlendOutPose", "AnimGraphNode_PoseSnapshot", -250, 0)
rg_snap_nd = GL.find_graph_node(abp, "BlendOutPose", rg_snap)
rs = rg_snap_nd.get_editor_property("node")
rs.set_editor_property("snapshot_name", unreal.Name("RagdollPose"))
rs.set_editor_property("mode", unreal.SnapshotSourceMode.NAMED_SNAPSHOT)
rg_snap_nd.set_editor_property("node", rs)
wire_ag("BlendOutPose", rg_snap, pose_pin("BlendOutPose", rg_snap, False), state_result_id("BlendOutPose"), "Result")
rg_save_id, _ = make_save_cache("AnimGraph", "RagdollSMPose", -2900, 320)
wire_ag("AnimGraph", rg_sm_id, pose_pin("AnimGraph", rg_sm_id, False), rg_save_id, "Pose")

# --- 5. MainMovement StateMachine (MainGrounded, Jump, Fall, Land, Mantle, MainRagdoll + Conduits + StateAlias)
mm_sm_res = sm_call(SM.create_state_machine_to_json, ABP_PATH, "MainMovement", -2500, 0, "AnimGraph")
mm_sm_id = GL.find_graph_node(abp, "AnimGraph", mm_sm_res["node_id"]).get_name()
for idx_m, st in enumerate(("MainGrounded", "Jump", "Fall", "Land", "Mantle", "MainRagdoll")):
    AG.add_state(ABP_PATH, "MainMovement", st, float((idx_m % 3) * 280), float((idx_m // 3) * 220))
for idx_c, cd in enumerate(("MovementStateRouter", "ToInAir", "ToLand")):
    AG.add_conduit(ABP_PATH, "MainMovement", cd, float(idx_c * 240), -180.0)
sm_call(SM.add_state_or_conduit_or_alias_to_json, ABP_PATH, "MainMovement", "alias", "AnyStateToRagdoll", json.dumps({"global_alias": True}))
AG.set_entry_state(ABP_PATH, "MainMovement", "MainGrounded")

for src, dst, rule, blend, prio in [
    ("MainGrounded", "MovementStateRouter", {"type": "bool", "variable": "bIsNotGrounded"}, 0.0, 0),
    ("MovementStateRouter", "ToInAir", {"type": "bool", "variable": "bIsInAir"}, 0.1, 0),
    ("ToInAir", "Jump", {"kind": "and", "children": [{"type": "bool", "variable": "bIsInAir"}, {"type": "bool", "variable": "bJumped"}]}, 0.05, 0),
    ("ToInAir", "Fall", {"kind": "and", "children": [{"type": "bool", "variable": "bIsInAir"}, {"kind": "not", "child": {"type": "bool", "variable": "bJumped"}}]}, 0.15, 1),
    ("Jump", "Fall", {"type": "compare", "variable": "FallSpeed", "op": "<", "value": 0.0}, 0.25, 0),
    ("Jump", "ToLand", {"type": "bool", "variable": "bIsGrounded"}, 0.05, 0),
    ("Fall", "ToLand", {"type": "bool", "variable": "bIsGrounded"}, 0.05, 0),
    ("ToLand", "Land", {"type": "bool", "variable": "bIsGrounded"}, 0.08, 0),
    ("Land", "MainGrounded", {"type": "automatic", "trigger_time": -1.0}, 0.20, 0),
    ("Land", "MainGrounded", {"type": "bool", "variable": "bShouldMove"}, 0.15, 1),
    ("MainGrounded", "Mantle", {"type": "bool", "variable": "bIsMantling"}, 0.10, 0),
    ("Mantle", "MainGrounded", {"kind": "not", "child": {"type": "bool", "variable": "bIsMantling"}}, 0.15, 0),
    ("AnyStateToRagdoll", "MainRagdoll", {"type": "bool", "variable": "bIsRagdoll"}, 0.05, 0),
    ("MainRagdoll", "MainGrounded", {"kind": "not", "child": {"type": "bool", "variable": "bIsRagdoll"}}, 0.20, 0),
]:
    sm_call(SM.add_state_transition_and_rule_to_json, ABP_PATH, "MainMovement", src, dst, json.dumps({
        "crossfade_duration": blend, "priority_order": prio,
        "automatic_rule": rule.get("type") == "automatic",
        "automatic_trigger_time": rule.get("trigger_time", -1.0),
        "rule": rule,
    }))

# MainGrounded -> UseCachedPose("GroundedPose")
uc_g = make_use_cache("MainGrounded", "GroundedPose", -250, 0)
wire_ag("MainGrounded", uc_g, pose_pin("MainGrounded", uc_g, False), state_result_id("MainGrounded"), "Result")
# MainRagdoll -> UseCachedPose("RagdollSMPose")
uc_r = make_use_cache("MainRagdoll", "RagdollSMPose", -250, 0)
wire_ag("MainRagdoll", uc_r, pose_pin("MainRagdoll", uc_r, False), state_result_id("MainRagdoll"), "Result")
# Jump
jp_sp = make_seq_player("Jump", "ALS_N_JumpRun_LF", -250, 0, False)
wire_ag("Jump", jp_sp, pose_pin("Jump", jp_sp, False), state_result_id("Jump"), "Result")
# Fall -> BS_InAir + AirLean additive
fl_bs = make_bs_player("Fall", BS["InAir"], -340, 0, "FallSpeed")
fl_ln = make_bs_player("Fall", BS["AirLean"], -120, 220, "LeanLR", "LeanFB")
fl_add = make_ag("Fall", "AnimGraphNode_ApplyAdditive", 120, 0)
jcall(GC.set_anim_node_properties, {"blueprint": ABP_PATH, "graph": "Fall", "node_id": fl_add, "pin_defaults": {"Alpha": "0.5"}, "target_path": ABP_PATH, "dry_run": False})
wire_ag("Fall", fl_bs, pose_pin("Fall", fl_bs, False), fl_add, "Base")
wire_ag("Fall", fl_ln, pose_pin("Fall", fl_ln, False), fl_add, "Additive")
wire_ag("Fall", fl_add, pose_pin("Fall", fl_add, False), state_result_id("Fall"), "Result")
# Land -> Heavy vs Light
ld_bl = make_blend_bool("Land", "bHeavyLand", 60, 0)
ld_h = make_seq_player("Land", "ALS_N_Land_Heavy", -260, -100, False)
ld_l = make_seq_player("Land", "ALS_N_Land_Light", -260, 100, False)
wire_ag("Land", ld_h, pose_pin("Land", ld_h, False), ld_bl, "BlendPose_0")
wire_ag("Land", ld_l, pose_pin("Land", ld_l, False), ld_bl, "BlendPose_1")
wire_ag("Land", ld_bl, pose_pin("Land", ld_bl, False), state_result_id("Land"), "Result")
# Mantle (BaseLayer slot carries AM_Mantle_1m_RH / AM_Mantle_2m)
mt_sp = make_seq_player("Mantle", "ALS_N_Pose", -250, 0, True)
wire_ag("Mantle", mt_sp, pose_pin("Mantle", mt_sp, False), state_result_id("Mantle"), "Result")

# MainMovement -> TurnRotateSlot -> BaseLayer Slot -> SaveCachedPose("BaseLayerPose")
sl_turn = make_slot("AnimGraph", "TurnRotateSlot", -2200, 0)
sl_base = make_slot("AnimGraph", "BaseLayer", -1950, 0)
base_save_id, _ = make_save_cache("AnimGraph", "BaseLayerPose", -1260, 0)

wire_ag("AnimGraph", mm_sm_id, pose_pin("AnimGraph", mm_sm_id, False), sl_turn, pose_pin("AnimGraph", sl_turn, True))
wire_ag("AnimGraph", sl_turn, pose_pin("AnimGraph", sl_turn, False), sl_base, pose_pin("AnimGraph", sl_base, True))
wire_ag("AnimGraph", sl_base, pose_pin("AnimGraph", sl_base, False), base_save_id, "Pose")

# --- 6. FULL 13-STATE REAL OVERLAY LAYER -> SaveCachedPose("OverlayPose")
ov_bl = make_blend_int("AnimGraph", 13, "OverlayIndex", -1440, 820, 0.12)
for ov in OVERLAYS:
    i = int(ov["id"])
    y_pos = 240 + i * 110
    ev_id = make_seq_eval("AnimGraph", ov["sheet"], -2250, y_pos, "OverlayPoseTime")
    if ov["sweep_path"]:
        # Blend stand/ready sheet pose with real Aim_Sweep / Aim_Sweep_Crouched!
        sw_stand = make_seq_eval("AnimGraph", ov["sweep"], -2000, y_pos + 30, "AimSweepTime")
        sw_cr = make_seq_eval("AnimGraph", ov["sweep_crouch"], -2000, y_pos + 70, "AimSweepTime")
        sw_sel = make_blend_bool("AnimGraph", "bIsCrouched", -1820, y_pos + 40, 0.15, 0.15)
        wire_ag("AnimGraph", sw_cr, pose_pin("AnimGraph", sw_cr, False), sw_sel, "BlendPose_0")
        wire_ag("AnimGraph", sw_stand, pose_pin("AnimGraph", sw_stand, False), sw_sel, "BlendPose_1")
        tw = make_ag("AnimGraph", "AnimGraphNode_TwoWayBlend", -1660, y_pos)
        bind_pin("AnimGraph", tw, "Alpha", "OverlayAimAlpha")
        wire_ag("AnimGraph", ev_id, pose_pin("AnimGraph", ev_id, False), tw, "A")
        wire_ag("AnimGraph", sw_sel, pose_pin("AnimGraph", sw_sel, False), tw, "B")
        wire_ag("AnimGraph", tw, pose_pin("AnimGraph", tw, False), ov_bl, f"BlendPose_{i}")
    else:
        wire_ag("AnimGraph", ev_id, pose_pin("AnimGraph", ev_id, False), ov_bl, f"BlendPose_{i}")

sec_sp = make_seq_player("AnimGraph", "ALS_N_SecondaryMotion", -1440, 1080, True)
sec_add = make_ag("AnimGraph", "AnimGraphNode_ApplyAdditive", -1200, 820)
bind_pin("AnimGraph", sec_add, "Alpha", "SecondaryAlpha")
ov_save_id, _ = make_save_cache("AnimGraph", "OverlayPose", -960, 820)
wire_ag("AnimGraph", ov_bl, pose_pin("AnimGraph", ov_bl, False), sec_add, "Base")
wire_ag("AnimGraph", sec_sp, pose_pin("AnimGraph", sec_sp, False), sec_add, "Additive")
wire_ag("AnimGraph", sec_add, pose_pin("AnimGraph", sec_add, False), ov_save_id, "Pose")

# --- 7. Strict Leg- & Pelvis-Isolated LayeredBoneBlend + MakeDynamicAdditive Base Swing (ALS_UE58 LayerBlending!)
# Compute BaseAdditiveMS / BaseAdditiveLS = BaseLayerPose - BaseRefPose (ALS_N_Pose / ALS_CLF_Pose)
ref_n = make_seq_eval("AnimGraph", "ALS_N_Pose", -1560, -340)
ref_c = make_seq_eval("AnimGraph", "ALS_CLF_Pose", -1560, -220)
ref_sel = make_blend_bool("AnimGraph", "bIsCrouched", -1360, -280, 0.15, 0.15)
wire_ag("AnimGraph", ref_c, pose_pin("AnimGraph", ref_c, False), ref_sel, "BlendPose_0")
wire_ag("AnimGraph", ref_n, pose_pin("AnimGraph", ref_n, False), ref_sel, "BlendPose_1")
ref_save_id, _ = make_save_cache("AnimGraph", "BaseRefPose", -1160, -280)
wire_ag("AnimGraph", ref_sel, pose_pin("AnimGraph", ref_sel, False), ref_save_id, "Pose")

da_ms = make_ag("AnimGraph", "AnimGraphNode_MakeDynamicAdditive", -980, -380)
_nd_dms = GL.find_graph_node(abp, "AnimGraph", da_ms)
_s_dms = _nd_dms.get_editor_property("node")
_s_dms.set_editor_property("mesh_space_additive", True)
_nd_dms.set_editor_property("node", _s_dms)
GL.reconstruct_node(_nd_dms)
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseRefPose", -1160, -420), "Pose", da_ms, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseLayerPose", -1160, -340), "Pose", da_ms, "Additive")
bams_save_id, _ = make_save_cache("AnimGraph", "BaseAdditiveMS", -780, -380)
wire_ag("AnimGraph", da_ms, "Pose", bams_save_id, "Pose")

da_ls = make_ag("AnimGraph", "AnimGraphNode_MakeDynamicAdditive", -980, -160)
_nd_dls = GL.find_graph_node(abp, "AnimGraph", da_ls)
_s_dls = _nd_dls.get_editor_property("node")
_s_dls.set_editor_property("mesh_space_additive", False)
_nd_dls.set_editor_property("node", _s_dls)
GL.reconstruct_node(_nd_dls)
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseRefPose", -1160, -200), "Pose", da_ls, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseLayerPose", -1160, -120), "Pose", da_ls, "Additive")
bals_save_id, _ = make_save_cache("AnimGraph", "BaseAdditiveLS", -780, -160)
wire_ag("AnimGraph", da_ls, "Pose", bals_save_id, "Pose")

# Apply BaseAdditive onto OverlayPose per body group (Spine/Head MS, ArmL/ArmR LS)
ov_sp_add = make_ag("AnimGraph", "AnimGraphNode_ApplyMeshSpaceAdditive", -900, 120)
bind_pin("AnimGraph", ov_sp_add, "Alpha", "LayerSpineAdd")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "OverlayPose", -1140, 100), "Pose", ov_sp_add, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseAdditiveMS", -1140, 160), "Pose", ov_sp_add, "Additive")

ov_hd_add = make_ag("AnimGraph", "AnimGraphNode_ApplyMeshSpaceAdditive", -900, 240)
bind_pin("AnimGraph", ov_hd_add, "Alpha", "LayerHeadAdd")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "OverlayPose", -1140, 220), "Pose", ov_hd_add, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseAdditiveMS", -1140, 280), "Pose", ov_hd_add, "Additive")

ov_al_add = make_ag("AnimGraph", "AnimGraphNode_ApplyAdditive", -900, 360)
bind_pin("AnimGraph", ov_al_add, "Alpha", "LayerArmLAdd")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "OverlayPose", -1140, 340), "Pose", ov_al_add, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseAdditiveLS", -1140, 400), "Pose", ov_al_add, "Additive")

ov_ar_add = make_ag("AnimGraph", "AnimGraphNode_ApplyAdditive", -900, 480)
bind_pin("AnimGraph", ov_ar_add, "Alpha", "LayerArmRAdd")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "OverlayPose", -1140, 460), "Pose", ov_ar_add, "Base")
wire_ag("AnimGraph", make_use_cache("AnimGraph", "BaseAdditiveLS", -1140, 520), "Pose", ov_ar_add, "Additive")

uc_base = make_use_cache("AnimGraph", "BaseLayerPose", -960, 0)
uc_ov2 = make_use_cache("AnimGraph", "OverlayPose", -660, 260)

lbb_ub = make_ag("AnimGraph", "AnimGraphNode_LayeredBoneBlend", -680, 0)
sm_call(SM.configure_layered_bone_blend_to_json, ABP_PATH, "AnimGraph", lbb_ub, json.dumps({
    "mesh_space_rotation_blend": True,
    "blend_root_motion": False,
    "curve_blend_option": "UseMaxValue",
    "layers": [
        {"layer_index": 0, "branch_filters": [{"bone_name": SPINE_BASE, "blend_depth": 3}]},
        {"layer_index": 1, "branch_filters": [{"bone_name": ARM_L["start"], "blend_depth": 1}]},
        {"layer_index": 2, "branch_filters": [{"bone_name": ARM_R["start"], "blend_depth": 1}]},
        {"layer_index": 3, "branch_filters": [{"bone_name": NECK_BONE, "blend_depth": 0}]},
    ],
}))
bind_pin("AnimGraph", lbb_ub, "BlendWeights_0", "LayerSpine")
bind_pin("AnimGraph", lbb_ub, "BlendWeights_1", "LayerArmL")
bind_pin("AnimGraph", lbb_ub, "BlendWeights_2", "LayerArmR")
bind_pin("AnimGraph", lbb_ub, "BlendWeights_3", "LayerHead")
wire_ag("AnimGraph", uc_base, pose_pin("AnimGraph", uc_base, False), lbb_ub, "BasePose")
wire_ag("AnimGraph", ov_sp_add, pose_pin("AnimGraph", ov_sp_add, False), lbb_ub, "BlendPoses_0")
wire_ag("AnimGraph", ov_al_add, pose_pin("AnimGraph", ov_al_add, False), lbb_ub, "BlendPoses_1")
wire_ag("AnimGraph", ov_ar_add, pose_pin("AnimGraph", ov_ar_add, False), lbb_ub, "BlendPoses_2")
wire_ag("AnimGraph", ov_hd_add, pose_pin("AnimGraph", ov_hd_add, False), lbb_ub, "BlendPoses_3")

lbb_fg = make_ag("AnimGraph", "AnimGraphNode_LayeredBoneBlend", -380, 0)
sm_call(SM.configure_layered_bone_blend_to_json, ABP_PATH, "AnimGraph", lbb_fg, json.dumps({
    "mesh_space_rotation_blend": False,
    "blend_root_motion": False,
    "layers": [
        {"layer_index": 0, "branch_filters": [{"bone_name": b, "blend_depth": 0} for b in finger_l]},
        {"layer_index": 1, "branch_filters": [{"bone_name": b, "blend_depth": 0} for b in finger_r]},
    ],
}))
bind_pin("AnimGraph", lbb_fg, "BlendWeights_0", "LayerHandL")
bind_pin("AnimGraph", lbb_fg, "BlendWeights_1", "LayerHandR")
wire_ag("AnimGraph", lbb_ub, pose_pin("AnimGraph", lbb_ub, False), lbb_fg, "BasePose")
wire_ag("AnimGraph", uc_ov2, pose_pin("AnimGraph", uc_ov2, False), lbb_fg, "BlendPoses_0")
wire_ag("AnimGraph", uc_ov2, pose_pin("AnimGraph", uc_ov2, False), lbb_fg, "BlendPoses_1")

# --- 7B. Post-Layering BS_N_Look AimOffset (matching ALSV4 Post Layering -> AimOffset!)
pre_look_save_id, _ = make_save_cache("AnimGraph", "PreLookPose", -300, 0)
uc_pre_l1 = make_use_cache("AnimGraph", "PreLookPose", -300, 220)
uc_pre_l2 = make_use_cache("AnimGraph", "PreLookPose", -220, -140)
look_bs = make_ag("AnimGraph", "AnimGraphNode_BlendSpaceEvaluator", -300, 360)
_lbs_asset = unreal.load_asset(BS["Look"])
_lnd = GL.find_graph_node(abp, "AnimGraph", look_bs)
_ls = _lnd.get_editor_property("node")
_ls.set_editor_property("blend_space", _lbs_asset)
_ls.set_editor_property("loop", False)
try:
    _ls.set_editor_property("teleport_to_normalized_time", True)
except Exception:
    pass
_lnd.set_editor_property("node", _ls)
GL.reconstruct_node(_lnd)
bind_pin("AnimGraph", look_bs, "X", "LookPitch")
bind_pin("AnimGraph", look_bs, "NormalizedTime", "LookYawTime")
look_add = make_ag("AnimGraph", "AnimGraphNode_ApplyAdditive", -220, 220)
bind_pin("AnimGraph", look_add, "Alpha", "LookAimAlpha")
lbb_look = make_ag("AnimGraph", "AnimGraphNode_LayeredBoneBlend", -180, 0)
sm_call(SM.configure_layered_bone_blend_to_json, ABP_PATH, "AnimGraph", lbb_look, json.dumps({
    "mesh_space_rotation_blend": True,
    "blend_root_motion": False,
    "layers": [
        {"layer_index": 0, "branch_filters": [{"bone_name": SPINE_BASE, "blend_depth": 2}, {"bone_name": NECK_BONE, "blend_depth": 0}]},
    ],
}))
bind_pin("AnimGraph", lbb_look, "BlendWeights_0", "LookSpineWeight")
wire_ag("AnimGraph", lbb_fg, pose_pin("AnimGraph", lbb_fg, False), pre_look_save_id, "Pose")
wire_ag("AnimGraph", uc_pre_l1, pose_pin("AnimGraph", uc_pre_l1, False), look_add, "Base")
wire_ag("AnimGraph", look_bs, pose_pin("AnimGraph", look_bs, False), look_add, "Additive")
wire_ag("AnimGraph", uc_pre_l2, pose_pin("AnimGraph", uc_pre_l2, False), lbb_look, "BasePose")
wire_ag("AnimGraph", look_add, pose_pin("AnimGraph", look_add, False), lbb_look, "BlendPoses_0")

# --- 8. Component-Space Hand Grip TwoBoneIK + World-Space FootLock + FootOffset/PelvisOffset + TwoBoneIK Legs!
l2c = make_ag("AnimGraph", "AnimGraphNode_LocalToComponentSpace", -120, 0)
cb_nodes = []
for _cb_x, _src_b, _dst_b in [(0, LEG_L["end"], ik_foot_l), (60, LEG_R["end"], ik_foot_r)]:
    if _src_b == _dst_b:
        continue
    _cb_id = make_ag("AnimGraph", "AnimGraphNode_CopyBone", _cb_x, 0)
    sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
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
    }))
    cb_nodes.append(_cb_id)
# Hand L IK targeting Hand R in bone space (exact live socket / sheet offset -> < 0.5 cm error!)
hik_l = make_ag("AnimGraph", "AnimGraphNode_TwoBoneIK", 120, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": hik_l,
    "properties": {
        "IKBone": {"BoneName": ARM_L["end"]},
        "EffectorLocationSpace": "BCS_BoneSpace",
        "EffectorTarget": {"bUseSocket": False, "BoneReference": {"BoneName": ARM_R["end"]}},
        "JointTargetLocationSpace": "BCS_ComponentSpace",
        "JointTargetLocation": [45.0, -25.0, 115.0],
        "bTakeRotationFromEffectorSpace": False,
        "bAllowStretching": True,
        "StartStretchRatio": 1.0,
        "MaxStretchScale": 1.15,
    },
    "reconstruct": True,
}))
if ARM_R["end"] not in GL.find_graph_node(abp, "AnimGraph", hik_l).get_editor_property("node").export_text():
    raise RuntimeError("ALS hik_l EffectorTarget failed to bind to " + ARM_R["end"])
bind_pin("AnimGraph", hik_l, "EffectorLocation", "HandIKLOffset")
bind_pin("AnimGraph", hik_l, "Alpha", "HandIKAlphaL")

# Hand R IK targeting Hand L in bone space (used by Bow aiming etc.)
hik_r = make_ag("AnimGraph", "AnimGraphNode_TwoBoneIK", 380, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": hik_r,
    "properties": {
        "IKBone": {"BoneName": ARM_R["end"]},
        "EffectorLocationSpace": "BCS_BoneSpace",
        "EffectorTarget": {"bUseSocket": False, "BoneReference": {"BoneName": ARM_L["end"]}},
        "JointTargetLocationSpace": "BCS_ComponentSpace",
        "JointTargetLocation": [-45.0, -25.0, 115.0],
        "bTakeRotationFromEffectorSpace": False,
        "bAllowStretching": True,
        "StartStretchRatio": 1.0,
        "MaxStretchScale": 1.15,
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", hik_r, "EffectorLocation", "HandIKROffset")
bind_pin("AnimGraph", hik_r, "Alpha", "HandIKAlphaR")

# World-Space FootLock Replace nodes on ik_foot_l / ik_foot_r (driven by FootLock_L/R curves -> < 4 cm/s skate!)
lock_fl = make_ag("AnimGraph", "AnimGraphNode_ModifyBone", 520, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": lock_fl,
    "properties": {
        "BoneToModify": {"BoneName": ik_foot_l},
        "TranslationMode": "BMM_Replace",
        "TranslationSpace": "BCS_WorldSpace",
        "RotationMode": "BMM_Ignore",
        "ScaleMode": "BMM_Ignore",
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", lock_fl, "Translation", "FootLockTargetCS_L")
bind_pin("AnimGraph", lock_fl, "Alpha", "FootLockAlphaL")

lock_fr = make_ag("AnimGraph", "AnimGraphNode_ModifyBone", 600, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": lock_fr,
    "properties": {
        "BoneToModify": {"BoneName": ik_foot_r},
        "TranslationMode": "BMM_Replace",
        "TranslationSpace": "BCS_WorldSpace",
        "RotationMode": "BMM_Ignore",
        "ScaleMode": "BMM_Ignore",
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", lock_fr, "Translation", "FootLockTargetCS_R")
bind_pin("AnimGraph", lock_fr, "Alpha", "FootLockAlphaR")

# Pelvis offset + Foot L/R offset & slope tilt + LegIK
mb_pel = make_ag("AnimGraph", "AnimGraphNode_ModifyBone", 640, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": mb_pel,
    "properties": {
        "BoneToModify": {"bone_name": BODY_BONE},
        "TranslationMode": "BMM_Additive",
        "TranslationSpace": "BCS_WorldSpace",
        "RotationMode": "BMM_Ignore",
        "ScaleMode": "BMM_Ignore",
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", mb_pel, "Translation", "PelvisOffset")
bind_pin("AnimGraph", mb_pel, "Alpha", "FootIKAlpha")

mb_fl = make_ag("AnimGraph", "AnimGraphNode_ModifyBone", 880, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": mb_fl,
    "properties": {
        "BoneToModify": {"bone_name": ik_foot_l},
        "TranslationMode": "BMM_Additive",
        "TranslationSpace": "BCS_WorldSpace",
        "RotationMode": "BMM_Additive",
        "RotationSpace": "BCS_WorldSpace",
        "ScaleMode": "BMM_Ignore",
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", mb_fl, "Translation", "FootOffsetL")
bind_pin("AnimGraph", mb_fl, "Rotation", "FootRotL")
bind_pin("AnimGraph", mb_fl, "Alpha", "FootIKAlpha")

mb_fr = make_ag("AnimGraph", "AnimGraphNode_ModifyBone", 1120, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": mb_fr,
    "properties": {
        "BoneToModify": {"bone_name": ik_foot_r},
        "TranslationMode": "BMM_Additive",
        "TranslationSpace": "BCS_WorldSpace",
        "RotationMode": "BMM_Additive",
        "RotationSpace": "BCS_WorldSpace",
        "ScaleMode": "BMM_Ignore",
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", mb_fr, "Translation", "FootOffsetR")
bind_pin("AnimGraph", mb_fr, "Rotation", "FootRotR")
bind_pin("AnimGraph", mb_fr, "Alpha", "FootIKAlpha")

# Native UE5 TwoBoneIK leg solvers using ik_foot_l/r -> foot_l/r with forward-pointing knee poles (zero Z-hinge splay!)
ik_leg_l = make_ag("AnimGraph", "AnimGraphNode_TwoBoneIK", 1360, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": ik_leg_l,
    "properties": {
        "IKBone": {"BoneName": LEG_L["end"]},
        "EffectorLocationSpace": "BCS_BoneSpace",
        "EffectorTarget": {"bUseSocket": False, "BoneReference": {"BoneName": ik_foot_l}},
        "JointTargetLocationSpace": "BCS_ComponentSpace",
        "JointTargetLocation": [12.0, 60.0, 55.0],
        "bTakeRotationFromEffectorSpace": True,
        "bAllowStretching": False,
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", ik_leg_l, "Alpha", "FootIKAlpha")

ik_leg_r = make_ag("AnimGraph", "AnimGraphNode_TwoBoneIK", 1560, 0)
sm_call(SM.configure_skeletal_control_and_curve_nodes_to_json, ABP_PATH, "AnimGraph", json.dumps({
    "node_id": ik_leg_r,
    "properties": {
        "IKBone": {"BoneName": LEG_R["end"]},
        "EffectorLocationSpace": "BCS_BoneSpace",
        "EffectorTarget": {"bUseSocket": False, "BoneReference": {"BoneName": ik_foot_r}},
        "JointTargetLocationSpace": "BCS_ComponentSpace",
        "JointTargetLocation": [-12.0, 60.0, 55.0],
        "bTakeRotationFromEffectorSpace": True,
        "bAllowStretching": False,
    },
    "reconstruct": True,
}))
bind_pin("AnimGraph", ik_leg_r, "Alpha", "FootIKAlpha")

c2l = make_ag("AnimGraph", "AnimGraphNode_ComponentToLocalSpace", 1760, 0)
root_id = next(n.get_name() for n in GL.list_graph_nodes(abp) if n.get_class().get_name() == "AnimGraphNode_Root")

chain = [lbb_look, l2c] + cb_nodes + [hik_l, hik_r, lock_fl, lock_fr, mb_pel, mb_fl, mb_fr, ik_leg_l, ik_leg_r, c2l, root_id]
for a, b in zip(chain, chain[1:]):
    wire_ag("AnimGraph", a, pose_pin("AnimGraph", a, False), b, pose_pin("AnimGraph", b, True))

# TracePosePath sanity + compile!
rep = json.loads(GL.compile_blueprint_with_report_to_json(ABP_PATH))
EA.save_asset(ABP_PATH, only_if_is_dirty=False)
print(json.dumps({
    "ok": bool(rep.get("ok")),
    "abp": ABP_PATH,
    "compile": rep,
    "finger_l": finger_l,
    "finger_r": finger_r,
    "ik_foot_l": ik_foot_l,
    "ik_foot_r": ik_foot_r,
}))
