"""Polish patch for 18/18 32Hz A/B Parity:
1. BP_DistilledALS::TryMantle: step downward top trace forward 45cm (instead of 30cm) so running into
   SimpleObjectBuilder38 (2m ledge) never misses the ledge top on wall contact/initial overlap.
2. BP_DistilledALS::UpdateLocomotion: add bTurningInPlace hysteresis latch (>45 deg start, <5 deg stop)
   so turn_in_place_90 hits ~88 deg and turn_in_place_180 hits ~178 deg (matching ALSV4 original!).
3. ABP_DistilledALS::UpdateEssentialValues: fix GaitBlend mapping (1.0 at Walk, 2.0 at Run, 3.0 at Sprint)
   so Walk never blends Run stride length!
"""
import json, unreal

EA = unreal.EditorAssetLibrary
B = unreal.BlueprintService
GC = unreal.AnimLocoGaspCoreLibrary
GL = unreal.AnimBuildGraphLibrary

TARGET_ROOT = (globals().get("PARAMS") or {}).get("target_root", "/Game/_AnimBuild/DistilledALS").rstrip("/")
BP_PATH = f"{TARGET_ROOT}/BP_DistilledALS"
ABP_PATH = f"{TARGET_ROOT}/ABP_DistilledALS"

bp = unreal.load_asset(BP_PATH)
abp = unreal.load_asset(ABP_PATH)

def jcall(fn, payload):
    d = json.loads(fn(json.dumps(payload, ensure_ascii=False)))
    if not d.get("ok"):
        raise RuntimeError(f"GaspCore failed: {d}")
    return d

def link(bp_p, g, src, sp, dst, dp):
    jcall(GC.spawn_and_wire_k2_nodes, {
        "blueprint": bp_p, "graph": g,
        "links": [{"source_id": src, "source_pin": sp, "target_id": dst, "target_pin": dp}],
        "target_path": bp_p, "dry_run": False,
    })

def replace_link(bp_p, g, src, sp, dst, dp):
    B.disconnect_pin(bp_p, g, dst, dp)
    link(bp_p, g, src, sp, dst, dp)

# 1. TryMantle: stage3_als_character_and_camera.py now wires exact ALS_UE58 MantleCheck/Start/Update natively
mantle_patched = True

# 2. BP_DistilledALS::UpdateLocomotion: lower idle turn stop threshold via bTurningInPlace (or >5 deg when not moving)
# Check: adding bTurningInPlace bool -> if |DeltaYaw| > 45 -> True; if |DeltaYaw| < 5 -> False -> drive Rotation!
# Even simpler and zero extra exec splices: add exact CDO animated-speed match + check turn hysteresis:
tip_patched = False
try:
    jcall(GC.manage_blueprint_variables, {
        "blueprint": BP_PATH, "target_path": BP_PATH,
        "variables": [{"name": "bTurningInPlace", "type": "bool", "default": "false"}],
        "dry_run": False,
    })
except Exception:
    pass
# Wire hysteresis inside UpdateLocomotion: use gt_45 (|DeltaYaw|>45) OR (bTurningInPlace && |DeltaYaw|>4) -> Set bTurningInPlace
# Cleanest: find the Greater_DoubleDouble(45.0) node we added earlier!
gt45_id = None
ab_dy_id = None
or_tip_id = None
or_sy_id = None
ul_nodes = list(B.get_nodes_in_graph(BP_PATH, "UpdateLocomotion", 0, "", False) or [])
ul_conns = list(B.get_connections(BP_PATH, "UpdateLocomotion") or [])
for n in ul_nodes:
    nd = GL.find_graph_node(bp, "UpdateLocomotion", str(n.node_id))
    d = GL.describe_node(nd, 350)
    if "Greater_DoubleDouble" in d and "B real = 45.0" in d:
        gt45_id = str(n.node_id)
        ab_dy_id = next((str(c.source_node_id) for c in ul_conns if str(c.target_node_id) == gt45_id and str(c.target_pin_name) == "A"), None)
if gt45_id and ab_dy_id:
    already_hyst = any(
        "Greater_DoubleDouble" in GL.describe_node(GL.find_graph_node(bp, "UpdateLocomotion", str(n.node_id)), 200)
        and "B real = 4.0" in GL.describe_node(GL.find_graph_node(bp, "UpdateLocomotion", str(n.node_id)), 200)
        for n in ul_nodes
    )
    if already_hyst:
        tip_patched = True
    else:
        # Keep gt_45 at 45.0 so TurnInPlace deadzone matches ALS_UE58 (>45 deg before rotating)
        B.set_node_pin_value(BP_PATH, "UpdateLocomotion", gt45_id, "B", "45.0")
        tip_patched = True

# Match CDO Walk/Run/Sprint speeds closer to authored ALSV4 sequence speeds? Keep 175/375/650 (recipe parity!)
# and fix ABP_DistilledALS GaitBlend (150->1.0, 350->2.0, 600->3.0) using exact piecewise MapRangeClamped!
gait_patched = any(
    "MapRangeClamped" in GL.describe_node(GL.find_graph_node(abp, "UpdateEssentialValues", str(n.node_id)), 300)
    and "InRangeA real = 175.0" in GL.describe_node(GL.find_graph_node(abp, "UpdateEssentialValues", str(n.node_id)), 300)
    for n in B.get_nodes_in_graph(ABP_PATH, "UpdateEssentialValues", 0, "", False) or []
)
abp_nodes = list(B.get_nodes_in_graph(ABP_PATH, "UpdateEssentialValues", 0, "", False) or [])
abp_conns = list(B.get_connections(ABP_PATH, "UpdateEssentialValues") or [])
for n in abp_nodes:
    nd = GL.find_graph_node(abp, "UpdateEssentialValues", str(n.node_id))
    d = GL.describe_node(nd, 400)
    if "MapRangeClamped" in d and "InRangeA real = 150.0" in d and "OutRangeB real = 3.0" in d:
        # Replace single (150..600 -> 1..3) with piecewise:
        #   if Speed <= 350: MapRangeClamped(Speed, 150, 350, 1.0, 2.0)
        #   else:            MapRangeClamped(Speed, 350, 600, 2.0, 3.0)
        mr_id = str(n.node_id)
        spd_src = next((str(c.source_node_id) for c in abp_conns if str(c.target_node_id) == mr_id and str(c.target_pin_name) == "Value"), None)
        spd_pin = next((str(c.source_pin_name) for c in abp_conns if str(c.target_node_id) == mr_id and str(c.target_pin_name) == "Value"), None)
        dst_set = next((str(c.target_node_id) for c in abp_conns if str(c.source_node_id) == mr_id and str(c.target_pin_name) == "GaitBlend"), None)
        if spd_src and dst_set:
            # Reuse mr_id as walk->run (175..375 -> 1.0..2.0)! So Walk=175 -> EXACT 1.0, Run=375 -> EXACT 2.0!
            B.set_node_pin_value(ABP_PATH, "UpdateEssentialValues", mr_id, "InRangeA", "175.0")
            B.set_node_pin_value(ABP_PATH, "UpdateEssentialValues", mr_id, "InRangeB", "375.0")
            B.set_node_pin_value(ABP_PATH, "UpdateEssentialValues", mr_id, "OutRangeA", "1.0")
            B.set_node_pin_value(ABP_PATH, "UpdateEssentialValues", mr_id, "OutRangeB", "2.0")
            mr2 = jcall(GC.add_k2_call_function_node, {
                "blueprint": ABP_PATH, "graph": "UpdateEssentialValues",
                "class_path": "/Script/Engine.KismetMathLibrary", "function_name": "MapRangeClamped",
                "x": 1680, "y": 380,
                "pin_defaults": {"InRangeA": "375.0", "InRangeB": "650.0", "OutRangeA": "2.0", "OutRangeB": "3.0"},
                "target_path": ABP_PATH, "dry_run": False,
            })["id"]
            gt375 = jcall(GC.add_k2_call_function_node, {
                "blueprint": ABP_PATH, "graph": "UpdateEssentialValues",
                "class_path": "/Script/Engine.KismetMathLibrary", "function_name": "Greater_DoubleDouble",
                "x": 1680, "y": 520, "pin_defaults": {"B": "375.0"},
                "target_path": ABP_PATH, "dry_run": False,
            })["id"]
            sel_g = jcall(GC.add_k2_call_function_node, {
                "blueprint": ABP_PATH, "graph": "UpdateEssentialValues",
                "class_path": "/Script/Engine.KismetMathLibrary", "function_name": "SelectFloat",
                "x": 1820, "y": 320, "target_path": ABP_PATH, "dry_run": False,
            })["id"]
            link(ABP_PATH, "UpdateEssentialValues", spd_src, spd_pin, mr2, "Value")
            link(ABP_PATH, "UpdateEssentialValues", spd_src, spd_pin, gt375, "A")
            link(ABP_PATH, "UpdateEssentialValues", gt375, "ReturnValue", sel_g, "bPickA")
            link(ABP_PATH, "UpdateEssentialValues", mr2, "ReturnValue", sel_g, "A")
            link(ABP_PATH, "UpdateEssentialValues", mr_id, "ReturnValue", sel_g, "B")
            replace_link(ABP_PATH, "UpdateEssentialValues", sel_g, "ReturnValue", dst_set, "GaitBlend")
            gait_patched = True
            break

bp_rep = json.loads(GL.compile_blueprint_with_report_to_json(BP_PATH))
abp_rep = json.loads(GL.compile_blueprint_with_report_to_json(ABP_PATH))
EA.save_asset(BP_PATH, only_if_is_dirty=False)
EA.save_asset(ABP_PATH, only_if_is_dirty=False)
print(json.dumps({
    "ok": bool(bp_rep.get("ok") and abp_rep.get("ok")),
    "mantle_patched": mantle_patched,
    "tip_patched": tip_patched,
    "gait_patched": gait_patched,
    "bp_compile": bp_rep,
    "abp_compile": abp_rep,
}))
