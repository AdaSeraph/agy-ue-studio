"""Stage 2b (In-Editor): Complete 100% engine-native K2 graph wiring & binding on ABP_DistilledGASP.

Wires zero-stub thread-safe/runtime K2 logic on /Game/_AnimBuild/DistilledGASP/ABP_DistilledGASP:
- Sets ChooserTable OutputObjectType on CHT_PoseSearchDatabases (PoseSearchDatabase) and CHT_Traversal (AnimMontage).
- Update_MotionMatching(Context, Node): EvaluateChooser(ALL_RESULTS) -> Set ValidDatabases -> SetDatabasesToSearch.
  Bound to AnimGraphNode_MotionMatching_0.UpdateFunction.
- Update_MotionMatching_PostSelection(Context, Node): GetMotionMatchingSearchResult -> BreakStruct ->
  CurrentSelectedAnim, CurrentSelectedDatabase, SearchCost, CurrentDatabaseTags.
  Bound to AnimGraphNode_MotionMatching_0.OnMotionMatchingStateUpdatedFunction.
- Update_EssentialValues(): reads Owner Pawn / BP_DistilledGASP / CMC to compute Velocity, Speed2D,
  Acceleration, LastNonZeroVelocity, bHasVelocity, bIsMoving, bIsStarting, bIsPivoting, bIsInAir,
  bIsCrouching, bIsSliding, bJustExitedSlide, bJustLandedLight/Heavy, TargetSpeed, GaitIndex,
  DesiredFacing, bIsTurnInPlace, bSteeringEnabled, LocomotionSpeed, MMBlendTime, OffsetRoot params.
- Update_Trajectory(): PoseSearchGenerateTransformTrajectory + HandleTransformTrajectoryWorldCollisions +
  GetTransformTrajectoryVelocity (past/current/future).
- EventGraph.BlueprintUpdateAnimation(DeltaTimeX): guards valid pawn owner, caches DeltaTime,
  calls Update_EssentialValues() and Update_Trajectory().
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
CH = unreal.AnimBuildChooserLibrary

ABP_PATH = f"{TARGET_ROOT}/ABP_DistilledGASP"
BP_CHAR_PATH = f"{TARGET_ROOT}/BP_DistilledGASP"
CHT_DB_PATH = f"{TARGET_ROOT}/Choosers/CHT_PoseSearchDatabases"
CHT_TR_PATH = f"{TARGET_ROOT}/Choosers/CHT_Traversal"

abp = unreal.load_asset(ABP_PATH)
cht_db = unreal.load_asset(CHT_DB_PATH)
cht_tr = unreal.load_asset(CHT_TR_PATH)

# --- 1. Set proper ChooserTable OutputObjectType so EvaluateChooser returns typed arrays!
cht_db.set_editor_property("output_object_type", unreal.PoseSearchDatabase)
CH.compile_chooser(cht_db)
EA.save_asset(CHT_DB_PATH, only_if_is_dirty=False)

cht_tr.set_editor_property("output_object_type", unreal.AnimMontage)
CH.compile_chooser(cht_tr)
EA.save_asset(CHT_TR_PATH, only_if_is_dirty=False)

def jcall(fn, payload):
    raw = fn(json.dumps(payload, ensure_ascii=False))
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"GaspCore call failed: {data}")
    return data

def link(graph, src, sp, dst, dp):
    raw = GC.spawn_and_wire_k2_nodes(json.dumps({
        "blueprint": ABP_PATH, "graph": graph,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": ABP_PATH, "dry_run": False,
    }, ensure_ascii=False))
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"Link failed [{graph}] {src}.{sp} -> {dst}.{dp}: {data}")
    return data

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
        try:
            _bp_c = unreal.load_asset(BP_CHAR_PATH)
            if _bp_c:
                unreal.BlueprintEditorLibrary.compile_blueprint(_bp_c)
            unreal.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous([TARGET_ROOT], True)
            nid = B.create_node_by_key(ABP_PATH, graph, key, x, y)
        except Exception:
            pass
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

# --- 2. Wire Update_MotionMatching(Context, Node)
um_g = "Update_MotionMatching"
if not (B.get_function_parameters(ABP_PATH, um_g) or []):
    B.add_function_parameter(ABP_PATH, um_g, "Context", "FAnimUpdateContext", False)
    B.add_function_parameter(ABP_PATH, um_g, "Node", "FAnimNodeReference", False)
if not (B.get_function_parameters(ABP_PATH, "Update_MotionMatching_PostSelection") or []):
    B.add_function_parameter(ABP_PATH, "Update_MotionMatching_PostSelection", "Context", "FAnimUpdateContext", False)
    B.add_function_parameter(ABP_PATH, "Update_MotionMatching_PostSelection", "Node", "FAnimNodeReference", False)
for fn_sig in (um_g, "Update_MotionMatching_PostSelection"):
    jcall(GC.configure_k2_function_signature, {
        "blueprint": ABP_PATH, "graph": fn_sig,
        "thread_safe": True,
        "param_flags": {
            "Context": {"const": True, "reference": True},
            "Node": {"const": True, "reference": True},
        },
        "target_path": ABP_PATH, "dry_run": False,
    })
clear_graph_non_entry(um_g)
um_ent = entry_id(um_g)
um_self = spawn_key(um_g, "NODE K2Node_Self", -220, 180)
um_eval = spawn_key(um_g, "SPAWN K2Node_EvaluateChooser2|Evaluate Chooser", 0, 0)
nd_eval = GL.find_graph_node(abp, um_g, um_eval)
if nd_eval:
    nd_eval.set_editor_property("chooser", cht_db)
    nd_eval.set_editor_property("mode", unreal.EvaluateChooserMode.ALL_RESULTS)
    GL.reconstruct_node(nd_eval)
um_set_dbs = vnode(um_g, "ValidDatabases", True, 360, 0)
um_conv = call_fn(um_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "ConvertToMotionMatchingNodePure", 280, 200)
um_set_search = call_fn(um_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "SetDatabasesToSearch", 680, 0, {
    "InterruptMode": "InterruptOnDatabaseChange",
})
link(um_g, um_ent, "then", um_eval, "execute")
link(um_g, um_self, "self", um_eval, "ABP_DistilledGASP_C")
link(um_g, um_eval, "execute", um_set_dbs, "execute")
link(um_g, um_eval, "Result", um_set_dbs, "ValidDatabases")
link(um_g, um_ent, "Node", um_conv, "Node")
link(um_g, um_set_dbs, "then", um_set_search, "execute")
link(um_g, um_conv, "MotionMatchingNode", um_set_search, "MotionMatchingNode")
link(um_g, um_set_dbs, "Output_Get", um_set_search, "Databases")

# --- 3. Wire Update_MotionMatching_PostSelection(Context, Node)
ps_g = "Update_MotionMatching_PostSelection"
clear_graph_non_entry(ps_g)
ps_ent = entry_id(ps_g)
ps_conv = call_fn(ps_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "ConvertToMotionMatchingNodePure", 0, 120)
ps_res = call_fn(ps_g, "/Script/PoseSearch.MotionMatchingAnimNodeLibrary", "GetMotionMatchingSearchResult", 280, 120)
ps_br = spawn_key(ps_g, "NODE K2Node_IfThenElse", 320, 0)
ps_brk = jcall(GC.add_k2_break_struct_node, {
    "blueprint": ABP_PATH, "graph": ps_g,
    "struct_path": "/Script/PoseSearch.PoseSearchBlueprintResult",
    "x": 560, "y": 140, "target_path": ABP_PATH, "dry_run": False,
})["id"]
# Inspect break struct pins to handle SelectedAnim vs SelectedAsset naming cleanly across UE 5.8
brk_node = GL.find_graph_node(abp, ps_g, ps_brk)
brk_pins = [str(s).split(":")[0] for s in GL.describe_pins(brk_node)]
anim_pin = next((p for p in brk_pins if "SelectedAnim" in p or "SelectedAsset" in p), "")
db_pin = next((p for p in brk_pins if "SelectedDatabase" in p), "")
cost_pin = next((p for p in brk_pins if "SearchCost" in p), "")

ps_cast_anim = spawn_key(ps_g, "SPAWN K2Node_DynamicCast|Cast To AnimationAsset", 720, 0)
ps_s_anim = vnode(ps_g, "CurrentSelectedAnim", True, 960, 0)
ps_s_db = vnode(ps_g, "CurrentSelectedDatabase", True, 1220, 0)
ps_s_cost = vnode(ps_g, "SearchCost", True, 1480, 0)
ps_tags = call_fn(ps_g, "/Script/PoseSearch.PoseSearchLibrary", "GetDatabaseTags", 1480, 140)
ps_s_tags = vnode(ps_g, "CurrentDatabaseTags", True, 1740, 0)

link(ps_g, ps_ent, "Node", ps_conv, "Node")
link(ps_g, ps_conv, "MotionMatchingNode", ps_res, "MotionMatchingNode")
link(ps_g, ps_ent, "then", ps_br, "execute")
link(ps_g, ps_res, "bIsResultValid", ps_br, "Condition")
link(ps_g, ps_res, "Result", ps_brk, "PoseSearchBlueprintResult")
link(ps_g, ps_br, "then", ps_cast_anim, "execute")
if anim_pin:
    link(ps_g, ps_brk, anim_pin, ps_cast_anim, "Object")
GL.reconstruct_node(GL.find_graph_node(abp, ps_g, ps_cast_anim))
link(ps_g, ps_cast_anim, "then", ps_s_anim, "execute")
link(ps_g, ps_cast_anim, "AsAnimation Asset", ps_s_anim, "CurrentSelectedAnim")
link(ps_g, ps_cast_anim, "CastFailed", ps_s_db, "execute")
link(ps_g, ps_s_anim, "then", ps_s_db, "execute")
if db_pin:
    link(ps_g, ps_brk, db_pin, ps_s_db, "CurrentSelectedDatabase")
link(ps_g, ps_s_db, "then", ps_s_cost, "execute")
if cost_pin:
    link(ps_g, ps_brk, cost_pin, ps_s_cost, "SearchCost")
link(ps_g, ps_s_db, "Output_Get", ps_tags, "Database")
link(ps_g, ps_s_cost, "then", ps_s_tags, "execute")
link(ps_g, ps_tags, "Tags", ps_s_tags, "CurrentDatabaseTags")

# Bind AnimGraphNode_MotionMatching_0 function slots!
jcall(GC.set_anim_node_function_binding, {
    "blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": "AnimGraphNode_MotionMatching_0",
    "binding_slot": "UpdateFunction", "function_name": "Update_MotionMatching",
    "target_path": ABP_PATH, "dry_run": False,
})
jcall(GC.set_anim_node_function_binding, {
    "blueprint": ABP_PATH, "graph": "AnimGraph", "node_id": "AnimGraphNode_MotionMatching_0",
    "binding_slot": "OnMotionMatchingStateUpdatedFunction", "function_name": "Update_MotionMatching_PostSelection",
    "target_path": ABP_PATH, "dry_run": False,
})

# --- 4. Wire Update_EssentialValues()
ev_g = "Update_EssentialValues"
clear_graph_non_entry(ev_g)
ev_ent = entry_id(ev_g)

ev_own = call_fn(ev_g, "/Script/Engine.AnimInstance", "TryGetPawnOwner", -600, 120)
ev_cast = B.create_node_by_key(ABP_PATH, ev_g, "SPAWN K2Node_DynamicCast|Cast To BP_DistilledGASP", -340, 0)
if not ev_cast:
    ev_cast = spawn_key(ev_g, "NODE K2Node_DynamicCast", -340, 0)
    B.configure_node(ABP_PATH, ev_g, ev_cast, "TargetType", f"{BP_CHAR_PATH}.BP_DistilledGASP_C")
    GL.reconstruct_node(GL.find_graph_node(abp, ev_g, ev_cast))
link(ev_g, ev_ent, "then", ev_cast, "execute")
link(ev_g, ev_own, "ReturnValue", ev_cast, "Object")
GL.reconstruct_node(GL.find_graph_node(abp, ev_g, ev_cast))

s_oc = vnode(ev_g, "OwnerCharacter", True, -60, 0)
link(ev_g, ev_cast, "then", s_oc, "execute")
link(ev_g, ev_cast, "AsBP Distilled GASP", s_oc, "OwnerCharacter")

# Velocity, Speed2D, CharacterTransform, Acceleration
ev_vel = call_fn(ev_g, "/Script/Engine.Actor", "GetVelocity", -60, 180)
ev_sp = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSizeXY", 160, 180)
ev_xform = call_fn(ev_g, "/Script/Engine.Actor", "GetTransform", -60, 260)
ev_prev_v = vnode(ev_g, "Velocity_LastFrame", False, -60, 340)
ev_dv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", 160, 320)
ev_dt = vnode(ev_g, "CachedDeltaTime", False, -60, 420)
ev_max_dt = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FMax", 140, 420, {"B": "0.001"})
ev_acc = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Divide_VectorFloat", 340, 360)

link(ev_g, ev_cast, "AsBP Distilled GASP", ev_vel, "self")
link(ev_g, ev_vel, "ReturnValue", ev_sp, "A")
link(ev_g, ev_cast, "AsBP Distilled GASP", ev_xform, "self")
link(ev_g, ev_vel, "ReturnValue", ev_dv, "A")
link(ev_g, ev_prev_v, "Velocity_LastFrame", ev_dv, "B")
link(ev_g, ev_dt, "CachedDeltaTime", ev_max_dt, "A")
link(ev_g, ev_dv, "ReturnValue", ev_acc, "A")
link(ev_g, ev_max_dt, "ReturnValue", ev_acc, "B")

s_vel = vnode(ev_g, "Velocity", True, 220, 0)
s_spd = vnode(ev_g, "Speed2D", True, 440, 0)
s_locspd = vnode(ev_g, "LocomotionSpeed", True, 660, 0)
s_xf = vnode(ev_g, "CharacterTransform", True, 900, 0)
s_acc = vnode(ev_g, "Acceleration", True, 1140, 0)
s_vlf = vnode(ev_g, "Velocity_LastFrame", True, 1380, 0)
link(ev_g, s_oc, "then", s_vel, "execute")
link(ev_g, ev_vel, "ReturnValue", s_vel, "Velocity")
link(ev_g, s_vel, "then", s_spd, "execute")
link(ev_g, ev_sp, "ReturnValue", s_spd, "Speed2D")
link(ev_g, s_spd, "then", s_locspd, "execute")
link(ev_g, ev_sp, "ReturnValue", s_locspd, "LocomotionSpeed")
link(ev_g, s_locspd, "then", s_xf, "execute")
link(ev_g, ev_xform, "ReturnValue", s_xf, "CharacterTransform")
link(ev_g, s_xf, "then", s_acc, "execute")
link(ev_g, ev_acc, "ReturnValue", s_acc, "Acceleration")
link(ev_g, s_acc, "then", s_vlf, "execute")
link(ev_g, ev_vel, "ReturnValue", s_vlf, "Velocity_LastFrame")

# Read state booleans & floats directly from BP_DistilledGASP (external member gets!)
BP_CLS = f"{BP_CHAR_PATH}.BP_DistilledGASP_C"
CHR_CLS = "/Script/Engine.Character"
CMC_CLS = "/Script/Engine.CharacterMovementComponent"
g_cmc = vnode(ev_g, "CharacterMovement", False, 1380, 220, class_path=CHR_CLS)
link(ev_g, ev_cast, "AsBP Distilled GASP", g_cmc, "self")
f_air = call_fn(ev_g, "/Script/Engine.NavMovementComponent", "IsFalling", 1580, 220)
link(ev_g, g_cmc, "CharacterMovement", f_air, "self")

s_air = vnode(ev_g, "bIsInAir", True, 1620, 0)
link(ev_g, s_vlf, "then", s_air, "execute")
link(ev_g, f_air, "ReturnValue", s_air, "bIsInAir")

prev_exec = s_air
x_cur = 1860
for src_cls, src_var, dst_var in [
    (CHR_CLS, "bIsCrouched", "bIsCrouching"),
    (BP_CLS, "bIsSliding", "bIsSliding"),
    (BP_CLS, "bJustExitedSlide", "bJustExitedSlide"),
    (BP_CLS, "bDoingTraversal", "bDoingTraversal"),
    (BP_CLS, "bJustLandedLight", "bJustLandedLight"),
    (BP_CLS, "bJustLandedHeavy", "bJustLandedHeavy"),
    (BP_CLS, "TargetSpeed", "TargetSpeed"),
    (BP_CLS, "GaitIndex", "GaitIndex"),
    (BP_CLS, "bWantsToAim", "bIsAiming"),
]:
    gv = vnode(ev_g, src_var, False, x_cur - 60, 180, class_path=src_cls)
    sv = vnode(ev_g, dst_var, True, x_cur, 0)
    link(ev_g, ev_cast, "AsBP Distilled GASP", gv, "self")
    link(ev_g, prev_exec, "then", sv, "execute")
    link(ev_g, gv, src_var, sv, dst_var)
    prev_exec = sv
    x_cur += 240

# Slide entry tracking (0.0..0.45s -> PSD_Slide_Into -> PSD_Slide_FootOut)
g_sle_cur = vnode(ev_g, "SlideElapsed", False, x_cur - 60, 260)
g_sl_cur = vnode(ev_g, "bIsSliding", False, x_cur - 60, 340)
add_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", x_cur + 80, 260)
sel_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 220, 260, {"B": "0.0"})
s_sle = vnode(ev_g, "SlideElapsed", True, x_cur, 0)
lt_sle = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", x_cur + 220, 360, {"B": "0.45"})
and_sbe = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 380, 340)
s_sbe = vnode(ev_g, "bSlideEntry", True, x_cur + 240, 0)
link(ev_g, g_sle_cur, "SlideElapsed", add_sle, "A")
link(ev_g, ev_dt, "CachedDeltaTime", add_sle, "B")
link(ev_g, g_sl_cur, "bIsSliding", sel_sle, "bPickA")
link(ev_g, add_sle, "ReturnValue", sel_sle, "A")
link(ev_g, prev_exec, "then", s_sle, "execute")
link(ev_g, sel_sle, "ReturnValue", s_sle, "SlideElapsed")
link(ev_g, s_sle, "Output_Get", lt_sle, "A")
link(ev_g, g_sl_cur, "bIsSliding", and_sbe, "A")
link(ev_g, lt_sle, "ReturnValue", and_sbe, "B")
link(ev_g, s_sle, "then", s_sbe, "execute")
link(ev_g, and_sbe, "ReturnValue", s_sbe, "bSlideEntry")
prev_exec = s_sbe
x_cur += 480

# bHasVelocity, FutureSpeed2D, bIsMoving, bIsStarting, bWasMovingLastFrame, LastNonZeroVelocity
gt_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", x_cur, 180, {"B": "10.0"})
s_hv = vnode(ev_g, "bHasVelocity", True, x_cur, 0)
link(ev_g, ev_sp, "ReturnValue", gt_v, "A")
link(ev_g, prev_exec, "then", s_hv, "execute")
link(ev_g, gt_v, "ReturnValue", s_hv, "bHasVelocity")

g_tfv = vnode(ev_g, "Trj_FutureVelocity", False, x_cur + 160, 260)
f_fsp = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSizeXY", x_cur + 340, 260)
s_fsp = vnode(ev_g, "FutureSpeed2D", True, x_cur + 240, 0)
gt_f = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", x_cur + 500, 260, {"B": "10.0"})
and_m = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 500, 160)
s_mov = vnode(ev_g, "bIsMoving", True, x_cur + 480, 0)
g_wm = vnode(ev_g, "bWasMovingLastFrame", False, x_cur + 640, 220)
not_wm = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", x_cur + 760, 220)
and_st = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 840, 160)
s_st = vnode(ev_g, "bIsStarting", True, x_cur + 720, 0)
s_wm = vnode(ev_g, "bWasMovingLastFrame", True, x_cur + 960, 0)

link(ev_g, g_tfv, "Trj_FutureVelocity", f_fsp, "A")
link(ev_g, s_hv, "then", s_fsp, "execute")
link(ev_g, f_fsp, "ReturnValue", s_fsp, "FutureSpeed2D")
link(ev_g, f_fsp, "ReturnValue", gt_f, "A")
link(ev_g, gt_v, "ReturnValue", and_m, "A")
link(ev_g, gt_f, "ReturnValue", and_m, "B")
link(ev_g, s_fsp, "then", s_mov, "execute")
link(ev_g, and_m, "ReturnValue", s_mov, "bIsMoving")
link(ev_g, g_wm, "bWasMovingLastFrame", not_wm, "A")
link(ev_g, and_m, "ReturnValue", and_st, "A")
link(ev_g, not_wm, "ReturnValue", and_st, "B")
link(ev_g, s_mov, "then", s_st, "execute")
link(ev_g, and_st, "ReturnValue", s_st, "bIsStarting")

# bIsPivoting = bIsMoving && DotProduct2D(Normal2D(Conv_VectorToVector2D(Velocity)), Normal2D(Conv_VectorToVector2D(Trj_FutureVelocity))) < -0.25
c2d_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_VectorToVector2D", x_cur + 960, 200)
c2d_fv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_VectorToVector2D", x_cur + 960, 280)
n_v = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Normal2D", x_cur + 1120, 200)
n_fv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Normal2D", x_cur + 1120, 280)
dot_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "DotProduct2D", x_cur + 1280, 240)
lt_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", x_cur + 1440, 240, {"B": "-0.25"})
and_piv = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 1600, 200)
s_piv = vnode(ev_g, "bIsPivoting", True, x_cur + 1200, 0)
link(ev_g, s_st, "then", s_piv, "execute")
link(ev_g, ev_vel, "ReturnValue", c2d_v, "InVector")
link(ev_g, g_tfv, "Trj_FutureVelocity", c2d_fv, "InVector")
link(ev_g, c2d_v, "ReturnValue", n_v, "A")
link(ev_g, c2d_fv, "ReturnValue", n_fv, "A")
link(ev_g, n_v, "ReturnValue", dot_p, "A")
link(ev_g, n_fv, "ReturnValue", dot_p, "B")
link(ev_g, dot_p, "ReturnValue", lt_p, "A")
link(ev_g, and_m, "ReturnValue", and_piv, "A")
link(ev_g, lt_p, "ReturnValue", and_piv, "B")
link(ev_g, and_piv, "ReturnValue", s_piv, "bIsPivoting")

# LastNonZeroVelocity update if bHasVelocity
br_lnz = spawn_key(ev_g, "NODE K2Node_IfThenElse", x_cur + 1440, 0)
s_lnz = vnode(ev_g, "LastNonZeroVelocity", True, x_cur + 1660, -80)
link(ev_g, s_piv, "then", br_lnz, "execute")
link(ev_g, gt_v, "ReturnValue", br_lnz, "Condition")
link(ev_g, br_lnz, "then", s_lnz, "execute")
link(ev_g, ev_vel, "ReturnValue", s_lnz, "LastNonZeroVelocity")

# DesiredFacing = Quat(Yaw of ControlRotation), bIsTurnInPlace, bSteeringEnabled, MMBlendTime, OffsetRootTranslationHalflife
cr_ev = call_fn(ev_g, "/Script/Engine.Pawn", "GetControlRotation", x_cur + 1680, 320)
ar_ev = call_fn(ev_g, "/Script/Engine.Actor", "K2_GetActorRotation", x_cur + 1680, 420)
own_ev = call_fn(ev_g, "/Script/Engine.AnimInstance", "GetOwningComponent", x_cur + 1680, 520)
sk_rot = call_fn(ev_g, "/Script/Engine.SceneComponent", "GetSocketRotation", x_cur + 1880, 520, {"InSocketName": "root"})
b_rr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 2060, 520)
vis_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", x_cur + 2220, 520, {"B": "90.0"})
vis_r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2380, 520, {"Pitch": "0.0", "Roll": "0.0"})
dr_vis = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", x_cur + 2060, 620)
b_dr_vis = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 2240, 620)
b_cr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 1880, 320)
m_yr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2060, 320, {"Roll": "0.0", "Pitch": "0.0"})
c_quat = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Conv_RotatorToQuaternion", x_cur + 2240, 320)
dr_ev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", x_cur + 1880, 440)
b_dr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 2080, 440)
abs_dy = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Abs", x_cur + 2260, 440)
gt_tip = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", x_cur + 2420, 440, {"B": "50.0"})
not_m = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", x_cur + 2420, 340)
not_air = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", x_cur + 2420, 260)
and_t1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 2580, 300)
g_aim_tip = vnode(ev_g, "bIsAiming", False, x_cur + 2420, 500)
g_tip_prev = vnode(ev_g, "bIsTurnInPlace", False, x_cur + 2420, 560)
or_tip_g1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 2580, 500)
or_tip_g2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 2700, 520)
and_tip0 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 2660, 360)
and_tip = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 2820, 360)
and_st_en = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 2580, 180)
sel_mmb_g = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 2580, 260, {"A": "0.30", "B": "0.50"})
sel_mmb = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 2740, 180, {"A": "0.20"})
sel_hl = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 2740, 80, {"A": "0.10", "B": "0.10"})

link(ev_g, ev_cast, "AsBP Distilled GASP", cr_ev, "self")
link(ev_g, ev_cast, "AsBP Distilled GASP", ar_ev, "self")
link(ev_g, cr_ev, "ReturnValue", b_cr, "InRot")
link(ev_g, b_cr, "Yaw", m_yr, "Yaw")
link(ev_g, m_yr, "ReturnValue", c_quat, "InRot")
link(ev_g, cr_ev, "ReturnValue", dr_ev, "A")
link(ev_g, ar_ev, "ReturnValue", dr_ev, "B")
link(ev_g, dr_ev, "ReturnValue", b_dr, "InRot")
link(ev_g, own_ev, "ReturnValue", sk_rot, "self")
link(ev_g, sk_rot, "ReturnValue", b_rr, "InRot")
link(ev_g, b_rr, "Yaw", vis_y, "A")
link(ev_g, vis_y, "ReturnValue", vis_r, "Yaw")
link(ev_g, cr_ev, "ReturnValue", dr_vis, "A")
link(ev_g, vis_r, "ReturnValue", dr_vis, "B")
link(ev_g, dr_vis, "ReturnValue", b_dr_vis, "InRot")
link(ev_g, b_dr_vis, "Yaw", abs_dy, "A")
link(ev_g, abs_dy, "ReturnValue", gt_tip, "A")
link(ev_g, and_m, "ReturnValue", not_m, "A")
link(ev_g, f_air, "ReturnValue", not_air, "A")
link(ev_g, not_m, "ReturnValue", and_t1, "A")
link(ev_g, not_air, "ReturnValue", and_t1, "B")
link(ev_g, and_t1, "ReturnValue", and_tip0, "A")
link(ev_g, gt_tip, "ReturnValue", and_tip0, "B")
link(ev_g, g_aim_tip, "bIsAiming", or_tip_g1, "A")
link(ev_g, g_wm, "bWasMovingLastFrame", or_tip_g1, "B")
link(ev_g, or_tip_g1, "ReturnValue", or_tip_g2, "A")
link(ev_g, g_tip_prev, "bIsTurnInPlace", or_tip_g2, "B")
link(ev_g, and_tip0, "ReturnValue", and_tip, "A")
link(ev_g, or_tip_g2, "ReturnValue", and_tip, "B")
link(ev_g, and_m, "ReturnValue", and_st_en, "A")
link(ev_g, not_air, "ReturnValue", and_st_en, "B")
link(ev_g, and_m, "ReturnValue", sel_mmb_g, "bPickA")
link(ev_g, f_air, "ReturnValue", sel_mmb, "bPickA")
link(ev_g, sel_mmb_g, "ReturnValue", sel_mmb, "B")
link(ev_g, and_m, "ReturnValue", sel_hl, "bPickA")

s_df = vnode(ev_g, "DesiredFacing", True, x_cur + 1900, 0)
s_tip = vnode(ev_g, "bIsTurnInPlace", True, x_cur + 2140, 0)
s_ste = vnode(ev_g, "bSteeringEnabled", True, x_cur + 2380, 0)
s_mmb = vnode(ev_g, "MMBlendTime", True, x_cur + 2620, 0)
s_hl = vnode(ev_g, "OffsetRootTranslationHalflife", True, x_cur + 2860, 0)
# AimPitch/AimYaw -> AimRotSpine, AimRotHead, AimPitchAlpha + OffsetRootBone (Release when idle/in-air/traversal/DefaultSlot!)
clp_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", x_cur + 2420, 560, {"Min": "-75.0", "Max": "75.0"})
clp_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", x_cur + 2420, 640, {"Min": "-90.0", "Max": "90.0"})
g_ay_cur = vnode(ev_g, "AimYaw", False, x_cur + 2420, 720)
fin_ay = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FInterpTo", x_cur + 2520, 660, {"InterpSpeed": "8.0"})
s_ay = vnode(ev_g, "AimYaw", True, x_cur + 2920, -280)
mul_sp_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 540, {"B": "-0.095"})
mul_sp_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 610, {"B": "0.115"})
mul_n1_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 650, {"B": "-0.13"})
mul_n1_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 690, {"B": "0.58"})
mul_n2_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 730, {"B": "-0.33"})
mul_n2_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 770, {"B": "0.28"})
mul_hd_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 810, {"B": "-0.34"})
mul_hd_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", x_cur + 2660, 850, {"B": "0.30"})
mk_spr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2800, 560, {"Pitch": "0.0"})
mk_n1r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2800, 640, {"Pitch": "0.0"})
mk_n2r = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2800, 720, {"Pitch": "0.0"})
mk_hdr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 2800, 800, {"Pitch": "0.0"})
s_spr = vnode(ev_g, "AimRotSpine", True, x_cur + 2980, -200)
s_n1r = vnode(ev_g, "AimRotNeck01", True, x_cur + 3100, -200)
s_n2r = vnode(ev_g, "AimRotNeck02", True, x_cur + 3220, -200)
s_hdr = vnode(ev_g, "AimRotHead", True, x_cur + 3340, -200)

g_trv = vnode(ev_g, "bDoingTraversal", False, x_cur + 2600, 860)
is_slt = call_fn(ev_g, "/Script/Engine.AnimInstance", "IsSlotActive", x_cur + 2600, 940, {"SlotNodeName": "DefaultSlot"})
g_sl_abp = vnode(ev_g, "bIsSliding", False, x_cur + 2600, 1020)
or_ts = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 2800, 900)
or_ts2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 2900, 960)
or_air_t = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 2960, 860)
not_air_t = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", x_cur + 3120, 1020)
and_swa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanAND", x_cur + 3200, 1020)
or_rel_t = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 3120, 820)
g_ai_apa = vnode(ev_g, "bIsAiming", False, x_cur + 2960, 940)
sel_apa_g = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3120, 940, {"A": "0.85", "B": "0.60"})
sel_apa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3300, 940, {"A": "0.0"})
sel_aha_a = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3120, 1180, {"A": "0.85", "B": "0.50"})
sel_aha = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3300, 1180, {"A": "0.0"})
sel_swa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3300, 1020, {"A": "1.0", "B": "0.0"})
sel_fpa = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3300, 1100, {"A": "0.0", "B": "1.0"})
s_apa = vnode(ev_g, "AimPitchAlpha", True, x_cur + 3460, -200)
s_aha = vnode(ev_g, "AimHeadAlpha", True, x_cur + 3460, -140)
s_swa = vnode(ev_g, "StrideWarpingAlpha", True, x_cur + 3460, -80)
s_fpa = vnode(ev_g, "FootPlacementAlpha", True, x_cur + 3460, 40)
clp_ao_y = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", x_cur + 2420, 1260, {"Min": "-135.0", "Max": "135.0"})
clp_ao_p = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "FClamp", x_cur + 2420, 1340, {"Min": "-90.0", "Max": "90.0"})
sel_ao_a = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "SelectFloat", x_cur + 3300, 1260, {"A": "0.0", "B": "1.0"})
s_ao_y = vnode(ev_g, "AimYawAO", True, x_cur + 3580, -200)
s_ao_p = vnode(ev_g, "AimPitchAO", True, x_cur + 3580, -120)
s_ao_a = vnode(ev_g, "AimOffsetAlpha", True, x_cur + 3580, -40)

g_has_prev = vnode(ev_g, "bHasPrevActorPose", False, x_cur + 3400, 260)
not_has_prev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", x_cur + 3560, 260)
aloc_ev = call_fn(ev_g, "/Script/Engine.Actor", "K2_GetActorLocation", x_cur + 3400, 340)
g_ploc = vnode(ev_g, "PrevActorLoc", False, x_cur + 3400, 420)
sub_ploc = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", x_cur + 3560, 380)
vsz_ploc = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "VSize", x_cur + 3720, 380)
gt_tele = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", x_cur + 3880, 380, {"B": "80.0"})
b_ar_ev = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 3400, 500)
g_pyaw = vnode(ev_g, "PrevActorYaw", False, x_cur + 3400, 580)
mk_pyr = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "MakeRotator", x_cur + 3560, 580, {"Pitch": "0.0", "Roll": "0.0"})
dr_pyaw = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", x_cur + 3720, 540)
b_drpy = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BreakRotator", x_cur + 3880, 540)
abs_py = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Abs", x_cur + 4040, 540)
gt_y_tele = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", x_cur + 4180, 540, {"B": "45.0"})
or_rst1 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 4040, 320)
or_rst2 = call_fn(ev_g, "/Script/Engine.KismetMathLibrary", "BooleanOR", x_cur + 4200, 360)
s_fr_orb = vnode(ev_g, "bForceResetOffsetRoot", True, x_cur + 3820, 0)
s_ploc = vnode(ev_g, "PrevActorLoc", True, x_cur + 4060, 0)
s_pyaw = vnode(ev_g, "PrevActorYaw", True, x_cur + 4280, 0)
s_hpap = vnode(ev_g, "bHasPrevActorPose", True, x_cur + 4500, 0, {"bHasPrevActorPose": "true"})

orb_enum = getattr(unreal, "OffsetRootBoneMode", None)
s_tm_i = vnode(ev_g, "OffsetRootTranslationMode", True, x_cur + 3120, -60, {"OffsetRootTranslationMode": orb_enum.INTERPOLATE.name if orb_enum and hasattr(orb_enum, "INTERPOLATE") else "Interpolate"})
s_tm_r = vnode(ev_g, "OffsetRootTranslationMode", True, x_cur + 3120, 80, {"OffsetRootTranslationMode": orb_enum.RELEASE.name if orb_enum and hasattr(orb_enum, "RELEASE") else "Release"})
s_rm_a = vnode(ev_g, "OffsetRootRotationMode", True, x_cur + 3620, -60, {"OffsetRootRotationMode": orb_enum.ACCUMULATE.name if orb_enum and hasattr(orb_enum, "ACCUMULATE") else "Accumulate"})
s_rm_r = vnode(ev_g, "OffsetRootRotationMode", True, x_cur + 3620, 80, {"OffsetRootRotationMode": orb_enum.RELEASE.name if orb_enum and hasattr(orb_enum, "RELEASE") else "Release"})
br_orb_t = spawn_key(ev_g, "NODE K2Node_IfThenElse", x_cur + 2980, 0)
br_orb_r = spawn_key(ev_g, "NODE K2Node_IfThenElse", x_cur + 3400, 0)

link(ev_g, b_dr, "Pitch", clp_p, "Value")
link(ev_g, b_dr_vis, "Yaw", clp_y, "Value")
link(ev_g, g_ay_cur, "AimYaw", fin_ay, "Current")
link(ev_g, clp_y, "ReturnValue", fin_ay, "Target")
link(ev_g, ev_dt, "CachedDeltaTime", fin_ay, "DeltaTime")
link(ev_g, fin_ay, "ReturnValue", s_ay, "AimYaw")
link(ev_g, clp_p, "ReturnValue", mul_sp_p, "A")
link(ev_g, s_ay, "Output_Get", mul_sp_y, "A")
link(ev_g, clp_p, "ReturnValue", mul_n1_p, "A")
link(ev_g, s_ay, "Output_Get", mul_n1_y, "A")
link(ev_g, clp_p, "ReturnValue", mul_n2_p, "A")
link(ev_g, s_ay, "Output_Get", mul_n2_y, "A")
link(ev_g, clp_p, "ReturnValue", mul_hd_p, "A")
link(ev_g, s_ay, "Output_Get", mul_hd_y, "A")
link(ev_g, mul_sp_p, "ReturnValue", mk_spr, "Roll")
link(ev_g, mul_sp_y, "ReturnValue", mk_spr, "Yaw")
link(ev_g, mul_n1_p, "ReturnValue", mk_n1r, "Roll")
link(ev_g, mul_n1_y, "ReturnValue", mk_n1r, "Yaw")
link(ev_g, mul_n2_p, "ReturnValue", mk_n2r, "Roll")
link(ev_g, mul_n2_y, "ReturnValue", mk_n2r, "Yaw")
link(ev_g, mul_hd_p, "ReturnValue", mk_hdr, "Roll")
link(ev_g, mul_hd_y, "ReturnValue", mk_hdr, "Yaw")
link(ev_g, g_trv, "bDoingTraversal", or_ts, "A")
link(ev_g, is_slt, "ReturnValue", or_ts, "B")
link(ev_g, or_ts, "ReturnValue", or_ts2, "A")
link(ev_g, g_sl_abp, "bIsSliding", or_ts2, "B")
link(ev_g, f_air, "ReturnValue", or_air_t, "A")
link(ev_g, or_ts2, "ReturnValue", or_air_t, "B")
link(ev_g, not_m, "ReturnValue", or_rel_t, "A")
link(ev_g, or_air_t, "ReturnValue", or_rel_t, "B")
link(ev_g, g_ai_apa, "bIsAiming", sel_apa_g, "bPickA")
link(ev_g, or_air_t, "ReturnValue", sel_apa, "bPickA")
link(ev_g, sel_apa_g, "ReturnValue", sel_apa, "B")
link(ev_g, g_ai_apa, "bIsAiming", sel_aha_a, "bPickA")
link(ev_g, or_air_t, "ReturnValue", sel_aha, "bPickA")
link(ev_g, sel_aha_a, "ReturnValue", sel_aha, "B")
link(ev_g, or_air_t, "ReturnValue", not_air_t, "A")
link(ev_g, and_m, "ReturnValue", and_swa, "A")
link(ev_g, not_air_t, "ReturnValue", and_swa, "B")
link(ev_g, and_swa, "ReturnValue", sel_swa, "bPickA")
link(ev_g, or_air_t, "ReturnValue", sel_fpa, "bPickA")

link(ev_g, br_lnz, "else", s_df, "execute")
link(ev_g, s_lnz, "then", s_df, "execute")
link(ev_g, c_quat, "ReturnValue", s_df, "DesiredFacing")
link(ev_g, s_df, "then", s_tip, "execute")
link(ev_g, and_tip, "ReturnValue", s_tip, "bIsTurnInPlace")
link(ev_g, s_tip, "then", s_wm, "execute")
link(ev_g, and_m, "ReturnValue", s_wm, "bWasMovingLastFrame")
link(ev_g, s_wm, "then", s_ste, "execute")
link(ev_g, and_st_en, "ReturnValue", s_ste, "bSteeringEnabled")
link(ev_g, s_ste, "then", s_mmb, "execute")
link(ev_g, sel_mmb, "ReturnValue", s_mmb, "MMBlendTime")
link(ev_g, s_mmb, "then", s_hl, "execute")
link(ev_g, sel_hl, "ReturnValue", s_hl, "OffsetRootTranslationHalflife")
link(ev_g, s_hl, "then", s_ay, "execute")
link(ev_g, s_ay, "then", s_spr, "execute")
link(ev_g, mk_spr, "ReturnValue", s_spr, "AimRotSpine")
link(ev_g, s_spr, "then", s_n1r, "execute")
link(ev_g, mk_n1r, "ReturnValue", s_n1r, "AimRotNeck01")
link(ev_g, s_n1r, "then", s_n2r, "execute")
link(ev_g, mk_n2r, "ReturnValue", s_n2r, "AimRotNeck02")
link(ev_g, s_n2r, "then", s_hdr, "execute")
link(ev_g, mk_hdr, "ReturnValue", s_hdr, "AimRotHead")
link(ev_g, s_hdr, "then", s_apa, "execute")
link(ev_g, sel_apa, "ReturnValue", s_apa, "AimPitchAlpha")
link(ev_g, s_apa, "then", s_aha, "execute")
link(ev_g, sel_aha, "ReturnValue", s_aha, "AimHeadAlpha")
link(ev_g, s_aha, "then", s_swa, "execute")
link(ev_g, sel_swa, "ReturnValue", s_swa, "StrideWarpingAlpha")
link(ev_g, s_swa, "then", s_fpa, "execute")
link(ev_g, sel_fpa, "ReturnValue", s_fpa, "FootPlacementAlpha")
link(ev_g, s_fpa, "then", br_orb_t, "execute")
link(ev_g, or_rel_t, "ReturnValue", br_orb_t, "Condition")
link(ev_g, br_orb_t, "then", s_tm_r, "execute")
link(ev_g, br_orb_t, "else", s_tm_i, "execute")
link(ev_g, s_tm_r, "then", br_orb_r, "execute")
link(ev_g, s_tm_i, "then", br_orb_r, "execute")
link(ev_g, or_air_t, "ReturnValue", br_orb_r, "Condition")
link(ev_g, br_orb_r, "then", s_rm_r, "execute")
link(ev_g, br_orb_r, "else", s_rm_a, "execute")
link(ev_g, b_dr_vis, "Yaw", clp_ao_y, "Value")
link(ev_g, b_dr, "Pitch", clp_ao_p, "Value")
link(ev_g, or_air_t, "ReturnValue", sel_ao_a, "bPickA")
link(ev_g, s_rm_r, "then", s_ao_y, "execute")
link(ev_g, s_rm_a, "then", s_ao_y, "execute")
link(ev_g, clp_ao_y, "ReturnValue", s_ao_y, "AimYawAO")
link(ev_g, s_ao_y, "then", s_ao_p, "execute")
link(ev_g, clp_ao_p, "ReturnValue", s_ao_p, "AimPitchAO")
link(ev_g, s_ao_p, "then", s_ao_a, "execute")
link(ev_g, sel_ao_a, "ReturnValue", s_ao_a, "AimOffsetAlpha")
link(ev_g, g_has_prev, "bHasPrevActorPose", not_has_prev, "A")
link(ev_g, ev_cast, "AsBP Distilled GASP", aloc_ev, "self")
link(ev_g, aloc_ev, "ReturnValue", sub_ploc, "A")
link(ev_g, g_ploc, "PrevActorLoc", sub_ploc, "B")
link(ev_g, sub_ploc, "ReturnValue", vsz_ploc, "A")
link(ev_g, vsz_ploc, "ReturnValue", gt_tele, "A")
link(ev_g, ar_ev, "ReturnValue", b_ar_ev, "InRot")
link(ev_g, g_pyaw, "PrevActorYaw", mk_pyr, "Yaw")
link(ev_g, ar_ev, "ReturnValue", dr_pyaw, "A")
link(ev_g, mk_pyr, "ReturnValue", dr_pyaw, "B")
link(ev_g, dr_pyaw, "ReturnValue", b_drpy, "InRot")
link(ev_g, b_drpy, "Yaw", abs_py, "A")
link(ev_g, abs_py, "ReturnValue", gt_y_tele, "A")
link(ev_g, not_has_prev, "ReturnValue", or_rst1, "A")
link(ev_g, gt_tele, "ReturnValue", or_rst1, "B")
link(ev_g, or_rst1, "ReturnValue", or_rst2, "A")
link(ev_g, gt_y_tele, "ReturnValue", or_rst2, "B")
link(ev_g, s_ao_a, "then", s_fr_orb, "execute")
link(ev_g, or_rst2, "ReturnValue", s_fr_orb, "bForceResetOffsetRoot")
link(ev_g, s_fr_orb, "then", s_ploc, "execute")
link(ev_g, aloc_ev, "ReturnValue", s_ploc, "PrevActorLoc")
link(ev_g, s_ploc, "then", s_pyaw, "execute")
link(ev_g, b_ar_ev, "Yaw", s_pyaw, "PrevActorYaw")
link(ev_g, s_pyaw, "then", s_hpap, "execute")

# --- 5. Wire Update_Trajectory()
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
tr_gen = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "PoseSearchGenerateTransformTrajectory", 40, 0, {
    "InHistorySamplingInterval": "-1.0",
    "InTrajectoryHistoryCount": "30",
    "InPredictionSamplingInterval": "0.1",
    "InTrajectoryPredictionCount": "15",
})
tr_col = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "HandleTransformTrajectoryWorldCollisions", 480, 0, {
    "bApplyGravity": "true",
    "FloorCollisionsOffset": "0.01",
    "bTraceComplex": "false",
    "bIgnoreSelf": "true",
    "MaxObstacleHeight": "150.0",
    "DrawDebugType": "None",
})
tr_set_t = vnode(tr_g, "Trajectory", True, 920, 0)
tr_set_c = vnode(tr_g, "TrajectoryCollision", True, 1180, 0)
tr_vp = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 180, {"Time1": "-0.3", "Time2": "-0.2", "bExtrapolate": "false"})
tr_vc = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 310, {"Time1": "0.0", "Time2": "0.2", "bExtrapolate": "false"})
tr_vf = call_fn(tr_g, "/Script/PoseSearch.PoseSearchTrajectoryLibrary", "GetTransformTrajectoryVelocity", 1180, 440, {"Time1": "0.4", "Time2": "0.5", "bExtrapolate": "false"})
tr_s_vp = vnode(tr_g, "Trj_PastVelocity", True, 1460, 0)
tr_s_vc = vnode(tr_g, "Trj_CurrentVelocity", True, 1700, 0)
tr_s_vf = vnode(tr_g, "Trj_FutureVelocity", True, 1940, 0)

link(tr_g, tr_ent, "then", tr_br_td, "execute")
link(tr_g, tr_is_mov, "bIsMoving", tr_br_td, "Condition")
link(tr_g, tr_br_td, "then", tr_s_tdm, "execute")
link(tr_g, tr_tdm, "TrajectoryData_Moving", tr_s_tdm, "CurrentTrajectoryData")
link(tr_g, tr_br_td, "else", tr_s_tdi, "execute")
link(tr_g, tr_tdi, "TrajectoryData_Idle", tr_s_tdi, "CurrentTrajectoryData")
link(tr_g, tr_s_tdm, "then", tr_gen, "execute")
link(tr_g, tr_s_tdi, "then", tr_gen, "execute")
link(tr_g, tr_self, "self", tr_gen, "InAnimInstance")
link(tr_g, tr_ctd, "CurrentTrajectoryData", tr_gen, "InTrajectoryData")
link(tr_g, tr_dt, "CachedDeltaTime", tr_gen, "InDeltaTime")
link(tr_g, tr_t, "Trajectory", tr_gen, "InOutTrajectory")
link(tr_g, tr_yaw, "PreviousDesiredControllerYaw", tr_gen, "InOutDesiredControllerYawLastUpdate")
link(tr_g, tr_gen, "then", tr_col, "execute")
link(tr_g, tr_self, "self", tr_col, "WorldContextObject")
link(tr_g, tr_self, "self", tr_col, "AnimInstance")
link(tr_g, tr_gen, "OutTrajectory", tr_col, "InTrajectory")
link(tr_g, tr_col, "then", tr_set_t, "execute")
link(tr_g, tr_col, "OutTrajectory", tr_set_t, "Trajectory")
link(tr_g, tr_set_t, "then", tr_set_c, "execute")
link(tr_g, tr_col, "CollisionResult", tr_set_c, "TrajectoryCollision")
link(tr_g, tr_set_t, "Output_Get", tr_vp, "InTrajectory")
link(tr_g, tr_set_t, "Output_Get", tr_vc, "InTrajectory")
link(tr_g, tr_set_t, "Output_Get", tr_vf, "InTrajectory")
link(tr_g, tr_set_c, "then", tr_s_vp, "execute")
link(tr_g, tr_vp, "OutVelocity", tr_s_vp, "Trj_PastVelocity")
link(tr_g, tr_s_vp, "then", tr_s_vc, "execute")
link(tr_g, tr_vc, "OutVelocity", tr_s_vc, "Trj_CurrentVelocity")
link(tr_g, tr_s_vc, "then", tr_s_vf, "execute")
link(tr_g, tr_vf, "OutVelocity", tr_s_vf, "Trj_FutureVelocity")

# --- 6. Wire EventGraph.BlueprintUpdateAnimation(DeltaTimeX)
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
link("EventGraph", ev_ua, "then", ua_br, "execute")
link("EventGraph", ua_own, "ReturnValue", ua_val, "Object")
link("EventGraph", ua_val, "ReturnValue", ua_br, "Condition")
link("EventGraph", ua_br, "then", ua_sdt, "execute")
link("EventGraph", ev_ua, "DeltaTimeX", ua_sdt, "CachedDeltaTime")
link("EventGraph", ua_sdt, "then", ua_call_tr, "execute")
link("EventGraph", ua_call_tr, "then", ua_call_ev, "execute")

# --- 7. Compile & verify Pose Path + Report!
compile_raw = GL.compile_blueprint_with_report_to_json(ABP_PATH)
pose_trace = GL.trace_pose_path_to_json(ABP_PATH, "AnimGraph")
EA.save_asset(ABP_PATH, only_if_is_dirty=False)
print(json.dumps({
    "compile": json.loads(compile_raw),
    "pose_trace": json.loads(pose_trace),
    "mm_break_pins": brk_pins,
}, indent=2))
