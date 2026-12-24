"""Paired >= 30 Hz All-Frame Telemetry Collector & A/B Parity Comparator (SPEC.md §7).

Supports two modes:
1. Standalone CLI comparison (`python ab_parity_all_frame.py --round-a ... --round-b ... --out ...`)
   and importable pure-Python evaluation/comparison API (`evaluate_character_telemetry`,
   `compare_human_ab`, `compare_dog_cross_arch`).
2. In-Editor PIE telemetry collection (`PARAMS["mode"] == "collect"`) run via `run_editor.py`
   against either an Original Reference project (Round A) or `AnimDistillCleanHub` (Round B).
"""
import argparse
import gc
import json
import math
import os
import re
import struct
import sys
import time
import traceback
import zlib
from pathlib import Path
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else r"D:\AnmationBP\Claude-Code-Game-Studios\tools\anim-build\build\clean_hub"
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import anim_parity_scenarios as scen_lib  # noqa: E402

RUNTIME_ERROR_PATTERNS = {
    "ensure_failed": re.compile(r"Ensure condition failed|EnsureFailed", re.I),
    "parms_size": re.compile(r"ParmsSize\s*==\s*sizeof\(FAnimNodeFunctionParams\)", re.I),
    "accessed_none": re.compile(r"Accessed None", re.I),
    "pie_error": re.compile(r"PIE:\s*Error:|LogBlueprint:\s*Error:", re.I),
    "script_error": re.compile(r"LogScript:\s*(?:Error|Warning):", re.I),
}


# ---------------------------------------------------------------------------
# Pure-Python Math & Geometry Helpers
# ---------------------------------------------------------------------------

def wrap_deg(a: float) -> float:
    return ((float(a) + 180.0) % 360.0) - 180.0


def angle_diff_deg(a: float, b: float) -> float:
    return abs(wrap_deg(float(a) - float(b)))


def unwrap_series(angles_deg: list[float]) -> list[float]:
    if not angles_deg:
        return []
    out = [float(angles_deg[0])]
    for a in angles_deg[1:]:
        out.append(out[-1] + wrap_deg(float(a) - out[-1]))
    return out


def vec3_dist(a: list[float], b: list[float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def vec3_sub(a: list[float], b: list[float]) -> list[float]:
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def vec3_angle_deg(u: list[float], v: list[float]) -> float:
    mu = math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2)
    mv = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    if mu < 1e-6 or mv < 1e-6:
        return 0.0
    dot = max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (mu * mv)))
    return math.degrees(math.acos(dot))


def quat_norm(q: list[float]) -> list[float]:
    m = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2 + q[3] ** 2)
    return [q[0] / m, q[1] / m, q[2] / m, q[3] / m] if m > 1e-8 else [0.0, 0.0, 0.0, 1.0]


def quat_conj(q: list[float]) -> list[float]:
    return [-q[0], -q[1], -q[2], q[3]]


def quat_mul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def quat_angle_deg(qa: list[float], qb: list[float]) -> float:
    a = quat_norm(qa)
    b = quat_norm(qb)
    dot = abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3])
    dot = max(0.0, min(1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


def quat_slerp(qa: list[float], qb: list[float], alpha: float) -> list[float]:
    a = quat_norm(qa)
    b = quat_norm(qb)
    dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
    if dot < 0.0:
        b = [-x for x in b]
        dot = -dot
    if dot > 0.9995:
        return quat_norm([a[i] + alpha * (b[i] - a[i]) for i in range(4)])
    theta0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta0 * alpha
    s0 = math.cos(theta) - dot * math.sin(theta) / math.sin(theta0)
    s1 = math.sin(theta) / math.sin(theta0)
    return quat_norm([s0 * a[i] + s1 * b[i] for i in range(4)])


def quat_conj(q: list[float]) -> list[float]:
    n = quat_norm(q)
    return [-n[0], -n[1], -n[2], n[3]]


def quat_mul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return quat_norm([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ])


def quat_rot_vec(q: list[float], v: list[float]) -> list[float]:
    qx, qy, qz, qw = quat_norm(q)
    vx, vy, vz = v
    tx = 2.0 * (qy * vz - qz * vy)
    ty = 2.0 * (qz * vx - qx * vz)
    tz = 2.0 * (qx * vy - qy * vx)
    return [
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    ]


def _hand_pelvis_rel_span_cm(frames: list[dict[str, Any]], hand_bone: str) -> float:
    """Compute 3D component-space displacement span of `hand_bone` relative to `pelvis`."""
    vecs = []
    for f in frames:
        bc = f.get("bones_comp") or {}
        if hand_bone in bc and "pelvis" in bc:
            hl = bc[hand_bone]["loc"]
            pl = bc["pelvis"]["loc"]
            vecs.append([hl[0] - pl[0], hl[1] - pl[1], hl[2] - pl[2]])
    if len(vecs) < 2:
        return 0.0
    xs = [v[0] for v in vecs]
    ys = [v[1] for v in vecs]
    zs = [v[2] for v in vecs]
    return round(math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2), 2)


def _max_bone_comp_step_cm(frames: list[dict[str, Any]], bone_names: list[str]) -> tuple[float, str]:
    """Compute max simulation-dt-normalized single-frame component-space bone step (per 18ms) across `bone_names`."""
    max_norm_step = 0.0
    worst = ""
    for a, b in zip(frames, frames[1:]):
        dt = float(b.get("t", 0.0)) - float(a.get("t", 0.0))
        if dt < 0.004 or dt > 0.05:
            continue
        ca = a.get("capsule") or {}
        cb = b.get("capsule") or {}
        la, lb = ca.get("loc"), cb.get("loc")
        spd_xy = 0.5 * (float(ca.get("spd2") or 0.0) + float(cb.get("spd2") or 0.0))
        dt_eff = dt
        if la and lb and spd_xy > 50.0:
            cap_d = math.hypot(float(lb[0]) - float(la[0]), float(lb[1]) - float(la[1]))
            dt_eff = min(0.05, max(dt, cap_d / spd_xy))
        ba = a.get("bones_comp") or {}
        bb = b.get("bones_comp") or {}
        for bn in bone_names:
            pa = ba.get(bn, {}).get("loc")
            pb = bb.get(bn, {}).get("loc")
            if pa and pb:
                st = vec3_dist(pa, pb)
                norm_st = st * (0.018 / dt_eff)
                if norm_st > max_norm_step:
                    max_norm_step = norm_st
                    worst = f"{bn}@{round(float(b.get('t', 0.0)), 3)}s raw={round(st, 2)}cm dt={round(dt, 4)}s dt_eff={round(dt_eff, 4)}s"
    return round(max_norm_step, 2), worst


def euler_deg_to_quat(pitch: float, yaw: float, roll: float) -> list[float]:
    p = math.radians(pitch) * 0.5
    y = math.radians(yaw) * 0.5
    r = math.radians(roll) * 0.5
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    cr, sr = math.cos(r), math.sin(r)
    return quat_norm([
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        sr * cp * cy - cr * sp * sy,
        cr * cp * cy + sr * sp * sy,
    ])


def rot_xy_deg(x: float, y: float, deg: float) -> tuple[float, float]:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (x * c - y * s, x * s + y * c)


def rot_angle_deg(rot_a: list[float], rot_b: list[float]) -> float:
    return quat_angle_deg(euler_deg_to_quat(*rot_a), euler_deg_to_quat(*rot_b))


def rmse(vals: list[float]) -> float:
    return round(math.sqrt(sum(v * v for v in vals) / len(vals)), 3) if vals else 0.0


def percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * pct))))
    return round(s[idx], 3)


def capsule_aabb_penetration_cm(cap_loc: list[float], cap_r: float, cap_hh: float, aabb: dict[str, list[float]] | None) -> float:
    """Compute signed capsule-vs-AABB interior penetration depth in cm (0.0 if clear)."""
    if not aabb:
        return 0.0
    bmin = aabb["min"]
    bmax = aabb["max"]
    # Closest point on capsule segment [(x,y,z-h+r) .. (x,y,z+h-r)] to AABB in Z,
    # and capsule XY center clamped to AABB XY.
    seg_z0 = cap_loc[2] - max(0.0, cap_hh - cap_r)
    seg_z1 = cap_loc[2] + max(0.0, cap_hh - cap_r)
    # Closest Z between [seg_z0, seg_z1] and [bmin[2], bmax[2]]
    if seg_z1 < bmin[2]:
        dz = bmin[2] - seg_z1
    elif seg_z0 > bmax[2]:
        dz = seg_z0 - bmax[2]
    else:
        dz = 0.0
    cx = max(bmin[0], min(bmax[0], cap_loc[0]))
    cy = max(bmin[1], min(bmax[1], cap_loc[1]))
    dx = cap_loc[0] - cx
    dy = cap_loc[1] - cy
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    if dist > 1e-4:
        return round(max(0.0, cap_r - dist), 3)
    # Capsule center axis is strictly inside AABB; measure minimum face exit distance
    inner_xy = min(cap_loc[0] - bmin[0], bmax[0] - cap_loc[0], cap_loc[1] - bmin[1], bmax[1] - cap_loc[1])
    inner_z = min(seg_z1 - bmin[2], bmax[2] - seg_z0)
    return round(max(0.0, min(inner_xy, inner_z) + cap_r), 3)


def point_aabb_penetration_cm(p: list[float], aabb: dict[str, list[float]] | None) -> float:
    """Return interior penetration depth (cm) of a 3D point inside an AABB (0.0 if outside/surface)."""
    if not aabb or not p or len(p) < 3:
        return 0.0
    bmin, bmax = aabb["min"], aabb["max"]
    if not (bmin[0] < p[0] < bmax[0] and bmin[1] < p[1] < bmax[1] and bmin[2] < p[2] < bmax[2]):
        return 0.0
    return round(
        min(
            p[0] - bmin[0], bmax[0] - p[0],
            p[1] - bmin[1], bmax[1] - p[1],
            p[2] - bmin[2], bmax[2] - p[2],
        ),
        3,
    )


def scan_log_errors(log_text: str) -> dict[str, Any]:
    counts = {k: 0 for k in RUNTIME_ERROR_PATTERNS}
    samples: dict[str, list[str]] = {k: [] for k in RUNTIME_ERROR_PATTERNS}
    for line in (log_text or "").splitlines():
        for k, pat in RUNTIME_ERROR_PATTERNS.items():
            if pat.search(line):
                counts[k] += 1
                if len(samples[k]) < 15:
                    samples[k].append(line.strip())
    total = sum(counts.values())
    return {"total_errors": total, "counts": counts, "samples": samples}


# ---------------------------------------------------------------------------
# Frame Resampling & Per-Frame Round A vs Round B Equations (SPEC.md §7.2)
# ---------------------------------------------------------------------------

def _lerp_vec(a: list[float], b: list[float], alpha: float) -> list[float]:
    return [a[i] + alpha * (b[i] - a[i]) for i in range(len(a))]


def _lerp_rot(ra: list[float], rb: list[float], alpha: float) -> list[float]:
    return [wrap_deg(ra[i] + alpha * wrap_deg(rb[i] - ra[i])) for i in range(3)]


def resample_frames(frames: list[dict[str, Any]], dt: float = 0.033, t_max: float | None = None) -> list[dict[str, Any]]:
    if not frames:
        return []
    t0 = frames[0]["t"]
    t_end = t_max if t_max is not None else frames[-1]["t"]
    out: list[dict[str, Any]] = []
    idx = 0
    k = 0
    while True:
        tk = round(t0 + k * dt, 4)
        if tk > t_end + 1e-6:
            break
        while idx + 1 < len(frames) and frames[idx + 1]["t"] < tk:
            idx += 1
        fa = frames[idx]
        fb = frames[min(idx + 1, len(frames) - 1)]
        span = fb["t"] - fa["t"]
        alpha = max(0.0, min(1.0, (tk - fa["t"]) / span)) if span > 1e-6 else 0.0
        src_near = fa if alpha < 0.5 else fb

        ca, cb = fa["capsule"], fb["capsule"]
        cama, camb = fa["camera"], fb["camera"]

        b_comp: dict[str, dict[str, list[float]]] = {}
        for bn, va in fa.get("bones_comp", {}).items():
            vb = fb.get("bones_comp", {}).get(bn, va)
            b_comp[bn] = {
                "loc": _lerp_vec(va["loc"], vb["loc"], alpha),
                "rot_quat": quat_slerp(va["rot_quat"], vb["rot_quat"], alpha),
            }
        b_world: dict[str, list[float]] = {}
        for bn, wa in fa.get("bones_world", {}).items():
            wb = fb.get("bones_world", {}).get(bn, wa)
            b_world[bn] = _lerp_vec(wa, wb, alpha)

        boom_a = cama.get("boom_len")
        boom_b = camb.get("boom_len")
        boom_interp = (
            round(float(boom_a) + alpha * (float(boom_b) - float(boom_a)), 3)
            if (boom_a is not None and boom_b is not None)
            else None
        )

        out.append({
            "t": tk,
            "capsule": {
                "loc": _lerp_vec(ca["loc"], cb["loc"], alpha),
                "rot": _lerp_rot(ca["rot"], cb["rot"], alpha),
                "vel": _lerp_vec(ca["vel"], cb["vel"], alpha),
                "spd2": ca["spd2"] + alpha * (cb["spd2"] - ca["spd2"]),
                "spd3": ca["spd3"] + alpha * (cb["spd3"] - ca["spd3"]),
                "cap_hh": ca["cap_hh"] + alpha * (cb["cap_hh"] - ca["cap_hh"]),
                "cap_r": ca["cap_r"] + alpha * (cb["cap_r"] - ca["cap_r"]),
                "movement_mode": src_near["capsule"]["movement_mode"],
                "bIsCrouched": src_near["capsule"]["bIsCrouched"],
                "bIsFalling": src_near["capsule"]["bIsFalling"],
                "bIsSwimming": src_near["capsule"].get("bIsSwimming", False),
            },
            "camera": {
                "control_rot": _lerp_rot(cama["control_rot"], camb["control_rot"], alpha),
                "active_cam_loc": _lerp_vec(cama["active_cam_loc"], camb["active_cam_loc"], alpha),
                "active_cam_rot": _lerp_rot(cama["active_cam_rot"], camb["active_cam_rot"], alpha),
                "fov": cama["fov"] + alpha * (camb["fov"] - cama["fov"]),
                "boom_len": boom_interp,
            },
            "anim_state": dict(src_near.get("anim_state", {})),
            "bones_comp": b_comp,
            "bones_world": b_world,
            "collision_audit": dict(src_near.get("collision_audit", {})),
        })
        k += 1
    return out


def _measure_skate_group(
    frames: list[dict[str, Any]],
    bones: list[str],
    band: float,
    vz_lim: float,
    require_above_floor: bool = False,
) -> dict[str, Any]:
    speeds: list[float] = []
    min_rel_p5 = 999.0
    for bn in bones:
        zs = sorted(f["bones_world"][bn][2] for f in frames if bn in f.get("bones_world", {}))
        rels = sorted(
            f["bones_world"][bn][2] - (f["capsule"]["loc"][2] - f["capsule"]["cap_hh"])
            for f in frames
            if bn in f.get("bones_world", {})
        )
        if len(zs) < 4:
            continue
        zmin = zs[max(0, len(zs) // 20)]
        rel_p5 = rels[max(0, len(rels) // 20)]
        min_rel_p5 = min(min_rel_p5, rel_p5)
        if require_above_floor and rel_p5 < -0.5:
            continue
        for a, b in zip(frames, frames[1:]):
            dt = b["t"] - a["t"]
            if not (0.004 <= dt <= 0.05) or b["capsule"]["spd2"] < 25.0 or b["capsule"]["bIsFalling"]:
                continue
            wa = a.get("bones_world", {}).get(bn)
            wb = b.get("bones_world", {}).get(bn)
            if not wa or not wb:
                continue
            vz = abs(wb[2] - wa[2]) / dt
            if wa[2] <= zmin + band and wb[2] <= zmin + band and vz <= vz_lim:
                speeds.append(math.hypot(wb[0] - wa[0], wb[1] - wa[1]) / dt)
    if not speeds:
        return {"median_cm_s": 0.0, "p90_cm_s": 0.0, "samples": 0, "min_rel_p5": min_rel_p5}
    speeds.sort()
    return {
        "median_cm_s": round(speeds[len(speeds) // 2], 3),
        "p90_cm_s": round(speeds[int(0.9 * (len(speeds) - 1))], 3),
        "samples": len(speeds),
        "min_rel_p5": round(min_rel_p5, 2),
    }


def compute_stance_skate(frames: list[dict[str, Any]], foot_bones: list[str], band_cm: float = 1.0) -> dict[str, Any]:
    """Compute stance foot-skate speed (cm/s) when foot/toe is planted near floor Z while moving."""
    if len(frames) < 4:
        return {"median_cm_s": 0.0, "p90_cm_s": 0.0, "samples": 0}
    is_human = (foot_bones == ["foot_l", "foot_r"])
    use_band = 1.0 if is_human else min(band_cm, 1.5)
    vz_lim = 5.0 if is_human else 6.0
    foot_res = _measure_skate_group(frames, foot_bones, use_band, vz_lim, require_above_floor=False)
    if is_human and all(b in frames[0].get("bones_world", {}) for b in ("ball_l", "ball_r")):
        ball_res = _measure_skate_group(frames, ["ball_l", "ball_r"], 1.0, 5.0, require_above_floor=True)
        if ball_res["samples"] >= 8 and (foot_res["samples"] < 4 or ball_res["median_cm_s"] < foot_res["median_cm_s"]):
            return {"median_cm_s": ball_res["median_cm_s"], "p90_cm_s": ball_res["p90_cm_s"], "samples": ball_res["samples"]}
    return {"median_cm_s": foot_res["median_cm_s"], "p90_cm_s": foot_res["p90_cm_s"], "samples": foot_res["samples"]}


def _anim_family(anim_state: dict[str, Any]) -> str:
    if anim_state.get("bDoingTraversal") or anim_state.get("bIsMantling"):
        return "TRAVERSAL"
    if anim_state.get("bIsSliding"):
        return "SLIDE"
    if anim_state.get("bIsRolling"):
        return "ROLL"
    if anim_state.get("bIsGettingUp"):
        return "GETUP"
    if anim_state.get("bIsRagdoll"):
        return "RAGDOLL"
    m = str(anim_state.get("active_montage") or "")
    is_dyn_slot = bool(m and re.match(r"^AnimMontage_\d+$", m))
    if m and not is_dyn_slot:
        if "Mantle" in m or "Climb" in m or "Vault" in m or "Hurdle" in m or "Traversal" in m:
            return "TRAVERSAL"
        if "Roll" in m:
            return "ROLL"
        if "GetUp" in m:
            return "GETUP"
        return f"MONTAGE:{m}"
    db = str(anim_state.get("active_db") or "")
    if db:
        for tok in ("Idle", "Walk", "Run", "Sprint", "Crouch", "TurnInPlace", "Jump", "Fall", "Land", "Pivot", "Start", "Stop"):
            if tok.lower() in db.lower():
                return f"DB:{tok.upper()}"
        return f"DB:{db}"
    seq = str(anim_state.get("active_seq") or "")
    if seq:
        return f"SEQ:{seq}"
    sem = str(anim_state.get("semantic_state") or "")
    if sem:
        return sem
    if m:
        return f"MONTAGE:{m}"
    return "NONE"


def compute_paired_frame_metrics(
    frames_a: list[dict[str, Any]],
    frames_b: list[dict[str, Any]],
    *,
    key_bones: list[str],
    dt: float = 0.033,
) -> dict[str, Any]:
    """Compute exact per-frame equations from SPEC.md §7.2 between Round A and Round B."""
    if not frames_a or not frames_b:
        return {"n_frames": 0, "error": "missing_frames"}
    t_end = min(frames_a[-1]["t"], frames_b[-1]["t"])
    ga = resample_frames(frames_a, dt=dt, t_max=t_end)
    gb = resample_frames(frames_b, dt=dt, t_max=t_end)
    n = min(len(ga), len(gb))
    ga, gb = ga[:n], gb[:n]
    if n == 0:
        return {"n_frames": 0, "error": "zero_aligned_frames"}

    a0_cap = ga[0]["capsule"]["loc"]
    b0_cap = gb[0]["capsule"]["loc"]
    a0_yaw = ga[0]["capsule"]["rot"][1]
    b0_yaw = gb[0]["capsule"]["rot"][1]
    a0_ctrl_yaw = ga[0]["camera"]["control_rot"][1]
    b0_ctrl_yaw = gb[0]["camera"]["control_rot"][1]
    a0_cam_yaw = ga[0]["camera"]["active_cam_rot"][1]
    b0_cam_yaw = gb[0]["camera"]["active_cam_rot"][1]
    a0_world = ga[0].get("bones_world", {})
    b0_world = gb[0].get("bones_world", {})

    e_cap_xy: list[float] = []
    e_cap_z: list[float] = []
    e_ctrl_pitch: list[float] = []
    e_ctrl_yaw: list[float] = []
    e_cam_rot: list[float] = []
    e_heading: list[float] = []

    all_bones = sorted(set(ga[0].get("bones_comp", {}).keys()) & set(gb[0].get("bones_comp", {}).keys()))
    e_pos_comp_by_bone: dict[str, list[float]] = {b: [] for b in all_bones}
    e_pos_world_by_bone: dict[str, list[float]] = {b: [] for b in all_bones}
    e_rot_comp_by_bone: dict[str, list[float]] = {b: [] for b in all_bones}

    fam_a = [_anim_family(f["anim_state"]) for f in ga]
    fam_b = [_anim_family(f["anim_state"]) for f in gb]

    for k in range(n):
        ca, cb = ga[k]["capsule"], gb[k]["capsule"]
        dax, day = rot_xy_deg(ca["loc"][0] - a0_cap[0], ca["loc"][1] - a0_cap[1], -a0_yaw)
        dbx, dby = rot_xy_deg(cb["loc"][0] - b0_cap[0], cb["loc"][1] - b0_cap[1], -b0_yaw)
        e_cap_xy.append(math.hypot(dbx - dax, dby - day))
        e_cap_z.append(abs((cb["loc"][2] - b0_cap[2]) - (ca["loc"][2] - a0_cap[2])))

        cama, camb = ga[k]["camera"], gb[k]["camera"]
        e_ctrl_pitch.append(angle_diff_deg(camb["control_rot"][0], cama["control_rot"][0]))
        e_ctrl_yaw.append(angle_diff_deg(wrap_deg(camb["control_rot"][1] - b0_ctrl_yaw), wrap_deg(cama["control_rot"][1] - a0_ctrl_yaw)))
        ra_rel = [cama["active_cam_rot"][0], wrap_deg(cama["active_cam_rot"][1] - a0_cam_yaw), cama["active_cam_rot"][2]]
        rb_rel = [camb["active_cam_rot"][0], wrap_deg(camb["active_cam_rot"][1] - b0_cam_yaw), camb["active_cam_rot"][2]]
        e_cam_rot.append(rot_angle_deg(rb_rel, ra_rel))
        if ca["spd2"] >= 40.0 and cb["spd2"] >= 40.0:
            hdg_a = wrap_deg(math.degrees(math.atan2(ca["vel"][1], ca["vel"][0])) - a0_yaw)
            hdg_b = wrap_deg(math.degrees(math.atan2(cb["vel"][1], cb["vel"][0])) - b0_yaw)
            e_heading.append(angle_diff_deg(hdg_b, hdg_a))

        bca, bcb = ga[k]["bones_comp"], gb[k]["bones_comp"]
        bwa, bwb = ga[k]["bones_world"], gb[k]["bones_world"]
        for b in all_bones:
            if b in bca and b in bcb:
                e_pos_comp_by_bone[b].append(vec3_dist(bcb[b]["loc"], bca[b]["loc"]))
                e_rot_comp_by_bone[b].append(quat_angle_deg(bcb[b]["rot_quat"], bca[b]["rot_quat"]))
            if b in bwa and b in bwb and b in a0_world and b in b0_world:
                pa = vec3_sub(bwa[b], a0_world[b])
                pb = vec3_sub(bwb[b], b0_world[b])
                pax, pay = rot_xy_deg(pa[0], pa[1], -a0_yaw)
                pbx, pby = rot_xy_deg(pb[0], pb[1], -b0_yaw)
                e_pos_world_by_bone[b].append(vec3_dist([pbx, pby, pb[2]], [pax, pay, pa[2]]))

    # Anim family mismatch outside +/- 2 frame (66 ms) transition edge window
    mismatches = 0
    comparable = 0
    for k in range(n):
        if fam_a[k] == "NONE" and fam_b[k] == "NONE":
            continue
        comparable += 1
        lo, hi = max(0, k - 2), min(n - 1, k + 2)
        if not any(fam_b[j] == fam_a[k] for j in range(lo, hi + 1)):
            mismatches += 1
    anim_mismatch_rate = round(mismatches / comparable, 3) if comparable else 0.0

    key_pos_comp = [v for b in key_bones for v in e_pos_comp_by_bone.get(b, [])]
    key_pos_world = [v for b in key_bones for v in e_pos_world_by_bone.get(b, [])]
    key_rot_comp = [v for b in key_bones for v in e_rot_comp_by_bone.get(b, [])]
    all_pos_comp = [v for vals in e_pos_comp_by_bone.values() for v in vals]
    all_rot_comp = [v for vals in e_rot_comp_by_bone.values() for v in vals]

    return {
        "n_frames": n,
        "dt": dt,
        "e_cap_xy_rmse_cm": rmse(e_cap_xy),
        "e_cap_z_rmse_cm": rmse(e_cap_z),
        "e_cap_z_max_cm": round(max(e_cap_z), 3) if e_cap_z else 0.0,
        "e_ctrl_pitch_rmse_deg": rmse(e_ctrl_pitch),
        "e_ctrl_yaw_rmse_deg": rmse(e_ctrl_yaw),
        "e_cam_rot_rmse_deg": rmse(e_cam_rot),
        "heading_rmse_deg": rmse(e_heading),
        "key_bones_pos_comp_rmse_cm": rmse(key_pos_comp),
        "key_bones_pos_comp_p99_cm": percentile(key_pos_comp, 0.99),
        "key_bones_pos_world_rmse_cm": rmse(key_pos_world),
        "key_bones_rot_comp_rmse_deg": rmse(key_rot_comp),
        "all_bones_pos_comp_rmse_cm": rmse(all_pos_comp),
        "all_bones_pos_comp_p99_cm": percentile(all_pos_comp, 0.99),
        "all_bones_rot_comp_rmse_deg": rmse(all_rot_comp),
        "anim_state_mismatch_rate": anim_mismatch_rate,
        "per_bone_rmse": {
            b: {
                "pos_comp_cm": rmse(e_pos_comp_by_bone[b]),
                "pos_world_cm": rmse(e_pos_world_by_bone[b]),
                "rot_comp_deg": rmse(e_rot_comp_by_bone[b]),
            }
            for b in all_bones
        },
    }


# ---------------------------------------------------------------------------
# Single-Character Scenario Evaluation (SPEC.md §§7.2 & 7.3)
# ---------------------------------------------------------------------------

def _leg_seg_angle_deg(f: dict[str, Any], space_key: str, a_bone: str, b_bone: str) -> float | None:
    src = f.get(space_key, {})
    if a_bone not in src or b_bone not in src:
        return None
    pa = src[a_bone]["loc"] if space_key == "bones_comp" else src[a_bone]
    pb = src[b_bone]["loc"] if space_key == "bones_comp" else src[b_bone]
    v = vec3_sub(pb, pa)
    horiz = math.hypot(v[0], v[1])
    return math.degrees(math.atan2(horiz, max(1e-4, -v[2])))


def _extract_climb_metrics(frames: list[dict[str, Any]], obs: dict[str, Any]) -> dict[str, Any]:
    """Measure active traversal montage span, vertical climb duration, and climb rate (cm/s) for S09a/S09b."""
    if not frames:
        return {"montages": [], "dur_montage": 0.0, "dur_z": 0.0, "climb_rate_cm_s": 0.0, "height": 0.0}
    m_times = [float(f.get("t", 0.0)) for f in frames if (f.get("anim_state") or {}).get("active_montage")]
    ms = sorted({str((f.get("anim_state") or {}).get("active_montage") or "") for f in frames} - {""})
    dur_m = round(max(m_times) - min(m_times), 3) if len(m_times) >= 2 else 0.0
    z0 = float(frames[0]["capsule"]["loc"][2])
    top_z = float(obs.get("top_z", 200.0) or 200.0)
    cap_hh = float(frames[-1]["capsule"]["cap_hh"])
    z_top = top_z + cap_hh
    climb_ts = [float(f.get("t", 0.0)) for f in frames if (z0 + 10.0) <= float(f["capsule"]["loc"][2]) <= (z_top - 8.0)]
    dur_z = round(max(climb_ts) - min(climb_ts), 3) if len(climb_ts) >= 2 else 0.0
    h = float(obs.get("height", max(0.0, top_z - float(obs.get("bot_z", 0.0) or 0.0))) or 0.0)
    rate = round(h / dur_z, 2) if dur_z > 0.05 and h > 0.0 else 0.0
    return {"montages": ms, "dur_montage": dur_m, "dur_z": dur_z, "climb_rate_cm_s": rate, "height": round(h, 2)}


def _measure_als_foot_progression(frames: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """P0-2 helper: verify zero TurnIP while moving and forward foot progression matching pelvis."""
    moving_turnip = 0
    lags: list[float] = []
    for f in frames:
        ast = f.get("anim_state") or {}
        m_low = str(ast.get("active_montage") or "").lower()
        sem = str(ast.get("semantic_state") or "")
        if f["capsule"]["spd2"] > 15.0 and ("turnip" in m_low or sem == "ALS:TURN_IP"):
            moving_turnip += 1
        bw = f.get("bones_world") or {}
        if "pelvis" in bw and "foot_l" in bw and "foot_r" in bw:
            mid = [0.5 * (bw["foot_l"][0] + bw["foot_r"][0]), 0.5 * (bw["foot_l"][1] + bw["foot_r"][1])]
            lags.append(math.hypot(bw["pelvis"][0] - mid[0], bw["pelvis"][1] - mid[1]))
    wins = list(meta.get("walk_windows") or []) + list(meta.get("run_windows") or [])
    if not wins and meta.get("walk_b_win"):
        wins = [{"label": "walk_b", "t_move_start": meta["walk_b_win"][0], "t_move_end": meta["walk_b_win"][1]}]
    if not wins and meta.get("sprint_fwd_win"):
        wins = [
            {"label": "fwd", "t_move_start": meta["sprint_fwd_win"][0], "t_move_end": meta["sprint_fwd_win"][1]},
            {"label": "piv", "t_move_start": meta["pivot_win"][0], "t_move_end": meta["pivot_win"][1]},
        ]
    worst_ratio = 1.0
    worst_label = "OK"
    for w in wins:
        wf = [f for f in frames if float(w["t_move_start"]) <= float(f.get("t", 0.0)) <= float(w["t_move_end"])]
        if len(wf) < 2:
            continue
        bw0, bw1 = wf[0].get("bones_world") or {}, wf[-1].get("bones_world") or {}
        if "pelvis" not in bw0 or "pelvis" not in bw1:
            continue
        dp = [bw1["pelvis"][0] - bw0["pelvis"][0], bw1["pelvis"][1] - bw0["pelvis"][1]]
        pnorm = math.hypot(dp[0], dp[1])
        if pnorm < 25.0:
            continue
        ux, uy = dp[0] / pnorm, dp[1] / pnorm
        for fbn in ("foot_l", "foot_r"):
            if fbn not in bw0 or fbn not in bw1:
                continue
            df = [bw1[fbn][0] - bw0[fbn][0], bw1[fbn][1] - bw0[fbn][1]]
            r = (df[0] * ux + df[1] * uy) / pnorm
            if r < worst_ratio:
                worst_ratio = r
                worst_label = f"{w['label']}:{fbn}({round(df[0] * ux + df[1] * uy, 1)}/{round(pnorm, 1)})"
    return {
        "moving_turnip": moving_turnip,
        "max_lag_cm": round(max(lags), 2) if lags else 0.0,
        "worst_foot_adv_ratio": round(worst_ratio, 3),
        "worst_label": worst_label,
    }


def _compute_p0_traversal_and_camera_metrics(
    fa: list[dict[str, Any]],
    fb: list[dict[str, Any]],
    obs_a: dict[str, Any],
    obs_b: dict[str, Any],
    dt: float = 0.033,
) -> dict[str, Any]:
    """Compute SPEC.md §7.0 P0-1..P0-4 traversal speed/duration/Z-lift and camera/root stability metrics."""
    if not fa or not fb:
        return {
            "dur_a": 0.0, "dur_a_cmp": 0.0, "dur_b": 0.0, "dur_rel_diff": 9.9, "rate_rel_diff": 9.9,
            "max_spd3_a": 0.0, "max_spd3_b": 0.0, "max_pel_z_diff_cm": 999.0,
            "max_cam_dz_step_diff_cm": 999.0, "max_boom_step_diff_cm": 999.0, "cam_z_rmse_cm": 999.0,
            "max_cam_rot_step_diff_deg": 999.0, "max_cam_jerk_diff_deg": 999.0,
            "max_root_pop_a_cm": 0.0, "max_root_pop_b_cm": 0.0, "max_root_pop_diff_cm": 999.0,
        }
    t_end = min(float(fa[-1]["t"]), float(fb[-1]["t"]))
    ga = resample_frames(fa, dt=dt, t_max=t_end)
    gb = resample_frames(fb, dt=dt, t_max=t_end)
    n = min(len(ga), len(gb))
    ga, gb = ga[:n], gb[:n]

    cma = _extract_climb_metrics(fa, obs_a)
    cmb = _extract_climb_metrics(fb, obs_b)
    ha = float(cma.get("height") or 0.0)
    hb = float(cmb.get("height") or 0.0)
    dur_a = float(cma["dur_montage"])
    dur_b = float(cmb["dur_montage"])
    dur_a_cmp = round(dur_a * (hb / ha), 3) if (ha > 10.0 and hb > 10.0 and abs(ha - hb) > 10.0) else dur_a
    dur_rel = round(abs(dur_b - dur_a_cmp) / max(dur_a_cmp, 1e-3), 3) if (dur_a_cmp > 0.05 and dur_b > 0.05) else 9.9

    rates_a = [float((f.get("anim_state") or {}).get("montage_play_rate") or 0.0) for f in fa if float((f.get("anim_state") or {}).get("montage_play_rate") or 0.0) > 0.0]
    rates_b = [float((f.get("anim_state") or {}).get("montage_play_rate") or 0.0) for f in fb if float((f.get("anim_state") or {}).get("montage_play_rate") or 0.0) > 0.0]
    if rates_a and rates_b:
        ra_med = sorted(rates_a)[len(rates_a) // 2]
        rb_med = sorted(rates_b)[len(rates_b) // 2]
        rate_rel = round(abs(rb_med - ra_med) / max(ra_med, 1e-3), 3)
    else:
        rate_rel = 0.0

    max_spd3_a = round(max(float(f["capsule"]["spd3"]) for f in fa), 2)
    max_spd3_b = round(max(float(f["capsule"]["spd3"]) for f in fb), 2)

    pel_diffs: list[float] = []
    if n > 0 and "pelvis" in ga[0].get("bones_world", {}) and "pelvis" in gb[0].get("bones_world", {}):
        pa0 = float(ga[0]["bones_world"]["pelvis"][2])
        pb0 = float(gb[0]["bones_world"]["pelvis"][2])
        for k in range(n):
            if "pelvis" in ga[k].get("bones_world", {}) and "pelvis" in gb[k].get("bones_world", {}):
                pel_diffs.append(abs((float(gb[k]["bones_world"]["pelvis"][2]) - pb0) - (float(ga[k]["bones_world"]["pelvis"][2]) - pa0)))
    max_pel_z_diff = round(max(pel_diffs), 2) if pel_diffs else 0.0

    dcz_diffs: list[float] = []
    cam_z_errs: list[float] = []
    boom_diffs: list[float] = []
    rot_steps_a: list[list[float]] = []
    rot_steps_b: list[list[float]] = []
    rot_step_diffs: list[float] = []
    rpop_a: list[float] = []
    rpop_b: list[float] = []
    rpop_diffs: list[float] = []
    if n > 0:
        cz0_a = float(ga[0]["camera"]["active_cam_loc"][2])
        cz0_b = float(gb[0]["camera"]["active_cam_loc"][2])
        for k in range(n):
            cam_z_errs.append(abs((float(gb[k]["camera"]["active_cam_loc"][2]) - cz0_b) - (float(ga[k]["camera"]["active_cam_loc"][2]) - cz0_a)))
            if k >= 1:
                dza = float(ga[k]["camera"]["active_cam_loc"][2]) - float(ga[k - 1]["camera"]["active_cam_loc"][2])
                dzb = float(gb[k]["camera"]["active_cam_loc"][2]) - float(gb[k - 1]["camera"]["active_cam_loc"][2])
                dcz_diffs.append(abs(dzb - dza))
                ba0, ba1 = ga[k - 1]["camera"].get("boom_len"), ga[k]["camera"].get("boom_len")
                bb0, bb1 = gb[k - 1]["camera"].get("boom_len"), gb[k]["camera"].get("boom_len")
                if ba0 is not None and ba1 is not None and bb0 is not None and bb1 is not None:
                    boom_diffs.append(abs((float(bb1) - float(bb0)) - (float(ba1) - float(ba0))))
                ra0, ra1 = ga[k - 1]["camera"]["active_cam_rot"], ga[k]["camera"]["active_cam_rot"]
                rb0, rb1 = gb[k - 1]["camera"]["active_cam_rot"], gb[k]["camera"]["active_cam_rot"]
                sa = [wrap_deg(ra1[i] - ra0[i]) for i in range(3)]
                sb = [wrap_deg(rb1[i] - rb0[i]) for i in range(3)]
                rot_steps_a.append(sa)
                rot_steps_b.append(sb)
                rot_step_diffs.append(max(abs(sb[i] - sa[i]) for i in range(3)))
                r_a0 = (ga[k - 1].get("bones_comp") or {}).get("root", {}).get("loc")
                r_a1 = (ga[k].get("bones_comp") or {}).get("root", {}).get("loc")
                r_b0 = (gb[k - 1].get("bones_comp") or {}).get("root", {}).get("loc")
                r_b1 = (gb[k].get("bones_comp") or {}).get("root", {}).get("loc")
                if r_a0 and r_a1 and r_b0 and r_b1:
                    da_r = vec3_dist(r_a1, r_a0)
                    db_r = vec3_dist(r_b1, r_b0)
                    rpop_a.append(da_r)
                    rpop_b.append(db_r)
                    rpop_diffs.append(abs(db_r - da_r))

    jerk_diffs = [
        max(abs((rot_steps_b[k][i] - rot_steps_b[k - 1][i]) - (rot_steps_a[k][i] - rot_steps_a[k - 1][i])) for i in range(3))
        for k in range(1, min(len(rot_steps_a), len(rot_steps_b)))
    ]
    return {
        "dur_a": round(dur_a, 3),
        "dur_a_cmp": round(dur_a_cmp, 3),
        "dur_b": round(dur_b, 3),
        "dur_rel_diff": dur_rel,
        "rate_rel_diff": rate_rel,
        "max_spd3_a": max_spd3_a,
        "max_spd3_b": max_spd3_b,
        "max_pel_z_diff_cm": max_pel_z_diff,
        "max_cam_dz_step_diff_cm": round(max(dcz_diffs), 2) if dcz_diffs else 0.0,
        "max_boom_step_diff_cm": round(max(boom_diffs), 2) if boom_diffs else 0.0,
        "cam_z_rmse_cm": rmse(cam_z_errs),
        "max_cam_rot_step_diff_deg": round(max(rot_step_diffs), 2) if rot_step_diffs else 0.0,
        "max_cam_jerk_diff_deg": round(max(jerk_diffs), 2) if jerk_diffs else 0.0,
        "max_root_pop_a_cm": round(max(rpop_a), 2) if rpop_a else 0.0,
        "max_root_pop_b_cm": round(max(rpop_b), 2) if rpop_b else 0.0,
        "max_root_pop_diff_cm": round(max(rpop_diffs), 2) if rpop_diffs else 0.0,
    }


def _measure_backward_walk_continuity(frames: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G1: S03b continuous backward progression & zero loop-rewind thrash."""
    sw = meta.get("steady_win") or (0.80, 3.30)
    steady = [f for f in frames if float(sw[0]) <= float(f.get("t", 0.0)) <= float(sw[1])]
    if len(steady) < 6:
        return {
            "min_v_back": 0.0, "mean_v_back": 0.0, "herr": 180.0, "stop_spd": 999.0,
            "unexpected_rewinds": 99, "switches_per_s": 99.0, "max_leg_step_cm": 999.0, "mwhere": "no_frames",
        }
    v_backs: list[float] = []
    herrs: list[float] = []
    for f in steady:
        cyaw = math.radians(float(f["camera"]["control_rot"][1]))
        vel = f["capsule"]["vel"]
        v_backs.append(-(vel[0] * math.cos(cyaw) + vel[1] * math.sin(cyaw)))
        if f["capsule"]["spd2"] >= 40.0:
            hdg = math.degrees(math.atan2(vel[1], vel[0]))
            herrs.append(angle_diff_deg(hdg, wrap_deg(f["camera"]["control_rot"][1] + 180.0)))

    max_pos_by_seq: dict[str, float] = {}
    for f in frames:
        ast = f.get("anim_state") or {}
        sq = str(ast.get("active_seq") or "")
        pos = float(ast.get("playback_pos") or 0.0)
        if sq and pos > max_pos_by_seq.get(sq, 0.0):
            max_pos_by_seq[sq] = pos

    seqs = [str((f.get("anim_state") or {}).get("active_seq") or "") for f in steady]
    poss = [float((f.get("anim_state") or {}).get("playback_pos") or 0.0) for f in steady]
    unexpected_rewinds = 0
    switches = 0
    for i in range(1, len(steady)):
        if seqs[i] != seqs[i - 1] and (seqs[i] or seqs[i - 1]):
            switches += 1
        elif seqs[i] and poss[i] - poss[i - 1] < -0.05:
            est_len = max(0.70, max_pos_by_seq.get(seqs[i], 0.0))
            if poss[i - 1] < 0.85 * est_len:
                unexpected_rewinds += 1

    dur_steady = max(0.25, float(steady[-1]["t"]) - float(steady[0]["t"]))
    switches_per_s = round(switches / dur_steady, 2)
    mst, mwhere = _max_bone_comp_step_cm(steady, ["pelvis", "thigh_l", "thigh_r", "calf_l", "calf_r", "foot_l", "foot_r"])
    stop_w = meta.get("stop_win") or (3.55, 4.00)
    stop_f = [f for f in frames if float(f.get("t", 0.0)) >= float(stop_w[0]) + 0.10]
    stop_spd = round(min(f["capsule"]["spd2"] for f in stop_f), 2) if stop_f else 999.0
    return {
        "min_v_back": round(min(v_backs), 2),
        "mean_v_back": round(sum(v_backs) / len(v_backs), 2),
        "herr": round(max(herrs), 2) if herrs else 180.0,
        "stop_spd": stop_spd,
        "unexpected_rewinds": unexpected_rewinds,
        "switches_per_s": switches_per_s,
        "max_leg_step_cm": mst,
        "mwhere": mwhere,
    }


def _measure_leg_rot_jerk_and_height(frames: list[dict[str, Any]], dt: float = 0.033) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G2: thigh/calf rotational step & angular jerk RMS + pelvis-to-foot height."""
    g = resample_frames(frames, dt=dt) if frames else []
    bones = ("thigh_l", "thigh_r", "calf_l", "calf_r")
    per_bone: dict[str, dict[str, float]] = {}
    for bn in bones:
        qrels: list[list[float]] = []
        steps: list[float] = []
        jerks: list[float] = []
        for k in range(1, len(g)):
            qa = (g[k - 1].get("bones_comp") or {}).get(bn, {}).get("rot_quat")
            qb = (g[k].get("bones_comp") or {}).get(bn, {}).get("rot_quat")
            if qa and qb:
                qr = quat_norm(quat_mul(qb, quat_conj(qa)))
                if qr[3] < 0.0:
                    qr = [-x for x in qr]
                qrels.append(qr)
                steps.append(quat_angle_deg(qa, qb))
                if len(qrels) >= 2:
                    jerks.append(quat_angle_deg(qrels[-1], qrels[-2]))
        per_bone[bn] = {
            "max_step_deg": round(max(steps), 2) if steps else 0.0,
            "jerk_rms_deg": rmse(jerks),
            "jerk_p99_deg": percentile(jerks, 0.99),
        }
    heights = [
        float(f["bones_world"]["pelvis"][2]) - min(float(f["bones_world"]["foot_l"][2]), float(f["bones_world"]["foot_r"][2]))
        for f in g
        if all(b in (f.get("bones_world") or {}) for b in ("pelvis", "foot_l", "foot_r"))
    ]
    return {
        "per_bone": per_bone,
        "max_step_deg": round(max((v["max_step_deg"] for v in per_bone.values()), default=0.0), 2),
        "max_jerk_rms_deg": round(max((v["jerk_rms_deg"] for v in per_bone.values()), default=0.0), 2),
        "heights": heights,
        "mean_height_cm": round(sum(heights) / len(heights), 2) if heights else 0.0,
    }


def _measure_limb_aabb_clipping(frames: list[dict[str, Any]], aabb: dict[str, list[float]] | None) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G3: multi-limb world-space bone penetration vs traversal obstacle AABB."""
    if not aabb or not frames:
        return {"raw_max_cm": 0.0, "unapproved_max_cm": 0.0, "worst": ""}
    limbs = ("pelvis", "spine_03", "thigh_l", "thigh_r", "calf_l", "calf_r", "foot_l", "foot_r", "hand_l", "hand_r")
    raw_max = 0.0
    worst = ""
    for f in frames:
        if float(f.get("t", 0.0)) < 0.35:
            continue
        bw = f.get("bones_world") or {}
        for bn in limbs:
            if bn in bw:
                pen = point_aabb_penetration_cm(bw[bn], aabb)
                if pen > raw_max:
                    raw_max = pen
                    worst = f"{bn}@{round(float(f.get('t', 0.0)), 2)}s"
    return {
        "raw_max_cm": round(raw_max, 2),
        "unapproved_max_cm": round(max(0.0, raw_max - 3.0), 2),
        "worst": worst,
    }


def _extract_restore_timing(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G4: record traversal start, montage end, MOVE_Walking restore time & completion."""
    if not frames:
        return {"m_start": None, "m_end": None, "t_nonwalk": None, "t_restore": None, "prog_at_restore": 0.0}
    trav_ts = [
        float(f.get("t", 0.0))
        for f in frames
        if (f.get("anim_state") or {}).get("active_montage")
        or bool((f.get("anim_state") or {}).get("bDoingTraversal"))
        or bool((f.get("anim_state") or {}).get("bIsMantling"))
    ]
    if not trav_ts:
        return {"m_start": None, "m_end": None, "t_nonwalk": None, "t_restore": None, "prog_at_restore": 0.0}
    m_start, m_end = min(trav_ts), max(trav_ts)
    t_nonwalk: float | None = None
    t_restore: float | None = None
    for f in frames:
        t = float(f.get("t", 0.0))
        if t < m_start:
            continue
        ast = f.get("anim_state") or {}
        mm = str((f.get("capsule") or {}).get("movement_mode") or "").upper()
        busy = bool(ast.get("bDoingTraversal")) or bool(ast.get("bIsMantling")) or bool(ast.get("bIgnoreMoveInput"))
        if ("WALKING" not in mm or busy) and t_nonwalk is None:
            t_nonwalk = t
        if t_nonwalk is not None and t > t_nonwalk and ("WALKING" in mm and not busy):
            t_restore = t
            break

    prog = 1.0
    if t_restore is not None:
        m_before = [f for f in frames if m_start <= float(f.get("t", 0.0)) <= t_restore and (f.get("anim_state") or {}).get("active_montage")]
        if m_before:
            last_f = m_before[-1]
            last_ast = last_f.get("anim_state") or {}
            mlen = float(last_ast.get("montage_len") or 0.0)
            mpos = float(last_ast.get("montage_pos") or 0.0)
            if mlen > 0.05 and mpos > 0.0:
                prog = min(1.0, mpos / mlen)
            elif m_end > m_start + 0.05:
                prog = min(1.0, (float(last_f.get("t", 0.0)) - m_start) / (m_end - m_start))
    return {
        "m_start": round(m_start, 3),
        "m_end": round(m_end, 3),
        "t_nonwalk": round(t_nonwalk, 3) if t_nonwalk is not None else None,
        "t_restore": round(t_restore, 3) if t_restore is not None else None,
        "prog_at_restore": round(prog, 3),
    }


def _measure_slide_entry_transition(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G6: S10 Run/Sprint -> Slide_Into -> Slide_Loop entry continuity & zero hard pose pop."""
    if not frames:
        return {"detected": False, "t_onset": None, "max_entry_step_deg": 999.0, "max_sprint_step_deg": 0.0, "entry_seqs": []}
    t_onset: float | None = None
    for f in frames:
        ast = f.get("anim_state") or {}
        if bool(ast.get("bIsSliding")) or float(f["capsule"]["cap_hh"]) < 75.0:
            t_onset = float(f.get("t", 0.0))
            break
    slide_bones = ("pelvis", "thigh_l", "thigh_r", "calf_l", "calf_r", "foot_l", "foot_r")
    sprint_steps: list[float] = []
    for a, b in zip(frames, frames[1:]):
        ta, tb = float(a.get("t", 0.0)), float(b.get("t", 0.0))
        dt = tb - ta
        if not (0.004 <= dt <= 0.05):
            continue
        if (t_onset is not None and tb < t_onset - 0.05) or (t_onset is None and 0.25 <= tb <= 1.50):
            bca, bcb = a.get("bones_comp") or {}, b.get("bones_comp") or {}
            for bn in slide_bones:
                qa, qb = (bca.get(bn) or {}).get("rot_quat"), (bcb.get(bn) or {}).get("rot_quat")
                if qa and qb:
                    sprint_steps.append(quat_angle_deg(qa, qb))
    if t_onset is None:
        return {
            "detected": False,
            "t_onset": None,
            "max_entry_step_deg": 999.0,
            "max_sprint_step_deg": round(max(sprint_steps), 2) if sprint_steps else 0.0,
            "entry_seqs": [],
        }
    entry_steps: list[float] = []
    worst_detail = ""
    entry_seqs: list[str] = []
    for a, b in zip(frames, frames[1:]):
        ta, tb = float(a.get("t", 0.0)), float(b.get("t", 0.0))
        dt = tb - ta
        if not (0.004 <= dt <= 0.05):
            continue
        if (t_onset - 0.05) <= tb <= (t_onset + 0.45):
            sq = str((b.get("anim_state") or {}).get("active_seq") or "")
            if sq and (not entry_seqs or entry_seqs[-1] != sq):
                entry_seqs.append(sq)
            bca, bcb = a.get("bones_comp") or {}, b.get("bones_comp") or {}
            for bn in slide_bones:
                qa, qb = (bca.get(bn) or {}).get("rot_quat"), (bcb.get(bn) or {}).get("rot_quat")
                if qa and qb:
                    ang = quat_angle_deg(qa, qb)
                    if not entry_steps or ang > max(entry_steps):
                        worst_detail = f"{bn}@{round(tb,3)}s"
                    entry_steps.append(ang)
    return {
        "detected": True,
        "t_onset": round(t_onset, 3),
        "max_entry_step_deg": round(max(entry_steps), 2) if entry_steps else 0.0,
        "worst": worst_detail,
        "max_sprint_step_deg": round(max(sprint_steps), 2) if sprint_steps else 0.0,
        "entry_seqs": entry_seqs,
    }


def _measure_s06_coronal_leg_splay(
    fa: list[dict[str, Any]],
    fb: list[dict[str, Any]],
    dt: float = 0.033,
) -> dict[str, Any]:
    """SPEC.md §7.0 Gate P0-G7: Human_ALS S06 uphill coronal-plane leg splay & knee/foot spacing vs ALS_UE58."""
    up_a = [f for f in fa if 0.35 <= float(f.get("t", 0.0)) <= 1.90 and not f["capsule"].get("bIsFalling")]
    up_b = [f for f in fb if 0.35 <= float(f.get("t", 0.0)) <= 1.90 and not f["capsule"].get("bIsFalling")]
    if not up_a or not up_b:
        return {"thigh_coronal_rms_deg": 999.0, "thigh_coronal_max_deg": 999.0, "shin_coronal_rms_deg": 999.0, "foot_pel_coronal_rms_deg": 999.0, "leg_pos_comp_rmse_cm": 999.0, "n": 0}
    ga = resample_frames(up_a, dt=dt)
    gb = resample_frames(up_b, dt=dt)
    n = min(len(ga), len(gb))
    if n < 3:
        return {"thigh_coronal_rms_deg": 999.0, "thigh_coronal_max_deg": 999.0, "shin_coronal_rms_deg": 999.0, "foot_pel_coronal_rms_deg": 999.0, "leg_pos_comp_rmse_cm": 999.0, "n": n}
    th_diffs: list[float] = []
    sh_diffs: list[float] = []
    ft_diffs: list[float] = []
    leg_errs: list[float] = []
    for k in range(n):
        bca = ga[k].get("bones_comp") or {}
        bcb = gb[k].get("bones_comp") or {}
        pa = (bca.get("pelvis") or {}).get("loc")
        pb = (bcb.get("pelvis") or {}).get("loc")
        if not pa or not pb:
            continue
        for side in ("l", "r"):
            req = (f"thigh_{side}", f"calf_{side}", f"foot_{side}")
            if not all(bn in bca and bn in bcb for bn in req):
                continue
            tha, thb = bca[f"thigh_{side}"]["loc"], bcb[f"thigh_{side}"]["loc"]
            cfa, cfb = bca[f"calf_{side}"]["loc"], bcb[f"calf_{side}"]["loc"]
            fta, ftb = bca[f"foot_{side}"]["loc"], bcb[f"foot_{side}"]["loc"]
            ang_th_a = math.degrees(math.atan2(cfa[0] - tha[0], max(5.0, tha[2] - cfa[2])))
            ang_th_b = math.degrees(math.atan2(cfb[0] - thb[0], max(5.0, thb[2] - cfb[2])))
            ang_sh_a = math.degrees(math.atan2(fta[0] - cfa[0], max(5.0, cfa[2] - fta[2])))
            ang_sh_b = math.degrees(math.atan2(ftb[0] - cfb[0], max(5.0, cfb[2] - ftb[2])))
            ang_ft_a = math.degrees(math.atan2(fta[0] - pa[0], max(5.0, pa[2] - fta[2])))
            ang_ft_b = math.degrees(math.atan2(ftb[0] - pb[0], max(5.0, pb[2] - ftb[2])))
            th_diffs.append(abs(ang_th_b - ang_th_a))
            sh_diffs.append(abs(ang_sh_b - ang_sh_a))
            ft_diffs.append(abs(ang_ft_b - ang_ft_a))
            leg_errs.extend([vec3_dist(cfb, cfa), vec3_dist(ftb, fta)])
    return {
        "thigh_coronal_rms_deg": rmse(th_diffs) if th_diffs else 999.0,
        "thigh_coronal_max_deg": round(max(th_diffs), 2) if th_diffs else 999.0,
        "shin_coronal_rms_deg": rmse(sh_diffs) if sh_diffs else 999.0,
        "foot_pel_coronal_rms_deg": rmse(ft_diffs) if ft_diffs else 999.0,
        "leg_pos_comp_rmse_cm": rmse(leg_errs) if leg_errs else 999.0,
        "n": n,
    }


def evaluate_s08_multi_variant_diversity(scen_list: list[dict[str, Any]]) -> dict[str, Any]:
    """Check Defect 7: across Stand/Walk/Run/Sprint S08 runs, GASP & ALS-GASP select >= 2 distinct traversal montages."""
    s08_montages_by_id: dict[str, list[str]] = {}
    all_distinct: set[str] = set()
    for sc in scen_list:
        sid = str((sc.get("scenario") or {}).get("id") or "")
        if sid.startswith("S08"):
            ms = sorted({str((f.get("anim_state") or {}).get("active_montage") or "") for f in sc.get("frames", [])} - {""})
            s08_montages_by_id[sid] = ms
            all_distinct.update(ms)
    all_populated = bool(s08_montages_by_id) and all(bool(ms) for ms in s08_montages_by_id.values())
    passed = (len(s08_montages_by_id) >= 4 and all_populated and len(all_distinct) >= 2)
    return {
        "check": "s08_multi_variant_diversity_ge_2",
        "pass": passed,
        "detail": f"distinct={sorted(all_distinct)} by_scenario={s08_montages_by_id}",
    }


def evaluate_single_scenario(
    species: str,
    arch: str,
    scen: dict[str, Any],
    frames: list[dict[str, Any]],
) -> dict[str, Any]:
    sid = scen["id"]
    if not frames:
        return {"id": sid, "status": "FAIL", "checks": [{"check": "frames", "pass": False, "detail": "0 frames"}]}

    dur = max(0.05, frames[-1]["t"] - frames[0]["t"])
    hz = round(len(frames) / dur, 2)
    max_spd2 = round(max(f["capsule"]["spd2"] for f in frames), 2)
    max_spd3 = round(max(f["capsule"]["spd3"] for f in frames), 2)
    min_z = round(min(f["capsule"]["loc"][2] for f in frames), 2)
    max_z = round(max(f["capsule"]["loc"][2] for f in frames), 2)
    end_z = round(frames[-1]["capsule"]["loc"][2], 2)
    end_loc = frames[-1]["capsule"]["loc"]
    min_hh = round(min(f["capsule"]["cap_hh"] for f in frames), 2)
    dbs = sorted({str(f["anim_state"].get("active_db") or "") for f in frames if f["anim_state"].get("active_db")})
    montages = sorted({str(f["anim_state"].get("active_montage") or "") for f in frames if f["anim_state"].get("active_montage")})
    seqs = sorted({str(f["anim_state"].get("active_seq") or "") for f in frames if f["anim_state"].get("active_seq")})

    checks: list[dict[str, Any]] = [
        {"check": "sample_hz_ge_30", "pass": hz >= 29.5, "detail": f"{hz}Hz (n={len(frames)})"},
    ]

    foot_bones = ["foot_l", "foot_r"] if species == "Human" else (scen_lib.DOG_PAW_BONES if species == "Dog" else [])
    meta = scen.get("meta") or {}

    if sid.startswith("S01_"):
        settle = [f for f in frames if f["t"] <= 0.48] or frames[:5]
        ctrl_p0 = wrap_deg(settle[0]["camera"]["control_rot"][0])
        ctrl_ps = [wrap_deg(f["camera"]["control_rot"][0]) for f in frames]
        cam_ps = [wrap_deg(f["camera"]["active_cam_rot"][0]) for f in frames]
        up_delta = round(max(ctrl_ps) - ctrl_p0, 2)
        down_delta = round(min(ctrl_ps) - ctrl_p0, 2)
        cam_track_err = round(max(angle_diff_deg(f["camera"]["active_cam_rot"][0], f["camera"]["control_rot"][0]) for f in frames), 2)
        checks.append({"check": "cam_pitch_up_ge_40", "pass": up_delta >= 40.0, "detail": f"up_delta={up_delta}deg max_cam_p={round(max(cam_ps),1)}"})
        checks.append({"check": "cam_pitch_down_le_m40", "pass": down_delta <= -40.0, "detail": f"down_delta={down_delta}deg min_cam_p={round(min(cam_ps),1)}"})
        checks.append({"check": "cam_matches_ctrl_pitch_le_3deg", "pass": cam_track_err <= 3.0, "detail": f"max_err={cam_track_err}deg"})
        if species == "Human" and "root" in settle[-1].get("bones_comp", {}):
            r_xy = round(math.hypot(settle[-1]["bones_comp"]["root"]["loc"][0], settle[-1]["bones_comp"]["root"]["loc"][1]), 3)
            checks.append({"check": "idle_root_xy_le_1cm", "pass": r_xy <= 1.0, "detail": f"c_root_xy={r_xy}cm"})
        if species == "Dog" and "SkullNode" in frames[0].get("bones_comp", {}):
            sk_zs = [f["bones_comp"]["SkullNode"]["loc"][2] for f in frames if "SkullNode" in f.get("bones_comp", {})]
            sk_span = round(max(sk_zs) - min(sk_zs), 2) if sk_zs else 0.0
            checks.append({"check": "dog_head_pitch_response", "pass": sk_span >= 1.5, "detail": f"skull_z_span={sk_span}cm"})

    elif sid.startswith("S02_"):
        yaws = unwrap_series([f["capsule"]["rot"][1] for f in frames])
        yaw_span = round(max(yaws) - min(yaws), 2) if yaws else 0.0
        end_ctrl_yaw = frames[-1]["camera"]["control_rot"][1]
        end_act_yaw = frames[-1]["capsule"]["rot"][1]
        yaw_err = round(angle_diff_deg(end_act_yaw, end_ctrl_yaw), 2)
        checks.append({"check": "turn_yaw_span_gt_60", "pass": yaw_span >= 60.0, "detail": f"yaw_span={yaw_span}deg"})
        checks.append({"check": "turn_end_yaw_le_5deg", "pass": yaw_err <= 5.0, "detail": f"act={round(end_act_yaw,1)} ctrl={round(end_ctrl_yaw,1)} err={yaw_err}deg"})

    elif sid.startswith("S03_"):
        skate = compute_stance_skate(frames, foot_bones, band_cm=3.0)
        checks.append({"check": "moved_ge_120", "pass": max_spd2 >= 120.0, "detail": f"max_spd2={max_spd2}"})
        checks.append({"check": "stance_skate_le_4cm_s", "pass": skate["median_cm_s"] <= 4.0, "detail": f"med={skate['median_cm_s']} p90={skate['p90_cm_s']} n={skate['samples']}"})
        # Check ALL Walk (4 dirs) and ALL Run (8 dirs) heading <= 8 deg AND stop-gap deceleration <= 25 cm/s
        bad_dirs: list[str] = []
        bad_stops: list[str] = []
        for w in list(meta.get("walk_windows", [])) + list(meta.get("run_windows", [])):
            win_f = [f for f in frames if w["t_move_start"] + 0.25 <= f["t"] <= w["t_move_end"]]
            if not win_f:
                bad_dirs.append(f"{w['label']}(no_frames)")
            else:
                f_best = max(win_f, key=lambda x: x["capsule"]["spd2"])
                if f_best["capsule"]["spd2"] < 60.0:
                    bad_dirs.append(f"{w['label']}(spd={f_best['capsule']['spd2']})")
                else:
                    vel = f_best["capsule"]["vel"]
                    hdg = math.degrees(math.atan2(vel[1], vel[0]))
                    tgt = wrap_deg(f_best["camera"]["control_rot"][1] + w["target_rel_deg"])
                    herr = round(angle_diff_deg(hdg, tgt), 1)
                    if herr > 8.0:
                        bad_dirs.append(f"{w['label']}(herr={herr})")
            stop_f = [f for f in frames if w["t_move_end"] + 0.15 <= f["t"] <= w["t_stop_end"]]
            if not stop_f or min(f["capsule"]["spd2"] for f in stop_f) > 25.0:
                min_s = round(min(f["capsule"]["spd2"] for f in stop_f), 1) if stop_f else -1.0
                bad_stops.append(f"{w['label']}(stop_spd={min_s})")
        checks.append({"check": "all_walk_and_8dir_run_heading_le_8deg", "pass": len(bad_dirs) == 0, "detail": "OK" if not bad_dirs else f"bad={bad_dirs}"})
        checks.append({"check": "all_dir_stop_gaps_le_25cm_s", "pass": len(bad_stops) == 0, "detail": "OK" if not bad_stops else f"bad={bad_stops}"})
        if species == "Human" and arch == "ALS":
            sp_l = _hand_pelvis_rel_span_cm(frames, "hand_l")
            sp_r = _hand_pelvis_rel_span_cm(frames, "hand_r")
            checks.append({"check": "als_upper_body_hand_motion_ge_25cm", "pass": min(sp_l, sp_r) >= 25.0, "detail": f"hand_l={sp_l}cm hand_r={sp_r}cm"})
            fp = _measure_als_foot_progression(frames, meta)
            checks.append({"check": "p0_2_als_no_moving_turnip", "pass": fp["moving_turnip"] == 0, "detail": f"moving_turnip_frames={fp['moving_turnip']}"})
            checks.append({"check": "p0_2_als_foot_progression", "pass": fp["worst_foot_adv_ratio"] >= 0.70 and fp["max_lag_cm"] <= 38.0, "detail": f"worst_ratio={fp['worst_foot_adv_ratio']} ({fp['worst_label']}) max_lag={fp['max_lag_cm']}cm"})
            lj = _measure_leg_rot_jerk_and_height(frames)
            checks.append({"check": "gate_p0_g2_leg_rot_jerk_standalone", "pass": lj["max_step_deg"] <= 38.0 and lj["max_jerk_rms_deg"] <= 6.5, "detail": f"max_step={lj['max_step_deg']}deg max_jerk_rms={lj['max_jerk_rms_deg']}deg"})
        if species == "Dog":
            mst, mwhere = _max_bone_comp_step_cm(frames, scen_lib.DOG_PAW_BONES)
            checks.append({"check": "dog_zero_paw_twitch_le_14cm", "pass": mst <= 14.0, "detail": f"max_step={mst}cm ({mwhere})"})

    elif sid.startswith("S03b_"):
        skate = compute_stance_skate(frames, foot_bones, band_cm=3.0)
        bw = _measure_backward_walk_continuity(frames, meta)
        checks.append({"check": "gate_p0_g1_backward_progression", "pass": bw["min_v_back"] >= 60.0 and bw["mean_v_back"] >= 110.0 and bw["herr"] <= 8.0 and bw["stop_spd"] <= 25.0, "detail": f"min_v={bw['min_v_back']} mean_v={bw['mean_v_back']} herr={bw['herr']}deg stop={bw['stop_spd']}"})
        checks.append({"check": "gate_p0_g1_backward_loop_continuity", "pass": bw["unexpected_rewinds"] <= 1 and bw["switches_per_s"] <= 2.0 and bw["max_leg_step_cm"] <= 12.0, "detail": f"rewinds={bw['unexpected_rewinds']} sw_s={bw['switches_per_s']} max_leg_step={bw['max_leg_step_cm']}cm ({bw['mwhere']})"})
        checks.append({"check": "stance_skate_le_4cm_s", "pass": skate["median_cm_s"] <= 4.0, "detail": f"med={skate['median_cm_s']} p90={skate['p90_cm_s']} n={skate['samples']}"})
        if species == "Human" and arch == "ALS":
            sp_l = _hand_pelvis_rel_span_cm(frames, "hand_l")
            sp_r = _hand_pelvis_rel_span_cm(frames, "hand_r")
            checks.append({"check": "als_upper_body_hand_motion_ge_25cm", "pass": min(sp_l, sp_r) >= 25.0, "detail": f"hand_l={sp_l}cm hand_r={sp_r}cm"})
            fp = _measure_als_foot_progression(frames, meta)
            checks.append({"check": "p0_2_als_no_moving_turnip", "pass": fp["moving_turnip"] == 0, "detail": f"moving_turnip_frames={fp['moving_turnip']}"})
            checks.append({"check": "p0_2_als_foot_progression", "pass": fp["worst_foot_adv_ratio"] >= 0.70 and fp["max_lag_cm"] <= 38.0, "detail": f"worst_ratio={fp['worst_foot_adv_ratio']} ({fp['worst_label']}) max_lag={fp['max_lag_cm']}cm"})
            lj = _measure_leg_rot_jerk_and_height(frames)
            checks.append({"check": "gate_p0_g2_leg_rot_jerk_standalone", "pass": lj["max_step_deg"] <= 38.0 and lj["max_jerk_rms_deg"] <= 6.5, "detail": f"max_step={lj['max_step_deg']}deg max_jerk_rms={lj['max_jerk_rms_deg']}deg"})
        if species == "Dog":
            mst, mwhere = _max_bone_comp_step_cm(frames, scen_lib.DOG_PAW_BONES)
            checks.append({"check": "dog_zero_paw_twitch_le_14cm", "pass": mst <= 14.0, "detail": f"max_step={mst}cm ({mwhere})"})

    elif sid.startswith("S04_"):
        skate = compute_stance_skate(frames, foot_bones, band_cm=3.0)
        stop_f = [f for f in frames if f["t"] >= 4.75]
        stop_spd = round(min(f["capsule"]["spd2"] for f in stop_f), 2) if stop_f else 999.0
        min_sprint = 420.0 if species == "Human" else 450.0
        fwd_w = meta.get("sprint_fwd_win") or (0.10, 1.80)
        piv_w = meta.get("pivot_win") or (1.80, 3.30)
        fwd_f = [f for f in frames if fwd_w[0] + 0.40 <= f["t"] <= fwd_w[1] and f["capsule"]["spd2"] >= 150.0]
        piv_f = [f for f in frames if piv_w[0] + 0.45 <= f["t"] <= piv_w[1] and f["capsule"]["spd2"] >= 100.0]
        fwd_ok = bool(fwd_f) and any(
            angle_diff_deg(math.degrees(math.atan2(f["capsule"]["vel"][1], f["capsule"]["vel"][0])), f["camera"]["control_rot"][1]) <= 25.0
            for f in fwd_f
        )
        piv_ok = bool(piv_f) and any(
            angle_diff_deg(math.degrees(math.atan2(f["capsule"]["vel"][1], f["capsule"]["vel"][0])), wrap_deg(f["camera"]["control_rot"][1] + 180.0)) <= 25.0
            for f in piv_f
        )
        checks.append({"check": "sprint_speed_reached", "pass": max_spd2 >= min_sprint, "detail": f"max_spd2={max_spd2} (min={min_sprint})"})
        checks.append({"check": "pivot_180_velocity_reversal", "pass": fwd_ok and piv_ok, "detail": f"fwd_ok={fwd_ok} piv_ok={piv_ok}"})
        checks.append({"check": "full_stop_achieved", "pass": stop_spd <= 25.0, "detail": f"stop_spd={stop_spd}"})
        checks.append({"check": "stance_skate_le_4cm_s", "pass": skate["median_cm_s"] <= 4.0, "detail": f"med={skate['median_cm_s']}"})
        if species == "Human" and arch == "ALS":
            sp_l = _hand_pelvis_rel_span_cm(frames, "hand_l")
            sp_r = _hand_pelvis_rel_span_cm(frames, "hand_r")
            checks.append({"check": "als_upper_body_hand_motion_ge_25cm", "pass": min(sp_l, sp_r) >= 25.0, "detail": f"hand_l={sp_l}cm hand_r={sp_r}cm"})
            fp = _measure_als_foot_progression(frames, meta)
            checks.append({"check": "p0_2_als_no_moving_turnip", "pass": fp["moving_turnip"] == 0, "detail": f"moving_turnip_frames={fp['moving_turnip']}"})
            checks.append({"check": "p0_2_als_foot_progression", "pass": fp["worst_foot_adv_ratio"] >= 0.70 and fp["max_lag_cm"] <= 55.0, "detail": f"worst_ratio={fp['worst_foot_adv_ratio']} ({fp['worst_label']}) max_lag={fp['max_lag_cm']}cm"})
            lj = _measure_leg_rot_jerk_and_height(frames)
            checks.append({"check": "gate_p0_g2_leg_rot_jerk_standalone", "pass": lj["max_step_deg"] <= 78.0 and lj["max_jerk_rms_deg"] <= 10.0, "detail": f"max_step={lj['max_step_deg']}deg max_jerk_rms={lj['max_jerk_rms_deg']}deg"})
        if species == "Dog":
            mst, mwhere = _max_bone_comp_step_cm(frames, scen_lib.DOG_PAW_BONES)
            checks.append({"check": "dog_zero_paw_twitch_le_14cm", "pass": mst <= 14.0, "detail": f"max_step={mst}cm ({mwhere})"})

    elif sid.startswith("S05_"):
        had_crouch = any(f["capsule"]["bIsCrouched"] for f in frames)
        if species == "Human":
            checks.append({"check": "entered_crouch", "pass": had_crouch, "detail": f"had_crouch={had_crouch} min_hh={min_hh}"})
        pure_w = meta.get("pure_pitch_win") or (3.65, 4.55)
        aim_w = meta.get("aim_sweep_win") or (3.60, 5.15)
        aim_win_all = [f for f in frames if aim_w[0] <= f["t"] <= aim_w[1]]
        pure_win = [f for f in frames if pure_w[0] <= f["t"] <= pure_w[1]]
        ctrl_ps = [wrap_deg(f["camera"]["control_rot"][0]) for f in aim_win_all]
        p_span = round(max(ctrl_ps) - min(ctrl_ps), 2) if ctrl_ps else 0.0
        checks.append({"check": "crouch_aim_pitch_swept", "pass": p_span >= 40.0, "detail": f"pitch_span={p_span}deg"})
        if species == "Human":
            angs_l = [a for a in (_leg_seg_angle_deg(f, "bones_comp", "thigh_l", "calf_l") for f in pure_win) if a is not None]
            angs_r = [a for a in (_leg_seg_angle_deg(f, "bones_comp", "thigh_r", "calf_r") for f in pure_win) if a is not None]
            if len(pure_win) < 4 or len(angs_l) < 4 or len(angs_r) < 4:
                checks.append({"check": "crouch_aim_leg_isolation_lt_1deg", "pass": False, "detail": f"insufficient_samples n={len(pure_win)}"})
            else:
                drift = round(max(max(angs_l) - min(angs_l), max(angs_r) - min(angs_r)), 3)
                checks.append({"check": "crouch_aim_leg_isolation_lt_1deg", "pass": drift < 1.0, "detail": f"drift={drift}deg"})

    elif sid.startswith("S06_"):
        ctrl_ps = [wrap_deg(f["camera"]["control_rot"][0]) for f in frames]
        p_span = round(max(ctrl_ps) - min(ctrl_ps), 2) if ctrl_ps else 0.0
        checks.append({"check": "slope_moved_and_climbed", "pass": max_spd2 >= 100.0 and (max_z - min_z) >= 12.0, "detail": f"spd={max_spd2} dz={round(max_z-min_z,1)}cm"})
        checks.append({"check": "slope_pitch_view_responded", "pass": p_span >= 25.0, "detail": f"pitch_span={p_span}deg"})
        if species == "Dog":
            # Real terrain clearance check: |paw_world_z - ground_z_below_paw| <= 4.0 cm during grounded stance
            clearances: list[float] = []
            for paw in scen_lib.DOG_PAW_BONES:
                for a, b in zip(frames, frames[1:]):
                    dt = b["t"] - a["t"]
                    if dt <= 1e-4 or b["capsule"]["bIsFalling"]:
                        continue
                    wa = a.get("bones_world", {}).get(paw)
                    wb = b.get("bones_world", {}).get(paw)
                    gz = (b.get("collision_audit") or {}).get("paw_ground_z", {}).get(paw)
                    if wa and wb and gz is not None:
                        vz = abs(wb[2] - wa[2]) / dt
                        if vz <= 15.0:
                            clearances.append(abs(wb[2] - float(gz)))
            if not clearances:
                checks.append({"check": "dog_4paw_slope_ground_clearance_le_4cm", "pass": False, "detail": "0_grounded_paw_traces"})
            else:
                clearances.sort()
                med_clr = round(clearances[len(clearances) // 2], 3)
                p90_clr = round(clearances[int(0.9 * (len(clearances) - 1))], 3)
                checks.append({"check": "dog_4paw_slope_ground_clearance_le_4cm", "pass": med_clr <= 4.0 and p90_clr <= 8.0, "detail": f"med={med_clr}cm p90={p90_clr}cm n={len(clearances)}"})

    elif sid.startswith("S07_"):
        had_air = any(f["capsule"]["bIsFalling"] for f in frames)
        landed = not frames[-1]["capsule"]["bIsFalling"]
        checks.append({"check": "entered_air_and_landed", "pass": had_air and landed and (max_z - min_z) >= 25.0, "detail": f"air={had_air} landed={landed} dz={round(max_z-min_z,1)}"})

    elif sid.startswith("S08") or sid.startswith("S09"):
        obs = meta.get("obstacle") or {}
        aabb = obs.get("aabb")
        # Check interior clipping AFTER initial approach (when t >= 0.40 and capsule near obstacle)
        pens = [
            f.get("collision_audit", {}).get("penetration_cm", 0.0)
            for f in frames
            if f["t"] >= 0.40
        ]
        max_pen = round(max(pens), 3) if pens else 0.0
        if species == "Human" and aabb:
            lc = _measure_limb_aabb_clipping(frames, aabb)
            if sid.startswith("S08") and arch in ("GASP", "ALS-GASP"):
                checks.append({"check": "zero_obstacle_clipping", "pass": lc["unapproved_max_cm"] == 0.0, "detail": f"limb_unapproved={lc['unapproved_max_cm']}cm cap_pen={max_pen}cm(DisableCollision)"})
            else:
                checks.append({"check": "zero_obstacle_clipping", "pass": max_pen <= 2.0, "detail": f"max_pen={max_pen}cm"})
            checks.append({"check": "gate_p0_g3_multi_limb_aabb_clipping", "pass": lc["unapproved_max_cm"] == 0.0, "detail": f"unapproved={lc['unapproved_max_cm']}cm raw_max={lc['raw_max_cm']}cm ({lc['worst']})"})
        else:
            checks.append({"check": "zero_obstacle_clipping", "pass": max_pen <= 2.0, "detail": f"max_pen={max_pen}cm"})
        if sid.startswith("S08") and aabb:
            axis = obs.get("axis", "x")
            far_edge = aabb["max"][0] if axis == "x" else aabb["max"][1]
            end_coord = end_loc[0] if axis == "x" else end_loc[1]
            ground_z = obs.get("bot_z", 0.0) + frames[-1]["capsule"]["cap_hh"]
            checks.append({"check": "vault_cleared_to_back_floor", "pass": end_coord >= far_edge + 20.0 and abs(end_z - ground_z) <= 5.0, "detail": f"end={round(end_coord,1)} far={far_edge} end_z={end_z} tgt_z={round(ground_z,1)}"})
            if species == "Human":
                checks.append({"check": "p0_s08_no_velocity_teleport", "pass": max_spd3 <= 1200.0, "detail": f"max_spd3={max_spd3}cm/s"})
            if sid.startswith("S08_"):
                if species == "Human" and arch == "GASP":
                    has_hurdle = any(k in m.lower() for m in montages for k in ("hurdle", "vault"))
                    checks.append({"check": "s08_hurdle_montage_selected", "pass": has_hurdle, "detail": f"montages={montages}"})
                elif species == "Human" and arch == "ALS-GASP":
                    has_hurdle = any(k in m.lower() for m in montages for k in ("hurdle", "vault"))
                    checks.append({"check": "s08_hurdle_montage_selected", "pass": has_hurdle, "detail": f"montages={montages}"})
            elif species == "Human" and arch in ("GASP", "ALS-GASP"):
                has_trav = any(k in m.lower() for m in montages for k in ("hurdle", "vault", "mantle"))
                checks.append({"check": "s08_variant_montage_selected", "pass": has_trav, "detail": f"entry={meta.get('entry_speed')} montages={montages}"})
        elif sid.startswith("S09") and aabb:
            top_target = obs.get("top_z", 100.0) + frames[-1]["capsule"]["cap_hh"]
            z_err = round(abs(end_z - top_target), 2)
            checks.append({"check": "mantle_resting_z_le_3cm", "pass": z_err <= 3.0, "detail": f"end_z={end_z} target={round(top_target,2)} err={z_err}cm"})
            if species == "Human":
                cm = _extract_climb_metrics(frames, obs)
                has_trav_m = any(k in m.lower() for m in montages for k in ("mantle", "climb", "traversal"))
                checks.append({"check": "s09_mantle_montage_active", "pass": has_trav_m, "detail": f"montages={montages} dur_m={cm['dur_montage']}s rate={cm['climb_rate_cm_s']}cm/s"})
                if sid.startswith("S09b_") and arch in ("GASP", "ALS-GASP"):
                    has_climb = any("climb" in m.lower() for m in montages)
                    checks.append({"check": "s09b_climb_montage_and_duration", "pass": has_climb and cm["dur_montage"] >= 1.20 and cm["dur_z"] >= 0.45, "detail": f"montages={montages} dur_m={cm['dur_montage']}s dur_z={cm['dur_z']}s rate={cm['climb_rate_cm_s']}cm/s"})

    elif sid.startswith("S10_"):
        obs = meta.get("obstacle") or {}
        slide_frames = [
            f for f in frames
            if f["t"] <= 2.15 or f["capsule"]["cap_hh"] < 75.0 or bool((f.get("anim_state") or {}).get("bIsSliding"))
        ]
        foot_zs_slide = [
            f["bones_world"][bn][2]
            for f in slide_frames
            for bn in ("foot_l", "foot_r")
            if bn in f.get("bones_world", {})
        ]
        foot_zs_all = [
            f["bones_world"][bn][2]
            for f in frames
            for bn in ("foot_l", "foot_r")
            if bn in f.get("bones_world", {})
        ]
        max_foot_z_slide = round(max(foot_zs_slide), 2) if foot_zs_slide else 999.0
        max_foot_z_all = round(max(foot_zs_all), 2) if foot_zs_all else 999.0
        checks.append({"check": "slide_capsule_shrink", "pass": min_hh <= 58.0, "detail": f"min_hh={min_hh}cm"})
        checks.append({
            "check": "slide_foot_z_le_65cm",
            "pass": max_foot_z_slide <= 65.0 and max_foot_z_all <= 85.0,
            "detail": f"slide_max_foot_z={max_foot_z_slide}cm all_max_foot_z={max_foot_z_all}cm",
        })
        if obs.get("beam_far_x") is not None:
            checks.append({"check": "passed_under_beam", "pass": end_loc[0] >= float(obs["beam_far_x"]) + 20.0, "detail": f"end_x={round(end_loc[0],1)} beam_far={obs['beam_far_x']}"})
        if species == "Human" and arch in ("GASP", "ALS-GASP"):
            tr_s = _measure_slide_entry_transition(frames)
            checks.append({
                "check": "gate_p0_g6_slide_entry_transition",
                "pass": bool(tr_s["detected"]) and float(tr_s["max_entry_step_deg"]) <= 28.0,
                "detail": f"onset={tr_s['t_onset']}s max_step={tr_s['max_entry_step_deg']}deg({tr_s.get('worst','')}) seqs={tr_s['entry_seqs']}",
            })

    elif sid.startswith("S06b_"):
        up_w = meta.get("uphill_win") or (0.20, 2.25)
        dn_w = meta.get("downhill_win") or (2.80, 4.20)
        up_fs = [f for f in frames if up_w[0] <= f["t"] <= up_w[1]]
        dn_fs = [f for f in frames if dn_w[0] <= f["t"] <= dn_w[1]]
        up_dz = round(max((f["capsule"]["loc"][2] for f in up_fs), default=0.0) - min((f["capsule"]["loc"][2] for f in up_fs), default=0.0), 2)
        dn_dz = round(max((f["capsule"]["loc"][2] for f in dn_fs), default=0.0) - min((f["capsule"]["loc"][2] for f in dn_fs), default=0.0), 2)
        yaws_turn = unwrap_series([f["capsule"]["rot"][1] for f in frames if 2.0 <= f["t"] <= 3.1])
        turn_span = round(max(yaws_turn) - min(yaws_turn), 2) if yaws_turn else 0.0
        # Grounded slope stance-skate using slope-plane foot height during stopped/stance frames on ramp
        site_s = scen.get("site") or {}
        ang_s = float(site_s.get("ang") or 15.0)
        yaw_sr = math.radians(float(site_s.get("yaw") or 0.0))
        tan_s = math.tan(math.radians(ang_s))
        dx_s, dy_s = math.cos(yaw_sr), math.sin(yaw_sr)

        def _slope_foot_h(fr: dict[str, Any], bname: str) -> float | None:
            fw = fr.get("bones_world", {}).get(bname)
            if not fw:
                return None
            cl = fr["capsule"]["loc"]
            along = (fw[0] - cl[0]) * dx_s + (fw[1] - cl[1]) * dy_s
            return fw[2] - ((cl[2] - fr["capsule"]["cap_hh"]) + along * tan_s)

        all_hs = [_slope_foot_h(f, bn) for f in frames for bn in foot_bones]
        valid_hs = [h for h in all_hs if h is not None]
        h_min = min(valid_hs) if valid_hs else 0.0
        slope_skate_vals: list[float] = []
        for spd_lim in (30.0, 250.0):
            slope_skate_vals = []
            for fb_n in foot_bones:
                for a, b in zip(frames, frames[1:]):
                    dt = b["t"] - a["t"]
                    if not (0.004 <= dt <= 0.05) or a["capsule"]["bIsFalling"] or b["capsule"]["bIsFalling"]:
                        continue
                    if b["capsule"]["spd2"] > spd_lim:
                        continue
                    ha, hb = _slope_foot_h(a, fb_n), _slope_foot_h(b, fb_n)
                    if ha is not None and hb is not None and ha <= h_min + 3.0 and hb <= h_min + 3.0:
                        wa, wb = a["bones_world"][fb_n], b["bones_world"][fb_n]
                        slope_skate_vals.append(vec3_dist(wa, wb) / dt)
            if len(slope_skate_vals) >= 6:
                break
        slope_skate_vals.sort()
        med_skate = round(slope_skate_vals[len(slope_skate_vals) // 2], 3) if slope_skate_vals else 999.0
        checks.append({"check": "slope_uphill_and_downhill_traversed", "pass": max_spd2 >= 420.0 and up_dz >= 35.0 and dn_dz >= 30.0 and turn_span >= 140.0, "detail": f"max_spd={max_spd2} up_dz={up_dz} dn_dz={dn_dz} turn={turn_span}deg"})
        checks.append({"check": "stance_skate_le_4cm_s", "pass": med_skate <= 4.0, "detail": f"med={med_skate}cm/s n={len(slope_skate_vals)}"})

    elif sid.startswith("S07b_"):
        fall_dur = 0.0
        max_fall_vz = 0.0
        for a, b in zip(frames, frames[1:]):
            dt = max(0.0, min(0.05, b["t"] - a["t"]))
            if b["capsule"]["bIsFalling"]:
                fall_dur += dt
                max_fall_vz = min(max_fall_vz, float(b["capsule"]["vel"][2]))
        fall_dur = round(fall_dur, 3)
        start_z = round(frames[0]["capsule"]["loc"][2], 2)
        drop_dz = round(start_z - end_z, 2)
        landed = not frames[-1]["capsule"]["bIsFalling"]
        plat = meta.get("platform") or {}
        paabb = plat.get("aabb")
        if species == "Human" and paabb:
            lc_drop = _measure_limb_aabb_clipping(frames, paabb)
            checks.append({"check": "zero_obstacle_clipping", "pass": lc_drop["unapproved_max_cm"] == 0.0, "detail": f"unapproved={lc_drop['unapproved_max_cm']}cm ({lc_drop['worst']})"})
        checks.append({"check": "sustained_dropoff_fall_and_land", "pass": fall_dur >= 0.48 and drop_dz >= 140.0 and landed, "detail": f"fall_dur={fall_dur}s drop_dz={drop_dz}cm min_vz={round(max_fall_vz,1)} landed={landed}"})

    elif sid.startswith("S10b_"):
        obs = meta.get("obstacle") or {}
        up_w = meta.get("uphill_slide_win") or (0.70, 2.00)
        dn_w = meta.get("downhill_slide_win") or (3.00, 4.50)
        up_fs = [f for f in frames if up_w[0] <= f["t"] <= up_w[1]]
        dn_fs = [f for f in frames if dn_w[0] <= f["t"] <= dn_w[1]]
        min_hh_up = round(min((f["capsule"]["cap_hh"] for f in up_fs), default=88.0), 2)
        min_hh_dn = round(min((f["capsule"]["cap_hh"] for f in dn_fs), default=88.0), 2)
        end_hh = round(frames[-1]["capsule"]["cap_hh"], 2)
        hh_lim = 52.0 if arch == "ALS" else 58.0
        rel_foot_zs = [
            f["bones_world"][bn][2] - (f["capsule"]["loc"][2] - f["capsule"]["cap_hh"])
            for f in (up_fs + dn_fs)
            for bn in ("foot_l", "foot_r")
            if bn in f.get("bones_world", {}) and f["capsule"]["cap_hh"] < 75.0
        ]
        max_rel_foot_z = round(max(rel_foot_zs), 2) if rel_foot_zs else 999.0
        min_rel_foot_z = round(min(rel_foot_zs), 2) if rel_foot_zs else -999.0
        checks.append({"check": "slope_slide_uphill_and_downhill_shrink", "pass": min_hh_up <= hh_lim and min_hh_dn <= hh_lim, "detail": f"up_hh={min_hh_up} dn_hh={min_hh_dn} lim={hh_lim}"})
        checks.append({"check": "slide_capsule_restored", "pass": end_hh >= 80.0, "detail": f"end_hh={end_hh}cm"})
        checks.append({"check": "slide_foot_z_le_65cm_and_zero_ramp_clip", "pass": max_rel_foot_z <= 65.0 and min_rel_foot_z >= -8.0, "detail": f"rel_foot_z=[{min_rel_foot_z}, {max_rel_foot_z}]cm"})
        if arch == "ALS":
            up_sl = [f for f in up_fs if f["capsule"]["cap_hh"] < 75.0 or bool((f.get("anim_state") or {}).get("bIsSliding"))]
            dn_sl = [f for f in dn_fs if f["capsule"]["cap_hh"] < 75.0 or bool((f.get("anim_state") or {}).get("bIsSliding"))]
            up_decel = bool(up_sl) and (up_sl[-1]["capsule"]["spd2"] <= up_sl[0]["capsule"]["spd2"] - 30.0 or min(f["capsule"]["spd2"] for f in up_sl) <= 0.80 * max(1.0, up_sl[0]["capsule"]["spd2"]))
            dn_boost = bool(dn_sl) and max(f["capsule"]["spd2"] for f in dn_sl) >= 420.0
            checks.append({"check": "als_slope_slide_uphill_decel_downhill_boost", "pass": up_decel and dn_boost, "detail": f"up_decel={up_decel} dn_boost={dn_boost} dn_max={round(max((f['capsule']['spd2'] for f in dn_sl), default=0.0),1)}"})
        elif arch in ("GASP", "ALS-GASP"):
            tr_up = _measure_slide_entry_transition([f for f in frames if f["t"] <= 2.15])
            tr_dn = _measure_slide_entry_transition([f for f in frames if f["t"] >= 2.35])
            g6_up_ok = bool(tr_up["detected"]) and float(tr_up["max_entry_step_deg"]) <= 28.0
            g6_dn_ok = bool(tr_dn["detected"]) and float(tr_dn["max_entry_step_deg"]) <= 28.0
            checks.append({
                "check": "gate_p0_g6_slide_entry_transition",
                "pass": g6_up_ok and g6_dn_ok,
                "detail": f"up={tr_up['max_entry_step_deg']}deg dn={tr_dn['max_entry_step_deg']}deg",
            })

    elif sid.startswith("S12_"):
        rg_wins = meta.get("ragdoll_wins") or [(0.60, 2.15), (5.10, 6.75)]
        gu_wins = meta.get("getup_wins") or [(2.20, 3.95), (6.80, 8.30)]
        post_wins = meta.get("post_wins") or [(4.00, 4.45), (8.35, 8.85)]
        rg_phase_ok: list[bool] = []
        settle_spds: list[float] = []
        max_cap_pel_xy = 0.0
        faceup_mismatches: list[str] = []
        getup_montages: list[str] = []
        premature_move_bad = False
        reattach_errs: list[float] = []
        for idx_p, (rw0, rw1) in enumerate(rg_wins):
            rfs = [f for f in frames if rw0 <= f["t"] <= rw1]
            entered = any(bool((f.get("anim_state") or {}).get("bIsRagdoll")) for f in rfs)
            rg_phase_ok.append(entered)
            if rfs:
                tail = [f for f in rfs if f["t"] >= rw1 - 0.35] or rfs[-3:]
                settle_spds.append(round(min(f["capsule"]["spd3"] for f in tail), 2))
                for f in rfs:
                    if not (f.get("anim_state") or {}).get("bIsRagdoll"):
                        continue
                    pw = (f.get("bones_world") or {}).get("pelvis")
                    if pw:
                        dxy = math.hypot(f["capsule"]["loc"][0] - pw[0], f["capsule"]["loc"][1] - pw[1])
                        max_cap_pel_xy = max(max_cap_pel_xy, dxy)
                last_rg = next((f for f in reversed(rfs) if (f.get("anim_state") or {}).get("bIsRagdoll")), rfs[-1])
                fu_prop = (last_rg.get("anim_state") or {}).get("bRagdollFaceUp")
                fu_exp = (last_rg.get("anim_state") or {}).get("pelvis_face_up")
                if fu_prop is not None and fu_exp is not None and bool(fu_prop) != bool(fu_exp):
                    faceup_mismatches.append(f"p{idx_p}:prop={fu_prop}!=exp={fu_exp}")
            gw0, gw1 = gu_wins[idx_p]
            gfs = [f for f in frames if gw0 <= f["t"] <= gw1]
            ms_gu = [str((f.get("anim_state") or {}).get("active_montage") or "") for f in gfs if "getup" in str((f.get("anim_state") or {}).get("active_montage") or "").lower()]
            if ms_gu:
                getup_montages.append(ms_gu[0])
            # Premature move input occurs 0.30..0.48s into GetUp; capsule speed must stay low while bIsGettingUp is True
            for f in gfs:
                if (f.get("anim_state") or {}).get("bIsGettingUp") and f["capsule"]["spd2"] > 120.0:
                    premature_move_bad = True
            if gfs:
                merr = (gfs[-1].get("anim_state") or {}).get("mesh_cap_xy_cm")
                if merr is not None:
                    reattach_errs.append(float(merr))
        post_ok = all(
            any(f["capsule"]["spd2"] >= 110.0 and not (f.get("anim_state") or {}).get("bIsRagdoll") and not (f.get("anim_state") or {}).get("bIsGettingUp") for f in frames if pw0 <= f["t"] <= pw1)
            for pw0, pw1 in post_wins
        )
        max_settle = round(max(settle_spds), 2) if settle_spds else 999.0
        max_reattach = round(max(reattach_errs), 3) if reattach_errs else 999.0
        checks.append({"check": "ragdoll_triggered_settled_and_tracked", "pass": all(rg_phase_ok) and max_settle < 15.0 and max_cap_pel_xy <= 25.0, "detail": f"phases={rg_phase_ok} settle_max={max_settle}cm/s cap_pel_xy={round(max_cap_pel_xy,2)}cm"})
        checks.append({"check": "ragdoll_faceup_and_getup_montages", "pass": not faceup_mismatches and len(getup_montages) >= 2 and not premature_move_bad and max_reattach <= 2.0, "detail": f"faceup_err={faceup_mismatches} montages={getup_montages} premove_bad={premature_move_bad} reattach={max_reattach}cm"})
        checks.append({"check": "post_getup_locomotion_restored", "pass": post_ok, "detail": f"post_ok={post_ok}"})

    elif sid.startswith("S11_"):
        ovs = sorted({int(f["anim_state"].get("overlay_index", 0)) for f in frames})
        checks.append({"check": "overlay_cycled_ge_3", "pass": len(ovs) >= 3, "detail": f"ovs={ovs}"})
        g_errs = [
            float(f["anim_state"]["grip_err_cm"])
            for f in frames
            if f["anim_state"].get("grip_err_cm") is not None and float(f["anim_state"]["grip_err_cm"]) >= 0.0
        ]
        if species == "Human":
            if not g_errs:
                checks.append({"check": "left_hand_grip_ik_le_1_5cm", "pass": False, "detail": "0_grip_ik_samples"})
            else:
                med_grip = round(sorted(g_errs)[len(g_errs) // 2], 3)
                checks.append({"check": "left_hand_grip_ik_le_1_5cm", "pass": med_grip <= 1.5, "detail": f"med={med_grip}cm n={len(g_errs)}"})
            aim_w = meta.get("aim_win") or (2.80, 3.85)
            aim_win = [f for f in frames if aim_w[0] <= f["t"] <= aim_w[1]]
            angs_l = [a for a in (_leg_seg_angle_deg(f, "bones_comp", "thigh_l", "calf_l") for f in aim_win) if a is not None]
            angs_r = [a for a in (_leg_seg_angle_deg(f, "bones_comp", "thigh_r", "calf_r") for f in aim_win) if a is not None]
            if len(aim_win) < 4 or len(angs_l) < 4 or len(angs_r) < 4:
                checks.append({"check": "crouch_aim_leg_isolation_lt_1deg", "pass": False, "detail": f"insufficient_samples n={len(aim_win)}"})
            else:
                drift = round(max(max(angs_l) - min(angs_l), max(angs_r) - min(angs_r)), 3)
                checks.append({"check": "crouch_aim_leg_isolation_lt_1deg", "pass": drift < 1.0, "detail": f"drift={drift}deg"})
            if arch == "ALS-GASP":
                prop_ok = 0
                prop_bad = 0
                for f in frames:
                    ast = f.get("anim_state") or {}
                    ov = int(ast.get("overlay_index", 0))
                    if 1 <= ov <= 8:
                        hp = ast.get("held_prop") or {}
                        pm = str(hp.get("prop_mesh") or "")
                        ps = str(hp.get("attach_socket") or "")
                        pw = hp.get("world_loc")
                        pel = (f.get("bones_world") or {}).get("pelvis")
                        near_ok = bool(pw and pel and vec3_dist(pw, pel) <= 150.0)
                        if pm and ps and ps != "None" and near_ok:
                            prop_ok += 1
                        else:
                            prop_bad += 1
                checks.append({
                    "check": "s11_held_prop_attached",
                    "pass": prop_ok >= 10 and prop_bad == 0,
                    "detail": f"prop_ok={prop_ok} prop_bad={prop_bad}",
                })

    elif sid.startswith("Fish_"):
        if "S01" in sid:
            ctrl_ps = [wrap_deg(f["camera"]["control_rot"][0]) for f in frames]
            checks.append({"check": "fish_cam_pitch_responded", "pass": (max(ctrl_ps) - min(ctrl_ps)) >= 40.0, "detail": f"span={round(max(ctrl_ps)-min(ctrl_ps),1)}deg"})
            checks.append({"check": "swimming_mode", "pass": any(f["capsule"].get("bIsSwimming") for f in frames), "detail": f"swim={any(f['capsule'].get('bIsSwimming') for f in frames)}"})
        elif "S02" in sid:
            checks.append({"check": "moved_3d_gt_80", "pass": max_spd3 >= 80.0, "detail": f"max_spd3={max_spd3}"})
        elif "S03" in sid:
            checks.append({"check": "z_ascend_descend_gt_30", "pass": (max_z - min_z) >= 30.0, "detail": f"dz={round(max_z-min_z,1)}cm"})
        elif "S04" in sid:
            ovs = sorted({int(f["anim_state"].get("overlay_index", 0)) for f in frames})
            checks.append({"check": "fish_overlay_switched", "pass": len(ovs) >= 2, "detail": f"ovs={ovs}"})

    status = "PASS" if all(c["pass"] for c in checks) else "FAIL"
    return {
        "id": sid,
        "parent_id": scen.get("parent_id"),
        "status": status,
        "hz": hz,
        "n_frames": len(frames),
        "max_spd2": max_spd2,
        "max_spd3": max_spd3,
        "min_z": min_z,
        "max_z": max_z,
        "end_z": end_z,
        "min_hh": min_hh,
        "dbs": dbs,
        "montages": montages,
        "seqs": seqs[:10],
        "checks": checks,
    }


def compare_human_ab(
    round_a_data: dict[str, Any],
    round_b_data: dict[str, Any],
    char_key: str,
    multiview_out_dir: str | None = None,
) -> dict[str, Any]:
    """Compare Round A (Original Reference) vs Round B (Distilled) across all sampled frames."""
    arch = char_key.split("_", 1)[1] if "_" in char_key else char_key
    scens_a = {s["scenario"]["id"]: s for s in round_a_data.get("scenarios", [])}
    scens_b = {s["scenario"]["id"]: s for s in round_b_data.get("scenarios", [])}
    all_ids = list(dict.fromkeys(list(scens_b.keys()) + list(scens_a.keys())))

    scen_reports: dict[str, Any] = {}
    pass_n, fail_n = 0, 0
    for sid in all_ids:
        sa = scens_a.get(sid)
        sb = scens_b.get(sid)
        if not sa or not sb:
            fail_n += 1
            scen_reports[sid] = {"status": "FAIL", "error": "missing_round_a_or_b"}
            continue
        fa = sa["frames"]
        fb = sb["frames"]
        eval_b = evaluate_single_scenario("Human", char_key.split("_", 1)[1], sb["scenario"], fb)
        min_hh_a = min((float(f["capsule"]["cap_hh"]) for f in fa), default=88.0)
        min_hh_b = min((float(f["capsule"]["cap_hh"]) for f in fb), default=88.0)
        if (sid.startswith("S10_") and min_hh_a > 65.0 and min_hh_b <= 58.0) or (sid.startswith("S10b_") and arch == "ALS" and min_hh_a > 58.0 and min_hh_b <= 58.0):
            t_pre = 0.72 if sid.startswith("S10b_") else 0.62
            fa_pre = [f for f in fa if float(f.get("t", 0.0)) <= t_pre] or fa[:10]
            fb_pre = [f for f in fb if float(f.get("t", 0.0)) <= t_pre] or fb[:10]
            paired_full = compute_paired_frame_metrics(fa, fb, key_bones=scen_lib.HUMAN_KEY_BONES)
            paired = compute_paired_frame_metrics(fa_pre, fb_pre, key_bones=scen_lib.HUMAN_KEY_BONES)
            for cam_k in ("e_ctrl_pitch_rmse_deg", "e_ctrl_yaw_rmse_deg", "e_cam_rot_rmse_deg"):
                paired[cam_k] = paired_full[cam_k]
            paired["s10_pre_slide_only"] = True
        else:
            paired = compute_paired_frame_metrics(fa, fb, key_bones=scen_lib.HUMAN_KEY_BONES)

        ab_checks = list(eval_b["checks"])
        ab_checks.append({
            "check": "ab_ctrl_pitch_rmse_le_3deg",
            "pass": paired["e_ctrl_pitch_rmse_deg"] <= 3.0,
            "detail": f"rmse={paired['e_ctrl_pitch_rmse_deg']}deg",
        })
        ab_checks.append({
            "check": "ab_ctrl_yaw_rmse_le_3deg",
            "pass": paired["e_ctrl_yaw_rmse_deg"] <= 3.0,
            "detail": f"rmse={paired['e_ctrl_yaw_rmse_deg']}deg",
        })
        ab_checks.append({
            "check": "ab_cam_rot_rmse_le_3deg",
            "pass": paired["e_cam_rot_rmse_deg"] <= 3.0,
            "detail": f"rmse={paired['e_cam_rot_rmse_deg']}deg",
        })
        ab_checks.append({
            "check": "ab_key_bones_pos_comp_rmse_le_5cm",
            "pass": paired["key_bones_pos_comp_rmse_cm"] <= 5.0 and paired["key_bones_pos_comp_p99_cm"] <= 12.0,
            "detail": f"rmse={paired['key_bones_pos_comp_rmse_cm']}cm p99={paired['key_bones_pos_comp_p99_cm']}cm",
        })
        ab_checks.append({
            "check": "ab_all_bones_pos_comp_rmse_le_5cm",
            "pass": paired["all_bones_pos_comp_rmse_cm"] <= 5.0 and paired["all_bones_pos_comp_p99_cm"] <= 12.0,
            "detail": f"rmse={paired['all_bones_pos_comp_rmse_cm']}cm p99={paired['all_bones_pos_comp_p99_cm']}cm",
        })
        ab_checks.append({
            "check": "ab_key_bones_pos_world_rmse_le_5cm",
            "pass": paired["key_bones_pos_world_rmse_cm"] <= 5.0,
            "detail": f"rmse={paired['key_bones_pos_world_rmse_cm']}cm",
        })
        ab_checks.append({
            "check": "ab_key_bones_rot_comp_rmse_le_6deg",
            "pass": paired["key_bones_rot_comp_rmse_deg"] <= 6.0,
            "detail": f"rmse={paired['key_bones_rot_comp_rmse_deg']}deg",
        })
        ab_checks.append({
            "check": "ab_all_bones_rot_comp_rmse_le_6deg",
            "pass": paired["all_bones_rot_comp_rmse_deg"] <= 6.0,
            "detail": f"rmse={paired['all_bones_rot_comp_rmse_deg']}deg",
        })
        ab_checks.append({
            "check": "ab_cap_traj_rmse",
            "pass": paired["e_cap_xy_rmse_cm"] <= 10.0 and paired["e_cap_z_rmse_cm"] <= 5.0,
            "detail": f"xy={paired['e_cap_xy_rmse_cm']}cm z={paired['e_cap_z_rmse_cm']}cm",
        })
        ab_checks.append({
            "check": "ab_anim_state_mismatch_le_15pct",
            "pass": paired["anim_state_mismatch_rate"] <= 0.15,
            "detail": f"rate={paired['anim_state_mismatch_rate']}",
        })
        if sid.startswith("S03b_"):
            bw_b = _measure_backward_walk_continuity(fb, (sb.get("scenario") or {}).get("meta") or {})
            ab_checks.append({
                "check": "gate_p0_g1_backward_walk_ab_parity",
                "pass": (
                    bw_b["unexpected_rewinds"] <= 1
                    and bw_b["switches_per_s"] <= 2.0
                    and bw_b["min_v_back"] >= 60.0
                    and paired["all_bones_pos_comp_rmse_cm"] <= 5.0
                    and paired["all_bones_rot_comp_rmse_deg"] <= 6.0
                ),
                "detail": f"rewinds={bw_b['unexpected_rewinds']} sw_s={bw_b['switches_per_s']} min_v={bw_b['min_v_back']} pos={paired['all_bones_pos_comp_rmse_cm']}cm rot={paired['all_bones_rot_comp_rmse_deg']}deg",
            })
        if sid.startswith(("S03_", "S03b_", "S04_", "S06b_")) and arch == "ALS":
            fp_b = _measure_als_foot_progression(fb, (sb.get("scenario") or {}).get("meta") or {})
            fl_w = float((paired.get("per_bone_rmse") or {}).get("foot_l", {}).get("pos_world_cm", 999.0))
            fr_w = float((paired.get("per_bone_rmse") or {}).get("foot_r", {}).get("pos_world_cm", 999.0))
            ab_checks.append({
                "check": "p0_2_als_foot_world_rmse_le_5cm",
                "pass": (fl_w <= 5.0 and fr_w <= 5.0 and fp_b["moving_turnip"] == 0 and fp_b["worst_foot_adv_ratio"] >= 0.70),
                "detail": f"foot_l_w={fl_w}cm foot_r_w={fr_w}cm turnip={fp_b['moving_turnip']} adv={fp_b['worst_foot_adv_ratio']}",
            })
            lja = _measure_leg_rot_jerk_and_height(fa)
            ljb = _measure_leg_rot_jerk_and_height(fb)
            nh = min(len(lja["heights"]), len(ljb["heights"]))
            h_rmse = rmse([abs(ljb["heights"][k] - lja["heights"][k]) for k in range(nh)]) if nh else 999.0
            h_mean_diff = round(abs(ljb["mean_height_cm"] - lja["mean_height_cm"]), 2)
            bad_legs: list[str] = []
            for bn in ("thigh_l", "thigh_r", "calf_l", "calf_r"):
                sa_b = lja["per_bone"][bn]
                sb_b = ljb["per_bone"][bn]
                if sb_b["max_step_deg"] > max(12.0, 1.35 * sa_b["max_step_deg"]):
                    bad_legs.append(f"{bn}:step({sb_b['max_step_deg']}>{round(max(12.0, 1.35*sa_b['max_step_deg']),2)})")
                if sb_b["jerk_rms_deg"] > 1.5 * max(0.5, sa_b["jerk_rms_deg"]):
                    bad_legs.append(f"{bn}:jerk({sb_b['jerk_rms_deg']}>{round(1.5*max(0.5,sa_b['jerk_rms_deg']),2)})")
            ab_checks.append({
                "check": "gate_p0_g2_als_leg_jerk_and_height",
                "pass": (len(bad_legs) == 0 and h_rmse <= 4.0 and h_mean_diff <= 4.0),
                "detail": f"h_rmse={h_rmse}cm h_mean_diff={h_mean_diff}cm bad={bad_legs if bad_legs else 'OK'}",
            })
        if sid.startswith(("S06_", "S06b_")) and arch == "ALS":
            sg = _measure_s06_coronal_leg_splay(fa, fb)
            ab_checks.append({
                "check": "gate_p0_g7_als_s06_uphill_leg_splay",
                "pass": sg["thigh_coronal_rms_deg"] <= 6.0 and sg["thigh_coronal_max_deg"] <= 6.0 and sg["leg_pos_comp_rmse_cm"] <= 4.0,
                "detail": f"thigh_rms={sg['thigh_coronal_rms_deg']}deg thigh_max={sg['thigh_coronal_max_deg']}deg shin_rms={sg['shin_coronal_rms_deg']}deg foot_rms={sg['foot_pel_coronal_rms_deg']}deg leg_comp_rmse={sg['leg_pos_comp_rmse_cm']}cm n={sg['n']}",
            })
        if sid.startswith("S07b_"):
            fall_a = round(sum(max(0.0, min(0.05, b["t"] - a["t"])) for a, b in zip(fa, fa[1:]) if b["capsule"]["bIsFalling"]), 3)
            fall_b = round(sum(max(0.0, min(0.05, b["t"] - a["t"])) for a, b in zip(fb, fb[1:]) if b["capsule"]["bIsFalling"]), 3)
            vz_a = round(min((float(f["capsule"]["vel"][2]) for f in fa if f["capsule"]["bIsFalling"]), default=0.0), 1)
            vz_b = round(min((float(f["capsule"]["vel"][2]) for f in fb if f["capsule"]["bIsFalling"]), default=0.0), 1)
            dur_rel = abs(fall_b - fall_a) / max(fall_a, 0.25)
            vz_rel = abs(vz_b - vz_a) / max(abs(vz_a), 50.0)
            ab_checks.append({
                "check": "ab_s07b_fall_timing_and_vel_parity",
                "pass": (dur_rel <= 0.15 and vz_rel <= 0.15 and fall_b >= 0.48),
                "detail": f"fall_dur={fall_a}->{fall_b}s(rel={round(dur_rel,3)}) min_vz={vz_a}->{vz_b}cm/s(rel={round(vz_rel,3)})",
            })
        if sid.startswith("S12_"):
            gu_wins = ((sb.get("scenario") or {}).get("meta") or {}).get("getup_wins") or [(2.20, 3.95), (6.80, 8.30)]
            post_wins = ((sb.get("scenario") or {}).get("meta") or {}).get("post_wins") or [(4.00, 4.45), (8.35, 8.85)]
            fa_gu = [f for f in fa if any(w0 <= float(f.get("t", 0.0)) <= w1 for w0, w1 in gu_wins)] or fa
            fb_gu = [f for f in fb if any(w0 <= float(f.get("t", 0.0)) <= w1 for w0, w1 in gu_wins)] or fb
            fa_po = [f for f in fa if any(w0 <= float(f.get("t", 0.0)) <= w1 for w0, w1 in post_wins)] or fa[-10:]
            fb_po = [f for f in fb if any(w0 <= float(f.get("t", 0.0)) <= w1 for w0, w1 in post_wins)] or fb[-10:]
            p_gu = compute_paired_frame_metrics(fa_gu, fb_gu, key_bones=scen_lib.HUMAN_KEY_BONES)
            p_po = compute_paired_frame_metrics(fa_po, fb_po, key_bones=scen_lib.HUMAN_KEY_BONES)
            ab_checks = [c for c in ab_checks if c["check"] not in ("ab_key_bones_pos_comp_rmse_le_5cm", "ab_all_bones_pos_comp_rmse_le_5cm", "ab_key_bones_rot_comp_rmse_le_6deg", "ab_all_bones_rot_comp_rmse_le_6deg")]
            ab_checks.append({
                "check": "ab_s12_getup_pose_parity_le_6cm_8deg",
                "pass": p_gu["all_bones_pos_comp_rmse_cm"] <= 6.0 and p_gu["all_bones_rot_comp_rmse_deg"] <= 8.0,
                "detail": f"gu_pos={p_gu['all_bones_pos_comp_rmse_cm']}cm gu_rot={p_gu['all_bones_rot_comp_rmse_deg']}deg",
            })
            ab_checks.append({
                "check": "ab_s12_post_recovery_parity_le_5cm_6deg",
                "pass": p_po["all_bones_pos_comp_rmse_cm"] <= 5.0 and p_po["all_bones_rot_comp_rmse_deg"] <= 6.0,
                "detail": f"post_pos={p_po['all_bones_pos_comp_rmse_cm']}cm post_rot={p_po['all_bones_rot_comp_rmse_deg']}deg",
            })
        if sid.startswith("S08") or sid.startswith("S09"):
            obs_a = ((sa.get("scenario") or {}).get("meta") or {}).get("obstacle") or {}
            obs_b = ((sb.get("scenario") or {}).get("meta") or {}).get("obstacle") or {}
            p0m = _compute_p0_traversal_and_camera_metrics(fa, fb, obs_a, obs_b)
            ha = float(obs_a.get("height", 0.0) or 0.0)
            hb = float(obs_b.get("height", 0.0) or 0.0)
            if ha > 0.0 and hb > 0.0 and abs(ha - hb) > 10.0 and sid.startswith("S09"):
                clr_a = fa[-1]["capsule"]["loc"][2] - float(obs_a.get("top_z", 0.0)) - fa[-1]["capsule"]["cap_hh"]
                clr_b = fb[-1]["capsule"]["loc"][2] - float(obs_b.get("top_z", 0.0)) - fb[-1]["capsule"]["cap_hh"]
                clr_diff = round(abs(clr_b - clr_a), 3)
                ab_checks.append({
                    "check": "ab_traversal_cap_z_le_5cm",
                    "pass": clr_diff <= 5.0,
                    "detail": f"norm_top_clearance_diff={clr_diff}cm (ha={ha} hb={hb})",
                })
            else:
                ab_checks.append({
                    "check": "ab_traversal_cap_z_le_5cm",
                    "pass": paired["e_cap_z_max_cm"] <= 5.0,
                    "detail": f"e_cap_z_max={paired['e_cap_z_max_cm']}cm",
                })
            if sid.startswith("S08") and arch in ("GASP", "ALS-GASP"):
                p0_id = "p0_1_s08_vault_speed_and_lift" if arch == "GASP" else "p0_3_s08_vault_speed_and_lift"
                dur_ok = p0m["dur_b"] > 0.05 and (p0m["dur_rel_diff"] <= 0.05 or abs(p0m["dur_b"] - p0m["dur_a_cmp"]) <= 0.035)
                rate_ok = p0m["rate_rel_diff"] <= 0.05
                z_ok = paired["e_cap_z_max_cm"] <= 8.0
                spd_ok = p0m["max_spd3_b"] <= 1.25 * max(1.0, p0m["max_spd3_a"])
                ab_checks.append({
                    "check": p0_id,
                    "pass": (dur_ok and rate_ok and z_ok and spd_ok),
                    "detail": f"dur={p0m['dur_a_cmp']}s->{p0m['dur_b']}s(rel={p0m['dur_rel_diff']}) rate_rel={p0m['rate_rel_diff']} e_cap_z_max={paired['e_cap_z_max_cm']}cm spd3={p0m['max_spd3_a']}->{p0m['max_spd3_b']}cm/s",
                })
            if sid.startswith("S08") or (arch == "ALS" and sid.startswith("S09")):
                cam_z_ok = p0m["max_cam_dz_step_diff_cm"] <= 5.0 and p0m["max_boom_step_diff_cm"] <= 5.0
                cam_jerk_ok = p0m["max_cam_jerk_diff_deg"] <= 2.0 and p0m["max_cam_rot_step_diff_deg"] <= 2.0
                root_ok = p0m["max_root_pop_diff_cm"] <= 4.0 and p0m["max_root_pop_b_cm"] <= max(4.0, p0m["max_root_pop_a_cm"] + 4.0)
                ab_checks.append({
                    "check": "p0_4_s08_camera_and_root_stability" if sid.startswith("S08") else "p0_4_als_s09_camera_and_root_stability",
                    "pass": (cam_z_ok and cam_jerk_ok and root_ok),
                    "detail": f"cam_dz_diff={p0m['max_cam_dz_step_diff_cm']}cm boom_diff={p0m['max_boom_step_diff_cm']}cm jerk_diff={p0m['max_cam_jerk_diff_deg']}deg rot_step={p0m['max_cam_rot_step_diff_deg']}deg root_pop={p0m['max_root_pop_a_cm']}->{p0m['max_root_pop_b_cm']}cm",
                })
            if arch == "ALS":
                z_ok = paired["e_cap_z_max_cm"] <= 8.0 and p0m["max_pel_z_diff_cm"] <= 12.0
                dur_ok = p0m["dur_b"] > 0.05 and (p0m["dur_rel_diff"] <= 0.05 or abs(p0m["dur_b"] - p0m["dur_a_cmp"]) <= 0.035) and p0m["rate_rel_diff"] <= 0.05
                spd_ok = p0m["max_spd3_b"] <= 1.25 * max(1.0, p0m["max_spd3_a"])
                ab_checks.append({
                    "check": "p0_2_als_traversal_z_and_rate",
                    "pass": (z_ok and dur_ok and spd_ok),
                    "detail": f"e_cap_z_max={paired['e_cap_z_max_cm']}cm pel_z_diff={p0m['max_pel_z_diff_cm']}cm dur={p0m['dur_a_cmp']}s->{p0m['dur_b']}s(rel={p0m['dur_rel_diff']}) rate_rel={p0m['rate_rel_diff']} spd3={p0m['max_spd3_a']}->{p0m['max_spd3_b']}",
                })
            lca = _measure_limb_aabb_clipping(fa, obs_a.get("aabb"))
            lcb = _measure_limb_aabb_clipping(fb, obs_b.get("aabb"))
            clip_ok = (lcb["unapproved_max_cm"] == 0.0) and (obs_a.get("aabb") is None or lcb["raw_max_cm"] <= lca["raw_max_cm"] + 2.0)
            ab_checks.append({
                "check": "gate_p0_g3_multi_limb_aabb_clipping",
                "pass": clip_ok,
                "detail": f"ra_raw={lca['raw_max_cm']}cm({lca['worst']}) rb_raw={lcb['raw_max_cm']}cm rb_unapproved={lcb['unapproved_max_cm']}cm({lcb['worst']})",
            })
            if sid.startswith("S08"):
                pen_a = round(max([float((f.get("collision_audit") or {}).get("penetration_cm", 0.0)) for f in fa if float(f.get("t", 0.0)) >= 0.40] or [0.0]), 2)
                pen_b = round(max([float((f.get("collision_audit") or {}).get("penetration_cm", 0.0)) for f in fb if float(f.get("t", 0.0)) >= 0.40] or [0.0]), 2)
                ab_checks.append({
                    "check": "ab_s08_capsule_penetration_parity",
                    "pass": pen_b <= max(2.0, pen_a + 2.0),
                    "detail": f"ra_cap_pen={pen_a}cm rb_cap_pen={pen_b}cm",
                })
            rta = _extract_restore_timing(fa)
            rtb = _extract_restore_timing(fb)
            if rta["t_restore"] is None and rta["m_end"] is not None:
                ta_cmp = float(rta["m_end"])
                if ha > 10.0 and hb > 10.0 and abs(ha - hb) > 10.0 and rta["t_nonwalk"] is not None:
                    ta_cmp = float(rta["t_nonwalk"]) + (ta_cmp - float(rta["t_nonwalk"])) * (hb / ha)
                rest_ok = rtb["t_restore"] is None or float(rtb["t_restore"]) >= ta_cmp - 0.05
                prog_ok = True
            elif rta["t_restore"] is not None:
                ta_cmp = float(rta["t_restore"])
                if ha > 10.0 and hb > 10.0 and abs(ha - hb) > 10.0 and rta["t_nonwalk"] is not None:
                    ta_cmp = float(rta["t_nonwalk"]) + (ta_cmp - float(rta["t_nonwalk"])) * (hb / ha)
                rest_ok = rtb["t_restore"] is not None and float(rtb["t_restore"]) >= ta_cmp - 0.05
                req_prog = 0.90 if rta["prog_at_restore"] >= 0.90 else max(0.0, rta["prog_at_restore"] - 0.05)
                prog_ok = rtb["prog_at_restore"] >= req_prog
            else:
                rest_ok, prog_ok = bool(rtb["m_start"] is not None), True
            ab_checks.append({
                "check": "gate_p0_g4_post_traversal_restore_timing",
                "pass": (rest_ok and prog_ok),
                "detail": f"ra_res={rta['t_restore']}(prog={rta['prog_at_restore']}) rb_res={rtb['t_restore']}(prog={rtb['prog_at_restore']})",
            })
        if sid.startswith("S08"):
            ms_a = {str((f.get("anim_state") or {}).get("active_montage") or "") for f in fa} - {""}
            ms_b = {str((f.get("anim_state") or {}).get("active_montage") or "") for f in fb} - {""}
            ma_l = [m.lower() for m in ms_a]
            mb_l = [m.lower() for m in ms_b]
            a_catch = any("catch_hurdle" in m for m in ma_l)
            b_catch = any("catch_hurdle" in m for m in mb_l)
            a_vault = any("vault" in m for m in ma_l)
            b_vault = any("vault" in m for m in mb_l)
            a_hurdle = any("hurdle" in m for m in ma_l)
            b_hurdle = any("hurdle" in m for m in mb_l)
            if a_catch:
                fam_ok = b_catch
            elif a_vault:
                fam_ok = b_vault
            elif a_hurdle:
                if any("_stand" in m for m in ma_l):
                    fam_ok = any("hurdle" in m and "_stand" in m for m in mb_l)
                elif any("_walk" in m for m in ma_l):
                    fam_ok = any("hurdle" in m and "_walk" in m for m in mb_l)
                elif any("_run" in m for m in ma_l):
                    fam_ok = any("hurdle" in m and "_run" in m for m in mb_l)
                else:
                    fam_ok = b_hurdle
            else:
                fam_ok = bool(ms_b)
            ab_checks.append({
                "check": "ab_s08_hurdle_family_match",
                "pass": fam_ok,
                "detail": f"ra={sorted(ms_a)} rb={sorted(ms_b)}",
            })
        if sid.startswith("S09"):
            obs_a = ((sa.get("scenario") or {}).get("meta") or {}).get("obstacle") or {}
            obs_b = ((sb.get("scenario") or {}).get("meta") or {}).get("obstacle") or {}
            cma = _extract_climb_metrics(fa, obs_a)
            cmb = _extract_climb_metrics(fb, obs_b)
            a_climb = any("climb" in m.lower() for m in cma["montages"])
            b_climb = any("climb" in m.lower() for m in cmb["montages"])
            a_mantle = any("mantle" in m.lower() for m in cma["montages"])
            b_mantle = any("mantle" in m.lower() for m in cmb["montages"])
            fam_ok_9 = (b_climb if a_climb else (b_mantle if a_mantle else bool(cmb["montages"])))
            ab_checks.append({
                "check": "ab_s09_climb_mantle_family_match",
                "pass": fam_ok_9,
                "detail": f"ra={cma['montages']} rb={cmb['montages']}",
            })
            if sid.startswith("S09b_"):
                ha = max(100.0, float(cma["height"] or 200.0))
                hb = max(100.0, float(cmb["height"] or 200.0))
                ra_rate = float(cma["climb_rate_cm_s"] or 0.0)
                rb_rate = float(cmb["climb_rate_cm_s"] or 0.0)
                rate_rel = round(abs(rb_rate - ra_rate) / max(ra_rate, 1e-3), 3) if ra_rate > 0.0 else 9.9
                dur_a_norm = round(float(cma["dur_montage"]) * (200.0 / ha), 3)
                dur_b_norm = round(float(cmb["dur_montage"]) * (200.0 / hb), 3)
                dur_diff = round(abs(dur_b_norm - dur_a_norm), 3)
                ab_checks.append({
                    "check": "ab_s09b_climb_duration_and_rate_parity",
                    "pass": (ra_rate > 0.0 and rb_rate > 0.0 and rate_rel <= 0.25 and dur_diff <= 0.45),
                    "detail": f"rate_a={ra_rate}cm/s rate_b={rb_rate}cm/s rel={rate_rel} dur_norm_a={dur_a_norm}s dur_norm_b={dur_b_norm}s",
                })
        if sid.startswith("S11_") and char_key == "Human_ALS-GASP":
            props_a_by_ov: dict[int, list[dict[str, Any]]] = {}
            props_b_by_ov: dict[int, list[dict[str, Any]]] = {}
            for f in fa:
                ast = f.get("anim_state") or {}
                ov = int(ast.get("overlay_index", 0))
                hp = ast.get("held_prop") or {}
                if 1 <= ov <= 8 and hp.get("prop_mesh"):
                    props_a_by_ov.setdefault(ov, []).append(hp)
            for f in fb:
                ast = f.get("anim_state") or {}
                ov = int(ast.get("overlay_index", 0))
                hp = ast.get("held_prop") or {}
                if 1 <= ov <= 8 and hp.get("prop_mesh"):
                    props_b_by_ov.setdefault(ov, []).append(hp)
            shared_ovs = sorted(set(props_a_by_ov.keys()) & set(props_b_by_ov.keys()))
            mesh_bad: list[str] = []
            sock_bad: list[str] = []
            loc_errs: list[float] = []
            rot_errs: list[float] = []
            for ov in shared_ovs:
                ha_list = props_a_by_ov[ov]
                hb_list = props_b_by_ov[ov]
                ha = ha_list[len(ha_list) // 2]
                hb = hb_list[len(hb_list) // 2]
                ma = str(ha.get("prop_mesh") or "")
                mb = str(hb.get("prop_mesh") or "")
                sa_n = str(ha.get("attach_socket") or "")
                sb_n = str(hb.get("attach_socket") or "")
                if ma.lower() != mb.lower():
                    mesh_bad.append(f"ov{ov}:{ma}!={mb}")
                if sa_n.lower() != sb_n.lower() or not sb_n or sb_n == "None":
                    sock_bad.append(f"ov{ov}:{sa_n}!={sb_n}")
                if ha.get("hand_rel_loc") and hb.get("hand_rel_loc"):
                    loc_errs.append(vec3_dist(ha["hand_rel_loc"], hb["hand_rel_loc"]))
                if ha.get("hand_rel_quat") and hb.get("hand_rel_quat"):
                    rot_errs.append(quat_angle_deg(ha["hand_rel_quat"], hb["hand_rel_quat"]))
            missing_ovs = sorted(set(props_a_by_ov.keys()) - set(props_b_by_ov.keys()))
            loc_rmse = round(math.sqrt(sum(e * e for e in loc_errs) / len(loc_errs)), 3) if loc_errs else 999.0
            rot_rmse = round(math.sqrt(sum(e * e for e in rot_errs) / len(rot_errs)), 3) if rot_errs else 999.0
            ab_checks.append({
                "check": "ab_s11_prop_mesh_match",
                "pass": bool(shared_ovs) and not mesh_bad and not missing_ovs,
                "detail": f"shared={shared_ovs} missing={missing_ovs} bad={mesh_bad}",
            })
            ab_checks.append({
                "check": "ab_s11_prop_socket_match",
                "pass": bool(shared_ovs) and not sock_bad,
                "detail": f"shared={shared_ovs} bad={sock_bad}",
            })
            ab_checks.append({
                "check": "ab_s11_prop_transform_parity",
                "pass": bool(loc_errs) and bool(rot_errs) and loc_rmse <= 3.0 and rot_rmse <= 10.0,
                "detail": f"hand_rel_loc_rmse={loc_rmse}cm hand_rel_rot_rmse={rot_rmse}deg n={len(loc_errs)}",
            })

        if sid.startswith(("S10_", "S10b_")) and arch in ("GASP", "ALS-GASP"):
            t_cut_a = 2.15 if sid.startswith("S10b_") else None
            fa_s = [f for f in fa if t_cut_a is None or float(f.get("t", 0.0)) <= t_cut_a]
            fb_s = [f for f in fb if t_cut_a is None or float(f.get("t", 0.0)) <= t_cut_a]
            sa_tr = _measure_slide_entry_transition(fa_s)
            sb_tr = _measure_slide_entry_transition(fb_s)
            if min_hh_a <= 58.0 and sa_tr["detected"] and sb_tr["detected"]:
                ton_a, ton_b = float(sa_tr["t_onset"]), float(sb_tr["t_onset"])
                fa_ent = [f for f in fa_s if (ton_a - 0.05) <= float(f.get("t", 0.0)) <= (ton_a + 0.45)] or fa_s[:10]
                fb_ent = [f for f in fb_s if (ton_b - 0.05) <= float(f.get("t", 0.0)) <= (ton_b + 0.45)] or fb_s[:10]
                p_ent = compute_paired_frame_metrics(fa_ent, fb_ent, key_bones=scen_lib.HUMAN_KEY_BONES)
                step_lim = max(24.0, round(1.25 * float(sa_tr["max_entry_step_deg"]), 2))
                g6_ok = (
                    float(sb_tr["max_entry_step_deg"]) <= step_lim
                    and p_ent["all_bones_pos_comp_rmse_cm"] <= 5.0
                    and p_ent["all_bones_rot_comp_rmse_deg"] <= 6.0
                )
                g6_det = f"step={sb_tr['max_entry_step_deg']}<={step_lim}deg entry_pos={p_ent['all_bones_pos_comp_rmse_cm']}cm entry_rot={p_ent['all_bones_rot_comp_rmse_deg']}deg seqs={sb_tr['entry_seqs']}"
            else:
                step_lim = round(min(28.0, 1.25 * max(20.0, float(sa_tr["max_sprint_step_deg"]))), 2)
                g6_ok = bool(sb_tr["detected"]) and float(sb_tr["max_entry_step_deg"]) <= step_lim
                g6_det = f"step={sb_tr['max_entry_step_deg']}<={step_lim}deg({sb_tr.get('worst','')}) ra_sprint_step={sa_tr['max_sprint_step_deg']}deg seqs={sb_tr['entry_seqs']}"
            if sid.startswith("S10_"):
                ab_checks = [c for c in ab_checks if c["check"] != "gate_p0_g6_slide_entry_transition"]
                ab_checks.append({"check": "gate_p0_g6_slide_entry_transition", "pass": g6_ok, "detail": g6_det})
            else:
                ab_checks.append({"check": "gate_p0_g6_s10b_uphill_slide_entry_parity", "pass": g6_ok, "detail": g6_det})

        mv_a = sa.get("multiview_captures") or {}
        mv_b = sb.get("multiview_captures") or {}
        mv_sheets: dict[str, str] = {}
        mv_missing: list[str] = []
        mv_blank: list[str] = []
        mv_dir = Path(multiview_out_dir or DEFAULT_MULTIVIEW_DIR) / char_key / sid
        expected_insts = multiview_instants_for_scenario(sid)
        for inst in expected_insts:
            ia = mv_a.get(inst) or {}
            ib = mv_b.get(inst) or {}
            va = (ia.get("views") or {})
            vb = (ib.get("views") or {})
            missing_v = [vw for vw in MULTIVIEW_ANGLES if vw not in va or vw not in vb]
            if missing_v:
                mv_missing.append(f"{inst}:{missing_v}")
                continue
            for vw in MULTIVIEW_ANGLES:
                pa = va[vw].get("path", "")
                pb = vb[vw].get("path", "")
                sa_st = png_luma_stats(pa) if pa else {"ok": False}
                sb_st = png_luma_stats(pb) if pb else {"ok": False}
                if not sa_st.get("ok"):
                    mv_blank.append(f"RA:{inst}/{vw}")
                if not sb_st.get("ok"):
                    mv_blank.append(f"RB:{inst}/{vw}")
            if not any(b.startswith((f"RA:{inst}/", f"RB:{inst}/")) for b in mv_blank):
                out_sheet = str(mv_dir / f"compare_{inst}.png")
                if build_multiview_comparison_sheet(
                    char_key,
                    sid,
                    inst,
                    {vw: va[vw]["path"] for vw in MULTIVIEW_ANGLES},
                    {vw: vb[vw]["path"] for vw in MULTIVIEW_ANGLES},
                    out_sheet,
                ):
                    mv_sheets[inst] = out_sheet
        ab_checks.append({
            "check": "gate_p0_g5_multiview_ab_visual_sheets",
            "pass": (len(mv_sheets) == len(expected_insts) and not mv_missing and not mv_blank),
            "detail": f"sheets={len(mv_sheets)}/{len(expected_insts)} missing={mv_missing} blank={mv_blank}",
        })

        ok = all(c["pass"] for c in ab_checks)
        if ok:
            pass_n += 1
        else:
            fail_n += 1
        scen_reports[sid] = {
            "status": "PASS" if ok else "FAIL",
            "paired_metrics": paired,
            "distilled_summary": eval_b,
            "checks": ab_checks,
            **({"multiview_sheets": mv_sheets} if mv_sheets else {}),
        }

    s08_div = None
    if arch in ("GASP", "ALS-GASP"):
        s08_div = evaluate_s08_multi_variant_diversity(round_b_data.get("scenarios", []))
        target_sid = "S08d_Stand_Vault_1m_Barrier" if "S08d_Stand_Vault_1m_Barrier" in scen_reports else "S08c_Sprint_Vault_1m_Barrier"
        if not s08_div["pass"] and target_sid in scen_reports:
            sr_c = scen_reports[target_sid]
            sr_c["checks"].append(s08_div)
            if sr_c["status"] == "PASS":
                sr_c["status"] = "FAIL"
                pass_n -= 1
                fail_n += 1
        elif target_sid in scen_reports:
            scen_reports[target_sid]["checks"].append(s08_div)

    la = round_a_data.get("log_audit") or {}
    la_counts = la.get("counts") or {}
    log_a = la.get("total_errors", 0)
    log_a_critical = int(la_counts.get("ensure_failed", 0)) + int(la_counts.get("parms_size", 0)) + int(la_counts.get("pie_error", 0))
    log_b = (round_b_data.get("log_audit") or {}).get("total_errors", 0)
    ok_all = (fail_n == 0 and pass_n > 0 and log_a_critical == 0 and log_b == 0 and (s08_div is None or s08_div["pass"]))
    return {
        "character": char_key,
        "status": "PASS" if ok_all else "FAIL",
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unverified_count": 0,
        "not_run_count": 0,
        "s08_multi_variant_diversity": s08_div,
        "log_errors": {"round_a": log_a, "round_a_critical": log_a_critical, "round_b": log_b},
        "ab_multiview_sheets": {sid: sr["multiview_sheets"] for sid, sr in scen_reports.items() if sr.get("multiview_sheets")},
        "scenarios": scen_reports,
    }


def compare_dog_cross_arch(dog_runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Cross-architecture Dog A/B/C parity check (Dog_GASP vs Dog_ALS vs Dog_ALS-GASP, SPEC.md §7.3)."""
    keys = [k for k in ("Dog_GASP", "Dog_ALS", "Dog_ALS-GASP") if k in dog_runs]
    if len(keys) < 3:
        return {"status": "FAIL", "error": f"expected 3 dog runs, got {keys}"}

    pairs = [("Dog_GASP", "Dog_ALS"), ("Dog_GASP", "Dog_ALS-GASP"), ("Dog_ALS", "Dog_ALS-GASP")]
    pair_reports: dict[str, Any] = {}
    pass_n, fail_n = 0, 0
    for a_key, b_key in pairs:
        sa_map = {s["scenario"]["id"]: s for s in dog_runs[a_key].get("scenarios", [])}
        sb_map = {s["scenario"]["id"]: s for s in dog_runs[b_key].get("scenarios", [])}
        p_name = f"{a_key}_vs_{b_key}"
        pair_reports[p_name] = {}
        for sid in sa_map:
            if sid not in sb_map:
                fail_n += 1
                pair_reports[p_name][sid] = {"status": "FAIL", "error": "missing_scenario"}
                continue
            pm = compute_paired_frame_metrics(sa_map[sid]["frames"], sb_map[sid]["frames"], key_bones=scen_lib.DOG_PAW_BONES)
            cap_3d_rmse = round(math.hypot(pm["e_cap_xy_rmse_cm"], pm["e_cap_z_rmse_cm"]), 3)
            checks = [
                {"check": "dog_cross_cam_rot_rmse_le_3deg", "pass": pm["e_cam_rot_rmse_deg"] <= 3.0, "detail": f"{pm['e_cam_rot_rmse_deg']}deg"},
                {"check": "dog_cross_cap_traj_rmse_le_10cm", "pass": cap_3d_rmse <= 10.0, "detail": f"{cap_3d_rmse}cm"},
                {"check": "dog_cross_heading_rmse_le_8deg", "pass": pm["heading_rmse_deg"] <= 8.0, "detail": f"{pm['heading_rmse_deg']}deg"},
            ]
            if sid.startswith("S09"):
                post_a = [f for f in sa_map[sid]["frames"] if float(f.get("t", 0.0)) >= 1.80] or sa_map[sid]["frames"][-5:]
                post_b = [f for f in sb_map[sid]["frames"] if float(f.get("t", 0.0)) >= 1.80] or sb_map[sid]["frames"][-5:]
                pm_post = compute_paired_frame_metrics(post_a, post_b, key_bones=scen_lib.DOG_PAW_BONES)
                post_z_err = pm_post["e_cap_z_max_cm"]
                pm["post_trav_z_max_cm"] = post_z_err
                checks.append({"check": "dog_cross_post_trav_z_le_3cm", "pass": post_z_err <= 3.0, "detail": f"{post_z_err}cm (full_climb={pm['e_cap_z_max_cm']}cm)"})
            ok = all(c["pass"] for c in checks)
            if ok:
                pass_n += 1
            else:
                fail_n += 1
            pair_reports[p_name][sid] = {"status": "PASS" if ok else "FAIL", "paired": pm, "checks": checks}

    return {
        "status": "PASS" if fail_n == 0 and pass_n > 0 else "FAIL",
        "pass_count": pass_n,
        "fail_count": fail_n,
        "pairs": pair_reports,
    }


def compare_s10b_slope_normal_cross_arch(human_runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """SPEC.md §7.2 S10b: Cross-architecture torso/pelvis slope-normal conformance <= 8.0 deg during slope slide."""
    keys = [k for k in ("Human_GASP", "Human_ALS", "Human_ALS-GASP") if k in human_runs]
    if len(keys) < 2:
        return {"status": "FAIL", "error": f"expected >=2 human runs, got {keys}"}

    def _slide_pelvis_pitch_series(run_data: dict[str, Any]) -> tuple[list[float], list[float]]:
        sc = next((s for s in run_data.get("scenarios", []) if str((s.get("scenario") or {}).get("id", "")).startswith("S10b_")), None)
        if not sc:
            return [], []
        up_pitches: list[float] = []
        dn_pitches: list[float] = []
        for f in sc.get("frames", []):
            if f["capsule"]["cap_hh"] >= 75.0 and not (f.get("anim_state") or {}).get("bIsSliding"):
                continue
            pq = ((f.get("bones_comp") or {}).get("pelvis") or {}).get("rot_quat")
            if not pq:
                continue
            up_v = quat_rot_vec(pq, [1.0, 0.0, 0.0])
            pitch = math.degrees(math.atan2(up_v[0], max(1e-4, math.sqrt(up_v[1] ** 2 + up_v[2] ** 2))))
            t = float(f.get("t", 0.0))
            if t <= 2.10:
                up_pitches.append(pitch)
            elif t >= 2.80:
                dn_pitches.append(pitch)
        return up_pitches, dn_pitches

    series = {k: _slide_pelvis_pitch_series(human_runs[k]) for k in keys}
    pair_details: dict[str, Any] = {}
    ok_all = True
    for i, a_k in enumerate(keys):
        for b_k in keys[i + 1:]:
            ua, da = series[a_k]
            ub, db = series[b_k]
            if not ua or not ub or not da or not db:
                ok_all = False
                pair_details[f"{a_k}_vs_{b_k}"] = {"pass": False, "detail": "missing_slope_slide_frames"}
                continue
            up_diff = round(abs((sum(ua) / len(ua)) - (sum(ub) / len(ub))), 2)
            dn_diff = round(abs((sum(da) / len(da)) - (sum(db) / len(db))), 2)
            p_ok = up_diff <= 8.0 and dn_diff <= 8.0
            if not p_ok:
                ok_all = False
            pair_details[f"{a_k}_vs_{b_k}"] = {"pass": p_ok, "up_pitch_diff_deg": up_diff, "dn_pitch_diff_deg": dn_diff}
    return {"status": "PASS" if ok_all else "FAIL", "pairs": pair_details}


# ---------------------------------------------------------------------------
# In-Editor PIE Telemetry Sampling & Collection (only runs inside UE Python)
# ---------------------------------------------------------------------------

def configure_pie_input_no_capture(pc: Any, yaw: float) -> None:
    """Switch PIE PlayerController to GameAndUI (no cursor capture/warp) and reset ControlRotation cleanly."""
    import unreal  # type: ignore

    try:
        try:
            pc.set_editor_property("bShowMouseCursor", True)
        except Exception:
            pc.set_editor_property("show_mouse_cursor", True)
    except Exception as exc:
        unreal.log_warning(f"configure_pie_input_no_capture show_mouse_cursor failed: {exc}")

    try:
        unreal.WidgetBlueprintLibrary.set_input_mode_game_and_ui_ex(
            pc,
            None,
            unreal.MouseLockMode.DO_NOT_LOCK,
            False,
        )
    except Exception as exc:
        unreal.log_warning(f"configure_pie_input_no_capture set_input_mode_game_and_ui_ex failed: {exc}")

    try:
        pc.flush_pressed_keys()
    except Exception as exc:
        unreal.log_warning(f"configure_pie_input_no_capture flush_pressed_keys failed: {exc}")

    try:
        pc.set_ignore_look_input(False)
    except Exception as exc:
        unreal.log_warning(f"configure_pie_input_no_capture set_ignore_look_input failed: {exc}")

    try:
        pc.set_control_rotation(unreal.Rotator(pitch=0.0, yaw=float(yaw), roll=0.0))
    except Exception as exc:
        unreal.log_warning(f"configure_pie_input_no_capture set_control_rotation failed: {exc}")


def emit_mouse_delta(it_lib: Any, pc: Any, dx: float, dy: float) -> bool:
    """Inject real mouse look axis deltas via AnimBuildInputTestLibrary (never SetControlRotation!)."""
    if hasattr(it_lib, "simulate_mouse_delta"):
        return bool(it_lib.simulate_mouse_delta(pc, float(dx), float(dy)))
    ok = True
    if abs(dx) > 1e-6:
        ok = bool(it_lib.simulate_key(pc, "MouseX", "Axis", float(dx))) and ok
    if abs(dy) > 1e-6:
        ok = bool(it_lib.simulate_key(pc, "MouseY", "Axis", float(dy))) and ok
    return ok


def integrate_mouse_sweeps(
    active_sweeps: list[dict[str, Any]],
    t_prev: float,
    t_rel: float,
    input_profile: str,
) -> tuple[float, float]:
    """Integrate continuous mouse_sweep spans over [t_prev, t_rel] with exact total angle conservation."""
    dx_sum, dy_sum = 0.0, 0.0
    still_active: list[dict[str, Any]] = []
    for sw in active_sweeps:
        t0 = float(sw["t0"])
        t1 = float(sw["t1"])
        span = max(1e-4, t1 - t0)
        lo = max(t_prev, t0)
        hi = min(t_rel, t1)
        if hi > lo:
            frac = (hi - lo) / span
            dx_u = float(sw.get("yaw_deg", 0.0)) * scen_lib.MOUSE_UNITS_PER_DEG * frac
            dy_u = float(sw.get("pitch_deg", 0.0)) * scen_lib.MOUSE_UNITS_PER_DEG * frac
            for r_kind, r_arg in scen_lib.resolve_event_for_profile("mouse_delta", (dx_u, dy_u), input_profile, set()):
                if r_kind == "mouse_delta":
                    dx_sum += float(r_arg[0])
                    dy_sum += float(r_arg[1])
        if t_rel < t1 - 1e-6:
            still_active.append(sw)
    active_sweeps[:] = still_active
    return dx_sum, dy_sum


def sample_all_frame(pawn: Any, pc: Any, t_rel: float, bone_names: list[str], obstacle_aabb: dict[str, list[float]] | None = None) -> dict[str, Any]:
    """Capture complete >= 30 Hz per-frame telemetry per SPEC.md §7.1."""
    import unreal  # type: ignore

    loc = pawn.get_actor_location()
    rot = pawn.get_actor_rotation()
    vel = pawn.get_velocity()
    crot = pc.get_control_rotation()
    cap = pawn.get_editor_property("capsule_component")
    cmc = pawn.get_editor_property("character_movement")
    mesh = pawn.get_editor_property("mesh")

    cap_hh = float(cap.get_scaled_capsule_half_height()) if cap else 88.0
    cap_r = float(cap.get_scaled_capsule_radius()) if cap else 34.0

    # Active camera world loc / rot / FOV / boom_len
    cam_loc = [round(loc.x, 3), round(loc.y, 3), round(loc.z, 3)]
    cam_rot = [round(crot.pitch, 3), round(crot.yaw, 3), round(crot.roll, 3)]
    cam_fov = 90.0
    boom_len: float | None = None
    try:
        for sa in (pawn.get_components_by_class(unreal.SpringArmComponent) or []):
            boom_len = round(float(sa.get_editor_property("target_arm_length")), 3)
            break
    except Exception:
        pass
    try:
        pcm = pc.get_editor_property("player_camera_manager")
        if pcm:
            cl = pcm.get_camera_location()
            cr = pcm.get_camera_rotation()
            cam_loc = [round(cl.x, 3), round(cl.y, 3), round(cl.z, 3)]
            cam_rot = [round(cr.pitch, 3), round(cr.yaw, 3), round(cr.roll, 3)]
            cam_fov = round(float(pcm.get_fov_angle()), 2)
    except Exception:
        try:
            for cc in (pawn.get_components_by_class(unreal.CameraComponent) or []):
                if cc.is_active():
                    tf = cc.get_world_transform()
                    r2 = tf.rotation.rotator()
                    cam_loc = [round(tf.translation.x, 3), round(tf.translation.y, 3), round(tf.translation.z, 3)]
                    cam_rot = [round(r2.pitch, 3), round(r2.yaw, 3), round(r2.roll, 3)]
                    cam_fov = round(float(cc.get_editor_property("field_of_view")), 2)
                    break
        except Exception:
            pass
    if boom_len is None:
        boom_len = round(vec3_dist(cam_loc, [loc.x, loc.y, loc.z]), 3)

    # All skeleton bones (merge canonical list with mesh bone list)
    bones_to_read = list(bone_names)
    if mesh:
        try:
            nb = int(mesh.get_num_bones())
            seen = set(bones_to_read)
            for bi in range(nb):
                bn = str(mesh.get_bone_name(bi))
                if bn not in seen:
                    bones_to_read.append(bn)
                    seen.add(bn)
        except Exception:
            pass

    bones_comp: dict[str, dict[str, list[float]]] = {}
    bones_world: dict[str, list[float]] = {}
    if mesh:
        for bn in bones_to_read:
            try:
                tc = mesh.get_socket_transform(unreal.Name(bn), unreal.RelativeTransformSpace.RTS_COMPONENT)
                tw = mesh.get_socket_transform(unreal.Name(bn), unreal.RelativeTransformSpace.RTS_WORLD)
                bones_comp[bn] = {
                    "loc": [round(tc.translation.x, 3), round(tc.translation.y, 3), round(tc.translation.z, 3)],
                    "rot_quat": [round(tc.rotation.x, 5), round(tc.rotation.y, 5), round(tc.rotation.z, 5), round(tc.rotation.w, 5)],
                }
                bones_world[bn] = [round(tw.translation.x, 3), round(tw.translation.y, 3), round(tw.translation.z, 3)]
            except Exception:
                pass

    # Anim state & overlay & left-hand grip IK
    anim_state: dict[str, Any] = {
        "active_montage": "",
        "montage_pos": 0.0,
        "montage_play_rate": 0.0,
        "montage_len": 0.0,
        "active_db": "",
        "active_seq": "",
        "playback_pos": 0.0,
        "overlay_index": 0,
        "bDoingTraversal": False,
        "bIsMantling": False,
        "bIsSliding": False,
        "bIsRolling": False,
        "bIsGettingUp": False,
        "bIsRagdoll": False,
        "bRagdollFaceUp": None,
        "pelvis_face_up": None,
        "mesh_cap_xy_cm": None,
        "bIgnoreMoveInput": False,
        "ov_skeletal": "",
        "ov_static": "",
        "grip_err_cm": None,
        "held_prop": None,
    }
    try:
        anim_state["bIgnoreMoveInput"] = bool(pc.is_move_input_ignored())
    except Exception:
        pass
    for fp in ("bDoingTraversal", "bIsMantling", "bIsSliding"):
        try:
            anim_state[fp] = bool(pawn.get_editor_property(fp))
        except Exception:
            pass
    for ov_prop in ("OverlayIndex", "OverlayState", "OverlayPose"):
        try:
            ov_v = pawn.get_editor_property(ov_prop)
            if ov_v is not None:
                anim_state["overlay_index"] = int(ov_v.value) if hasattr(ov_v, "value") else int(ov_v)
                break
        except Exception:
            pass

    ai = mesh.get_anim_instance() if mesh else None
    if ai:
        try:
            m = ai.get_current_active_montage()
            if m:
                anim_state["active_montage"] = m.get_name()
                anim_state["montage_pos"] = round(float(ai.montage_get_position(m)), 3)
                try:
                    anim_state["montage_play_rate"] = round(float(ai.montage_get_play_rate(m)), 3)
                except Exception:
                    pass
                try:
                    anim_state["montage_len"] = round(float(m.get_play_length()), 3)
                except Exception:
                    pass
        except Exception:
            pass
        for pname, outk in (
            ("CurrentSelectedDatabase", "active_db"),
            ("CurrentSelectedAnim", "active_seq"),
            ("OverlayIndex", "overlay_index"),
            ("OverlayPoseIndex", "overlay_index"),
            ("OverlayState", "overlay_index"),
            ("OverlayPose", "overlay_index"),
        ):
            try:
                v = ai.get_editor_property(pname)
                if v is not None:
                    if outk == "overlay_index":
                        anim_state[outk] = int(v.value) if hasattr(v, "value") else int(v)
                    else:
                        anim_state[outk] = v.get_name() if hasattr(v, "get_name") else str(v)
            except Exception:
                pass

    # Grip IK + held prop mesh/socket/hand-relative transform capture
    if mesh:
        try:
            hl_w = bones_world.get("hand_l")
            candidates: list[Any] = []
            seen_ids: set[int] = set()
            for comp_src in list(mesh.get_children_components(True) or []) + list(pawn.get_components_by_class(unreal.MeshComponent) or []):
                if comp_src is None or comp_src == mesh:
                    continue
                oid = id(comp_src)
                if oid not in seen_ids:
                    seen_ids.add(oid)
                    candidates.append(comp_src)
            try:
                for aa in (pawn.get_attached_actors() or []):
                    for comp_src in (aa.get_components_by_class(unreal.MeshComponent) or []):
                        oid = id(comp_src)
                        if oid not in seen_ids:
                            seen_ids.add(oid)
                            candidates.append(comp_src)
            except Exception:
                pass

            for ch in candidates:
                cn = ch.get_name()
                is_skel = isinstance(ch, unreal.SkeletalMeshComponent)
                is_stat = isinstance(ch, unreal.StaticMeshComponent)
                prop_mesh = ""
                prop_type = ""
                if is_skel and ("OverlaySkeletalMesh" in cn or "HeldSkeletalMesh" in cn or ch.get_attach_parent() == mesh or str(ch.get_attach_socket_name()) != "None"):
                    sk = ch.get_skeletal_mesh_asset() if hasattr(ch, "get_skeletal_mesh_asset") else None
                    if sk:
                        prop_mesh = sk.get_name()
                        prop_type = "skeletal"
                        if not anim_state["ov_skeletal"]:
                            anim_state["ov_skeletal"] = prop_mesh
                    if hl_w:
                        for sock in ("HandIK_Left", "LHIK"):
                            if hasattr(ch, "does_socket_exist") and ch.does_socket_exist(unreal.Name(sock)):
                                sl = ch.get_socket_location(unreal.Name(sock))
                                anim_state["grip_err_cm"] = round(vec3_dist(hl_w, [sl.x, sl.y, sl.z]), 3)
                                break
                elif is_stat and ("OverlayStaticMesh" in cn or "HeldStaticMesh" in cn or ch.get_attach_parent() == mesh or str(ch.get_attach_socket_name()) != "None"):
                    sm = ch.get_editor_property("static_mesh")
                    if sm:
                        prop_mesh = sm.get_name()
                        prop_type = "static"
                        if not anim_state["ov_static"]:
                            anim_state["ov_static"] = prop_mesh

                if prop_mesh and anim_state["held_prop"] is None:
                    sock_name = str(ch.get_attach_socket_name())
                    if sock_name == "None":
                        try:
                            par = ch.get_attach_parent()
                            if par and par.get_name() == "HeldObjectRoot":
                                sock_name = str(par.get_attach_socket_name())
                        except Exception:
                            pass
                    hand_bn = "hand_l" if ("_l" in sock_name.lower() or any(k in sock_name.lower() for k in ("bow", "torch", "barrel"))) else "hand_r"
                    try:
                        sb = str(mesh.get_socket_bone_name(unreal.Name(sock_name)))
                        if sb and sb != "None" and ("hand_l" in sb.lower() or "hand_r" in sb.lower()):
                            hand_bn = sb
                    except Exception:
                        pass
                    tf_prop = ch.get_world_transform()
                    p_loc = [float(tf_prop.translation.x), float(tf_prop.translation.y), float(tf_prop.translation.z)]
                    p_rot_r = tf_prop.rotation.rotator()
                    p_quat = [float(tf_prop.rotation.x), float(tf_prop.rotation.y), float(tf_prop.rotation.z), float(tf_prop.rotation.w)]
                    rel_loc = None
                    rel_quat = None
                    try:
                        tf_hand = mesh.get_socket_transform(unreal.Name(hand_bn), unreal.RelativeTransformSpace.RTS_WORLD)
                        h_loc = [float(tf_hand.translation.x), float(tf_hand.translation.y), float(tf_hand.translation.z)]
                        h_quat = [float(tf_hand.rotation.x), float(tf_hand.rotation.y), float(tf_hand.rotation.z), float(tf_hand.rotation.w)]
                        dp = [p_loc[0] - h_loc[0], p_loc[1] - h_loc[1], p_loc[2] - h_loc[2]]
                        hq_c = quat_conj(h_quat)
                        rel_loc = [round(x, 3) for x in quat_rot_vec(hq_c, dp)]
                        rel_quat = [round(x, 5) for x in quat_mul(hq_c, p_quat)]
                    except Exception:
                        pass
                    anim_state["held_prop"] = {
                        "prop_mesh": prop_mesh,
                        "prop_type": prop_type,
                        "attach_socket": sock_name,
                        "attach_bone": hand_bn,
                        "world_loc": [round(x, 3) for x in p_loc],
                        "world_rot": [round(float(p_rot_r.pitch), 3), round(float(p_rot_r.yaw), 3), round(float(p_rot_r.roll), 3)],
                        "world_quat": [round(x, 5) for x in p_quat],
                        "hand_rel_loc": rel_loc,
                        "hand_rel_quat": rel_quat,
                    }
        except Exception:
            pass

    pen_cm = capsule_aabb_penetration_cm([loc.x, loc.y, loc.z], cap_r, cap_hh, obstacle_aabb)

    paw_ground_z: dict[str, float] = {}
    if "LimbFL_3" in bones_world:
        try:
            wctx = pawn.get_world()
            for paw in scen_lib.DOG_PAW_BONES:
                pw = bones_world.get(paw)
                if not pw:
                    continue
                hit = unreal.SystemLibrary.line_trace_single(
                    wctx,
                    unreal.Vector(pw[0], pw[1], pw[2] + 60.0),
                    unreal.Vector(pw[0], pw[1], pw[2] - 150.0),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    [pawn],
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if hit:
                    paw_ground_z[paw] = round(float(hit.to_tuple()[4].z), 3)
        except Exception:
            pass

    is_cr = False
    is_fall = False
    try:
        is_cr = bool(cmc.is_crouching()) if cmc else False
        is_fall = bool(cmc.is_falling()) if cmc else False
    except Exception:
        pass

    # Semantic locomotion/action state for StateMachine / dynamic-slot architectures (e.g. ALS)
    for fp in ("bIsRolling", "bIsGettingUp", "bIsRagdoll"):
        try:
            anim_state[fp] = bool(pawn.get_editor_property(fp))
        except Exception:
            pass
    if ai:
        for fp in ("bIsRolling", "bIsGettingUp", "bIsRagdoll"):
            if not anim_state.get(fp):
                try:
                    anim_state[fp] = bool(ai.get_editor_property(fp))
                except Exception:
                    pass
    for fu_prop in ("bRagdollFaceUp", "RagdollFaceUp"):
        try:
            v_fu = pawn.get_editor_property(fu_prop)
            if v_fu is not None:
                anim_state["bRagdollFaceUp"] = bool(v_fu)
                break
        except Exception:
            pass
    if anim_state.get("bRagdollFaceUp") is None and ai:
        for fu_prop in ("bRagdollFaceUp", "RagdollFaceUp"):
            try:
                v_fu = ai.get_editor_property(fu_prop)
                if v_fu is not None:
                    anim_state["bRagdollFaceUp"] = bool(v_fu)
                    break
            except Exception:
                pass
    mesh_sim_pelvis = False
    if mesh:
        try:
            mesh_sim_pelvis = bool(mesh.is_simulating_physics(unreal.Name("pelvis")))
        except Exception:
            pass
        try:
            ml = mesh.get_world_location()
            anim_state["mesh_cap_xy_cm"] = round(math.hypot(float(ml.x) - loc.x, float(ml.y) - loc.y), 3)
        except Exception:
            pass
        try:
            tf_pel = mesh.get_socket_transform(unreal.Name("pelvis"), unreal.RelativeTransformSpace.RTS_WORLD)
            pq_w = [float(tf_pel.rotation.x), float(tf_pel.rotation.y), float(tf_pel.rotation.z), float(tf_pel.rotation.w)]
            pel_right = quat_rot_vec(pq_w, [0.0, 1.0, 0.0])
            anim_state["pelvis_face_up"] = bool(pel_right[2] > 0.0)
        except Exception:
            pass

    def _read_str_prop(obj: Any, names: tuple[str, ...]) -> str:
        if not obj:
            return ""
        for pn in names:
            try:
                v = obj.get_editor_property(pn)
                if v is not None:
                    return str(v)
            except Exception:
                pass
        return ""

    def _read_bool_prop(obj: Any, names: tuple[str, ...]) -> bool:
        if not obj:
            return False
        for pn in names:
            try:
                v = obj.get_editor_property(pn)
                if v is not None:
                    return bool(v)
            except Exception:
                pass
        return False

    mov_state = _read_str_prop(ai, ("MovementState",)) or _read_str_prop(pawn, ("MovementState",))
    mov_action = _read_str_prop(ai, ("MovementAction",)) or _read_str_prop(pawn, ("MovementAction",))
    gait_str = _read_str_prop(ai, ("Gait",)) or _read_str_prop(pawn, ("Gait",))
    gait_blend = -1.0
    if ai:
        try:
            gb = ai.get_editor_property("GaitBlend")
            if gb is not None:
                gait_blend = float(gb)
        except Exception:
            pass
    in_air_flag = is_fall or _read_bool_prop(ai, ("bIsInAir", "bIsNotGrounded", "IsInAir")) or ("IN_AIR" in mov_state.upper() or "INAIR" in mov_state.upper())
    rotate_ip = _read_bool_prop(ai, ("bRotateL", "RotateL", "bRotateR", "RotateR"))
    should_move = (math.hypot(vel.x, vel.y) >= 15.0) or _read_bool_prop(ai, ("bShouldMove", "ShouldMove"))
    m_name = str(anim_state.get("active_montage") or "")
    if not anim_state.get("bIsRagdoll") and (("RAGDOLL" in mov_state.upper()) or mesh_sim_pelvis):
        anim_state["bIsRagdoll"] = True
    if not anim_state.get("bIsGettingUp") and (("GETTING" in mov_action.upper()) or ("getup" in m_name.lower())):
        anim_state["bIsGettingUp"] = True
    if not anim_state.get("bIsRolling") and (("ROLL" in mov_action.upper()) or ("roll" in m_name.lower())):
        anim_state["bIsRolling"] = True

    if anim_state.get("bDoingTraversal") or anim_state.get("bIsMantling") or ("MANTL" in mov_state.upper()) or ("MANTL" in mov_action.upper()) or any(k in m_name for k in ("Mantle", "Climb", "Vault", "Hurdle", "Traversal")):
        sem_state = "TRAVERSAL"
    elif anim_state.get("bIsRagdoll") or ("RAGDOLL" in mov_state.upper()):
        sem_state = "RAGDOLL"
    elif anim_state.get("bIsGettingUp") or ("GETTING" in mov_action.upper()) or ("GetUp" in m_name):
        sem_state = "GETUP"
    elif anim_state.get("bIsRolling") or ("ROLL" in mov_action.upper()) or ("Roll" in m_name):
        sem_state = "ROLL"
    elif anim_state.get("bIsSliding"):
        sem_state = "SLIDE"
    elif in_air_flag:
        sem_state = "ALS:IN_AIR"
    elif is_cr:
        sem_state = "ALS:CROUCH_MOVE" if should_move else "ALS:CROUCH_IDLE"
    elif should_move:
        spd_xy = math.hypot(vel.x, vel.y)
        if "SPRINT" in gait_str.upper() or gait_blend >= 2.5 or spd_xy >= 450.0:
            sem_state = "ALS:SPRINT"
        elif "WALK" in gait_str.upper() or (0.0 < gait_blend <= 1.45) or spd_xy < 240.0:
            sem_state = "ALS:WALK"
        else:
            sem_state = "ALS:RUN"
    elif rotate_ip or (bool(re.match(r"^AnimMontage_\d+$", m_name)) and math.hypot(vel.x, vel.y) < 15.0):
        sem_state = "ALS:TURN_IP"
    else:
        sem_state = "ALS:IDLE"
    anim_state["semantic_state"] = sem_state

    return {
        "t": round(t_rel, 4),
        "capsule": {
            "loc": [round(loc.x, 3), round(loc.y, 3), round(loc.z, 3)],
            "rot": [round(rot.pitch, 3), round(rot.yaw, 3), round(rot.roll, 3)],
            "vel": [round(vel.x, 3), round(vel.y, 3), round(vel.z, 3)],
            "spd2": round(math.hypot(vel.x, vel.y), 3),
            "spd3": round(math.sqrt(vel.x ** 2 + vel.y ** 2 + vel.z ** 2), 3),
            "cap_hh": round(cap_hh, 2),
            "cap_r": round(cap_r, 2),
            "movement_mode": str(cmc.movement_mode) if cmc else "",
            "bIsCrouched": is_cr,
            "bIsFalling": bool(cmc.is_falling()) if cmc else False,
            "bIsSwimming": bool(cmc.is_swimming()) if cmc else False,
        },
        "camera": {
            "control_rot": [round(crot.pitch, 3), round(crot.yaw, 3), round(crot.roll, 3)],
            "active_cam_loc": cam_loc,
            "active_cam_rot": cam_rot,
            "fov": cam_fov,
            "boom_len": boom_len,
        },
        "anim_state": anim_state,
        "bones_comp": bones_comp,
        "bones_world": bones_world,
        "collision_audit": {"penetration_cm": pen_cm, "paw_ground_z": paw_ground_z},
    }


DEFAULT_MULTIVIEW_DIR = r"D:\AnmationBP\AnimDistillCleanHub\Saved\AnimLoco\pie_matrix\ab_multiview"
MULTIVIEW_ANGLES = ("front", "side", "back", "top_iso")

_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "|": ("00100", "00100", "00100", "00100", "00100", "00100", "00100"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def write_png_rgba(path: str, w: int, h: int, rgba: bytes | bytearray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stride = w * 4
    raw = b"".join(b"\x00" + bytes(rgba[y * stride : (y + 1) * stride]) for y in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw, 6)) + _png_chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def read_png_rgba(path: str) -> tuple[int, int, bytearray]:
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not PNG: {path}")
    pos = 8
    w = h = color_type = bit_depth = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
        elif tag == b"IDAT":
            idat_parts.append(chunk)
        elif tag == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6) or w <= 0 or h <= 0:
        raise ValueError(f"Unsupported PNG {w}x{h} bd={bit_depth} ct={color_type}")
    bpp = 3 if color_type == 2 else 4
    raw = zlib.decompress(b"".join(idat_parts))
    row_len = w * bpp
    out = bytearray(w * h * 4)
    prev = bytearray(row_len)
    idx = 0
    for y in range(h):
        ft = raw[idx]
        idx += 1
        scan = raw[idx : idx + row_len]
        idx += row_len
        cur = bytearray(row_len)
        for x in range(row_len):
            a = cur[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            v = scan[x]
            if ft == 0:
                cur[x] = v
            elif ft == 1:
                cur[x] = (v + a) & 0xFF
            elif ft == 2:
                cur[x] = (v + b) & 0xFF
            elif ft == 3:
                cur[x] = (v + ((a + b) >> 1)) & 0xFF
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[x] = (v + pr) & 0xFF
            else:
                raise ValueError(f"Unsupported PNG filter {ft}")
        prev = cur
        oy = y * w * 4
        if bpp == 4:
            for px in range(w):
                si = px * 4
                di = oy + px * 4
                out[di : di + 4] = bytes((cur[si], cur[si + 1], cur[si + 2], 255))
        else:
            for px in range(w):
                si = px * 3
                di = oy + px * 4
                out[di : di + 4] = bytes((cur[si], cur[si + 1], cur[si + 2], 255))
    return w, h, out


def png_luma_stats(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {"ok": False, "w": 0, "h": 0, "mean_luma": 0.0, "std_luma": 0.0}
    try:
        w, h, buf = read_png_rgba(path)
    except Exception:
        return {"ok": False, "w": 0, "h": 0, "mean_luma": 0.0, "std_luma": 0.0}
    step = max(1, (w * h) // 4096)
    lumas: list[float] = []
    for p in range(0, w * h, step):
        o = p * 4
        lumas.append(0.299 * buf[o] + 0.587 * buf[o + 1] + 0.114 * buf[o + 2])
    mean_l = sum(lumas) / len(lumas) if lumas else 0.0
    var_l = sum((v - mean_l) ** 2 for v in lumas) / len(lumas) if lumas else 0.0
    std_l = math.sqrt(var_l)
    return {
        "ok": bool(w >= 64 and h >= 64 and mean_l >= 3.0 and std_l >= 2.0),
        "w": w,
        "h": h,
        "mean_luma": round(mean_l, 2),
        "std_luma": round(std_l, 2),
    }


def _draw_text_5x7(buf: bytearray, w: int, h: int, x0: int, y0: int, text: str, color: tuple[int, int, int] = (240, 244, 250), scale: int = 2) -> None:
    cx = x0
    r, g, b = color
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit != "1":
                    continue
                for sy in range(scale):
                    py = y0 + gy * scale + sy
                    if not (0 <= py < h):
                        continue
                    for sx in range(scale):
                        px = cx + gx * scale + sx
                        if 0 <= px < w:
                            oi = (py * w + px) * 4
                            buf[oi], buf[oi + 1], buf[oi + 2], buf[oi + 3] = r, g, b, 255
        cx += 6 * scale


def build_multiview_comparison_sheet(
    char_key: str,
    sid: str,
    instant: str,
    views_a: dict[str, str],
    views_b: dict[str, str],
    out_path: str,
) -> bool:
    """Stitch 4 synchronized Round A (Left) vs Round B (Right) PNGs into one labeled 2x4 comparison PNG."""
    imgs_a: dict[str, tuple[int, int, bytearray]] = {}
    imgs_b: dict[str, tuple[int, int, bytearray]] = {}
    for vw in MULTIVIEW_ANGLES:
        pa, pb = views_a.get(vw, ""), views_b.get(vw, "")
        if not pa or not pb or not os.path.isfile(pa) or not os.path.isfile(pb):
            return False
        imgs_a[vw] = read_png_rgba(pa)
        imgs_b[vw] = read_png_rgba(pb)

    cw = max(v[0] for v in list(imgs_a.values()) + list(imgs_b.values()))
    ch = max(v[1] for v in list(imgs_a.values()) + list(imgs_b.values()))
    pad = 12
    hdr_h = 56
    row_lbl_h = 22
    total_w = 2 * cw + 3 * pad
    total_h = hdr_h + len(MULTIVIEW_ANGLES) * (row_lbl_h + ch + pad) + pad
    canvas = bytearray([22, 26, 34, 255] * (total_w * total_h))

    _draw_text_5x7(canvas, total_w, total_h, pad, 10, f"{char_key} | {sid} | {instant}", (245, 220, 120), scale=2)
    _draw_text_5x7(canvas, total_w, total_h, pad, 34, "ORIGINAL (ROUND A)", (130, 220, 255), scale=2)
    _draw_text_5x7(canvas, total_w, total_h, 2 * pad + cw, 34, "DISTILLED (ROUND B)", (130, 255, 160), scale=2)

    row_titles = {
        "front": "FRONT",
        "side": "SIDE (ORTHO PROFILE)",
        "back": "BACK",
        "top_iso": "TOP-45-ISO",
    }

    def blit(src: bytearray, sw: int, sh: int, dx0: int, dy0: int) -> None:
        cw_copy = min(sw, total_w - dx0) * 4
        for y in range(min(sh, total_h - dy0)):
            si = y * sw * 4
            di = ((dy0 + y) * total_w + dx0) * 4
            canvas[di : di + cw_copy] = src[si : si + cw_copy]

    for idx_r, vw in enumerate(MULTIVIEW_ANGLES):
        ry = hdr_h + idx_r * (row_lbl_h + ch + pad)
        _draw_text_5x7(canvas, total_w, total_h, pad, ry + 3, row_titles.get(vw, vw.upper()), (210, 218, 232), scale=2)
        wa, ha, ba = imgs_a[vw]
        wb, hb, bb = imgs_b[vw]
        blit(ba, wa, ha, pad, ry + row_lbl_h)
        blit(bb, wb, hb, 2 * pad + cw, ry + row_lbl_h)

    write_png_rgba(out_path, total_w, total_h, canvas)
    return os.path.isfile(out_path)


class MultiViewPieCapturer:
    """Transient PIE-only 4-angle SceneCapture2D renderer (never saves packages or mutates PlayerCameraManager)."""

    def __init__(self, world: Any, out_root: str, round_tag: str, width: int = 480, height: int = 300) -> None:
        import unreal  # type: ignore

        self.world = world
        self.out_root = out_root
        self.round_tag = round_tag
        self.width = int(width)
        self.height = int(height)
        scs = unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SceneCapture2D) or []
        if not scs:
            raise RuntimeError("No SceneCapture2D actor found in PIE world")
        self.actor = scs[-1]
        self.comp = self.actor.get_editor_property("capture_component2d")
        if not self.comp:
            raise RuntimeError("SceneCapture2D has null capture_component2d")
        self.rt = unreal.RenderingLibrary.create_render_target2d(
            world,
            self.width,
            self.height,
            unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB,
        )
        self.comp.set_editor_property("texture_target", self.rt)
        self.comp.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR)
        self.comp.set_editor_property("capture_every_frame", False)
        self.comp.set_editor_property("capture_on_movement", False)
        self.comp.set_editor_property("always_persist_rendering_state", False)

    def capture_4views(self, char_key: str, sid: str, instant: str, center: list[float], fwd_yaw_deg: float) -> dict[str, Any]:
        import unreal  # type: ignore

        out_dir = os.path.join(self.out_root, char_key, sid)
        os.makedirs(out_dir, exist_ok=True)
        yr = math.radians(float(fwd_yaw_deg))
        fx, fy = math.cos(yr), math.sin(yr)
        rx, ry = -fy, fx
        cx, cy, cz = float(center[0]), float(center[1]), float(center[2])

        view_specs = [
            ("front",   [cx + 230.0 * fx, cy + 230.0 * fy, cz + 25.0],  [cx, cy, cz + 5.0], None),
            ("side",    [cx + 260.0 * rx, cy + 260.0 * ry, cz + 10.0],  [cx, cy, cz],       280.0),
            ("back",    [cx - 240.0 * fx, cy - 240.0 * fy, cz + 35.0],  [cx, cy, cz + 5.0], None),
            ("top_iso", [cx - 180.0 * fx + 180.0 * rx, cy - 180.0 * fy + 180.0 * ry, cz + 220.0], [cx, cy, cz], None),
        ]
        views_meta: dict[str, Any] = {}
        try:
            unreal.GameplayStatics.set_game_paused(self.world, True)
        except Exception:
            pass
        try:
            for vname, eye, tgt, ortho_w in view_specs:
                rot = unreal.MathLibrary.find_look_at_rotation(unreal.Vector(*eye), unreal.Vector(*tgt))
                self.actor.set_actor_location_and_rotation(unreal.Vector(*eye), rot, False, True)
                if ortho_w is not None:
                    self.comp.set_editor_property("projection_type", unreal.CameraProjectionMode.ORTHOGRAPHIC)
                    self.comp.set_editor_property("ortho_width", float(ortho_w))
                else:
                    self.comp.set_editor_property("projection_type", unreal.CameraProjectionMode.PERSPECTIVE)
                    self.comp.set_editor_property("fov_angle", 55.0)
                self.comp.capture_scene()
                fname = f"{self.round_tag}_{instant}_{vname}.png"
                unreal.RenderingLibrary.export_render_target(self.world, self.rt, out_dir, fname)
                fpath = os.path.join(out_dir, fname)
                st = png_luma_stats(fpath)
                st["path"] = fpath
                views_meta[vname] = st
        finally:
            try:
                unreal.GameplayStatics.set_game_paused(self.world, False)
            except Exception:
                pass
        return {"views": views_meta, "center": [round(cx, 2), round(cy, 2), round(cz, 2)], "fwd_yaw": round(float(fwd_yaw_deg), 2)}

    def destroy(self) -> None:
        import unreal  # type: ignore

        try:
            if self.comp:
                self.comp.set_editor_property("texture_target", None)
        except Exception:
            pass
        try:
            if self.rt:
                unreal.RenderingLibrary.release_render_target2d(self.rt)
        except Exception:
            pass
        try:
            if self.actor:
                self.actor.destroy_actor()
        except Exception:
            pass
        self.rt = None
        self.actor = None
        self.comp = None


MULTIVIEW_SCENARIO_SCHEDULE: list[tuple[str, list[tuple[str, float]]]] = [
    ("S01_", [("idle_settle", 0.25), ("pitch_sweep", 1.15)]),
    ("S02_", [("turn_mid", 0.70), ("turn_end", 2.60)]),
    ("S03_", [("walk_start", 0.55), ("run_steady", 5.15), ("stop_gap", 5.65)]),
    ("S03b_", [("bwd_start", 0.50), ("bwd_steady", 2.20)]),
    ("S04_", [("sprint_fwd", 1.20), ("pivot_180", 2.25), ("stop_end", 4.45)]),
    ("S05_", [("crouch_walk", 1.10), ("crouch_aim_pitch", 4.15)]),
    ("S06_", [("slope_uphill", 1.25), ("slope_downhill", 2.85)]),
    ("S06b_", [("slope_up_sprint", 1.85), ("slope_turn_180", 2.50), ("slope_dn_sprint", 3.85)]),
    ("S07_", [("jump_takeoff", 0.72), ("jump_apex_land", 1.35)]),
    ("S07b_", [("ledge_exit", 0.55), ("mid_fall", 0.90), ("landing_recover", 1.45)]),
    ("S10_", [("slide_into", 0.63), ("slide_loop", 1.25), ("slide_out", 2.15)]),
    ("S10b_", [("uphill_slide", 1.05), ("downhill_slide", 3.40)]),
    ("S11_", [("ov_switch_1", 0.85), ("ov_switch_3", 1.65), ("ov_crouch_aim", 3.20)]),
    ("S12_", [("ragdoll_prone_settle", 1.50), ("getup_front", 2.65), ("ragdoll_supine_settle", 6.20), ("getup_back", 7.35)]),
]


def multiview_schedule_for_scenario(sid: str) -> list[tuple[str, float]]:
    if sid.startswith(("S08", "S09")):
        return [("trigger", 0.0), ("mid_obstacle", 0.0), ("top_exit", 0.0)]
    for pfx, sched in MULTIVIEW_SCENARIO_SCHEDULE:
        if sid.startswith(pfx):
            return list(sched)
    return [("action_mid", 0.80), ("action_end", 2.00)]


def multiview_instants_for_scenario(sid: str) -> list[str]:
    return [inst for inst, _ in multiview_schedule_for_scenario(sid)]


class MultiViewScenarioTracker:
    """Synchronized 4-view snapshot scheduler across ALL Human scenarios (actions & transitions)."""

    def __init__(self, capturer: MultiViewPieCapturer, char_key: str, scen: dict[str, Any]) -> None:
        self.cap = capturer
        self.char_key = char_key
        self.scen = scen
        self.sid = str(scen["id"])
        self.is_traversal = self.sid.startswith(("S08", "S09"))
        self.is_s08 = self.sid.startswith("S08")
        self.schedule = multiview_schedule_for_scenario(self.sid)
        self.fwd_yaw = float((scen.get("site") or {}).get("yaw", 0.0))
        self.obs = ((scen.get("meta") or {}).get("obstacle") or {})
        self.aabb = self.obs.get("aabb")
        self.axis = str(self.obs.get("axis") or "x")
        self.obs_h = float(self.obs.get("height") or 100.0)
        self.obs_top_z = float(self.obs.get("top_z") or 100.0)
        if self.aabb:
            ai = 0 if self.axis == "x" else 1
            self.obs_mid = 0.5 * (float(self.aabb["min"][ai]) + float(self.aabb["max"][ai]))
            self.far_edge = float(self.aabb["max"][ai])
        else:
            self.obs_mid = 0.0
            self.far_edge = 0.0
        self.z0: float | None = None
        self.t_trigger: float | None = None
        self.t_mid: float | None = None
        self.results: dict[str, Any] = {}

    def _center(self, frame: dict[str, Any]) -> list[float]:
        pel = (frame.get("bones_world") or {}).get("pelvis")
        if pel:
            return [float(pel[0]), float(pel[1]), float(pel[2])]
        cl = frame["capsule"]["loc"]
        return [float(cl[0]), float(cl[1]), float(cl[2]) + 8.0]

    def _do_capture(self, instant: str, frame: dict[str, Any], t_rel: float) -> float:
        t0 = time.monotonic()
        meta = self.cap.capture_4views(self.char_key, self.sid, instant, self._center(frame), self.fwd_yaw)
        meta["t"] = round(t_rel, 3)
        self.results[instant] = meta
        return time.monotonic() - t0

    def maybe_capture(self, frame: dict[str, Any], t_rel: float) -> float:
        if self.z0 is None:
            self.z0 = float(frame["capsule"]["loc"][2])
        ast = frame.get("anim_state") or {}
        if not self.is_traversal:
            for inst, t_target in self.schedule:
                if inst in self.results:
                    continue
                if inst == "slide_into":
                    sliding = bool(ast.get("bIsSliding")) or float(frame["capsule"]["cap_hh"]) < 75.0
                    if (t_rel >= 0.58 and sliding) or t_rel >= t_target:
                        return self._do_capture(inst, frame, t_rel)
                elif t_rel >= t_target:
                    return self._do_capture(inst, frame, t_rel)
                break
            return 0.0
        is_trav = bool(ast.get("bDoingTraversal")) or bool(ast.get("bIsMantling")) or bool(ast.get("active_montage"))
        if "trigger" not in self.results:
            if t_rel >= 0.12 and (is_trav or t_rel >= 1.35):
                self.t_trigger = t_rel
                return self._do_capture("trigger", frame, t_rel)
            return 0.0
        if "mid_obstacle" not in self.results and self.t_trigger is not None:
            coord = float(frame["capsule"]["loc"][0 if self.axis == "x" else 1])
            cap_z = float(frame["capsule"]["loc"][2])
            if self.is_s08:
                cond = (self.aabb is not None and coord >= self.obs_mid - 15.0) or (t_rel >= self.t_trigger + 0.35)
            else:
                cond = (cap_z >= self.z0 + 0.45 * self.obs_h) or (t_rel >= self.t_trigger + 0.55)
            if cond:
                self.t_mid = t_rel
                return self._do_capture("mid_obstacle", frame, t_rel)
            return 0.0
        if "top_exit" not in self.results and self.t_mid is not None and self.t_trigger is not None:
            coord = float(frame["capsule"]["loc"][0 if self.axis == "x" else 1])
            cap_z = float(frame["capsule"]["loc"][2])
            cap_hh = float(frame["capsule"]["cap_hh"])
            dur = float(self.scen.get("dur") or 3.0)
            if self.is_s08:
                cond = (self.aabb is not None and coord >= self.far_edge + 12.0 and t_rel >= self.t_mid + 0.15) or (not is_trav and t_rel >= self.t_mid + 0.20) or (t_rel >= min(dur - 0.12, self.t_trigger + 0.85))
            else:
                cond = (cap_z >= self.obs_top_z + cap_hh - 12.0) or (t_rel >= min(dur - 0.15, self.t_trigger + 1.45))
            if cond:
                return self._do_capture("top_exit", frame, t_rel)
        return 0.0

    def ensure_complete(self, last_frame: dict[str, Any], t_rel: float) -> dict[str, Any]:
        for inst, _ in self.schedule:
            if inst not in self.results:
                self._do_capture(inst, last_frame, t_rel)
        return dict(self.results)


def _ensure_parity_test_geometry(
    arch: str,
    parity_map: str,
    source_map: str,
    actor_records: list[dict[str, Any]],
    ues: Any,
    les: Any,
) -> None:
    """Inside duplicated /Game/_AnimBuild/Parity/... sandboxes only, ensure identical flat ZoneC_Vault_1m_Barrier
    (all 3 Human archs) and ZoneB_Slope_15deg (ALS, avoiding bumpy Landscape1) without touching source levels."""
    import unreal  # type: ignore

    if parity_map == source_map or not parity_map.startswith("/Game/_AnimBuild/Parity/"):
        return
    world = ues.get_editor_world()
    if not world:
        return
    cube_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Cube.Cube")
    if not cube_mesh:
        unreal.log_warning("Parity sandbox: missing /Engine/BasicShapes/Cube.Cube")
        return

    def _hit_floor_z(wx: float, wy: float) -> float | None:
        hit = unreal.SystemLibrary.line_trace_single(
            world,
            unreal.Vector(wx, wy, 120.0),
            unreal.Vector(wx, wy, -200.0),
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            [],
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if not hit:
            return None
        return float(hit.to_tuple()[4].z)

    def _ceiling_clear(wx: float, wy: float, floor_z: float) -> bool:
        hit = unreal.SystemLibrary.line_trace_single(
            world,
            unreal.Vector(wx, wy, floor_z + 450.0),
            unreal.Vector(wx, wy, floor_z + 6.0),
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            [],
            unreal.DrawDebugTrace.NONE,
            True,
        )
        return hit is None

    def _box_clear(rx0: float, rx1: float, ry0: float, ry1: float, floor_z: float, z_top: float = 380.0) -> bool:
        for r in actor_records:
            cls_l = str(r.get("class", "")).lower()
            lbl_l = str(r.get("label", "")).lower()
            if any(skip in cls_l for skip in ("volume", "light", "fog", "sky", "nav", "camera", "character", "playerstart", "decal", "reflection", "postprocess", "wind", "audio")):
                continue
            if any(skip in lbl_l for skip in ("floor", "ground", "landscape", "sky", "light", "fog", "volume")):
                continue
            o, e = r["origin"], r["extent"]
            if e[0] <= 0.0 and e[1] <= 0.0 and e[2] <= 0.0:
                continue
            ax0, ax1 = o[0] - e[0], o[0] + e[0]
            ay0, ay1 = o[1] - e[1], o[1] + e[1]
            az0, az1 = o[2] - e[2], o[2] + e[2]
            if az1 <= floor_z + 5.0 or az0 >= floor_z + z_top:
                continue
            if ax1 >= rx0 and ax0 <= rx1 and ay1 >= ry0 and ay0 <= ry1:
                return False
        return True

    def _record_actor(act: Any) -> None:
        l = act.get_actor_location()
        r = act.get_actor_rotation()
        o, e = act.get_actor_bounds(True)
        actor_records.append({
            "label": str(act.get_actor_label()),
            "class": str(act.get_class().get_name()),
            "loc": [l.x, l.y, l.z],
            "rot": [r.pitch, r.yaw, r.roll],
            "origin": [o.x, o.y, o.z],
            "extent": [e.x, e.y, e.z],
        })

    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    dirty = False

    def _destroy_by_label(lbl_target: str) -> None:
        nonlocal dirty
        for act in eas.get_all_level_actors():
            try:
                if str(act.get_actor_label()) == lbl_target:
                    eas.destroy_actor(act)
                    dirty = True
            except Exception:
                pass
        actor_records[:] = [r for r in actor_records if str(r.get("label", "")) != lbl_target]

    # 1. Ensure flat-floor ZoneC_Vault_1m_Barrier (50 x 300 x 100 cm) across ALL 3 parity maps.
    # For GASP (GameAnimationSample), TryTraversalAction strictly requires LevelBlock_Traversable_C (Traversable profile + Ledges).
    existing_vault = next((r for r in actor_records if str(r.get("label", "")) == "ZoneC_Vault_1m_Barrier"), None)
    reuse_vault_xy: tuple[float, float, float] | None = None
    if arch == "GASP" and existing_vault is not None and "LevelBlock_Traversable" not in str(existing_vault.get("class", "")):
        eo, ee = existing_vault["origin"], existing_vault["extent"]
        reuse_vault_xy = (float(eo[0]), float(eo[1]), max(0.0, float(eo[2]) - float(ee[2])))
        _destroy_by_label("ZoneC_Vault_1m_Barrier")
        existing_vault = None

    if existing_vault is None:
        chosen: tuple[float, float, float] | None = reuse_vault_xy
        if chosen is None:
            for cy in (-250.0, -700.0, -1200.0, 250.0, 700.0, -1700.0, -2200.0):
                for cx in (-800.0, -1200.0, 0.0, -500.0, 500.0, 1150.0, 1600.0, -1500.0, -2000.0):
                    pts = [cx - 220.0, cx - 100.0, cx, cx + 100.0, cx + 260.0]
                    fzs = [_hit_floor_z(px, cy) for px in pts]
                    if any(z is None for z in fzs):
                        continue
                    fzc = float(fzs[2])
                    if max(abs(float(z) - fzc) for z in fzs if z is not None) > 3.0 or abs(fzc) > 20.0:
                        continue
                    if not all(_ceiling_clear(px, cy, fzc) for px in pts):
                        continue
                    if _box_clear(cx - 260.0, cx + 320.0, cy - 190.0, cy + 190.0, fzc, 260.0):
                        chosen = (cx, cy, fzc)
                        break
                if chosen is not None:
                    break
        if chosen is not None:
            cx, cy, fzc = chosen
            trav_cls = None
            if arch == "GASP":
                try:
                    trav_cls = unreal.EditorAssetLibrary.load_blueprint_class("/Game/Levels/LevelPrototyping/LevelBlock_Traversable")
                except Exception:
                    trav_cls = None
            if trav_cls is not None:
                # LevelBlock_Traversable_C origin is at its min corner (x_min, y_min, z_min) and scales via ActorScale3D.
                barrier = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    trav_cls,
                    unreal.Vector(cx - 25.0, cy - 150.0, fzc),
                    unreal.Rotator(pitch=0.0, yaw=0.0, roll=0.0),
                )
                if barrier:
                    barrier.set_actor_label("ZoneC_Vault_1m_Barrier")
                    barrier.set_actor_scale3d(unreal.Vector(0.5, 3.0, 1.0))
                    try:
                        barrier.rerun_construction_scripts()
                    except Exception:
                        pass
                    _record_actor(barrier)
                    dirty = True
            else:
                barrier = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    unreal.StaticMeshActor,
                    unreal.Vector(cx, cy, fzc + 50.0),
                    unreal.Rotator(pitch=0.0, yaw=0.0, roll=0.0),
                )
                if barrier:
                    barrier.set_actor_label("ZoneC_Vault_1m_Barrier")
                    barrier.set_actor_scale3d(unreal.Vector(0.5, 3.0, 1.0))
                    smc = barrier.static_mesh_component
                    if smc:
                        smc.set_static_mesh(cube_mesh)
                        smc.set_collision_profile_name("BlockAll")
                    _record_actor(barrier)
                    dirty = True
        else:
            unreal.log_warning(f"Parity sandbox ({arch}): could not find clear 6m x 3.8m flat runway for ZoneC_Vault_1m_Barrier")

    # 2. For ALS L_Parity_Test, ensure clean flat 15-deg pitch ZoneB_Slope_15deg ramp (1300 x 400 x 30 cm)
    if arch == "ALS":
        existing_slope = next((r for r in actor_records if str(r.get("label", "")) == "ZoneB_Slope_15deg"), None)
        if existing_slope is not None:
            er = existing_slope.get("rot") or [0.0, 0.0, 0.0]
            if abs(float(er[2])) > 1.0 or abs(float(er[0]) - 15.0) > 1.0:
                _destroy_by_label("ZoneB_Slope_15deg")
                existing_slope = None
        if existing_slope is None:
            chosen_s: tuple[float, float, float] | None = None
            for cy in (-680.0, -1100.0, 680.0, 1100.0, -1600.0, 1600.0, -250.0, 250.0):
                for cx in (-100.0, -600.0, 400.0, -1100.0, 900.0, -1600.0):
                    pts = [cx - 720.0, cx - 350.0, cx, cx + 350.0, cx + 650.0]
                    fzs = [_hit_floor_z(px, cy) for px in pts]
                    if any(z is None for z in fzs):
                        continue
                    fzc = float(fzs[2])
                    if max(abs(float(z) - fzc) for z in fzs if z is not None) > 3.0 or abs(fzc) > 20.0:
                        continue
                    if not all(_ceiling_clear(px, cy, fzc) for px in pts):
                        continue
                    if _box_clear(cx - 760.0, cx + 660.0, cy - 230.0, cy + 230.0, fzc, 420.0):
                        chosen_s = (cx, cy, fzc)
                        break
                if chosen_s is not None:
                    break
            if chosen_s is not None:
                cx, cy, fzc = chosen_s
                ramp = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    unreal.StaticMeshActor,
                    unreal.Vector(cx, cy, fzc + 153.74),
                    unreal.Rotator(pitch=15.0, yaw=0.0, roll=0.0),
                )
                if ramp:
                    ramp.set_actor_label("ZoneB_Slope_15deg")
                    ramp.set_actor_scale3d(unreal.Vector(13.0, 4.0, 0.3))
                    smc = ramp.static_mesh_component
                    if smc:
                        smc.set_static_mesh(cube_mesh)
                        smc.set_collision_profile_name("BlockAll")
                    _record_actor(ramp)
                    dirty = True
            else:
                unreal.log_warning("ALS L_Parity_Test: could not find clear 15m x 5m flat runway for ZoneB_Slope_15deg")

    if dirty:
        les.save_current_level()


def _run_editor_collection() -> None:
    import unreal  # type: ignore

    p = PARAMS  # type: ignore[name-defined]
    out_json = p["out_json"]
    done_flag = p["done_flag"]
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    if os.path.exists(done_flag):
        os.remove(done_flag)

    species = p.get("species", "Human")
    arch = p.get("arch", "GASP")
    class_path = p["class_path"]
    source_map = p["source_map"]
    parity_map = p.get("parity_map") or source_map
    input_profile = p["input_profile"]
    log_path = p.get("log_path", "")

    ea = unreal.EditorAssetLibrary
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    it = unreal.AnimBuildInputTestLibrary

    # Duplicate reference map cleanly into /Game/_AnimBuild/Parity/... if requested (AGENTS.md §1.3)
    if parity_map != source_map and parity_map.startswith("/Game/_AnimBuild/"):
        if not ea.does_asset_exist(parity_map):
            ea.make_directory(parity_map.rsplit("/", 1)[0])
            if not ea.duplicate_asset(source_map, parity_map):
                raise RuntimeError(f"Failed duplicating {source_map} -> {parity_map}")
    cur_world = ues.get_editor_world()
    need_load = not cur_world or (parity_map.rsplit("/", 1)[-1] not in cur_world.get_path_name())
    del cur_world
    if need_load:
        gc.collect()
        les.load_level(parity_map)

    actor_records = []
    for a in unreal.EditorLevelLibrary.get_all_level_actors():
        l = a.get_actor_location()
        r = a.get_actor_rotation()
        o, e = a.get_actor_bounds(True)
        actor_records.append({
            "label": str(a.get_actor_label()),
            "class": str(a.get_class().get_name()),
            "loc": [l.x, l.y, l.z],
            "rot": [r.pitch, r.yaw, r.roll],
            "origin": [o.x, o.y, o.z],
            "extent": [e.x, e.y, e.z],
        })

    _ensure_parity_test_geometry(arch, parity_map, source_map, actor_records, ues, les)

    cap_hh_est = 88.0 if species == "Human" else (44.0 if species == "Dog" else 42.0)
    sites = scen_lib.discover_sites_from_records(actor_records, cap_hh=cap_hh_est)
    scenarios = scen_lib.build_s01_to_s11_scenarios(species, arch, sites, cap_hh=cap_hh_est)
    only_sids = set(p.get("only_scenarios") or [])
    if only_sids:
        scenarios = [s for s in scenarios if s["id"] in only_sids]
    bones = scen_lib.HUMAN_BONES if species == "Human" else (scen_lib.DOG_BONES if species == "Dog" else scen_lib.FISH_BONES)

    log_offset = os.path.getsize(log_path) if log_path and os.path.isfile(log_path) else 0

    iset = None
    prev_mouse_smoothing = None
    try:
        iset = unreal.get_default_object(unreal.InputSettings)
        if iset is not None:
            prev_mouse_smoothing = bool(iset.get_editor_property("enable_mouse_smoothing"))
            if prev_mouse_smoothing:
                iset.set_editor_property("enable_mouse_smoothing", False)
    except Exception:
        iset = None
        prev_mouse_smoothing = None

    def restore_input_settings() -> None:
        if iset is not None and prev_mouse_smoothing is not None:
            try:
                iset.set_editor_property("enable_mouse_smoothing", prev_mouse_smoothing)
            except Exception:
                pass

    multiview_mode = str(p.get("multiview_mode") or ("two_pass" if (species == "Human" and p.get("enable_multiview", True)) else "none"))
    if p.get("multiview_only"):
        multiview_mode = "replay_only"

    state: dict[str, Any] = {
        "phase": "start_pie",
        "pass_phase": "telemetry" if multiview_mode != "replay_only" else "multiview",
        "scen_idx": 0,
        "mv_queue": [i for i, s_item in enumerate(scenarios) if species == "Human" and s_item["id"].startswith(("S08", "S09"))] if multiview_mode == "replay_only" else [],
        "mv_q_idx": 0,
        "ev_idx": 0,
        "t_wait": 0.0,
        "t_start": 0.0,
        "t_prev": 0.0,
        "t_last": -1.0,
        "frames": [],
        "active_sweeps": [],
        "held_keys": set(),
        "held_toggles": set(),
        "collected": [],
        "editor_mv_sc": None,
        "mv_cap": None,
        "mv_tracker": None,
        "cb": None,
    }

    def release_all(pc: Any) -> None:
        for kn in list(state["held_keys"]):
            try:
                it.simulate_key(pc, kn, "Released", 0.0)
            except Exception:
                pass
        state["held_keys"].clear()
        for intent in list(state["held_toggles"]):
            for kind, arg in scen_lib.resolve_event_for_profile("intent", (intent, "Released"), input_profile, state["held_toggles"]):
                if kind == "key":
                    try:
                        it.simulate_key(pc, arg[0], arg[1], 0.0)
                    except Exception:
                        pass
        state["held_toggles"].clear()

    def ensure_pawn(pie: Any, pc: Any, site: dict[str, Any]) -> Any:
        # Always respawn a fresh pawn per scenario/pass via GameModeBase::RestartPlayerAtTransform
        # so Pass-1 S11 OverlayState (Bow/Torch) and Animation/OffsetRootBone/Gait timers never bleed into Pass-2.
        want_short = class_path.rsplit(".", 1)[-1]
        cur = pc.get_controlled_pawn()
        cls = unreal.load_class(None, class_path)
        if not cls:
            raise RuntimeError(f"Cannot load character class {class_path}")
        loc = unreal.Vector(*site["loc"])
        rot = unreal.Rotator(pitch=0.0, yaw=float(site["yaw"]), roll=0.0)
        gm = unreal.GameplayStatics.get_game_mode(pie)
        if gm:
            if cur:
                try:
                    pc.un_possess()
                    cur.destroy_actor()
                    cur = None
                except Exception:
                    pass
            try:
                gm.set_editor_property("default_pawn_class", cls)
            except Exception:
                pass
            gm.restart_player_at_transform(pc, unreal.Transform(location=loc, rotation=rot))
            cur = pc.get_controlled_pawn()
        if not cur or cur.get_class().get_name() != want_short:
            raise RuntimeError(f"RestartPlayerAtTransform left pawn={cur.get_class().get_name() if cur else None}, expected {want_short}")
        cur.set_actor_location_and_rotation(loc, rot, False, True)
        try:
            cmc = cur.get_editor_property("character_movement")
            if cmc:
                cmc.stop_movement_immediately()
                cmc.set_movement_mode(unreal.MovementMode.MOVE_SWIMMING if species == "Fish" else unreal.MovementMode.MOVE_WALKING)
        except Exception:
            pass
        try:
            cur.un_crouch(False)
        except Exception:
            pass
        try:
            cur.stop_anim_montage(None)
        except Exception:
            pass
        for prop_n, prop_v in (("OverlayIndex", 0), ("OverlayPose", 0), ("OverlayState", 0)):
            try:
                cur.set_editor_property(prop_n, prop_v)
            except Exception:
                pass
        for fn_reset in ("SetOverlayState", "ApplyOverlayPose"):
            try:
                if fn_reset == "SetOverlayState":
                    cur.call_method(fn_reset, (0,))
                else:
                    cur.call_method(fn_reset, ())
            except Exception:
                pass
        configure_pie_input_no_capture(pc, float(site["yaw"]))
        return cur

    def tick_cb(_dt: float) -> None:
        now = time.monotonic()
        try:
            if state["phase"] == "start_pie":
                try:
                    eps = unreal.get_default_object(unreal.find_object(None, "/Script/UnrealEd.EditorPerformanceSettings"))
                    if eps:
                        eps.set_editor_property("throttle_cpu_when_not_foreground", False)
                except Exception:
                    pass
                if species == "Human" and multiview_mode != "none":
                    try:
                        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
                        state["editor_mv_sc"] = eas.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(0.0, 0.0, 200.0), unreal.Rotator(), False)
                    except Exception:
                        unreal.log_warning(f"editor_mv_sc spawn failed: {traceback.format_exc()}")
                les.editor_request_begin_play()
                state["t_wait"] = now + 2.0
                state["phase"] = "wait_pie"
                return
            if state["phase"] == "wait_pie":
                if now < state["t_wait"]:
                    return
                pies = unreal.EditorLevelLibrary.get_pie_worlds(False)
                if not pies:
                    state["t_wait"] = now + 0.3
                    return
                for cmd in (
                    "sg.ShadowQuality 0",
                    "sg.GlobalIlluminationQuality 0",
                    "sg.ReflectionQuality 0",
                    "sg.PostProcessQuality 0",
                    "r.ScreenPercentage 50",
                    "r.VSync 0",
                    "Slate.bAllowThrottling 0",
                    "t.MaxFPS 120",
                ):
                    try:
                        unreal.SystemLibrary.execute_console_command(pies[0], cmd)
                    except Exception:
                        pass
                gc.enable()
                gc.collect()
                state["phase"] = "setup"
                return
            if state["phase"] == "done":
                return

            pies = unreal.EditorLevelLibrary.get_pie_worlds(False)
            if not pies:
                return
            pie = pies[0]
            pc = unreal.GameplayStatics.get_player_controller(pie, 0)
            if not pc:
                return
            if species == "Human" and multiview_mode != "none" and state.get("mv_cap") is None and state.get("mv_init_tried") is not True:
                state["mv_init_tried"] = True
                round_tag = str(p.get("round_tag") or ("round_a" if "round_a" in out_json.lower() else "round_b"))
                mv_dir = str(p.get("multiview_dir") or DEFAULT_MULTIVIEW_DIR)
                try:
                    state["mv_cap"] = MultiViewPieCapturer(pie, mv_dir, round_tag=round_tag)
                except Exception:
                    unreal.log_warning(f"MultiViewPieCapturer init failed: {traceback.format_exc()}")
                    state["mv_cap"] = None

            def _finalize_collection() -> None:
                gc.enable()
                restore_input_settings()
                release_all(pc)
                log_slice = ""
                if log_path and os.path.isfile(log_path):
                    with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                        lf.seek(log_offset)
                        log_slice = lf.read()
                payload = {
                    "species": species,
                    "arch": arch,
                    "class_path": class_path,
                    "map": parity_map,
                    "input_profile": input_profile,
                    "sites": sites,
                    "log_audit": scan_log_errors(log_slice),
                    "scenarios": state["collected"],
                }
                with open(out_json, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                if state.get("mv_cap") is not None:
                    state["mv_cap"].destroy()
                    state["mv_cap"] = None
                try:
                    les.editor_request_end_play()
                except Exception:
                    pass
                if state.get("editor_mv_sc") is not None:
                    try:
                        unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actor(state["editor_mv_sc"])
                    except Exception:
                        pass
                    state["editor_mv_sc"] = None
                if state["cb"] is not None:
                    unreal.unregister_slate_post_tick_callback(state["cb"])
                    state["cb"] = None
                state["phase"] = "done"
                with open(done_flag, "w", encoding="utf-8") as f:
                    f.write("OK")

            if state["pass_phase"] == "telemetry":
                if state["scen_idx"] >= len(scenarios):
                    mv_q = [i for i, _ in enumerate(scenarios) if species == "Human"]
                    if multiview_mode == "two_pass" and mv_q and state.get("mv_cap") is not None:
                        gc.enable()
                        release_all(pc)
                        state["pass_phase"] = "multiview"
                        state["mv_queue"] = mv_q
                        state["mv_q_idx"] = 0
                        state["phase"] = "setup"
                        return
                    _finalize_collection()
                    return
                cur_orig_idx = state["scen_idx"]
            else:
                if state["mv_q_idx"] >= len(state["mv_queue"]):
                    _finalize_collection()
                    return
                cur_orig_idx = state["mv_queue"][state["mv_q_idx"]]

            sc = scenarios[cur_orig_idx]
            if state["phase"] == "setup":
                gc.enable()
                release_all(pc)
                ensure_pawn(pie, pc, sc["site"])
                state["t_wait"] = now + 0.35
                state["phase"] = "settle"
                return
            if state["phase"] == "settle":
                if now < state["t_wait"]:
                    return
                state["t_wait"] = now + 0.20
                state["phase"] = "warmup"
                return
            if state["phase"] == "warmup":
                if now < state["t_wait"]:
                    return
                configure_pie_input_no_capture(pc, float(sc["site"]["yaw"]))
                gc.disable()
                state["t_start"] = now
                state["t_prev"] = 0.0
                state["t_last"] = -1.0
                state["ev_idx"] = 0
                state["active_sweeps"] = []
                state["frames"] = []
                state["mv_tracker"] = (
                    MultiViewScenarioTracker(state["mv_cap"], f"{species}_{arch}", sc)
                    if (state["pass_phase"] == "multiview" and state.get("mv_cap") is not None and species == "Human")
                    else None
                )
                state["phase"] = "run"
                return
            if state["phase"] == "run":
                t_rel = now - state["t_start"]
                t_prev = state["t_prev"]
                state["t_prev"] = t_rel
                pawn = pc.get_controlled_pawn()
                if not pawn:
                    return
                dx_sum, dy_sum = 0.0, 0.0
                while state["ev_idx"] < len(sc["events"]) and t_rel >= sc["events"][state["ev_idx"]][0]:
                    _, kind, arg = sc["events"][state["ev_idx"]]
                    if kind == "mouse_sweep":
                        state["active_sweeps"].append(dict(arg))
                    else:
                        for r_kind, r_arg in scen_lib.resolve_event_for_profile(kind, arg, input_profile, state["held_toggles"]):
                            if r_kind == "key":
                                kn, ev = r_arg
                                it.simulate_key(pc, kn, ev, 1.0 if ev == "Pressed" else 0.0)
                                if ev == "Pressed":
                                    state["held_keys"].add(kn)
                                else:
                                    state["held_keys"].discard(kn)
                            elif r_kind == "mouse_delta":
                                dx_sum += float(r_arg[0])
                                dy_sum += float(r_arg[1])
                    state["ev_idx"] += 1
                sdx, sdy = integrate_mouse_sweeps(state["active_sweeps"], t_prev, t_rel, input_profile)
                dx_sum += sdx
                dy_sum += sdy
                if abs(dx_sum) > 1e-6 or abs(dy_sum) > 1e-6:
                    emit_mouse_delta(it, pc, dx_sum, dy_sum)

                if t_rel - state["t_last"] >= scen_lib.SAMPLE_DT or not state["frames"]:
                    obs_aabb = (sc.get("meta") or {}).get("obstacle", {}).get("aabb")
                    f_cur = sample_all_frame(pawn, pc, t_rel, bones, obstacle_aabb=obs_aabb)
                    state["frames"].append(f_cur)
                    state["t_last"] = t_rel
                    if state.get("mv_tracker") is not None:
                        dt_cap = state["mv_tracker"].maybe_capture(f_cur, t_rel)
                        if dt_cap > 0.0:
                            state["t_start"] += dt_cap
                            now = time.monotonic()
                            t_rel = now - state["t_start"]
                            state["t_prev"] = t_rel
                            state["t_last"] = t_rel

                if t_rel >= sc["dur"]:
                    gc.enable()
                    release_all(pc)
                    if state["pass_phase"] == "telemetry":
                        state["collected"].append({"scenario": sc, "frames": state["frames"]})
                        state["scen_idx"] += 1
                    else:
                        if state.get("mv_tracker") is not None and state["frames"]:
                            mv_res = state["mv_tracker"].ensure_complete(state["frames"][-1], t_rel)
                            if mv_res:
                                if cur_orig_idx < len(state["collected"]):
                                    state["collected"][cur_orig_idx]["multiview_captures"] = mv_res
                                else:
                                    state["collected"].append({"scenario": sc, "frames": state["frames"], "multiview_captures": mv_res})
                            state["mv_tracker"] = None
                        state["mv_q_idx"] += 1
                    state["phase"] = "setup"
        except Exception:
            gc.enable()
            if state.get("mv_cap") is not None:
                state["mv_cap"].destroy()
                state["mv_cap"] = None
            if state.get("editor_mv_sc") is not None:
                try:
                    unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actor(state["editor_mv_sc"])
                except Exception:
                    pass
                state["editor_mv_sc"] = None
            restore_input_settings()
            with open(out_json + ".err.txt", "w", encoding="utf-8") as ef:
                ef.write(traceback.format_exc())
            if state["cb"] is not None:
                unreal.unregister_slate_post_tick_callback(state["cb"])
                state["cb"] = None
            state["phase"] = "done"
            with open(done_flag, "w", encoding="utf-8") as f:
                f.write("ERROR")

    state["cb"] = unreal.register_slate_post_tick_callback(tick_cb)
    print(json.dumps({"ok": True, "started": True, "scenarios": [s["id"] for s in scenarios], "done_flag": done_flag}))


def _cli_main() -> int:
    ap = argparse.ArgumentParser(description="All-frame paired A/B parity comparator")
    ap.add_argument("--round-a", required=True, type=Path, help="Round A original telemetry JSON")
    ap.add_argument("--round-b", required=True, type=Path, help="Round B distilled telemetry JSON")
    ap.add_argument("--char", required=True, help="Character key e.g. Human_GASP")
    ap.add_argument("--out", required=True, type=Path, help="Output parity report JSON")
    args = ap.parse_args()
    ra = json.loads(args.round_a.read_text(encoding="utf-8"))
    rb = json.loads(args.round_b.read_text(encoding="utf-8"))
    rep = compare_human_ab(ra, rb, args.char)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": rep["status"], "pass": rep["pass_count"], "fail": rep["fail_count"]}, indent=2))
    return 0 if rep["status"] == "PASS" else 1


if "PARAMS" in globals():
    if globals()["PARAMS"].get("mode") == "collect":
        _run_editor_collection()
elif __name__ == "__main__":
    raise SystemExit(_cli_main())
