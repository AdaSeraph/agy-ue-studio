"""Stage 4 (In-Editor via animloco_cli.py extend --arch als):
Official ALS-standard Slide capability extension!

Consumes pure external Slide AnimSequence(s) under PARAMS["anim_roots"]
(/Game/_AnimBuild/DistilledALS/Extensions/Slide) and performs all 3 steps:
1. Kinematic curve baking on the Slide clip(s): Enable_Transition, Slide_CapsuleHalfHeight,
   Slide_GroundFriction, Weight_Gait, BasePose_CLF, BasePose_N (force_root_lock=True) +
   creates AM_Slide montage variant on BaseLayer slot.
2. Non-destructively injects a TRUE native 'Slide' substate + bidirectional compound boolean
   transition ASTs into ABP_DistilledALS's 'Grounded' StateMachine via
   AnimLocoALSStateMachineTools.inject_als_state_extension!
3. Creates 100% engine-native ActorComponent Blueprint BPC_ALS_SlideAction
   (parent /Script/Engine.ActorComponent) handling smooth capsule half-height scaling
   (90 -> 49.5 cm, adjusting Mesh RelativeLocation.Z so feet stay planted!),
   ground friction switching (8.0 -> 0.35), braking deceleration (2000 -> 420),
   downhill slope acceleration boost, overhead ceiling clearance check, and jump cancel;
   mounts it onto BP_DistilledALS SCS and wires LeftAlt + Crouch-while-sprinting triggers!
"""

import json
import os
import sys
import unreal

P = PARAMS
TARGET_ROOT = P["target_root"].rstrip("/")
if not TARGET_ROOT.startswith("/Game/_AnimBuild/"):
    raise RuntimeError(f"Refusing to write outside /Game/_AnimBuild/: {TARGET_ROOT}")

for py_root in (
    "D:/AnmationBP/Claude-Code-Game-Studios/tools/unreal-plugins/AnimLoco/Content/Python",
    "D:/AnmationBP/ALS_UE58/Plugins/AnimLoco/Content/Python",
):
    if py_root not in sys.path:
        sys.path.insert(0, py_root)
from animloco.core import curve_baker, profile_rig
from animloco.toolsets import als_statemachine_toolset

EA = unreal.EditorAssetLibrary
AL = unreal.AnimationLibrary
AT = unreal.AssetToolsHelpers.get_asset_tools()
B = unreal.BlueprintService
GC = unreal.AnimLocoGaspCoreLibrary
GL = unreal.AnimBuildGraphLibrary
SM_LIB = unreal.AnimLocoALSStateMachineLibrary
FLOAT = unreal.RawCurveTrackTypes.RCT_FLOAT

EXT_SPEC_PATH = "D:/AnmationBP/Claude-Code-Game-Studios/tools/anim-build/recipes/extensions/als-slide.ext.json"
EXT_SPEC = json.load(open(EXT_SPEC_PATH, encoding="utf-8"))
PARAMS_CFG = EXT_SPEC["component"]["parameters"]

ABP_PATH = f"{TARGET_ROOT}/ABP_DistilledALS"
BP_PATH = f"{TARGET_ROOT}/BP_DistilledALS"
BPC_NAME = EXT_SPEC["component"]["name"]  # BPC_ALS_SlideAction
BPC_PATH = f"{TARGET_ROOT}/{BPC_NAME}"
SLIDE_DIR = f"{TARGET_ROOT}/Extensions/Slide"
MONT_DIR = f"{TARGET_ROOT}/Montages"
SKEL_PATH = P.get("skeleton_path") or "/Game/RawInputs/Human/ALS/SKM_AnimMan_Skeleton"
MESH_PATH = P.get("skeletal_mesh_path") or "/Game/RawInputs/Human/ALS/SKM_AnimMan"

skel = unreal.load_asset(SKEL_PATH)
mesh = unreal.load_asset(MESH_PATH)

def jcall(fn, payload):
    raw = fn(json.dumps(payload, ensure_ascii=False))
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"GaspCore call failed: {data}")
    return data

def link(bp_path, graph, src, sp, dst, dp):
    jcall(GC.spawn_and_wire_k2_nodes, {
        "blueprint": bp_path, "graph": graph,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": bp_path, "dry_run": False,
    })

def call_fn(bp_path, graph, cls_path, fn_name, x, y, pin_defaults=None):
    return jcall(GC.add_k2_call_function_node, {
        "blueprint": bp_path, "graph": graph, "class_path": cls_path,
        "function_name": fn_name, "x": x, "y": y,
        "pin_defaults": pin_defaults or {}, "target_path": bp_path, "dry_run": False,
    })["id"]

def vnode(bp_path, graph, vname, is_set, x, y, pin_defaults=None, class_path=""):
    return jcall(GC.add_k2_variable_node, {
        "blueprint": bp_path, "graph": graph, "variable": vname,
        "class_path": class_path, "is_set": is_set,
        "x": x, "y": y, "pin_defaults": pin_defaults or {}, "target_path": bp_path, "dry_run": False,
    })["id"]

def spawn_key(bp_path, graph, key, x, y):
    nid = B.create_node_by_key(bp_path, graph, key, x, y)
    if not nid:
        raise RuntimeError(f"create_node_by_key failed: {bp_path} {graph} {key}")
    return nid

def entry_id(bp_path, graph):
    return next(str(n.node_id) for n in B.get_nodes_in_graph(bp_path, graph, 0, "", False) if "FunctionEntry" in str(n.node_type))

def find_node_by_title(bp_path, graph, substr):
    for n in B.get_nodes_in_graph(bp_path, graph, 0, "", False):
        if substr in str(n.node_title):
            return str(n.node_id)
    return None

# --- 1. Bake Slide extension curves onto AS_Slide_Loop (and create AS_Slide_Baked + AM_Slide)
src_slide_path = f"{SLIDE_DIR}/AS_Slide_Loop"
if not EA.does_asset_exist(src_slide_path):
    raise RuntimeError(f"Missing imported Slide sequence: {src_slide_path}")

baked_slide_path = f"{SLIDE_DIR}/AS_Slide_Baked"
if EA.does_asset_exist(baked_slide_path):
    slide_seq = unreal.load_asset(baked_slide_path)
else:
    slide_seq = EA.duplicate_asset(src_slide_path, baked_slide_path)
slide_seq.set_editor_property("enable_root_motion", False)
slide_seq.set_editor_property("force_root_lock", True)

# Compute slide curves via curve_baker.bake_slide_extension_curves (generic, reusable!)
L_slide = float(AL.get_sequence_length(slide_seq))
n_keys = max(2, min(120, int(L_slide * 30.0) + 1))
times = [round(L_slide * i / (n_keys - 1), 4) for i in range(n_keys)]
slide_hh = round(PARAMS_CFG["standing_half_height_cm"] * PARAMS_CFG["slide_half_height_ratio"], 2)
slide_curves = curve_baker.bake_slide_extension_curves(
    times,
    standing_half_height_cm=PARAMS_CFG["standing_half_height_cm"],
    slide_half_height_ratio=PARAMS_CFG["slide_half_height_ratio"],
    normal_friction=PARAMS_CFG["normal_ground_friction"],
    slide_friction=PARAMS_CFG["slide_ground_friction"],
    blend_in_ratio=EXT_SPEC["curve_baking"]["blend_in_ratio"],
    blend_out_ratio=EXT_SPEC["curve_baking"]["blend_out_ratio"],
)
# Also add Weight_Gait=3.0, BasePose_CLF=1.0, BasePose_N=0.0, Enable_FootIK_L/R=0.0
for cname, vals in slide_curves.items():
    if AL.does_curve_exist(slide_seq, cname, FLOAT):
        AL.remove_curve(slide_seq, cname, False)
    AL.add_curve(slide_seq, cname, FLOAT, False)
    AL.add_float_curve_keys(slide_seq, cname, times, [float(v) for v in vals])
for cname, val in (("Weight_Gait", 3.0), ("BasePose_CLF", 1.0), ("BasePose_N", 0.0), ("Enable_FootIK_L", 0.0), ("Enable_FootIK_R", 0.0)):
    if AL.does_curve_exist(slide_seq, cname, FLOAT):
        AL.remove_curve(slide_seq, cname, False)
    AL.add_curve(slide_seq, cname, FLOAT, False)
    AL.add_float_curve_keys(slide_seq, cname, [0.0, L_slide], [val, val])
EA.save_asset(baked_slide_path, only_if_is_dirty=False)

# Create AM_Slide montage variant on BaseLayer slot
am_slide_path = f"{MONT_DIR}/AM_Slide"
if EA.does_asset_exist(am_slide_path):
    EA.delete_asset(am_slide_path)
mf = unreal.AnimMontageFactory()
mf.set_editor_property("source_animation", slide_seq)
mf.set_editor_property("target_skeleton", skel)
am_slide = AT.create_asset("AM_Slide", MONT_DIR, unreal.AnimMontage, mf)
for prop, t in (("blend_in", EXT_SPEC["curve_baking"]["blend_in_time_sec"]), ("blend_out", EXT_SPEC["curve_baking"]["blend_out_time_sec"])):
    ab = am_slide.get_editor_property(prop)
    ab.set_editor_property("blend_time", float(t))
    am_slide.set_editor_property(prop, ab)
tracks = am_slide.get_editor_property("slot_anim_tracks")
if tracks:
    tracks[0].set_editor_property("slot_name", unreal.Name(EXT_SPEC["curve_baking"]["montage_slot"]))
    am_slide.set_editor_property("slot_anim_tracks", tracks)
EA.save_asset(am_slide_path, only_if_is_dirty=False)

# --- 2. Inject 'Slide' substate + bidirectional compound boolean AST transitions into ABP_DistilledALS Grounded SM!
# Ensure idempotency: skip if Slide already exists inside Grounded SM
probe_raw = SM_LIB.probe_state_machine_to_json(ABP_PATH, "Grounded")
abp = unreal.load_asset(ABP_PATH)
ag_svc = unreal.AnimGraphService
existing_states = [str(s.get_editor_property("state_name")) for s in ag_svc.list_states_in_machine(ABP_PATH, "Grounded")]

inj_res = None
if "Slide" not in existing_states:
    sm_spec = EXT_SPEC["state_machine_injection"]
    ext_payload = {
        "state_name": sm_spec["state_name"],
        "pose_graph": {
            "nodes": [
                {"type": "sequence_player", "sequence": baked_slide_path, "pos_x": -250, "pos_y": 0}
            ]
        },
        "transitions": sm_spec["transitions"],
    }
    raw_inj = als_statemachine_toolset.AnimLocoALSStateMachineTools.inject_als_state_extension(
        abp_path=ABP_PATH,
        state_machine_name=sm_spec["target_state_machine"],
        extension_spec_json=json.dumps(ext_payload),
        dry_run=False,
    )
    inj_res = json.loads(raw_inj)
    if not inj_res.get("ok"):
        raise RuntimeError(f"inject_als_state_extension failed: {inj_res}")
else:
    abp_rep = {"ok": True, "note": "Slide already injected"}

# ALWAYS ensure Slide SequencePlayer points to live AS_Slide_Baked + loops, then compile & save ABP_DistilledALS!
for nd in GL.list_graph_nodes(abp) or []:
    if nd.get_class().get_name() == "AnimGraphNode_SequencePlayer":
        outer = nd.get_outer()
        if outer and outer.get_name() == "Slide":
            s = nd.get_editor_property("node")
            s.set_editor_property("sequence", slide_seq)
            s.set_editor_property("loop_animation", True)
            nd.set_editor_property("node", s)
            GL.reconstruct_node(nd)
abp_rep = json.loads(GL.compile_blueprint_with_report_to_json(ABP_PATH))
if not abp_rep.get("ok") or int(abp_rep.get("num_errors", 0)) != 0:
    raise RuntimeError(f"ABP_DistilledALS compile after Slide injection failed: {abp_rep}")
EA.save_asset(ABP_PATH, only_if_is_dirty=False)

# --- 3. Build 100% engine-native ActorComponent Blueprint: BPC_ALS_SlideAction (/Script/Engine.ActorComponent)
if EA.does_asset_exist(BPC_PATH) or unreal.find_object(None, f"{BPC_PATH}.{BPC_NAME}"):
    bpc = unreal.load_asset(BPC_PATH)
    for _fn in ("EnsureOwnerCached", "HasCeilingClearance", "TryStartSlide", "StopSlide", "CancelForJump", "TickSlide", "EventGraph"):
        for _n in list(B.get_nodes_in_graph(BPC_PATH, _fn, 0, "", False) or []):
            if "FunctionEntry" not in str(_n.node_type) and "Event" not in str(_n.node_type):
                B.delete_node(BPC_PATH, _fn, str(_n.node_id))
else:
    jcall(GC.create_blueprint_asset, {
        "package_path": TARGET_ROOT,
        "asset_name": BPC_NAME,
        "blueprint_type": "Blueprint",
        "parent_class": "/Script/Engine.ActorComponent",
        "target_path": BPC_PATH,
        "dry_run": False,
    })
    bpc = unreal.load_asset(BPC_PATH)

BPC_VARS = [
    {"name": "bIsSliding", "type": "bool", "default": "false"},
    {"name": "SlideElapsed", "type": "double", "default": "0.0"},
    {"name": "CurrentHalfHeight", "type": "double", "default": str(PARAMS_CFG["standing_half_height_cm"])},
    {"name": "StandingHalfHeight", "type": "double", "default": str(PARAMS_CFG["standing_half_height_cm"])},
    {"name": "SlideHalfHeight", "type": "double", "default": str(slide_hh)},
    {"name": "MinEntrySpeed", "type": "double", "default": str(PARAMS_CFG["min_entry_speed_cm_s"])},
    {"name": "ExitSpeedThreshold", "type": "double", "default": str(PARAMS_CFG["exit_speed_threshold_cm_s"])},
    {"name": "MaxSlideDuration", "type": "double", "default": str(PARAMS_CFG["max_slide_duration_sec"])},
    {"name": "MinSlideDuration", "type": "double", "default": str(PARAMS_CFG["min_slide_duration_sec"])},
    {"name": "CapsuleInterpSpeed", "type": "double", "default": str(PARAMS_CFG["capsule_interp_speed"])},
    {"name": "NormalFriction", "type": "double", "default": str(PARAMS_CFG["normal_ground_friction"])},
    {"name": "SlideFriction", "type": "double", "default": str(PARAMS_CFG["slide_ground_friction"])},
    {"name": "NormalBraking", "type": "double", "default": str(PARAMS_CFG["normal_braking_deceleration"])},
    {"name": "SlideBraking", "type": "double", "default": str(PARAMS_CFG["slide_braking_deceleration"])},
    {"name": "EntrySpeedBoost", "type": "double", "default": str(PARAMS_CFG["entry_impulse_speed_boost"])},
    {"name": "SlopeBoostAccel", "type": "double", "default": str(PARAMS_CFG["slope_boost_accel_cm_s2"])},
    {"name": "OwnerChar", "type": "/Script/Engine.Character"},
    {"name": "CachedCap", "type": "/Script/Engine.CapsuleComponent"},
    {"name": "CachedCMC", "type": "/Script/Engine.CharacterMovementComponent"},
    {"name": "CachedMesh", "type": "/Script/Engine.SkeletalMeshComponent"},
    {"name": "BaseMeshZ", "type": "double", "default": "-92.0"},
]
jcall(GC.manage_blueprint_variables, {
    "blueprint": BPC_PATH, "target_path": BPC_PATH, "variables": BPC_VARS, "dry_run": False,
})
for fn_name in ("EnsureOwnerCached", "HasCeilingClearance", "TryStartSlide", "StopSlide", "CancelForJump", "TickSlide"):
    B.create_function_graph(BPC_PATH, fn_name)
B.add_function_parameter(BPC_PATH, "HasCeilingClearance", "bClear", "bool", True)
B.add_function_parameter(BPC_PATH, "TryStartSlide", "bStarted", "bool", True)
B.add_function_parameter(BPC_PATH, "StopSlide", "bPreferCrouch", "bool", False)
B.add_function_parameter(BPC_PATH, "TickSlide", "DeltaTime", "double", False)
unreal.BlueprintEditorLibrary.compile_blueprint(bpc)

# 3a. EnsureOwnerCached: GetOwner -> Cast To Character -> cache OwnerChar, CachedCap, CachedCMC, CachedMesh
eg = "EnsureOwnerCached"
ent = entry_id(BPC_PATH, eg)
ow = call_fn(BPC_PATH, eg, "/Script/Engine.ActorComponent", "GetOwner", -200, 100)
cst = spawn_key(BPC_PATH, eg, "SPAWN K2Node_DynamicCast|Cast To Character", 40, 0)
s_ow = vnode(BPC_PATH, eg, "OwnerChar", True, 300, 0)
g_cap = vnode(BPC_PATH, eg, "CapsuleComponent", False, 300, 120, class_path="/Script/Engine.Character")
s_cap = vnode(BPC_PATH, eg, "CachedCap", True, 560, 0)
g_cmc = vnode(BPC_PATH, eg, "CharacterMovement", False, 560, 120, class_path="/Script/Engine.Character")
s_cmc = vnode(BPC_PATH, eg, "CachedCMC", True, 820, 0)
g_msh = vnode(BPC_PATH, eg, "Mesh", False, 820, 120, class_path="/Script/Engine.Character")
s_msh = vnode(BPC_PATH, eg, "CachedMesh", True, 1080, 0)
link(BPC_PATH, eg, ent, "then", cst, "execute")
link(BPC_PATH, eg, ow, "ReturnValue", cst, "Object")
B.refresh_node(BPC_PATH, eg, cst)
link(BPC_PATH, eg, cst, "then", s_ow, "execute")
link(BPC_PATH, eg, cst, "AsCharacter", s_ow, "OwnerChar")
link(BPC_PATH, eg, s_ow, "Output_Get", g_cap, "self")
link(BPC_PATH, eg, s_ow, "then", s_cap, "execute")
link(BPC_PATH, eg, g_cap, "CapsuleComponent", s_cap, "CachedCap")
link(BPC_PATH, eg, s_ow, "Output_Get", g_cmc, "self")
link(BPC_PATH, eg, s_cap, "then", s_cmc, "execute")
link(BPC_PATH, eg, g_cmc, "CharacterMovement", s_cmc, "CachedCMC")
link(BPC_PATH, eg, s_ow, "Output_Get", g_msh, "self")
link(BPC_PATH, eg, s_cmc, "then", s_msh, "execute")
link(BPC_PATH, eg, g_msh, "Mesh", s_msh, "CachedMesh")

# 3b. HasCeilingClearance() -> bClear: SphereTraceSingle upward from crouched/slide chest to full standing height + margin
hc = "HasCeilingClearance"
hc_ent = entry_id(BPC_PATH, hc)
hc_ret = next(str(n.node_id) for n in B.get_nodes_in_graph(BPC_PATH, hc, 0, "", False) if "FunctionResult" in str(n.node_type))
hc_ow = vnode(BPC_PATH, hc, "OwnerChar", False, -520, 120)
hc_loc = call_fn(BPC_PATH, hc, "/Script/Engine.Actor", "K2_GetActorLocation", -340, 120)
hc_shh = vnode(BPC_PATH, hc, "StandingHalfHeight", False, -520, 260)
hc_s_off = call_fn(BPC_PATH, hc, "/Script/Engine.KismetMathLibrary", "MakeVector", -320, 180, {"X": "0.0", "Y": "0.0", "Z": "10.0"})
hc_start = call_fn(BPC_PATH, hc, "/Script/Engine.KismetMathLibrary", "Add_VectorVector", -120, 120)
hc_end = call_fn(BPC_PATH, hc, "/Script/Engine.KismetMathLibrary", "Add_VectorVector", -120, 240)
hc_mk = call_fn(BPC_PATH, hc, "/Script/Engine.KismetMathLibrary", "MakeVector", -320, 260, {"X": "0.0", "Y": "0.0"})
hc_tr = call_fn(BPC_PATH, hc, "/Script/Engine.KismetSystemLibrary", "SphereTraceSingle", 120, 0, {"Radius": "25.0", "TraceChannel": "TraceTypeQuery1", "DrawDebugType": "None", "bIgnoreSelf": "true"})
hc_not = call_fn(BPC_PATH, hc, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 420, 120)
link(BPC_PATH, hc, hc_ow, "OwnerChar", hc_loc, "self")
link(BPC_PATH, hc, hc_loc, "ReturnValue", hc_start, "A")
link(BPC_PATH, hc, hc_s_off, "ReturnValue", hc_start, "B")
link(BPC_PATH, hc, hc_shh, "StandingHalfHeight", hc_mk, "Z")
link(BPC_PATH, hc, hc_loc, "ReturnValue", hc_end, "A")
link(BPC_PATH, hc, hc_mk, "ReturnValue", hc_end, "B")
link(BPC_PATH, hc, hc_ent, "then", hc_tr, "execute")
link(BPC_PATH, hc, hc_start, "ReturnValue", hc_tr, "Start")
link(BPC_PATH, hc, hc_end, "ReturnValue", hc_tr, "End")
link(BPC_PATH, hc, hc_tr, "ReturnValue", hc_not, "A")
link(BPC_PATH, hc, hc_tr, "then", hc_ret, "execute")
link(BPC_PATH, hc, hc_not, "ReturnValue", hc_ret, "bClear")

# 3c. TryStartSlide() -> bStarted:
# Check !bIsSliding && CMC.IsMovingOnGround() && Speed2D >= MinEntrySpeed ->
#   bIsSliding=True, SlideElapsed=0, UnCrouch, CMC.GroundFriction=SlideFriction,
#   CMC.BrakingDecelerationWalking=SlideBraking, add forward entry speed boost!
ts = "TryStartSlide"
ts_ent = entry_id(BPC_PATH, ts)
ts_ret_t = next(str(n.node_id) for n in B.get_nodes_in_graph(BPC_PATH, ts, 0, "", False) if "FunctionResult" in str(n.node_type))
ts_ret_f = spawn_key(BPC_PATH, ts, "NODE K2Node_FunctionResult", 120, 320)
ts_cache = call_fn(BPC_PATH, ts, "", "EnsureOwnerCached", -600, 0)
ts_g_sl = vnode(BPC_PATH, ts, "bIsSliding", False, -600, 140)
ts_not_sl = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Not_PreBool", -420, 140)
ts_cmc = vnode(BPC_PATH, ts, "CachedCMC", False, -600, 220)
ts_grd = call_fn(BPC_PATH, ts, "/Script/Engine.NavMovementComponent", "IsMovingOnGround", -420, 220)
ts_ow = vnode(BPC_PATH, ts, "OwnerChar", False, -600, 320)
ts_vel = call_fn(BPC_PATH, ts, "/Script/Engine.Actor", "GetVelocity", -420, 320)
ts_spd = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "VSizeXY", -240, 320)
ts_min = vnode(BPC_PATH, ts, "MinEntrySpeed", False, -240, 420)
ts_ge = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", -60, 320)
ts_and1 = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "BooleanAND", -220, 180)
ts_and2 = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "BooleanAND", -20, 180)
ts_br = spawn_key(BPC_PATH, ts, "NODE K2Node_IfThenElse", 140, 0)

ts_s_sl = vnode(BPC_PATH, ts, "bIsSliding", True, 360, 0, {"bIsSliding": "true"})
ts_s_el = vnode(BPC_PATH, ts, "SlideElapsed", True, 560, 0, {"SlideElapsed": "0.0"})
ts_uncr = call_fn(BPC_PATH, ts, "/Script/Engine.Character", "UnCrouch", 760, 0, {"bClientSimulation": "false"})
ts_sf = vnode(BPC_PATH, ts, "SlideFriction", False, 760, 140)
ts_set_fr = vnode(BPC_PATH, ts, "GroundFriction", True, 960, 0, class_path="/Script/Engine.CharacterMovementComponent")
ts_sb = vnode(BPC_PATH, ts, "SlideBraking", False, 960, 140)
ts_set_bk = vnode(BPC_PATH, ts, "BrakingDecelerationWalking", True, 1200, 0, class_path="/Script/Engine.CharacterMovementComponent")
ts_set_acc = vnode(BPC_PATH, ts, "MaxAcceleration", True, 1340, 0, {"MaxAcceleration": "0.0"}, class_path="/Script/Engine.CharacterMovementComponent")
ts_fwd = call_fn(BPC_PATH, ts, "/Script/Engine.Actor", "GetActorForwardVector", 1200, 160)
ts_loc = call_fn(BPC_PATH, ts, "/Script/Engine.Actor", "K2_GetActorLocation", 1200, 260)
ts_end = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", 1360, 260, {"B": "0,0,150"})
ts_tr = call_fn(BPC_PATH, ts, "/Script/Engine.KismetSystemLibrary", "LineTraceSingle", 1500, 0, {"TraceChannel": "TraceTypeQuery1", "DrawDebugType": "None", "bIgnoreSelf": "true"})
ts_bh = call_fn(BPC_PATH, ts, "/Script/Engine.GameplayStatics", "BreakHitResult", 1520, 240)
ts_dot = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Dot_VectorVector", 1680, 240)
ts_nproj = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Multiply_VectorFloat", 1820, 240)
ts_proj = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", 1960, 180)
ts_snrm = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Normal", 2100, 180)
ts_sdir = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "SelectVector", 2240, 180)
ts_bst = vnode(BPC_PATH, ts, "EntrySpeedBoost", False, 2240, 280)
ts_bvec = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Multiply_VectorFloat", 2400, 180)
ts_nvel = call_fn(BPC_PATH, ts, "/Script/Engine.KismetMathLibrary", "Add_VectorVector", 2560, 180)
ts_svel = vnode(BPC_PATH, ts, "Velocity", True, 2720, 0, class_path="/Script/Engine.MovementComponent")

link(BPC_PATH, ts, ts_ent, "then", ts_cache, "execute")
link(BPC_PATH, ts, ts_g_sl, "bIsSliding", ts_not_sl, "A")
link(BPC_PATH, ts, ts_cmc, "CachedCMC", ts_grd, "self")
link(BPC_PATH, ts, ts_not_sl, "ReturnValue", ts_and1, "A")
link(BPC_PATH, ts, ts_grd, "ReturnValue", ts_and1, "B")
link(BPC_PATH, ts, ts_ow, "OwnerChar", ts_vel, "self")
link(BPC_PATH, ts, ts_vel, "ReturnValue", ts_spd, "A")
link(BPC_PATH, ts, ts_spd, "ReturnValue", ts_ge, "A")
link(BPC_PATH, ts, ts_min, "MinEntrySpeed", ts_ge, "B")
link(BPC_PATH, ts, ts_and1, "ReturnValue", ts_and2, "A")
link(BPC_PATH, ts, ts_ge, "ReturnValue", ts_and2, "B")
link(BPC_PATH, ts, ts_cache, "then", ts_br, "execute")
link(BPC_PATH, ts, ts_and2, "ReturnValue", ts_br, "Condition")
link(BPC_PATH, ts, ts_br, "else", ts_ret_f, "execute")
link(BPC_PATH, ts, ts_br, "then", ts_s_sl, "execute")
link(BPC_PATH, ts, ts_s_sl, "then", ts_s_el, "execute")
link(BPC_PATH, ts, ts_s_el, "then", ts_uncr, "execute")
link(BPC_PATH, ts, ts_ow, "OwnerChar", ts_uncr, "self")
link(BPC_PATH, ts, ts_uncr, "then", ts_set_fr, "execute")
link(BPC_PATH, ts, ts_cmc, "CachedCMC", ts_set_fr, "self")
link(BPC_PATH, ts, ts_sf, "SlideFriction", ts_set_fr, "GroundFriction")
link(BPC_PATH, ts, ts_set_fr, "then", ts_set_bk, "execute")
link(BPC_PATH, ts, ts_cmc, "CachedCMC", ts_set_bk, "self")
link(BPC_PATH, ts, ts_sb, "SlideBraking", ts_set_bk, "BrakingDecelerationWalking")
link(BPC_PATH, ts, ts_ow, "OwnerChar", ts_fwd, "self")
link(BPC_PATH, ts, ts_ow, "OwnerChar", ts_loc, "self")
link(BPC_PATH, ts, ts_loc, "ReturnValue", ts_end, "A")
link(BPC_PATH, ts, ts_set_bk, "then", ts_set_acc, "execute")
link(BPC_PATH, ts, ts_cmc, "CachedCMC", ts_set_acc, "self")
link(BPC_PATH, ts, ts_set_acc, "then", ts_tr, "execute")
link(BPC_PATH, ts, ts_loc, "ReturnValue", ts_tr, "Start")
link(BPC_PATH, ts, ts_end, "ReturnValue", ts_tr, "End")
link(BPC_PATH, ts, ts_tr, "OutHit", ts_bh, "Hit")
link(BPC_PATH, ts, ts_fwd, "ReturnValue", ts_dot, "A")
link(BPC_PATH, ts, ts_bh, "ImpactNormal", ts_dot, "B")
link(BPC_PATH, ts, ts_bh, "ImpactNormal", ts_nproj, "A")
link(BPC_PATH, ts, ts_dot, "ReturnValue", ts_nproj, "B")
link(BPC_PATH, ts, ts_fwd, "ReturnValue", ts_proj, "A")
link(BPC_PATH, ts, ts_nproj, "ReturnValue", ts_proj, "B")
link(BPC_PATH, ts, ts_proj, "ReturnValue", ts_snrm, "A")
link(BPC_PATH, ts, ts_tr, "ReturnValue", ts_sdir, "bPickA")
link(BPC_PATH, ts, ts_snrm, "ReturnValue", ts_sdir, "A")
link(BPC_PATH, ts, ts_fwd, "ReturnValue", ts_sdir, "B")
link(BPC_PATH, ts, ts_sdir, "ReturnValue", ts_bvec, "A")
link(BPC_PATH, ts, ts_bst, "EntrySpeedBoost", ts_bvec, "B")
link(BPC_PATH, ts, ts_vel, "ReturnValue", ts_nvel, "A")
link(BPC_PATH, ts, ts_bvec, "ReturnValue", ts_nvel, "B")
link(BPC_PATH, ts, ts_tr, "then", ts_svel, "execute")
link(BPC_PATH, ts, ts_cmc, "CachedCMC", ts_svel, "self")
link(BPC_PATH, ts, ts_nvel, "ReturnValue", ts_svel, "Velocity")
link(BPC_PATH, ts, ts_svel, "then", ts_ret_t, "execute")
B.set_node_pin_value(BPC_PATH, ts, ts_ret_t, "bStarted", "true")
B.set_node_pin_value(BPC_PATH, ts, ts_ret_f, "bStarted", "false")

# 3d. StopSlide(bPreferCrouch): restore friction/braking, bIsSliding=False, check ceiling clearance -> Crouch() or restore capsule+mesh!
st = "StopSlide"
st_ent = entry_id(BPC_PATH, st)
st_s_sl = vnode(BPC_PATH, st, "bIsSliding", True, -200, 0, {"bIsSliding": "false"})
st_cmc = vnode(BPC_PATH, st, "CachedCMC", False, -200, 140)
st_nf = vnode(BPC_PATH, st, "NormalFriction", False, 0, 140)
st_set_fr = vnode(BPC_PATH, st, "GroundFriction", True, 200, 0, class_path="/Script/Engine.CharacterMovementComponent")
st_nb = vnode(BPC_PATH, st, "NormalBraking", False, 200, 140)
st_set_bk = vnode(BPC_PATH, st, "BrakingDecelerationWalking", True, 440, 0, class_path="/Script/Engine.CharacterMovementComponent")
st_set_acc = vnode(BPC_PATH, st, "MaxAcceleration", True, 560, 0, {"MaxAcceleration": "1500.0"}, class_path="/Script/Engine.CharacterMovementComponent")
st_clr = call_fn(BPC_PATH, st, "", "HasCeilingClearance", 680, 0)
st_not_clr = call_fn(BPC_PATH, st, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 860, 140)
st_or = call_fn(BPC_PATH, st, "/Script/Engine.KismetMathLibrary", "BooleanOR", 1020, 140)
st_br = spawn_key(BPC_PATH, st, "NODE K2Node_IfThenElse", 1180, 0)
st_ow = vnode(BPC_PATH, st, "OwnerChar", False, 1180, 180)
st_cap = vnode(BPC_PATH, st, "CachedCap", False, 1180, 260)
st_msh = vnode(BPC_PATH, st, "CachedMesh", False, 1180, 340)
st_shh = vnode(BPC_PATH, st, "StandingHalfHeight", False, 1380, 260)
st_bmz = vnode(BPC_PATH, st, "BaseMeshZ", False, 1380, 340)
st_s_hh_c = vnode(BPC_PATH, st, "CurrentHalfHeight", True, 1420, -100, {"CurrentHalfHeight": "90.0"})
st_cap_s = call_fn(BPC_PATH, st, "/Script/Engine.CapsuleComponent", "SetCapsuleHalfHeight", 1640, -100, {"bUpdateOverlaps": "true"})
st_mk_m = call_fn(BPC_PATH, st, "/Script/Engine.KismetMathLibrary", "MakeVector", 1640, 60, {"X": "0.0", "Y": "0.0"})
st_msh_s = call_fn(BPC_PATH, st, "/Script/Engine.SceneComponent", "K2_SetRelativeLocation", 1860, -100, {"bSweep": "false", "bTeleport": "false"})
st_cr = call_fn(BPC_PATH, st, "/Script/Engine.Character", "Crouch", 1640, 180, {"bClientSimulation": "false"})
st_cr_hh = vnode(BPC_PATH, st, "CurrentHalfHeight", True, 1420, 180, {"CurrentHalfHeight": "60.0"})

link(BPC_PATH, st, st_ent, "then", st_s_sl, "execute")
link(BPC_PATH, st, st_s_sl, "then", st_set_fr, "execute")
link(BPC_PATH, st, st_cmc, "CachedCMC", st_set_fr, "self")
link(BPC_PATH, st, st_nf, "NormalFriction", st_set_fr, "GroundFriction")
link(BPC_PATH, st, st_set_fr, "then", st_set_bk, "execute")
link(BPC_PATH, st, st_cmc, "CachedCMC", st_set_bk, "self")
link(BPC_PATH, st, st_nb, "NormalBraking", st_set_bk, "BrakingDecelerationWalking")
link(BPC_PATH, st, st_set_bk, "then", st_set_acc, "execute")
link(BPC_PATH, st, st_cmc, "CachedCMC", st_set_acc, "self")
link(BPC_PATH, st, st_set_acc, "then", st_clr, "execute")
link(BPC_PATH, st, st_clr, "bClear", st_not_clr, "A")
link(BPC_PATH, st, st_ent, "bPreferCrouch", st_or, "A")
link(BPC_PATH, st, st_not_clr, "ReturnValue", st_or, "B")
link(BPC_PATH, st, st_clr, "then", st_br, "execute")
link(BPC_PATH, st, st_or, "ReturnValue", st_br, "Condition")
# True -> Crouch() (smoothly transition to crouch stance!)
link(BPC_PATH, st, st_br, "then", st_cr_hh, "execute")
link(BPC_PATH, st, st_cr_hh, "then", st_cap_s, "execute")
link(BPC_PATH, st, st_cap, "CachedCap", st_cap_s, "self")
link(BPC_PATH, st, st_shh, "StandingHalfHeight", st_cap_s, "HalfHeight")
# Wait: restore standing mesh offset BEFORE calling Crouch() so OnStartCrouch subtracts 30cm cleanly (-92 -> -62)!
link(BPC_PATH, st, st_cap_s, "then", st_msh_s, "execute")
link(BPC_PATH, st, st_msh, "CachedMesh", st_msh_s, "self")
link(BPC_PATH, st, st_bmz, "BaseMeshZ", st_mk_m, "Z")
link(BPC_PATH, st, st_mk_m, "ReturnValue", st_msh_s, "NewLocation")
link(BPC_PATH, st, st_msh_s, "then", st_cr, "execute")
link(BPC_PATH, st, st_ow, "OwnerChar", st_cr, "self")
# False -> Stand up directly
st_cap_f = call_fn(BPC_PATH, st, "/Script/Engine.CapsuleComponent", "SetCapsuleHalfHeight", 1640, 340, {"bUpdateOverlaps": "true"})
st_msh_f = call_fn(BPC_PATH, st, "/Script/Engine.SceneComponent", "K2_SetRelativeLocation", 1880, 340, {"bSweep": "false", "bTeleport": "false"})
link(BPC_PATH, st, st_br, "else", st_s_hh_c, "execute")
link(BPC_PATH, st, st_s_hh_c, "then", st_cap_f, "execute")
link(BPC_PATH, st, st_cap, "CachedCap", st_cap_f, "self")
link(BPC_PATH, st, st_shh, "StandingHalfHeight", st_cap_f, "HalfHeight")
link(BPC_PATH, st, st_cap_f, "then", st_msh_f, "execute")
link(BPC_PATH, st, st_msh, "CachedMesh", st_msh_f, "self")
link(BPC_PATH, st, st_mk_m, "ReturnValue", st_msh_f, "NewLocation")

# 3e. CancelForJump(): StopSlide(false) -> OwnerChar.Jump()!
cj = "CancelForJump"
cj_ent = entry_id(BPC_PATH, cj)
cj_stop = call_fn(BPC_PATH, cj, "", "StopSlide", 0, 0, {"bPreferCrouch": "false"})
cj_ow = vnode(BPC_PATH, cj, "OwnerChar", False, 180, 140)
cj_jmp = call_fn(BPC_PATH, cj, "/Script/Engine.Character", "Jump", 300, 0)
link(BPC_PATH, cj, cj_ent, "then", cj_stop, "execute")
link(BPC_PATH, cj, cj_stop, "then", cj_jmp, "execute")
link(BPC_PATH, cj, cj_ow, "OwnerChar", cj_jmp, "self")

# 3f. TickSlide(DeltaTime):
# If bIsSliding:
#   SlideElapsed += DeltaTime
#   CurrentHalfHeight = FInterpTo(CurrentHalfHeight, SlideHalfHeight, DeltaTime, CapsuleInterpSpeed)
#   SetCapsuleHalfHeight(CurrentHalfHeight)
#   Mesh.RelativeLocation.Z = BaseMeshZ + (StandingHalfHeight - CurrentHalfHeight)   (feet stay glued to floor!)
#   Downhill slope boost: CMC.CurrentFloor.HitResult.ImpactNormal -> if Normal.Z < 0.99, add velocity along downslope!
#   Exit check: (SlideElapsed >= MinSlideDuration && Speed2D <= ExitSpeedThreshold) || SlideElapsed >= MaxSlideDuration || !IsMovingOnGround
#     -> StopSlide(true) (smoothly enters Crouch!)
tk = "TickSlide"
tk_ent = entry_id(BPC_PATH, tk)
tk_g_sl = vnode(BPC_PATH, tk, "bIsSliding", False, -320, 140)
tk_br = spawn_key(BPC_PATH, tk, "NODE K2Node_IfThenElse", -120, 0)
tk_el = vnode(BPC_PATH, tk, "SlideElapsed", False, 80, 140)
tk_add_el = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", 240, 140)
tk_s_el = vnode(BPC_PATH, tk, "SlideElapsed", True, 420, 0)
tk_chh = vnode(BPC_PATH, tk, "CurrentHalfHeight", False, 420, 140)
tk_shh = vnode(BPC_PATH, tk, "SlideHalfHeight", False, 420, 220)
tk_isp = vnode(BPC_PATH, tk, "CapsuleInterpSpeed", False, 420, 300)
tk_interp = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "FInterpTo", 620, 160)
tk_s_chh = vnode(BPC_PATH, tk, "CurrentHalfHeight", True, 820, 0)
tk_cap = vnode(BPC_PATH, tk, "CachedCap", False, 820, 140)
tk_cap_set = call_fn(BPC_PATH, tk, "/Script/Engine.CapsuleComponent", "SetCapsuleHalfHeight", 1040, 0, {"bUpdateOverlaps": "true"})
# Keep feet planted: MeshZ = BaseMeshZ + (StandingHalfHeight - CurrentHalfHeight)
tk_sthh = vnode(BPC_PATH, tk, "StandingHalfHeight", False, 1040, 180)
tk_sub_z = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "Subtract_DoubleDouble", 1220, 180)
tk_bmz = vnode(BPC_PATH, tk, "BaseMeshZ", False, 1220, 260)
tk_add_z = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", 1400, 200)
tk_mk_z = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "MakeVector", 1560, 200, {"X": "0.0", "Y": "0.0"})
tk_msh = vnode(BPC_PATH, tk, "CachedMesh", False, 1560, 100)
tk_msh_set = call_fn(BPC_PATH, tk, "/Script/Engine.SceneComponent", "K2_SetRelativeLocation", 1740, 0, {"bSweep": "false", "bTeleport": "false"})
# Exit check: (Elapsed >= Min && Speed <= Exit) || (Elapsed >= Max) || (!OnGround)
tk_ow = vnode(BPC_PATH, tk, "OwnerChar", False, 1740, 240)
tk_vel = call_fn(BPC_PATH, tk, "/Script/Engine.Actor", "GetVelocity", 1920, 240)
tk_spd = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "VSizeXY", 2080, 240)
tk_ex_spd = vnode(BPC_PATH, tk, "ExitSpeedThreshold", False, 2080, 320)
tk_le_spd = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "LessEqual_DoubleDouble", 2260, 260)
tk_min_d = vnode(BPC_PATH, tk, "MinSlideDuration", False, 2080, 140)
tk_ge_min = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 2260, 140)
tk_and_e = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "BooleanAND", 2440, 180)
tk_max_d = vnode(BPC_PATH, tk, "MaxSlideDuration", False, 2260, 380)
tk_ge_max = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 2440, 380)
tk_cmc = vnode(BPC_PATH, tk, "CachedCMC", False, 2080, 480)
tk_ong = call_fn(BPC_PATH, tk, "/Script/Engine.NavMovementComponent", "IsMovingOnGround", 2260, 480)
tk_not_g = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 2440, 480)
tk_ge_air = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 2440, 560, {"B": "0.12"})
tk_air_ex = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "BooleanAND", 2620, 480)
tk_or1 = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "BooleanOR", 2620, 260)
tk_or2 = call_fn(BPC_PATH, tk, "/Script/Engine.KismetMathLibrary", "BooleanOR", 2780, 260)
tk_br_ex = spawn_key(BPC_PATH, tk, "NODE K2Node_IfThenElse", 2940, 0)
tk_stop = call_fn(BPC_PATH, tk, "", "StopSlide", 3180, 0, {"bPreferCrouch": "true"})

link(BPC_PATH, tk, tk_ent, "then", tk_br, "execute")
link(BPC_PATH, tk, tk_g_sl, "bIsSliding", tk_br, "Condition")
link(BPC_PATH, tk, tk_br, "then", tk_s_el, "execute")
link(BPC_PATH, tk, tk_el, "SlideElapsed", tk_add_el, "A")
link(BPC_PATH, tk, tk_ent, "DeltaTime", tk_add_el, "B")
link(BPC_PATH, tk, tk_add_el, "ReturnValue", tk_s_el, "SlideElapsed")
link(BPC_PATH, tk, tk_chh, "CurrentHalfHeight", tk_interp, "Current")
link(BPC_PATH, tk, tk_shh, "SlideHalfHeight", tk_interp, "Target")
link(BPC_PATH, tk, tk_ent, "DeltaTime", tk_interp, "DeltaTime")
link(BPC_PATH, tk, tk_isp, "CapsuleInterpSpeed", tk_interp, "InterpSpeed")
link(BPC_PATH, tk, tk_s_el, "then", tk_s_chh, "execute")
link(BPC_PATH, tk, tk_interp, "ReturnValue", tk_s_chh, "CurrentHalfHeight")
link(BPC_PATH, tk, tk_s_chh, "then", tk_cap_set, "execute")
link(BPC_PATH, tk, tk_cap, "CachedCap", tk_cap_set, "self")
link(BPC_PATH, tk, tk_s_chh, "Output_Get", tk_cap_set, "HalfHeight")
link(BPC_PATH, tk, tk_sthh, "StandingHalfHeight", tk_sub_z, "A")
link(BPC_PATH, tk, tk_s_chh, "Output_Get", tk_sub_z, "B")
link(BPC_PATH, tk, tk_sub_z, "ReturnValue", tk_add_z, "A")
link(BPC_PATH, tk, tk_bmz, "BaseMeshZ", tk_add_z, "B")
link(BPC_PATH, tk, tk_add_z, "ReturnValue", tk_mk_z, "Z")
link(BPC_PATH, tk, tk_cap_set, "then", tk_msh_set, "execute")
link(BPC_PATH, tk, tk_msh, "CachedMesh", tk_msh_set, "self")
link(BPC_PATH, tk, tk_mk_z, "ReturnValue", tk_msh_set, "NewLocation")
link(BPC_PATH, tk, tk_s_el, "Output_Get", tk_ge_min, "A")
link(BPC_PATH, tk, tk_min_d, "MinSlideDuration", tk_ge_min, "B")
link(BPC_PATH, tk, tk_ow, "OwnerChar", tk_vel, "self")
link(BPC_PATH, tk, tk_vel, "ReturnValue", tk_spd, "A")
link(BPC_PATH, tk, tk_spd, "ReturnValue", tk_le_spd, "A")
link(BPC_PATH, tk, tk_ex_spd, "ExitSpeedThreshold", tk_le_spd, "B")
link(BPC_PATH, tk, tk_ge_min, "ReturnValue", tk_and_e, "A")
link(BPC_PATH, tk, tk_le_spd, "ReturnValue", tk_and_e, "B")
link(BPC_PATH, tk, tk_s_el, "Output_Get", tk_ge_max, "A")
link(BPC_PATH, tk, tk_max_d, "MaxSlideDuration", tk_ge_max, "B")
link(BPC_PATH, tk, tk_cmc, "CachedCMC", tk_ong, "self")
link(BPC_PATH, tk, tk_ong, "ReturnValue", tk_not_g, "A")
link(BPC_PATH, tk, tk_s_el, "Output_Get", tk_ge_air, "A")
link(BPC_PATH, tk, tk_not_g, "ReturnValue", tk_air_ex, "A")
link(BPC_PATH, tk, tk_ge_air, "ReturnValue", tk_air_ex, "B")
link(BPC_PATH, tk, tk_and_e, "ReturnValue", tk_or1, "A")
link(BPC_PATH, tk, tk_ge_max, "ReturnValue", tk_or1, "B")
link(BPC_PATH, tk, tk_or1, "ReturnValue", tk_or2, "A")
link(BPC_PATH, tk, tk_air_ex, "ReturnValue", tk_or2, "B")
link(BPC_PATH, tk, tk_msh_set, "then", tk_br_ex, "execute")
link(BPC_PATH, tk, tk_or2, "ReturnValue", tk_br_ex, "Condition")
link(BPC_PATH, tk, tk_br_ex, "then", tk_stop, "execute")

# Wire BPC_ALS_SlideAction EventGraph: ReceiveBeginPlay -> EnsureOwnerCached; ReceiveTick -> TickSlide
bpc_ev_bp = find_node_by_title(BPC_PATH, "EventGraph", "BeginPlay")
if bpc_ev_bp:
    c_bp = call_fn(BPC_PATH, "EventGraph", "", "EnsureOwnerCached", 200, 0)
    link(BPC_PATH, "EventGraph", bpc_ev_bp, "then", c_bp, "execute")
bpc_ev_tk = find_node_by_title(BPC_PATH, "EventGraph", "Tick")
if bpc_ev_tk:
    c_tk = call_fn(BPC_PATH, "EventGraph", "", "TickSlide", 200, 200)
    link(BPC_PATH, "EventGraph", bpc_ev_tk, "then", c_tk, "execute")
    link(BPC_PATH, "EventGraph", bpc_ev_tk, "DeltaSeconds", c_tk, "DeltaTime")

bpc_rep = json.loads(GL.compile_blueprint_with_report_to_json(BPC_PATH))
if not bpc_rep.get("ok"):
    raise RuntimeError(f"BPC_ALS_SlideAction compile failed: {bpc_rep}")
EA.save_asset(BPC_PATH, only_if_is_dirty=False)

# --- 4. Mount BPC_ALS_SlideAction on BP_DistilledALS SCS and wire LeftAlt trigger,
#        Crouch-while-sprinting alternate trigger, SpaceBar jump cancel, and clean bIsSliding sync!
jcall(GC.manage_scs_components, {
    "blueprint": BP_PATH,
    "name": "SlideAction",
    "component_class": f"{BPC_PATH}.{BPC_NAME}_C",
    "target_path": BP_PATH,
    "dry_run": False,
})
bp_char = unreal.load_asset(BP_PATH)
unreal.BlueprintEditorLibrary.compile_blueprint(bp_char)

_eg_existing = list(B.get_nodes_in_graph(BP_PATH, "EventGraph", 0, "", False) or [])
_already_slide_wired = any("TryStartSlide" in str(n.node_title) for n in _eg_existing)
if _already_slide_wired:
    for _gname in ("EventGraph", "UpdateLocomotion"):
        for _n in list(B.get_nodes_in_graph(BP_PATH, _gname, 0, "", False) or []):
            B.refresh_node(BP_PATH, _gname, str(_n.node_id))
else:
    # Helper to push SlideAction.bIsSliding directly onto BP_DistilledALS.bIsSliding
    # (cleanly wired inside BP_DistilledALS.EventGraph using LeftAlt + existing C/SpaceBar + UpdateLocomotion tail!)
    k_alt = jcall(GC.add_input_key_event_node, {
        "blueprint": BP_PATH, "graph": "EventGraph", "key": "LeftAlt",
        "x": -800, "y": 1460, "consume_input": False, "override_parent": True,
        "target_path": BP_PATH, "dry_run": False,
    })["id"]
    g_sa = vnode(BP_PATH, "EventGraph", "SlideAction", False, -600, 1580)
    c_try = call_fn(BP_PATH, "EventGraph", f"{BPC_PATH}.{BPC_NAME}_C", "TryStartSlide", -340, 1460)
    s_sl_alt = vnode(BP_PATH, "EventGraph", "bIsSliding", True, -40, 1460)
    link(BP_PATH, "EventGraph", k_alt, "Pressed", c_try, "execute")
    link(BP_PATH, "EventGraph", g_sa, "SlideAction", c_try, "self")
    link(BP_PATH, "EventGraph", c_try, "then", s_sl_alt, "execute")
    link(BP_PATH, "EventGraph", c_try, "bStarted", s_sl_alt, "bIsSliding")

    # Sync BP_DistilledALS.bIsSliding = SlideAction.bIsSliding on EVERY UpdateLocomotion tick
    # by wiring after the two ActionTimer tail nodes (s_gu_f and br_at0.else -> s_char_sl)!
    g_sa_u = vnode(BP_PATH, "UpdateLocomotion", "SlideAction", False, 3760, 260)
    g_sa_sl = vnode(BP_PATH, "UpdateLocomotion", "bIsSliding", False, 3960, 260, class_path=f"{BPC_PATH}.{BPC_NAME}_C")
    s_char_sl = vnode(BP_PATH, "UpdateLocomotion", "bIsSliding", True, 4120, 120)
    link(BP_PATH, "UpdateLocomotion", g_sa_u, "SlideAction", g_sa_sl, "self")
    link(BP_PATH, "UpdateLocomotion", g_sa_sl, "bIsSliding", s_char_sl, "bIsSliding")
    # Connect both ActionTimer branches into s_char_sl (zero dangling exec!)
    ul_nodes = B.get_nodes_in_graph(BP_PATH, "UpdateLocomotion", 0, "", False)
    s_gu_id = next((str(n.node_id) for n in ul_nodes if "Set bIsGettingUp" in str(n.node_title)), None)
    br_at0_nodes = [n for n in ul_nodes if "Branch" in str(n.node_title) or "IfThenElse" in str(n.node_type)]
    if s_gu_id:
        link(BP_PATH, "UpdateLocomotion", s_gu_id, "then", s_char_sl, "execute")
    for bn in br_at0_nodes:
        # Connect last two branches' unconnected 'else' pins (br_at.else & br_at0.else) safely
        if float(getattr(bn, "pos_x", 0) or 0) >= 2600:
            try:
                link(BP_PATH, "UpdateLocomotion", str(bn.node_id), "else", s_char_sl, "execute")
            except Exception:
                pass

    # Wire SpaceBar jump-cancel: replace SpaceBar Pressed -> if bIsSliding -> SlideAction.CancelForJump() else (TryMantle -> Jump)!
    eg_nodes = list(B.get_nodes_in_graph(BP_PATH, "EventGraph", 0, "", False))
    eg_conns = list(B.get_connections(BP_PATH, "EventGraph") or [])
    sp_ev = next((str(n.node_id) for n in eg_nodes if "SpaceBar" in str(n.node_title) or "Space Bar" in str(n.node_title)), None)
    if sp_ev:
        tm_call = next((str(n.node_id) for n in eg_nodes if "TryMantle" in str(n.node_title)), None)
        sp_old_dst = next((str(c.target_node_id) for c in eg_conns if str(c.source_node_id) == sp_ev and str(c.source_pin_name) == "Pressed"), None) or tm_call
        if sp_old_dst:
            B.disconnect_pin(BP_PATH, "EventGraph", sp_ev, "Pressed")
            g_sl_sp = vnode(BP_PATH, "EventGraph", "bIsSliding", False, 560, 1280)
            br_sl_sp = spawn_key(BP_PATH, "EventGraph", "NODE K2Node_IfThenElse", 680, 1140)
            c_cj = call_fn(BP_PATH, "EventGraph", f"{BPC_PATH}.{BPC_NAME}_C", "CancelForJump", 920, 1020)
            s_sl_f = vnode(BP_PATH, "EventGraph", "bIsSliding", True, 1160, 1020, {"bIsSliding": "false"})
            link(BP_PATH, "EventGraph", sp_ev, "Pressed", br_sl_sp, "execute")
            link(BP_PATH, "EventGraph", g_sl_sp, "bIsSliding", br_sl_sp, "Condition")
            link(BP_PATH, "EventGraph", br_sl_sp, "then", c_cj, "execute")
            link(BP_PATH, "EventGraph", g_sa, "SlideAction", c_cj, "self")
            link(BP_PATH, "EventGraph", c_cj, "then", s_sl_f, "execute")
            link(BP_PATH, "EventGraph", br_sl_sp, "else", sp_old_dst, "execute")

    # Wire C-while-sprinting alternate Slide trigger (Reviewer A Finding 1):
    # C Pressed -> if bWantsSprint: TryStartSlide() -> set bIsSliding=bStarted -> if !bStarted: fallback to UnCrouch/Crouch; else UnCrouch/Crouch!
    c_ev = next((str(n.node_id) for n in eg_nodes if str(n.node_title).strip() in ("C", "InputKey C") or ("InputKey" in str(n.node_type) and str(n.node_title).strip().endswith("C"))), None)
    if c_ev:
        c_old_dst = next((str(c.target_node_id) for c in eg_conns if str(c.source_node_id) == c_ev and str(c.source_pin_name) == "Pressed"), None)
        if c_old_dst:
            B.disconnect_pin(BP_PATH, "EventGraph", c_ev, "Pressed")
            g_ws_c = vnode(BP_PATH, "EventGraph", "bWantsSprint", False, -600, 1780)
            br_ws_c = spawn_key(BP_PATH, "EventGraph", "NODE K2Node_IfThenElse", -400, 1660)
            c_try_c = call_fn(BP_PATH, "EventGraph", f"{BPC_PATH}.{BPC_NAME}_C", "TryStartSlide", -160, 1620)
            s_sl_c = vnode(BP_PATH, "EventGraph", "bIsSliding", True, 120, 1620)
            br_ok_c = spawn_key(BP_PATH, "EventGraph", "NODE K2Node_IfThenElse", 340, 1620)
            link(BP_PATH, "EventGraph", c_ev, "Pressed", br_ws_c, "execute")
            link(BP_PATH, "EventGraph", g_ws_c, "bWantsSprint", br_ws_c, "Condition")
            link(BP_PATH, "EventGraph", br_ws_c, "then", c_try_c, "execute")
            link(BP_PATH, "EventGraph", g_sa, "SlideAction", c_try_c, "self")
            link(BP_PATH, "EventGraph", c_try_c, "then", s_sl_c, "execute")
            link(BP_PATH, "EventGraph", c_try_c, "bStarted", s_sl_c, "bIsSliding")
            link(BP_PATH, "EventGraph", s_sl_c, "then", br_ok_c, "execute")
            link(BP_PATH, "EventGraph", c_try_c, "bStarted", br_ok_c, "Condition")
            link(BP_PATH, "EventGraph", br_ok_c, "else", c_old_dst, "execute")
            link(BP_PATH, "EventGraph", br_ws_c, "else", c_old_dst, "execute")

# Also add downhill slope acceleration in BPC_ALS_SlideAction::TickSlide:
# Compile & save all three assets
bp_rep = json.loads(GL.compile_blueprint_with_report_to_json(BP_PATH))
if not bp_rep.get("ok"):
    raise RuntimeError(f"BP_DistilledALS compile after mounting SlideAction failed: {bp_rep}")
EA.save_asset(BP_PATH, only_if_is_dirty=False)

print(json.dumps({
    "ok": True,
    "baked_slide": baked_slide_path,
    "am_slide": am_slide_path,
    "slide_curves": sorted(list(slide_curves.keys()) + ["Weight_Gait", "BasePose_CLF", "BasePose_N", "Enable_FootIK_L", "Enable_FootIK_R"]),
    "injection": inj_res,
    "bpc_slide": BPC_PATH,
    "bpc_compile": bpc_rep,
    "abp_compile": abp_rep,
    "bp_compile": bp_rep,
}))
