"""Stage 2b (In-Editor): Complete per-frame K2 logic on ABP_DistilledALS.

Wires BlueprintUpdateAnimation(DeltaTimeX) + helper functions:
- UpdateEssentialValues(DeltaTime): reads OwnerChar / CMC -> Velocity, Speed, FallSpeed,
  Direction, 6-dir MoveDirIndex (0=F, 1=B, 2=LF, 3=LB, 4=RF, 5=RB), GaitBlend (1..3),
  StrideBlend (0..1), StandingPlayRate & CrouchingPlayRate calibrated to exact animated speeds,
  LeanLR/LeanFB/LeanAlpha, LookPitch/LookAimAlpha/AimSweepTime, bShouldMove/bIsInAir/
  bIsGrounded/bIsNotGrounded/bIsCrouched/bJumped/bHeavyLand/bRotateL/bRotateR, FlailRate,
  and syncs BP_DistilledALS flags (bIsMantling, bIsRagdoll, bIsRolling, bIsGettingUp,
  bIsSliding, OverlayIndex, bWantsAim).
- UpdateOverlayAndHandIK(): looks up exact 13-state overlay curves & HandIKL/R offsets from
  CDO arrays populated from stage1_report.json, strictly zeroing all weights when
  bIsMantling / bIsRagdoll / bIsRolling / bIsGettingUp / bIsSliding!
- UpdateFootIK(): live downward LineTraceSingle under foot_l & foot_r world XY to compute
  FootOffsetL/R, slope-adapted FootRotL/R, and PelvisOffset (zeroed when in-air/ragdoll/sliding)!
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

ABP_PATH = f"{TARGET_ROOT}/ABP_DistilledALS"
abp = unreal.load_asset(ABP_PATH)
if not abp:
    raise RuntimeError(f"Missing {ABP_PATH}")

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
        raise RuntimeError(f"create_node_by_key failed: {graph} / {key}")
    return nid

def entry_id(graph):
    return next(str(n.node_id) for n in B.get_nodes_in_graph(ABP_PATH, graph, 0, "", False) if "FunctionEntry" in str(n.node_type))

def find_event(graph, substr):
    for n in B.get_nodes_in_graph(ABP_PATH, graph, 0, "", False):
        if substr in str(n.node_title) or substr in str(n.node_type):
            return str(n.node_id)
    return None

def array_get(graph, arr_var, idx_node, idx_pin, x, y):
    ag = vnode(graph, arr_var, False, x - 180, y)
    gn = spawn_key(graph, "NODE K2Node_GetArrayItem", x, y)
    # Try Array_Get KismetArrayLibrary if K2Node_GetArrayItem differs
    link(graph, ag, arr_var, gn, "Array")
    link(graph, idx_node, idx_pin, gn, "Dimension 1")
    return gn, "Output"

def safe_array_get(graph, arr_var, idx_node, idx_pin, x, y):
    ag = vnode(graph, arr_var, False, x - 180, y)
    gn = spawn_key(graph, "NODE K2Node_GetArrayItem", x, y)
    link(graph, ag, arr_var, gn, "Array")
    B.refresh_node(ABP_PATH, graph, gn)
    link(graph, idx_node, idx_pin, gn, "Dimension 1")
    return gn, "Output"

# Create helper functions (clear non-entry nodes if re-running so idempotent!)
for fn_name in ("UpdateEssentialValues", "UpdateOverlayAndHandIK", "UpdateFootIK"):
    existing = B.get_nodes_in_graph(ABP_PATH, fn_name, 0, "", False) or []
    if not existing:
        B.create_function_graph(ABP_PATH, fn_name)
    else:
        for n in list(existing):
            if "FunctionEntry" not in str(n.node_type):
                B.delete_node(ABP_PATH, fn_name, str(n.node_id))
for n in list(B.get_nodes_in_graph(ABP_PATH, "SyncFromCharacter", 0, "", False) or []):
    if "FunctionEntry" not in str(n.node_type):
        B.delete_node(ABP_PATH, "SyncFromCharacter", str(n.node_id))
    else:
        B.disconnect_pin(ABP_PATH, "SyncFromCharacter", str(n.node_id), "then")
unreal.BlueprintEditorLibrary.compile_blueprint(abp)

# ==============================================================================
# 1. UpdateEssentialValues()
# ==============================================================================
g = "UpdateEssentialValues"
ent = entry_id(g)
g_ow = vnode(g, "OwnerChar", False, -900, 120)
vel = call_fn(g, "/Script/Engine.Actor", "GetVelocity", -700, 120)
s_vel = vnode(g, "Velocity", True, -480, 0)
bv = call_fn(g, "/Script/Engine.KismetMathLibrary", "BreakVector", -480, 160)
s_fs = vnode(g, "FallSpeed", True, -240, 0)
spd = call_fn(g, "/Script/Engine.KismetMathLibrary", "VSizeXY", -480, 280)
s_spd = vnode(g, "Speed", True, 0, 0)
gt_mv = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 0, 140, {"B": "3.0"})
acc_mv = call_fn(g, "/Script/Engine.CharacterMovementComponent", "GetCurrentAcceleration", -480, 500)
acc_sz_mv = call_fn(g, "/Script/Engine.KismetMathLibrary", "VSizeXY", -280, 500)
has_inp_mv = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", -100, 500, {"B": "10.0"})
and_mv_in = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 80, 180)
gt_mv_hi = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 80, 260, {"B": "150.0"})
or_mv = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 200, 200)
s_mv = vnode(g, "bShouldMove", True, 240, 0)
g_cmc = vnode(g, "CharacterMovement", False, -700, 380, class_path="/Script/Engine.Character")
is_fl = call_fn(g, "/Script/Engine.NavMovementComponent", "IsFalling", -480, 380)
s_air = vnode(g, "bIsInAir", True, 480, 0)
not_air = call_fn(g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 480, 140)
s_grd = vnode(g, "bIsGrounded", True, 720, 0)
s_ngrd = vnode(g, "bIsNotGrounded", True, 960, 0)
is_cr = vnode(g, "bIsCrouched", False, 720, 160, class_path="/Script/Engine.Character")
s_cr = vnode(g, "bIsCrouched", True, 1200, 0)
# bJumped = bIsInAir && FallSpeed > 50
gt_jp = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 960, 260, {"B": "50.0"})
and_jp = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 1160, 200)
s_jp = vnode(g, "bJumped", True, 1440, 0)
# bHeavyLand = FallSpeed < -550
lt_hl = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 1440, 160, {"B": "-550.0"})
s_hl = vnode(g, "bHeavyLand", True, 1680, 0)

link(g, g_ow, "OwnerChar", vel, "self")
link(g, ent, "then", s_vel, "execute")
link(g, vel, "ReturnValue", s_vel, "Velocity")
link(g, s_vel, "Output_Get", bv, "InVec")
link(g, s_vel, "then", s_fs, "execute")
link(g, bv, "Z", s_fs, "FallSpeed")
link(g, s_vel, "Output_Get", spd, "A")
link(g, s_fs, "then", s_spd, "execute")
link(g, spd, "ReturnValue", s_spd, "Speed")
link(g, s_spd, "Output_Get", gt_mv, "A")
link(g, s_spd, "Output_Get", gt_mv_hi, "A")
link(g, g_cmc, "CharacterMovement", acc_mv, "self")
link(g, acc_mv, "ReturnValue", acc_sz_mv, "A")
link(g, acc_sz_mv, "ReturnValue", has_inp_mv, "A")
link(g, gt_mv, "ReturnValue", and_mv_in, "A")
link(g, has_inp_mv, "ReturnValue", and_mv_in, "B")
link(g, and_mv_in, "ReturnValue", or_mv, "A")
link(g, gt_mv_hi, "ReturnValue", or_mv, "B")
link(g, s_spd, "then", s_mv, "execute")
link(g, or_mv, "ReturnValue", s_mv, "bShouldMove")
link(g, g_ow, "OwnerChar", g_cmc, "self")
link(g, g_cmc, "CharacterMovement", is_fl, "self")
link(g, s_mv, "then", s_air, "execute")
link(g, is_fl, "ReturnValue", s_air, "bIsInAir")
link(g, s_air, "Output_Get", not_air, "A")
link(g, s_air, "then", s_grd, "execute")
link(g, not_air, "ReturnValue", s_grd, "bIsGrounded")
link(g, s_grd, "then", s_ngrd, "execute")
link(g, s_air, "Output_Get", s_ngrd, "bIsNotGrounded")
link(g, g_ow, "OwnerChar", is_cr, "self")
link(g, s_ngrd, "then", s_cr, "execute")
link(g, is_cr, "bIsCrouched", s_cr, "bIsCrouched")
link(g, s_fs, "Output_Get", gt_jp, "A")
link(g, s_air, "Output_Get", and_jp, "A")
link(g, gt_jp, "ReturnValue", and_jp, "B")
link(g, s_cr, "then", s_jp, "execute")
link(g, and_jp, "ReturnValue", s_jp, "bJumped")
link(g, s_fs, "Output_Get", lt_hl, "A")
link(g, s_jp, "then", s_hl, "execute")
link(g, lt_hl, "ReturnValue", s_hl, "bHeavyLand")

# GaitBlend = MapRangeClamped(Speed, 150, 600, 1.0, 3.0)
# StrideBlend = MapRangeClamped(Speed, 0, 150, 0.0, 1.0)
# StandingPlayRate = FClamp(Speed / AnimWalkSpeed if Speed<250 else (Speed/AnimRunSpeed if Speed<475 else Speed/AnimSprintSpeed), 0.75, 1.5)
# Piecewise GaitBlend: <=375 -> [175..350 => 1.0..2.0], >375 -> [375..620 => 2.0..3.0]
mr_gait = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 1680, 260, {"InRangeA": "175.0", "InRangeB": "350.0", "OutRangeA": "1.0", "OutRangeB": "2.0"})
mr_gait2 = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 1680, 400, {"InRangeA": "375.0", "InRangeB": "620.0", "OutRangeA": "2.0", "OutRangeB": "3.0"})
gt_g375 = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 1680, 540, {"B": "375.0"})
sel_gait = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 1840, 320)
s_gait = vnode(g, "GaitBlend", True, 1920, 0)
mr_str = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 1920, 180, {"InRangeA": "0.0", "InRangeB": "150.0", "OutRangeA": "0.0", "OutRangeB": "1.0"})
g_cur_str = vnode(g, "StrideBlend", False, 1920, 260)
g_dt_str = vnode(g, "CachedDelta", False, 1920, 320)
ge_str_acc = call_fn(g, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 2000, 260)
it_str_dn = call_fn(g, "/Script/Engine.KismetMathLibrary", "FInterpTo", 2000, 340, {"InterpSpeed": "7.5"})
sel_str = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 2080, 260)
s_str = vnode(g, "StrideBlend", True, 2160, 0)
g_aw = vnode(g, "AnimWalkSpeed", False, 2160, 220)
g_ar = vnode(g, "AnimRunSpeed", False, 2160, 300)
g_as = vnode(g, "AnimSprintSpeed", False, 2160, 380)
g_ac = vnode(g, "AnimCrouchSpeed", False, 2160, 460)
mr_as_wr = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 2360, 220, {"InRangeA": "1.0", "InRangeB": "2.0"})
mr_as_rs = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 2360, 340, {"InRangeA": "2.0", "InRangeB": "3.0"})
gt_gb2 = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 2360, 540, {"B": "2.0"})
sel_as = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 2540, 300)
div_spr = call_fn(g, "/Script/Engine.KismetMathLibrary", "Divide_DoubleDouble", 2720, 220)
fmax_str = call_fn(g, "/Script/Engine.KismetMathLibrary", "FMax", 2720, 140, {"B": "0.55"})
mr_wlk_cad = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 2720, 60, {"InRangeA": "1.0", "InRangeB": "2.0", "OutRangeA": "1.24", "OutRangeB": "0.98"})
div_spr_st = call_fn(g, "/Script/Engine.KismetMathLibrary", "Divide_DoubleDouble", 2820, 220)
mul_spr_cad = call_fn(g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 2860, 140)
div_c = call_fn(g, "/Script/Engine.KismetMathLibrary", "Divide_DoubleDouble", 2360, 460)
clp_sr = call_fn(g, "/Script/Engine.KismetMathLibrary", "FClamp", 2900, 220, {"Min": "0.75", "Max": "1.8"})
s_spr = vnode(g, "StandingPlayRate", True, 2400, 0)
clp_cr = call_fn(g, "/Script/Engine.KismetMathLibrary", "FClamp", 2640, 460, {"Min": "0.75", "Max": "1.4"})
s_cpr = vnode(g, "CrouchingPlayRate", True, 2660, 0)

link(g, s_spd, "Output_Get", mr_gait, "Value")
link(g, s_spd, "Output_Get", mr_gait2, "Value")
link(g, s_spd, "Output_Get", gt_g375, "A")
link(g, gt_g375, "ReturnValue", sel_gait, "bPickA")
link(g, mr_gait2, "ReturnValue", sel_gait, "A")
link(g, mr_gait, "ReturnValue", sel_gait, "B")
link(g, s_hl, "then", s_gait, "execute")
link(g, sel_gait, "ReturnValue", s_gait, "GaitBlend")
link(g, s_spd, "Output_Get", mr_str, "Value")
link(g, mr_str, "ReturnValue", ge_str_acc, "A")
link(g, g_cur_str, "StrideBlend", ge_str_acc, "B")
link(g, g_cur_str, "StrideBlend", it_str_dn, "Current")
link(g, mr_str, "ReturnValue", it_str_dn, "Target")
link(g, g_dt_str, "CachedDelta", it_str_dn, "DeltaTime")
link(g, ge_str_acc, "ReturnValue", sel_str, "bPickA")
link(g, mr_str, "ReturnValue", sel_str, "A")
link(g, it_str_dn, "ReturnValue", sel_str, "B")
link(g, s_gait, "then", s_str, "execute")
link(g, sel_str, "ReturnValue", s_str, "StrideBlend")
link(g, s_gait, "Output_Get", mr_as_wr, "Value")
link(g, g_aw, "AnimWalkSpeed", mr_as_wr, "OutRangeA")
link(g, g_ar, "AnimRunSpeed", mr_as_wr, "OutRangeB")
link(g, s_gait, "Output_Get", mr_as_rs, "Value")
link(g, g_ar, "AnimRunSpeed", mr_as_rs, "OutRangeA")
link(g, g_as, "AnimSprintSpeed", mr_as_rs, "OutRangeB")
link(g, s_gait, "Output_Get", gt_gb2, "A")
link(g, gt_gb2, "ReturnValue", sel_as, "bPickA")
link(g, mr_as_rs, "ReturnValue", sel_as, "A")
link(g, mr_as_wr, "ReturnValue", sel_as, "B")
link(g, s_spd, "Output_Get", div_spr, "A")
link(g, sel_as, "ReturnValue", div_spr, "B")
link(g, s_str, "Output_Get", fmax_str, "A")
link(g, s_gait, "Output_Get", mr_wlk_cad, "Value")
link(g, div_spr, "ReturnValue", div_spr_st, "A")
link(g, fmax_str, "ReturnValue", div_spr_st, "B")
link(g, div_spr_st, "ReturnValue", mul_spr_cad, "A")
link(g, mr_wlk_cad, "ReturnValue", mul_spr_cad, "B")
link(g, s_spd, "Output_Get", div_c, "A")
link(g, g_ac, "AnimCrouchSpeed", div_c, "B")
link(g, mul_spr_cad, "ReturnValue", clp_sr, "Value")
link(g, s_str, "then", s_spr, "execute")
link(g, clp_sr, "ReturnValue", s_spr, "StandingPlayRate")
link(g, div_c, "ReturnValue", clp_cr, "Value")
link(g, s_spr, "then", s_cpr, "execute")
link(g, clp_cr, "ReturnValue", s_cpr, "CrouchingPlayRate")

# Direction (-180..180) & 6-dir MoveDirIndex (0=F, 1=B, 2=LF, 3=LB, 4=RF, 5=RB)
arot = call_fn(g, "/Script/Engine.Actor", "K2_GetActorRotation", 2660, 140)
calc_d = call_fn(g, "/Script/Engine.AnimInstance", "CalculateDirection", 2900, 140)
s_dir = vnode(g, "Direction", True, 2900, 0)
abs_d = call_fn(g, "/Script/Engine.KismetMathLibrary", "Abs", 3140, 140)
is_f = call_fn(g, "/Script/Engine.KismetMathLibrary", "LessEqual_DoubleDouble", 3300, 120, {"B": "35.0"})
is_b = call_fn(g, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 3300, 200, {"B": "145.0"})
is_neg = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 3300, 280, {"B": "0.0"})
is_fwd_q = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 3300, 360, {"B": "95.0"})
# Compute side index: left(2/3), right(4/5)
sel_l = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectInt", 3500, 260, {"A": "2", "B": "3"})
sel_r = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectInt", 3500, 360, {"A": "4", "B": "5"})
sel_side = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectInt", 3680, 300)
sel_b = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectInt", 3860, 220, {"A": "1"})
sel_f = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectInt", 4040, 160, {"A": "0"})
s_mdi = vnode(g, "MoveDirIndex", True, 3140, 0)

link(g, g_ow, "OwnerChar", arot, "self")
link(g, s_vel, "Output_Get", calc_d, "Velocity")
link(g, arot, "ReturnValue", calc_d, "BaseRotation")
link(g, s_cpr, "then", s_dir, "execute")
link(g, calc_d, "ReturnValue", s_dir, "Direction")
link(g, s_dir, "Output_Get", abs_d, "A")
link(g, abs_d, "ReturnValue", is_f, "A")
link(g, abs_d, "ReturnValue", is_b, "A")
link(g, s_dir, "Output_Get", is_neg, "A")
link(g, abs_d, "ReturnValue", is_fwd_q, "A")
link(g, is_fwd_q, "ReturnValue", sel_l, "bPickA")
link(g, is_fwd_q, "ReturnValue", sel_r, "bPickA")
link(g, is_neg, "ReturnValue", sel_side, "bPickA")
link(g, sel_l, "ReturnValue", sel_side, "A")
link(g, sel_r, "ReturnValue", sel_side, "B")
link(g, is_b, "ReturnValue", sel_b, "bPickA")
link(g, sel_side, "ReturnValue", sel_b, "B")
link(g, is_f, "ReturnValue", sel_f, "bPickA")
link(g, sel_b, "ReturnValue", sel_f, "B")
link(g, s_dir, "then", s_mdi, "execute")
link(g, sel_f, "ReturnValue", s_mdi, "MoveDirIndex")

# LookPitch (-90..90) + AimSweepTime (0..1) from ControlRotation - ActorRotation
crot = call_fn(g, "/Script/Engine.Pawn", "GetControlRotation", 3140, 480)
drot = call_fn(g, "/Script/Engine.KismetMathLibrary", "NormalizedDeltaRotator", 3360, 480)
br_dr = call_fn(g, "/Script/Engine.KismetMathLibrary", "BreakRotator", 3560, 480)
clp_p = call_fn(g, "/Script/Engine.KismetMathLibrary", "FClamp", 3740, 440, {"Min": "-90.0", "Max": "90.0"})
s_lp = vnode(g, "LookPitch", True, 3400, 0)
mr_sw = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 3920, 440, {"InRangeA": "-90.0", "InRangeB": "90.0", "OutRangeA": "1.0", "OutRangeB": "0.0"})
s_sw = vnode(g, "AimSweepTime", True, 3660, 0)
mr_ly = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 3920, 500, {"InRangeA": "-180.0", "InRangeB": "180.0", "OutRangeA": "0.0", "OutRangeB": "1.0"})
s_lyt = vnode(g, "LookYawTime", True, 3790, 0)
# RotateL / RotateR ONLY when aiming & idle & |AimYawDelta| > 45 deg (unarmed uses TurnInPlace montages!)
gt_rr = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 3740, 560, {"B": "45.0"})
lt_rl = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 3740, 640, {"B": "-45.0"})
not_mv = call_fn(g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 3740, 720)
rot_aim = vnode(g, "bIsAiming", False, 3740, 800)
rot_nmov_aim = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 3860, 740)
and_rr = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 3940, 560)
and_rl = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 3940, 640)
s_rr = vnode(g, "bRotateR", True, 3920, 0)
s_rl = vnode(g, "bRotateL", True, 4160, 0)
# FlailRate = MapRangeClamped(VSize(Velocity), 0, 1000, 0.5, 2.5)
vsz = call_fn(g, "/Script/Engine.KismetMathLibrary", "VSize", 3940, 760)
mr_fl = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 4120, 760, {"InRangeA": "0.0", "InRangeB": "1000.0", "OutRangeA": "0.5", "OutRangeB": "2.5"})
s_flr = vnode(g, "FlailRate", True, 4400, 0)
# LeanAlpha = SelectFloat(bShouldMove, 0.35, 0.0)
sel_la = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 4120, 860, {"A": "0.35", "B": "0.0"})
s_la = vnode(g, "LeanAlpha", True, 4640, 0)

link(g, g_ow, "OwnerChar", crot, "self")
link(g, crot, "ReturnValue", drot, "A")
link(g, arot, "ReturnValue", drot, "B")
link(g, drot, "ReturnValue", br_dr, "InRot")
link(g, br_dr, "Pitch", clp_p, "Value")
link(g, s_mdi, "then", s_lp, "execute")
link(g, clp_p, "ReturnValue", s_lp, "LookPitch")
link(g, s_lp, "Output_Get", mr_sw, "Value")
link(g, s_lp, "then", s_sw, "execute")
link(g, mr_sw, "ReturnValue", s_sw, "AimSweepTime")
link(g, br_dr, "Yaw", mr_ly, "Value")
link(g, s_sw, "then", s_lyt, "execute")
link(g, mr_ly, "ReturnValue", s_lyt, "LookYawTime")
link(g, br_dr, "Yaw", gt_rr, "A")
link(g, br_dr, "Yaw", lt_rl, "A")
link(g, s_mv, "Output_Get", not_mv, "A")
link(g, not_mv, "ReturnValue", rot_nmov_aim, "A")
link(g, rot_aim, "bIsAiming", rot_nmov_aim, "B")
link(g, gt_rr, "ReturnValue", and_rr, "A")
link(g, rot_nmov_aim, "ReturnValue", and_rr, "B")
link(g, lt_rl, "ReturnValue", and_rl, "A")
link(g, rot_nmov_aim, "ReturnValue", and_rl, "B")
link(g, s_lyt, "then", s_rr, "execute")
link(g, and_rr, "ReturnValue", s_rr, "bRotateR")
link(g, s_rr, "then", s_rl, "execute")
link(g, and_rl, "ReturnValue", s_rl, "bRotateL")
link(g, s_vel, "Output_Get", vsz, "A")
link(g, vsz, "ReturnValue", mr_fl, "Value")
link(g, s_rl, "then", s_flr, "execute")
link(g, mr_fl, "ReturnValue", s_flr, "FlailRate")
link(g, s_mv, "Output_Get", sel_la, "bPickA")
link(g, s_flr, "then", s_la, "execute")
link(g, sel_la, "ReturnValue", s_la, "LeanAlpha")
# StopL / StopR foot phase from Feet_Position (< 0 -> Left foot stopping, >= 0 -> Right foot stopping), gated on Speed < 160 so Run->Idle smooths without StopL leg whip!
cv_fp = call_fn(g, "/Script/Engine.AnimInstance", "GetCurveValue", 4640, 220, {"CurveName": "Feet_Position"})
lt_fp = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 4820, 220, {"B": "0.0"})
not_fp = call_fn(g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 4980, 300)
lt_st_sp = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 4820, 360, {"B": "85.0"})
and_stl = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5000, 220)
and_str = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5000, 360)
s_stl = vnode(g, "bStopL", True, 4900, 0)
s_strp = vnode(g, "bStopR", True, 5140, 0)
link(g, cv_fp, "ReturnValue", lt_fp, "A")
link(g, lt_fp, "ReturnValue", not_fp, "A")
link(g, s_spd, "Output_Get", lt_st_sp, "A")
link(g, lt_fp, "ReturnValue", and_stl, "A")
link(g, lt_st_sp, "ReturnValue", and_stl, "B")
link(g, not_fp, "ReturnValue", and_str, "A")
link(g, lt_st_sp, "ReturnValue", and_str, "B")
link(g, s_la, "then", s_stl, "execute")
link(g, and_stl, "ReturnValue", s_stl, "bStopL")
link(g, s_stl, "then", s_strp, "execute")
link(g, and_str, "ReturnValue", s_strp, "bStopR")

# TurnInPlace dynamic montage trigger (TurnRotateSlot: ALS_UE58 MapRangeClamped(45..180 -> 0.75..0.0) delay)
# + Apply RotationAmount curve (ALREADY in deg/sec!) directly to OwnerChar world Yaw when idle!
ra_cv = call_fn(g, "/Script/Engine.AnimInstance", "GetCurveValue", 5160, 480, {"CurveName": "RotationAmount"})
ra_dt = vnode(g, "CachedDelta", False, 5160, 560)
ra_mul1 = call_fn(g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 5320, 520)
ra_m_r180 = vnode(g, "AM_TurnIP_R180", False, 5160, 640)
ra_m_l180 = vnode(g, "AM_TurnIP_L180", False, 5160, 720)
ra_p_r180 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_IsPlaying", 5320, 640)
ra_p_l180 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_IsPlaying", 5320, 720)
ra_is180 = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanOR", 5480, 680)
ra_rate_s = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 5640, 680, {"A": "1.2", "B": "1.0"})
ra_mul_r = call_fn(g, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", 5480, 520)
ra_abs = call_fn(g, "/Script/Engine.KismetMathLibrary", "Abs", 5600, 520)
ra_gt = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 5740, 520, {"B": "0.0001"})
ra_and = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5880, 480)
ra_br = spawn_key(g, "NODE K2Node_IfThenElse", 5220, 0)
ra_mk = call_fn(g, "/Script/Engine.KismetMathLibrary", "MakeRotator", 5880, 580, {"Roll": "0.0", "Pitch": "0.0"})
ra_add = call_fn(g, "/Script/Engine.Actor", "K2_AddActorWorldRotation", 5380, -140, {"bSweep": "false", "bTeleport": "true"})

tip_abs = call_fn(g, "/Script/Engine.KismetMathLibrary", "Abs", 5420, 180)
tip_gt45 = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 5560, 180, {"B": "45.0"})
tip_lt5 = call_fn(g, "/Script/Engine.KismetMathLibrary", "Less_DoubleDouble", 5420, 220, {"B": "5.0"})
tip_and0 = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5500, 220)
tip_ncr = call_fn(g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 5420, 260)
tip_grd = vnode(g, "bIsGrounded", False, 5420, 320)
tip_and1 = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5580, 260)
tip_and2 = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5720, 220)
tip_and3 = call_fn(g, "/Script/Engine.KismetMathLibrary", "BooleanAND", 5860, 200)
tip_br_elig = spawn_key(g, "NODE K2Node_IfThenElse", 5640, 0)
tip_rst0 = vnode(g, "TurnInPlaceTimer", True, 5880, 120, {"TurnInPlaceTimer": "0.0"})
tip_br_mvstop = spawn_key(g, "NODE K2Node_IfThenElse", 6100, 120)
tip_slot_act = call_fn(g, "/Script/Engine.AnimInstance", "IsSlotActive", 6100, 220, {"SlotNodeName": "TurnRotateSlot"})
tip_br_sstop = spawn_key(g, "NODE K2Node_IfThenElse", 6320, 120)
tip_stop_slot = call_fn(g, "/Script/Engine.AnimInstance", "StopSlotAnimation", 6540, 120, {"InBlendOutTime": "0.15", "SlotNodeName": "TurnRotateSlot"})

tip_is_mt = call_fn(g, "/Script/Engine.AnimInstance", "IsAnyMontagePlaying", 5880, 340)
tip_not_mt = call_fn(g, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 6060, 340)
tip_br_mt = spawn_key(g, "NODE K2Node_IfThenElse", 5900, 0)
tip_gtmr = vnode(g, "TurnInPlaceTimer", False, 6080, 180)
tip_dt = vnode(g, "CachedDelta", False, 6080, 240)
tip_add = call_fn(g, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", 6240, 180)
tip_stmr = vnode(g, "TurnInPlaceTimer", True, 6160, 0)
tip_delay = call_fn(g, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 6240, 260, {"InRangeA": "45.0", "InRangeB": "180.0", "OutRangeA": "0.75", "OutRangeB": "0.0"})
tip_ge45 = call_fn(g, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 6400, 180)
tip_br_go = spawn_key(g, "NODE K2Node_IfThenElse", 6420, 0)
tip_rst1 = vnode(g, "TurnInPlaceTimer", True, 6660, 0, {"TurnInPlaceTimer": "0.0"})

tip_ge130 = call_fn(g, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", 6440, 240, {"B": "130.0"})
tip_is_r = call_fn(g, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 6440, 320, {"B": "0.0"})
tip_sel_ltd = call_fn(g, "/Script/Engine.KismetMathLibrary", "SelectFloat", 6440, 400, {"A": "1.0", "B": "-1.0"})
tip_s_ltd = vnode(g, "LastTurnDir", True, 6560, 0)
tip_br_180 = spawn_key(g, "NODE K2Node_IfThenElse", 6740, 0)
tip_br_r180 = spawn_key(g, "NODE K2Node_IfThenElse", 6960, -120)
tip_br_r90 = spawn_key(g, "NODE K2Node_IfThenElse", 6960, 120)
tip_m_r180 = vnode(g, "AM_TurnIP_R180", False, 6960, -240)
tip_m_l180 = vnode(g, "AM_TurnIP_L180", False, 6960, -180)
tip_m_r90 = vnode(g, "AM_TurnIP_R90", False, 6960, 260)
tip_m_l90 = vnode(g, "AM_TurnIP_L90", False, 6960, 320)
tip_p_r180 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_Play", 7220, -240, {"InPlayRate": "1.2", "InTimeToStartMontageAt": "0.0", "bStopAllMontages": "true"})
tip_p_l180 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_Play", 7220, -80, {"InPlayRate": "1.2", "InTimeToStartMontageAt": "0.0", "bStopAllMontages": "true"})
tip_p_r90 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_Play", 7220, 100, {"InPlayRate": "1.0", "InTimeToStartMontageAt": "0.0", "bStopAllMontages": "true"})
tip_p_l90 = call_fn(g, "/Script/Engine.AnimInstance", "Montage_Play", 7220, 260, {"InPlayRate": "1.0", "InTimeToStartMontageAt": "0.0", "bStopAllMontages": "true"})

link(g, ra_cv, "ReturnValue", ra_mul1, "A")
link(g, ra_dt, "CachedDelta", ra_mul1, "B")
link(g, ra_m_r180, "AM_TurnIP_R180", ra_p_r180, "Montage")
link(g, ra_m_l180, "AM_TurnIP_L180", ra_p_l180, "Montage")
link(g, ra_p_r180, "ReturnValue", ra_is180, "A")
link(g, ra_p_l180, "ReturnValue", ra_is180, "B")
link(g, ra_is180, "ReturnValue", ra_rate_s, "bPickA")
link(g, ra_mul1, "ReturnValue", ra_mul_r, "A")
link(g, ra_rate_s, "ReturnValue", ra_mul_r, "B")
link(g, ra_mul_r, "ReturnValue", ra_abs, "A")
link(g, ra_abs, "ReturnValue", ra_gt, "A")
link(g, not_mv, "ReturnValue", ra_and, "A")
link(g, ra_gt, "ReturnValue", ra_and, "B")
link(g, ra_mul_r, "ReturnValue", ra_mk, "Yaw")
link(g, g_ow, "OwnerChar", ra_add, "self")
link(g, ra_mk, "ReturnValue", ra_add, "DeltaRotation")
link(g, s_strp, "then", ra_br, "execute")
link(g, ra_and, "ReturnValue", ra_br, "Condition")
link(g, ra_br, "then", ra_add, "execute")
link(g, ra_add, "then", tip_br_elig, "execute")
link(g, ra_br, "else", tip_br_elig, "execute")

link(g, br_dr, "Yaw", tip_abs, "A")
link(g, tip_abs, "ReturnValue", tip_gt45, "A")
link(g, s_cr, "Output_Get", tip_ncr, "A")
link(g, s_spd, "Output_Get", tip_lt5, "A")
link(g, not_mv, "ReturnValue", tip_and0, "A")
link(g, tip_lt5, "ReturnValue", tip_and0, "B")
link(g, tip_and0, "ReturnValue", tip_and1, "A")
link(g, tip_ncr, "ReturnValue", tip_and1, "B")
link(g, tip_and1, "ReturnValue", tip_and2, "A")
link(g, tip_grd, "bIsGrounded", tip_and2, "B")
link(g, tip_and2, "ReturnValue", tip_and3, "A")
link(g, tip_gt45, "ReturnValue", tip_and3, "B")
link(g, tip_and3, "ReturnValue", tip_br_elig, "Condition")
link(g, tip_br_elig, "else", tip_rst0, "execute")
link(g, tip_rst0, "then", tip_br_mvstop, "execute")
link(g, s_mv, "Output_Get", tip_br_mvstop, "Condition")
link(g, tip_br_mvstop, "then", tip_br_sstop, "execute")
link(g, tip_slot_act, "ReturnValue", tip_br_sstop, "Condition")
link(g, tip_br_sstop, "then", tip_stop_slot, "execute")
link(g, tip_br_elig, "then", tip_br_mt, "execute")
link(g, tip_is_mt, "ReturnValue", tip_not_mt, "A")
link(g, tip_not_mt, "ReturnValue", tip_br_mt, "Condition")
link(g, tip_gtmr, "TurnInPlaceTimer", tip_add, "A")
link(g, tip_dt, "CachedDelta", tip_add, "B")
link(g, tip_br_mt, "then", tip_stmr, "execute")
link(g, tip_add, "ReturnValue", tip_stmr, "TurnInPlaceTimer")
link(g, tip_abs, "ReturnValue", tip_delay, "Value")
link(g, tip_stmr, "Output_Get", tip_ge45, "A")
link(g, tip_delay, "ReturnValue", tip_ge45, "B")
link(g, tip_stmr, "then", tip_br_go, "execute")
link(g, tip_ge45, "ReturnValue", tip_br_go, "Condition")
link(g, tip_br_go, "then", tip_rst1, "execute")
link(g, tip_abs, "ReturnValue", tip_ge130, "A")
link(g, br_dr, "Yaw", tip_is_r, "A")
link(g, tip_is_r, "ReturnValue", tip_sel_ltd, "bPickA")
link(g, tip_rst1, "then", tip_s_ltd, "execute")
link(g, tip_sel_ltd, "ReturnValue", tip_s_ltd, "LastTurnDir")
link(g, tip_s_ltd, "then", tip_br_180, "execute")
link(g, tip_ge130, "ReturnValue", tip_br_180, "Condition")
link(g, tip_br_180, "then", tip_br_r180, "execute")
link(g, tip_is_r, "ReturnValue", tip_br_r180, "Condition")
link(g, tip_br_180, "else", tip_br_r90, "execute")
link(g, tip_is_r, "ReturnValue", tip_br_r90, "Condition")
link(g, tip_br_r180, "then", tip_p_r180, "execute")
link(g, tip_m_r180, "AM_TurnIP_R180", tip_p_r180, "MontageToPlay")
link(g, tip_br_r180, "else", tip_p_l180, "execute")
link(g, tip_m_l180, "AM_TurnIP_L180", tip_p_l180, "MontageToPlay")
link(g, tip_br_r90, "then", tip_p_r90, "execute")
link(g, tip_m_r90, "AM_TurnIP_R90", tip_p_r90, "MontageToPlay")
link(g, tip_br_r90, "else", tip_p_l90, "execute")
link(g, tip_m_l90, "AM_TurnIP_L90", tip_p_l90, "MontageToPlay")

# ==============================================================================
# 2. UpdateOverlayAndHandIK() — 13-state lookup + strict override zeroing!
# ==============================================================================
og = "UpdateOverlayAndHandIK"
o_ent = entry_id(og)
o_idx = vnode(og, "OverlayIndex", False, -900, 140)
# Override mask: bIsMantling || bIsRagdoll || bIsRolling || bIsGettingUp || bIsSliding
o_mn = vnode(og, "bIsMantling", False, -900, 260)
o_rg = vnode(og, "bIsRagdoll", False, -900, 320)
o_rl = vnode(og, "bIsRolling", False, -900, 380)
o_gu = vnode(og, "bIsGettingUp", False, -900, 440)
o_sl = vnode(og, "bIsSliding", False, -900, 500)
or1 = call_fn(og, "/Script/Engine.KismetMathLibrary", "BooleanOR", -700, 280)
or2 = call_fn(og, "/Script/Engine.KismetMathLibrary", "BooleanOR", -540, 360)
or3 = call_fn(og, "/Script/Engine.KismetMathLibrary", "BooleanOR", -380, 420)
or4 = call_fn(og, "/Script/Engine.KismetMathLibrary", "BooleanOR", -220, 460)
mask = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", -40, 440, {"A": "0.0", "B": "1.0"})
link(og, o_mn, "bIsMantling", or1, "A")
link(og, o_rg, "bIsRagdoll", or1, "B")
link(og, o_rl, "bIsRolling", or2, "A")
link(og, o_gu, "bIsGettingUp", or2, "B")
link(og, or1, "ReturnValue", or3, "A")
link(og, or2, "ReturnValue", or3, "B")
link(og, or3, "ReturnValue", or4, "A")
link(og, o_sl, "bIsSliding", or4, "B")
link(og, or4, "ReturnValue", mask, "bPickA")

# Clamp OverlayIndex 0..12
o_clp = call_fn(og, "/Script/Engine.KismetMathLibrary", "Clamp", -680, 140, {"Min": "0", "Max": "12"})
link(og, o_idx, "OverlayIndex", o_clp, "Value")

# OverlayPoseTime: select CrouchTime / AimCrouchTime / AimTime / MoveTime / StandTime
o_st, p_st = safe_array_get(og, "OvStandTime", o_clp, "ReturnValue", -400, 620)
o_mv, p_mv = safe_array_get(og, "OvMoveTime", o_clp, "ReturnValue", -400, 720)
o_cr, p_cr = safe_array_get(og, "OvCrouchTime", o_clp, "ReturnValue", -400, 820)
o_am, p_am = safe_array_get(og, "OvAimTime", o_clp, "ReturnValue", -400, 920)
o_ac, p_ac = safe_array_get(og, "OvAimCrouchTime", o_clp, "ReturnValue", -400, 1020)
o_hs, p_hs = safe_array_get(og, "OvHasSweep", o_clp, "ReturnValue", -400, 1120)
o_bmov = vnode(og, "bShouldMove", False, -200, 720)
o_bcr = vnode(og, "bIsCrouched", False, -200, 820)
o_baim = vnode(og, "bIsAiming", False, -200, 920)
sel_sm = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 0, 680)
sel_cr = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 160, 780)
sel_aa = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 160, 940)
sel_fin = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 340, 820)
s_opt = vnode(og, "OverlayPoseTime", True, 0, 0)
link(og, o_bmov, "bShouldMove", sel_sm, "bPickA")
link(og, o_mv, p_mv, sel_sm, "A")
link(og, o_st, p_st, sel_sm, "B")
link(og, o_bcr, "bIsCrouched", sel_cr, "bPickA")
link(og, o_cr, p_cr, sel_cr, "A")
link(og, sel_sm, "ReturnValue", sel_cr, "B")
link(og, o_bcr, "bIsCrouched", sel_aa, "bPickA")
link(og, o_ac, p_ac, sel_aa, "A")
link(og, o_am, p_am, sel_aa, "B")
link(og, o_baim, "bIsAiming", sel_fin, "bPickA")
link(og, sel_aa, "ReturnValue", sel_fin, "A")
link(og, sel_cr, "ReturnValue", sel_fin, "B")
link(og, o_ent, "then", s_opt, "execute")
link(og, sel_fin, "ReturnValue", s_opt, "OverlayPoseTime")

# OverlayAimAlpha = (bIsAiming && OvHasSweep[idx]) ? 1.0 : 0.0
and_sw = call_fn(og, "/Script/Engine.KismetMathLibrary", "BooleanAND", 340, 1120)
sel_oa = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 500, 1120, {"A": "1.0", "B": "0.0"})
s_oaa = vnode(og, "OverlayAimAlpha", True, 240, 0)
sel_laa = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 680, 1120, {"A": "1.0", "B": "1.0"})
s_laa = vnode(og, "LookAimAlpha", True, 480, 0)
sel_sec = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectFloat", 680, 1220, {"A": "0.20", "B": "0.15"})
s_sec = vnode(og, "SecondaryAlpha", True, 720, 0)
link(og, o_baim, "bIsAiming", and_sw, "A")
link(og, o_hs, p_hs, and_sw, "B")
link(og, and_sw, "ReturnValue", sel_oa, "bPickA")
link(og, s_opt, "then", s_oaa, "execute")
link(og, sel_oa, "ReturnValue", s_oaa, "OverlayAimAlpha")
link(og, and_sw, "ReturnValue", sel_laa, "bPickA")
link(og, s_oaa, "then", s_laa, "execute")
link(og, sel_laa, "ReturnValue", s_laa, "LookAimAlpha")
link(og, o_baim, "bIsAiming", sel_sec, "bPickA")
link(og, s_laa, "then", s_sec, "execute")
link(og, sel_sec, "ReturnValue", s_sec, "SecondaryAlpha")

# Lookup and multiply by override mask for LayerSpine/ArmL/ArmR/HandL/HandR/HandIKAlphaL/R
prev_e = (s_sec, "then")
for k, (arr_v, dst_v) in enumerate([
    ("OvLayerSpine", "LayerSpine"),
    ("OvLayerHead", "LayerHead"),
    ("OvLayerArmL", "LayerArmL"),
    ("OvLayerArmR", "LayerArmR"),
    ("OvLayerSpineAdd", "LayerSpineAdd"),
    ("OvLayerHeadAdd", "LayerHeadAdd"),
    ("OvLayerArmLAdd", "LayerArmLAdd"),
    ("OvLayerArmRAdd", "LayerArmRAdd"),
    ("OvLayerHandL", "LayerHandL"),
    ("OvLayerHandR", "LayerHandR"),
    ("OvHandIKAlphaL", "HandIKAlphaL"),
    ("OvHandIKAlphaR", "HandIKAlphaR"),
]):
    xn = 980 + k * 240
    gn, gp = safe_array_get(og, arr_v, o_clp, "ReturnValue", xn, 240)
    mul = call_fn(og, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", xn, 140)
    sn = vnode(og, dst_v, True, xn, 0)
    link(og, gn, gp, mul, "A")
    link(og, mask, "ReturnValue", mul, "B")
    link(og, prev_e[0], prev_e[1], sn, "execute")
    link(og, mul, "ReturnValue", sn, dst_v)
    prev_e = (sn, "then")

# HandIKLOffset & HandIKROffset (prefer LiveHandIKTargetL when HeldSkeletalMesh has HandIK_Left socket, else Aim/Stand!)
hl_st, phls = safe_array_get(og, "OvHandIKLStand", o_clp, "ReturnValue", 2680, 200)
hl_am, phla = safe_array_get(og, "OvHandIKLAim", o_clp, "ReturnValue", 2680, 300)
sv_l = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectVector", 2880, 240)
g_hlive = vnode(og, "bHasLiveHandIKL", False, 2760, 420)
g_vlive = vnode(og, "LiveHandIKTargetL", False, 2760, 500)
sv_l_live = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectVector", 2960, 380)
s_hlo = vnode(og, "HandIKLOffset", True, 3020, 0)
hr_st, phrs = safe_array_get(og, "OvHandIKRStand", o_clp, "ReturnValue", 3120, 200)
hr_am, phra = safe_array_get(og, "OvHandIKRAim", o_clp, "ReturnValue", 3120, 300)
sv_r = call_fn(og, "/Script/Engine.KismetMathLibrary", "SelectVector", 3320, 240)
s_hro = vnode(og, "HandIKROffset", True, 3320, 0)

link(og, o_baim, "bIsAiming", sv_l, "bPickA")
link(og, hl_am, phla, sv_l, "A")
link(og, hl_st, phls, sv_l, "B")
link(og, g_hlive, "bHasLiveHandIKL", sv_l_live, "bPickA")
link(og, g_vlive, "LiveHandIKTargetL", sv_l_live, "A")
link(og, sv_l, "ReturnValue", sv_l_live, "B")
link(og, prev_e[0], prev_e[1], s_hlo, "execute")
link(og, sv_l_live, "ReturnValue", s_hlo, "HandIKLOffset")
link(og, o_baim, "bIsAiming", sv_r, "bPickA")
link(og, hr_am, phra, sv_r, "A")
link(og, hr_st, phrs, sv_r, "B")
link(og, s_hlo, "then", s_hro, "execute")
link(og, sv_r, "ReturnValue", s_hro, "HandIKROffset")

# ==============================================================================
# 3. UpdateFootIK() — downward ground traces & slope tilt for foot_l & foot_r!
# ==============================================================================
fg = "UpdateFootIK"
f_ent = entry_id(fg)
f_air = vnode(fg, "bIsInAir", False, -600, 120)
f_rg = vnode(fg, "bIsRagdoll", False, -600, 200)
f_sl = vnode(fg, "bIsSliding", False, -600, 280)
f_mn = vnode(fg, "bIsMantling", False, -600, 360)
fo1 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanOR", -400, 160)
fo2 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanOR", -400, 300)
fo3 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanOR", -240, 220)
f_alp = call_fn(fg, "/Script/Engine.KismetMathLibrary", "SelectFloat", -60, 220, {"A": "0.0"})
s_fia = vnode(fg, "FootIKAlpha", True, 120, 0)
g_sp_top = vnode(fg, "Speed", False, -400, 440)
mr_ik_top = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", -220, 440, {"InRangeA": "200.0", "InRangeB": "260.0", "OutRangeA": "1.0", "OutRangeB": "0.0"})
link(fg, f_air, "bIsInAir", fo1, "A")
link(fg, f_rg, "bIsRagdoll", fo1, "B")
link(fg, f_sl, "bIsSliding", fo2, "A")
link(fg, f_mn, "bIsMantling", fo2, "B")
link(fg, fo1, "ReturnValue", fo3, "A")
link(fg, fo2, "ReturnValue", fo3, "B")
link(fg, fo3, "ReturnValue", f_alp, "bPickA")
link(fg, g_sp_top, "Speed", mr_ik_top, "Value")
link(fg, mr_ik_top, "ReturnValue", f_alp, "B")
link(fg, f_ent, "then", s_fia, "execute")
link(fg, f_alp, "ReturnValue", s_fia, "FootIKAlpha")

f_ow = vnode(fg, "OwnerChar", False, 120, 220)
f_msh = vnode(fg, "Mesh", False, 300, 220, class_path="/Script/Engine.Character")
f_aloc = call_fn(fg, "/Script/Engine.Actor", "K2_GetActorLocation", 300, 320)
f_bal = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakVector", 480, 320)
# Floor reference Z = ActorZ - 90.0 (or -60.0 crouched) matching CapsuleHalfHeight!
f_cr = vnode(fg, "bIsCrouched", False, 480, 420)
f_hh = call_fn(fg, "/Script/Engine.KismetMathLibrary", "SelectFloat", 640, 400, {"A": "60.0", "B": "90.0"})
f_refz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Subtract_DoubleDouble", 820, 340)
link(fg, f_ow, "OwnerChar", f_msh, "self")
link(fg, f_ow, "OwnerChar", f_aloc, "self")
link(fg, f_aloc, "ReturnValue", f_bal, "InVec")
link(fg, f_cr, "bIsCrouched", f_hh, "bPickA")
link(fg, f_bal, "Z", f_refz, "A")
link(fg, f_hh, "ReturnValue", f_refz, "B")

prev_fe = (s_fia, "then")
z_nodes = {}
g_dt_fk = vnode(fg, "CachedDelta", False, 1040, 880)
g_sp_fk = vnode(fg, "Speed", False, 1040, 940)
mtp_fk = call_fn(fg, "/Script/Engine.AnimInstance", "IsAnyMontagePlaying", 1040, 1020)
not_mtp_fk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Not_PreBool", 1220, 1020)
le_wlk_fk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "LessEqual_DoubleDouble", 1220, 980, {"B": "238.0"})
and_wlk_fk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanAND", 1680, 960)
mr_ik_spd = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MapRangeClamped", 860, 500, {"InRangeA": "200.0", "InRangeB": "260.0", "OutRangeA": "1.0", "OutRangeB": "0.0"})
gt_fia_fk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", 1220, 1080, {"B": "0.5"})
mxf_fk = call_fn(fg, "/Script/Engine.SceneComponent", "K2_GetComponentToWorld", 1220, 820)
bmxf_fk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakTransform", 1380, 820)
link(fg, mtp_fk, "ReturnValue", not_mtp_fk, "A")
link(fg, not_mtp_fk, "ReturnValue", and_wlk_fk, "A")
link(fg, g_sp_fk, "Speed", le_wlk_fk, "A")
link(fg, g_sp_fk, "Speed", mr_ik_spd, "Value")
link(fg, le_wlk_fk, "ReturnValue", and_wlk_fk, "B")
link(fg, s_fia, "Output_Get", gt_fia_fk, "A")
link(fg, f_msh, "Mesh", mxf_fk, "self")
link(fg, mxf_fk, "ReturnValue", bmxf_fk, "InTransform")

for idx_f, (bname, lk_curve, blk_var, flw_var, flcs_var, fla_var, off_var, rot_var) in enumerate([
    ("foot_l", "FootLock_L", "bFootLockedL", "FootLockWorldL", "FootLockTargetCS_L", "FootLockAlphaL", "FootOffsetL", "FootRotL"),
    ("foot_r", "FootLock_R", "bFootLockedR", "FootLockWorldR", "FootLockTargetCS_R", "FootLockAlphaR", "FootOffsetR", "FootRotR"),
]):
    bx = 1040 + idx_f * 2400
    fsl = call_fn(fg, "/Script/Engine.SceneComponent", "GetSocketLocation", bx, 200, {"InSocketName": bname})
    bf = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakVector", bx + 180, 200)
    upz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", bx + 340, 140, {"B": "50.0"})
    dnz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Subtract_DoubleDouble", bx + 340, 240, {"B": "45.0"})
    st_v = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeVector", bx + 500, 140)
    en_v = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeVector", bx + 500, 240)
    tr = call_fn(fg, "/Script/Engine.KismetSystemLibrary", "LineTraceSingle", bx + 680, 0, {"TraceChannel": "TraceTypeQuery1", "DrawDebugType": "None", "bIgnoreSelf": "true"})
    bh = call_fn(fg, "/Script/Engine.GameplayStatics", "BreakHitResult", bx + 680, 240)
    bi = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakVector", bx + 900, 240)
    dz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Subtract_DoubleDouble", bx + 1060, 240)
    clpz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "FClamp", bx + 1060, 340, {"Min": "-22.0", "Max": "22.0"})
    selz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "SelectFloat", bx + 1060, 440, {"B": "0.0"})
    mul_dz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", bx + 1160, 440)
    # Ground normal -> slope pitch/roll (Atan2)
    bn = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakVector", bx + 900, 360)
    at_p = call_fn(fg, "/Script/Engine.KismetMathLibrary", "DegAtan2", bx + 1060, 660)
    at_r = call_fn(fg, "/Script/Engine.KismetMathLibrary", "DegAtan2", bx + 1060, 760)
    neg_p = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", bx + 1200, 660, {"B": "-1.0"})
    mul_rp = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", bx + 1260, 660)
    mul_rr = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Multiply_DoubleDouble", bx + 1260, 760)
    mkrot = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeRotator", bx + 1320, 760, {"Yaw": "0.0"})
    g_crot = vnode(fg, rot_var, False, bx + 1180, 860)
    rit_rot = call_fn(fg, "/Script/Engine.KismetMathLibrary", "RInterpTo", bx + 1320, 760, {"InterpSpeed": "30.0"})
    srot = vnode(fg, rot_var, True, bx + 1180, 0)

    # World-space FootLock logic (using FootLock_L/R >= 0.90 at walk speed <= 238 cm/s):
    lk_cv = call_fn(fg, "/Script/Engine.AnimInstance", "GetCurveValue", bx + 1360, 200, {"CurveName": lk_curve})
    lk_ge = call_fn(fg, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", bx + 1520, 200, {"B": "0.90"})
    lk_mov_and = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanAND", bx + 1680, 200)
    lk_want = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanAND", bx + 1840, 200)
    br_want = spawn_key(fg, "NODE K2Node_IfThenElse", bx + 1420, 0)

    g_blk = vnode(fg, blk_var, False, bx + 1420, 340)
    not_blk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Not_PreBool", bx + 1580, 340)
    g_flw = vnode(fg, flw_var, False, bx + 1420, 420)
    sub_fl = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", bx + 1580, 420)
    dist_fl = call_fn(fg, "/Script/Engine.KismetMathLibrary", "VSizeXY", bx + 1740, 420)
    gt_leash = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Greater_DoubleDouble", bx + 1900, 420, {"B": "34.0"})
    sub_msh_f = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Subtract_VectorVector", bx + 1580, 500)
    dist_msh_f = call_fn(fg, "/Script/Engine.KismetMathLibrary", "VSizeXY", bx + 1740, 500)
    gt_msh_f = call_fn(fg, "/Script/Engine.KismetMathLibrary", "LessEqual_DoubleDouble", bx + 1900, 500, {"B": "34.0"})
    ge_lock_spd = call_fn(fg, "/Script/Engine.KismetMathLibrary", "GreaterEqual_DoubleDouble", bx + 1900, 580, {"B": "12.0"})
    and_cap_vld0 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanAND", bx + 2080, 380)
    and_cap_vld = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BooleanAND", bx + 2240, 380)
    br_cap = spawn_key(fg, "NODE K2Node_IfThenElse", bx + 1680, 0)
    br_islk = spawn_key(fg, "NODE K2Node_IfThenElse", bx + 1780, 60)
    br_leash = spawn_key(fg, "NODE K2Node_IfThenElse", bx + 1920, 60)
    s_flw = vnode(fg, flw_var, True, bx + 1900, -100)
    s_blkt = vnode(fg, blk_var, True, bx + 2120, -100, {blk_var: "true"})

    g_flw2 = vnode(fg, flw_var, False, bx + 1900, 140)
    brk_flw2 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "BreakVector", bx + 2060, 140)
    add_flz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "Add_DoubleDouble", bx + 2060, 220, {"B": "13.5"})
    sel_flz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "SelectFloat", bx + 2160, 220)
    mk_tw = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeVector", bx + 2240, 140)
    s_flcs = vnode(fg, flcs_var, True, bx + 2340, 0)
    int_fla1 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "FInterpTo", bx + 2440, 80, {"InterpSpeed": "15.0"})
    s_fla1 = vnode(fg, fla_var, True, bx + 2580, 0)

    s_blkf = vnode(fg, blk_var, True, bx + 1680, 120, {blk_var: "false"})
    g_fla = vnode(fg, fla_var, False, bx + 1880, 120)
    int_fla0 = call_fn(fg, "/Script/Engine.KismetMathLibrary", "FInterpTo", bx + 2040, 120, {"Target": "0.0", "InterpSpeed": "24.0"})
    s_fla0 = vnode(fg, fla_var, True, bx + 2240, 120)

    sel_offz = call_fn(fg, "/Script/Engine.KismetMathLibrary", "SelectFloat", bx + 2580, 320, {"A": "0.0"})
    mkoff = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeVector", bx + 2760, 320, {"X": "0.0", "Y": "0.0"})
    g_coff = vnode(fg, off_var, False, bx + 2760, 420)
    vit_off = call_fn(fg, "/Script/Engine.KismetMathLibrary", "VInterpTo", bx + 2920, 320, {"InterpSpeed": "15.0"})
    soff = vnode(fg, off_var, True, bx + 2840, 0)

    link(fg, f_msh, "Mesh", fsl, "self")
    link(fg, fsl, "ReturnValue", bf, "InVec")
    link(fg, f_refz, "ReturnValue", upz, "A")
    link(fg, f_refz, "ReturnValue", dnz, "A")
    link(fg, bf, "X", st_v, "X"); link(fg, bf, "Y", st_v, "Y"); link(fg, upz, "ReturnValue", st_v, "Z")
    link(fg, bf, "X", en_v, "X"); link(fg, bf, "Y", en_v, "Y"); link(fg, dnz, "ReturnValue", en_v, "Z")
    link(fg, prev_fe[0], prev_fe[1], tr, "execute")
    link(fg, st_v, "ReturnValue", tr, "Start")
    link(fg, en_v, "ReturnValue", tr, "End")
    link(fg, tr, "OutHit", bh, "Hit")
    link(fg, bh, "ImpactPoint", bi, "InVec")
    link(fg, bi, "Z", dz, "A"); link(fg, f_refz, "ReturnValue", dz, "B")
    link(fg, dz, "ReturnValue", clpz, "Value")
    link(fg, tr, "ReturnValue", selz, "bPickA"); link(fg, clpz, "ReturnValue", selz, "A")
    link(fg, selz, "ReturnValue", mul_dz, "A"); link(fg, mr_ik_spd, "ReturnValue", mul_dz, "B")
    link(fg, bh, "ImpactNormal", bn, "InVec")
    link(fg, bn, "X", at_p, "Y"); link(fg, bn, "Z", at_p, "X")
    link(fg, bn, "Y", at_r, "Y"); link(fg, bn, "Z", at_r, "X")
    link(fg, at_p, "ReturnValue", neg_p, "A")
    link(fg, neg_p, "ReturnValue", mul_rp, "A"); link(fg, mr_ik_spd, "ReturnValue", mul_rp, "B")
    link(fg, at_r, "ReturnValue", mul_rr, "A"); link(fg, mr_ik_spd, "ReturnValue", mul_rr, "B")
    link(fg, mul_rp, "ReturnValue", mkrot, "Pitch"); link(fg, mul_rr, "ReturnValue", mkrot, "Roll")
    link(fg, g_crot, rot_var, rit_rot, "Current")
    link(fg, mkrot, "ReturnValue", rit_rot, "Target")
    link(fg, g_dt_fk, "CachedDelta", rit_rot, "DeltaTime")
    link(fg, tr, "then", srot, "execute"); link(fg, rit_rot, "ReturnValue", srot, rot_var)

    link(fg, lk_cv, "ReturnValue", lk_ge, "A")
    link(fg, lk_ge, "ReturnValue", lk_mov_and, "A")
    link(fg, and_wlk_fk, "ReturnValue", lk_mov_and, "B")
    link(fg, lk_mov_and, "ReturnValue", lk_want, "A")
    link(fg, gt_fia_fk, "ReturnValue", lk_want, "B")
    link(fg, srot, "then", br_want, "execute")
    link(fg, lk_want, "ReturnValue", br_want, "Condition")

    link(fg, g_blk, blk_var, not_blk, "A")
    link(fg, bmxf_fk, "Location", sub_fl, "A")
    link(fg, g_flw, flw_var, sub_fl, "B")
    link(fg, sub_fl, "ReturnValue", dist_fl, "A")
    link(fg, dist_fl, "ReturnValue", gt_leash, "A")
    link(fg, fsl, "ReturnValue", sub_msh_f, "A")
    link(fg, bmxf_fk, "Location", sub_msh_f, "B")
    link(fg, sub_msh_f, "ReturnValue", dist_msh_f, "A")
    link(fg, dist_msh_f, "ReturnValue", gt_msh_f, "A")
    link(fg, not_blk, "ReturnValue", and_cap_vld0, "A")
    link(fg, gt_msh_f, "ReturnValue", and_cap_vld0, "B")
    link(fg, and_cap_vld0, "ReturnValue", and_cap_vld, "A")
    link(fg, g_sp_fk, "Speed", ge_lock_spd, "A")
    link(fg, ge_lock_spd, "ReturnValue", and_cap_vld, "B")
    link(fg, br_want, "then", br_cap, "execute")
    link(fg, and_cap_vld, "ReturnValue", br_cap, "Condition")
    link(fg, br_cap, "then", s_flw, "execute")
    link(fg, fsl, "ReturnValue", s_flw, flw_var)
    link(fg, s_flw, "then", s_blkt, "execute")
    link(fg, s_blkt, "then", s_flcs, "execute")
    link(fg, br_cap, "else", br_islk, "execute")
    link(fg, g_blk, blk_var, br_islk, "Condition")
    link(fg, br_islk, "then", br_leash, "execute")
    link(fg, br_islk, "else", s_blkf, "execute")
    link(fg, gt_leash, "ReturnValue", br_leash, "Condition")
    link(fg, br_leash, "then", s_blkf, "execute")
    link(fg, br_leash, "else", s_flcs, "execute")

    link(fg, g_flw2, flw_var, brk_flw2, "InVec")
    link(fg, brk_flw2, "X", mk_tw, "X")
    link(fg, brk_flw2, "Y", mk_tw, "Y")
    link(fg, bi, "Z", add_flz, "A")
    link(fg, tr, "ReturnValue", sel_flz, "bPickA")
    link(fg, add_flz, "ReturnValue", sel_flz, "A")
    link(fg, brk_flw2, "Z", sel_flz, "B")
    link(fg, sel_flz, "ReturnValue", mk_tw, "Z")
    link(fg, mk_tw, "ReturnValue", s_flcs, flcs_var)
    link(fg, g_fla, fla_var, int_fla1, "Current")
    link(fg, s_fia, "Output_Get", int_fla1, "Target")
    link(fg, g_dt_fk, "CachedDelta", int_fla1, "DeltaTime")
    link(fg, s_flcs, "then", s_fla1, "execute")
    link(fg, int_fla1, "ReturnValue", s_fla1, fla_var)

    link(fg, br_want, "else", s_blkf, "execute")
    link(fg, g_fla, fla_var, int_fla0, "Current")
    link(fg, g_dt_fk, "CachedDelta", int_fla0, "DeltaTime")
    link(fg, s_blkf, "then", s_fla0, "execute")
    link(fg, int_fla0, "ReturnValue", s_fla0, fla_var)

    link(fg, lk_want, "ReturnValue", sel_offz, "bPickA")
    link(fg, mul_dz, "ReturnValue", sel_offz, "B")
    link(fg, sel_offz, "ReturnValue", mkoff, "Z")
    link(fg, g_coff, off_var, vit_off, "Current")
    link(fg, mkoff, "ReturnValue", vit_off, "Target")
    link(fg, g_dt_fk, "CachedDelta", vit_off, "DeltaTime")
    link(fg, s_fla1, "then", soff, "execute")
    link(fg, s_fla0, "then", soff, "execute")
    link(fg, vit_off, "ReturnValue", soff, off_var)

    z_nodes[bname] = (mul_dz, "ReturnValue")
    prev_fe = (soff, "then")

# PelvisOffset.Z = min(footL_offset_z, footR_offset_z) (VInterpTo 15.0)
pmin = call_fn(fg, "/Script/Engine.KismetMathLibrary", "FMin", 3650, 220)
pmk = call_fn(fg, "/Script/Engine.KismetMathLibrary", "MakeVector", 3820, 220, {"X": "0.0", "Y": "0.0"})
g_cpel = vnode(fg, "PelvisOffset", False, 3820, 340)
vit_pel = call_fn(fg, "/Script/Engine.KismetMathLibrary", "VInterpTo", 3980, 220, {"InterpSpeed": "15.0"})
spel = vnode(fg, "PelvisOffset", True, 3820, 0)
link(fg, z_nodes["foot_l"][0], z_nodes["foot_l"][1], pmin, "A")
link(fg, z_nodes["foot_r"][0], z_nodes["foot_r"][1], pmin, "B")
link(fg, pmin, "ReturnValue", pmk, "Z")
link(fg, g_cpel, "PelvisOffset", vit_pel, "Current")
link(fg, pmk, "ReturnValue", vit_pel, "Target")
link(fg, g_dt_fk, "CachedDelta", vit_pel, "DeltaTime")
link(fg, prev_fe[0], prev_fe[1], spel, "execute")
link(fg, vit_pel, "ReturnValue", spel, "PelvisOffset")

# ==============================================================================
# 4. EventGraph.BlueprintUpdateAnimation(DeltaTimeX):
#    TryGetPawnOwner -> Cast To Character -> set OwnerChar -> UpdateEssentialValues ->
#    UpdateOverlayAndHandIK -> UpdateFootIK
#    (Plus BP_DistilledALS property reads wired in stage3b/here after BP_DistilledALS exists!)
# ==============================================================================
eg = "EventGraph"
for n in list(B.get_nodes_in_graph(ABP_PATH, eg, 0, "", False) or []):
    if "Event" not in str(n.node_type):
        B.delete_node(ABP_PATH, eg, str(n.node_id))
_upd_nodes = [
    str(n.node_id)
    for n in (B.get_nodes_in_graph(ABP_PATH, eg, 0, "", False) or [])
    if "BlueprintUpdateAnimation" in str(n.node_title) or "Blueprint Update Animation" in str(n.node_title)
]
for _dup in _upd_nodes[1:]:
    B.delete_node(ABP_PATH, eg, _dup)
ev_upd = _upd_nodes[0] if _upd_nodes else None
if not ev_upd:
    ev_upd = spawn_key(eg, "SPAWN K2Node_Event|Event Blueprint Update Animation", -600, 0)
B.disconnect_pin(ABP_PATH, eg, ev_upd, "then")
s_dt = vnode(eg, "CachedDelta", True, -320, 0)
own_p = call_fn(eg, "/Script/Engine.AnimInstance", "TryGetPawnOwner", -320, 140)
cst = spawn_key(eg, "SPAWN K2Node_DynamicCast|Cast To Character", -80, 0)
s_ow = vnode(eg, "OwnerChar", True, 180, 0)
_has_sync = "SyncFromCharacter" in [str(getattr(g_i, "graph_name", g_i)) for g_i in (B.list_graphs(ABP_PATH) or [])]
c_sy = call_fn(eg, "", "SyncFromCharacter", 360, 0) if _has_sync else None
c_ev = call_fn(eg, "", "UpdateEssentialValues", 580, 0)
c_ov = call_fn(eg, "", "UpdateOverlayAndHandIK", 840, 0)
c_fk = call_fn(eg, "", "UpdateFootIK", 1100, 0)
link(eg, ev_upd, "then", s_dt, "execute")
link(eg, ev_upd, "DeltaTimeX", s_dt, "CachedDelta")
link(eg, s_dt, "then", cst, "execute")
link(eg, own_p, "ReturnValue", cst, "Object")
B.refresh_node(ABP_PATH, eg, cst)
link(eg, cst, "then", s_ow, "execute")
link(eg, cst, "AsCharacter", s_ow, "OwnerChar")
if c_sy:
    link(eg, s_ow, "then", c_sy, "execute")
    link(eg, c_sy, "then", c_ev, "execute")
else:
    link(eg, s_ow, "then", c_ev, "execute")
link(eg, c_ev, "then", c_ov, "execute")
link(eg, c_ov, "then", c_fk, "execute")

# Wire all 4 Conduit BoundGraphs idempotently
CONDUIT_VARS = {
    "MovementStateRouter": "bIsNotGrounded",
    "ToInAir": "bIsInAir",
    "ToLand": "bIsGrounded",
    "StanceRouter": "bIsCrouched",
}
for nd in GL.list_graph_nodes(abp) or []:
    if nd.get_class().get_name() == "AnimGraphNode_TransitionResult":
        cg = nd.get_outer()
        if cg and cg.get_name() in CONDUIT_VARS:
            cgn = cg.get_name()
            for n in list(B.get_nodes_in_graph(ABP_PATH, cgn, 0, "", False) or []):
                if "TransitionResult" not in str(n.node_type):
                    B.delete_node(ABP_PATH, cgn, str(n.node_id))
            cv_id = vnode(cgn, CONDUIT_VARS[cgn], False, -220, 0)
            link(cgn, cv_id, CONDUIT_VARS[cgn], nd.get_name(), "bCanEnterTransition")

rep = json.loads(GL.compile_blueprint_with_report_to_json(ABP_PATH))
if not rep.get("ok"):
    raise RuntimeError(f"ABP_DistilledALS K2 compile failed: {rep}")
EA.save_asset(ABP_PATH, only_if_is_dirty=False)
print(json.dumps({"ok": True, "abp": ABP_PATH, "compile": rep}))
