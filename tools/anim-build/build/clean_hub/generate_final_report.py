"""Assemble Stage 4 Final Clean-Room & All-Frame A/B Parity Verification Report (.json and .md)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {"status": "MISSING", "path": str(path)}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-dir", default=r"D:\AnmationBP\AnimDistillCleanHub")
    ap.add_argument("--doctor-rc", type=int, default=-1)
    ap.add_argument("--doctor-summary", default="")
    ap.add_argument("--allow-no-ab-parity", action="store_true", help="Allow report generation without paired Human Round A vs B file")
    args = ap.parse_args()

    proj = Path(args.project_dir)
    al_dir = proj / "Saved" / "AnimLoco"
    purity_pre = load_json(al_dir / "clean_room_purity_pre.json")
    pie_rep = load_json(al_dir / "pie_matrix" / "matrix_pie_report.json")
    parity_rep = load_json(al_dir / "parity_all_frame_report.json")
    audit23 = load_json(al_dir / "final_audit_gates23.json")
    cold_boot = load_json(al_dir / "cold_boot_audit.json")
    if cold_boot.get("status") == "MISSING" and isinstance(audit23.get("cold_boot_log_audit"), dict):
        cold_boot = audit23["cold_boot_log_audit"]
    intake_info = load_json(al_dir / "raw_import_report.json")

    pre_ok = (purity_pre.get("data", purity_pre).get("status") == "PASS")
    pie_ok = (
        bool(pie_rep.get("ok"))
        and pie_rep.get("fail_count", 1) == 0
        and pie_rep.get("unverified_count", 0) == 0
        and pie_rep.get("not_run_count", 0) == 0
        and (pie_rep.get("log_audit") or {}).get("total_errors", 0) == 0
    )

    human_ab = parity_rep.get("human_ab_parity") or {}
    required_humans = ("Human_GASP", "Human_ALS", "Human_ALS-GASP")
    has_all_humans = all(k in human_ab and human_ab[k].get("status") == "PASS" for k in required_humans)
    dog_cross = parity_rep.get("dog_cross_arch_parity") or pie_rep.get("dog_cross_arch_parity") or {}
    dog_cross_ok = dog_cross.get("status") == "PASS"
    s10b_cross = parity_rep.get("s10b_slope_normal_cross_arch") or pie_rep.get("s10b_slope_normal_cross_arch") or {}
    s10b_cross_ok = (not s10b_cross) or (s10b_cross.get("status") == "PASS")
    if args.allow_no_ab_parity:
        parity_ok = (parity_rep.get("status") in ("PASS", "MISSING")) and dog_cross_ok and s10b_cross_ok
    else:
        parity_ok = (parity_rep.get("status") == "PASS") and has_all_humans and dog_cross_ok and s10b_cross_ok

    fh = audit23.get("forbidden_hotkeys") or {}
    zc = audit23.get("zero_crutches") or {}
    cs = audit23.get("compile_sweep") or {}
    fw = audit23.get("dependency_firewall") or {}
    g23_ok = (
        audit23.get("status") == "PASS"
        and fh.get("violation_count", 1) == 0
        and zc.get("animbuild_graph_nodes", 1) == 0
        and zc.get("anim_build_layering_nodes", 1) == 0
        and zc.get("violation_count", 1) == 0
        and cs.get("error_count", 1) == 0
        and fw.get("status") == "PASS"
    )
    cb_cnt = cold_boot.get("counts") or cold_boot
    cb_ok = (
        cold_boot.get("status") == "PASS"
        and cb_cnt.get("load_errors", 1) == 0
        and cb_cnt.get("blueprint_failed_to_compile", 1) == 0
        and cb_cnt.get("log_blueprint_error", 1) == 0
    )
    doc_ok = (args.doctor_rc == 0)

    overall_pass = all([pre_ok, pie_ok, parity_ok, g23_ok, cb_ok, doc_ok])
    final = {
        "overall_status": "PASS" if overall_pass else "FAIL",
        "project": str(proj / "AnimDistillCleanHub.uproject"),
        "mcp_port": 8017,
        "startup_map": "/Game/_AnimBuild/Hub/L_CleanDistillHub",
        "gates": {
            "gate0_clean_room_purity_pre": purity_pre.get("data", purity_pre),
            "gate1_live_pie_9combo_s01_s11": {
                "status": "PASS" if pie_ok else "FAIL",
                "pass_count": pie_rep.get("pass_count", 0),
                "fail_count": pie_rep.get("fail_count", 0),
                "unverified_count": pie_rep.get("unverified_count", 0),
                "not_run_count": pie_rep.get("not_run_count", 0),
                "log_audit": pie_rep.get("log_audit"),
                "results": pie_rep.get("results", {}),
            },
            "gate1b_all_frame_ab_parity": {
                "status": "PASS" if parity_ok else "FAIL",
                "human_ab_parity": human_ab,
                "dog_cross_arch_parity": dog_cross,
                "ab_multiview_sheets": parity_rep.get("ab_multiview_sheets") or {},
            },
            "gate2_native_purity_and_firewall": {
                "clean_room_purity_post": audit23.get("clean_room_purity"),
                "zero_crutches": zc,
                "forbidden_hotkeys": fh,
                "dependency_firewall": fw,
                "abp_evidence": audit23.get("abp_evidence"),
            },
            "gate3_project_wide_compile_sweep": cs,
            "gate4_cold_boot_log_audit": cold_boot,
            "studio_doctor": {"returncode": args.doctor_rc, "summary": args.doctor_summary},
        },
        "raw_import_summary": intake_info,
    }

    out_json = al_dir / "final_clean_hub_verification_report.json"
    out_md = al_dir / "final_clean_hub_verification_report.md"
    out_json.write_text(json.dumps(final, indent=2, ensure_ascii=False), encoding="utf-8")

    pp_data = purity_pre.get("data", purity_pre)
    pie_log_errs = (pie_rep.get("log_audit") or {}).get("total_errors", -1)

    lines = [
        "# Stage 4 Final Clean-Room & All-Frame Parity Verification Report (`AnimDistillCleanHub`)",
        "",
        f"- **Overall Status**: **`{final['overall_status']}`**",
        f"- **Project**: `{final['project']}`",
        f"- **MCP Port**: `8017`",
        f"- **Default Startup Map**: `/Game/_AnimBuild/Hub/L_CleanDistillHub`",
        "",
        "## 1. Hard Gates Summary",
        "| Gate | Status | Key Metrics |",
        "| --- | --- | --- |",
        f"| **T0 Clean-Room Pre-Purity** | `{'PASS' if pre_ok else 'FAIL'}` | `raw_count={pp_data.get('allowed_asset_count', pp_data.get('scanned_count', pp_data.get('raw_asset_count', '-')))}`, forbidden=`{pp_data.get('forbidden_total', pp_data.get('violation_count', 0))}`, outside_BPs=`{pp_data.get('outside_animbuild_blueprint_count', 0)}` |",
        f"| **Gate 1: 9-Combo S01-S12 >=30Hz PIE** | `{'PASS' if pie_ok else 'FAIL'}` | `{pie_rep.get('pass_count', 0)}` PASS, `{pie_rep.get('fail_count', 0)}` FAIL, `{pie_rep.get('unverified_count', 0)} UNVERIFIED`, `{pie_rep.get('not_run_count', 0)} NOT_RUN`, `log_errors={pie_log_errs}` |",
        f"| **Gate 1b: All-Frame A/B Parity** | `{'PASS' if parity_ok else 'FAIL'}` | human_chars=`{sorted(human_ab.keys())}`, dog_cross_arch=`{dog_cross.get('status', '-')}` (`{dog_cross.get('pass_count', 0)}` PASS / `{dog_cross.get('fail_count', 0)}` FAIL) |",
        f"| **Gate 2: Native Purity & Firewall** | `{'PASS' if g23_ok else 'FAIL'}` | checked_BPs=`{zc.get('checked_blueprints', 0)}`, `AnimBuild*={zc.get('animbuild_graph_nodes', -1)}`, `AnimBuildLayering={zc.get('anim_build_layering_nodes', -1)}`, hotkeys=`{fh.get('violation_count', -1)}`, firewall=`{fw.get('status', '-')}` |",
        f"| **Gate 3: 100% AssetRegistry Compile Sweep** | `{'PASS' if cs.get('error_count', 1) == 0 else 'FAIL'}` | compiled=`{cs.get('compiled_count', 0)}`, `error_blueprints={cs.get('error_count', -1)}` |",
        f"| **Gate 4: Cold-Boot Log Audit** | `{'PASS' if cb_ok else 'FAIL'}` | `LoadErrors={cb_cnt.get('load_errors', -1)}`, `Blueprint failed to compile={cb_cnt.get('blueprint_failed_to_compile', -1)}`, `LogBlueprint: Error={cb_cnt.get('log_blueprint_error', -1)}` |",
        f"| **`studio-doctor` (`doctor.sh`)** | `{'PASS' if doc_ok else 'FAIL'}` | exit=`{args.doctor_rc}` `{args.doctor_summary}` |",
        "",
        "## 2. Paired All-Frame Human A/B Parity (Round A Reference vs Round B Distilled)",
    ]

    if human_ab:
        for hkey in required_humans:
            hrep = human_ab.get(hkey)
            if not hrep:
                lines.append(f"### `{hkey}` — `NOT_RUN`")
                continue
            lines.append(f"### `{hkey}` — **{hrep.get('status')}** (`{hrep.get('pass_count', 0)}` PASS, `{hrep.get('fail_count', 0)}` FAIL)")
            lines.append("| Scenario | Status | N | CtrlPitch RMSE | CamRot RMSE | KeyBone Pos RMSE (P99) | KeyBone Rot RMSE | CapZ Max | Anim Mismatch |")
            lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for sid, srep in (hrep.get("scenarios") or {}).items():
                pm = srep.get("paired_metrics") or {}
                lines.append(
                    f"| `{sid}` | **{srep.get('status')}** | {pm.get('n_frames', 0)} | "
                    f"{pm.get('e_ctrl_pitch_rmse_deg', '-')}° | {pm.get('e_cam_rot_rmse_deg', '-')}° | "
                    f"{pm.get('key_bones_pos_comp_rmse_cm', '-')} ({pm.get('key_bones_pos_comp_p99_cm', '-')}) cm | "
                    f"{pm.get('key_bones_rot_comp_rmse_deg', '-')}° | {pm.get('e_cap_z_max_cm', '-')} cm | "
                    f"{pm.get('anim_state_mismatch_rate', '-')} |"
                )
            lines.append("")
        mv_all = parity_rep.get("ab_multiview_sheets") or {k: v.get("ab_multiview_sheets", {}) for k, v in human_ab.items() if v.get("ab_multiview_sheets")}
        if mv_all:
            lines.append("### Synchronized 4-View Visual A/B Sheets (`Gate P0-G5`: Front / Side-Ortho / Back / Top-45-Iso)")
            for hkey in required_humans:
                sheets_by_sid = mv_all.get(hkey) or {}
                for sid_mv, inst_map in sorted(sheets_by_sid.items()):
                    for inst_n, spath in sorted(inst_map.items()):
                        lines.append(f"- `{hkey} / {sid_mv} / {inst_n}`: `{spath}`")
            lines.append("")
    else:
        lines.append("_No paired Human Round A vs Round B report found._")
        lines.append("")

    lines.append("## 3. 9-Combination × S01-S11 >= 30 Hz Live PIE Telemetry")
    for ckey, sdict in (pie_rep.get("results") or {}).items():
        lines.append(f"### `{ckey}`")
        lines.append("| Scenario | Status | Hz | MaxSpd 2D/3D | ActiveDBs | Checks |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for sname, res in sdict.items():
            chk = "; ".join(f"{'PASS' if c['pass'] else 'FAIL'} `{c['check']}` ({c['detail']})" for c in res.get("checks", []))
            lines.append(f"| `{sname}` | **{res['status']}** | {res['hz']} | {res['max_spd2']}/{res['max_spd3']} | {res.get('dbs', [])} | {chk} |")
        lines.append("")

    lines.extend([
        "## 4. Native Architecture Graph Evidence",
        "| AnimBlueprint | Parent Class | MotionMatching | StateMachine | LayeredBoneBlend | IK | AnimBuildNodes | Nodes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for pkg, ev in sorted((audit23.get("abp_evidence") or {}).items()):
        lines.append(
            f"| `{pkg}` | `{ev.get('parent_class')}` | {ev.get('has_mm')} | {ev.get('has_sm')} | "
            f"{ev.get('has_lbb')} | {ev.get('has_ik')} | {ev.get('animbuild_nodes', 0)} | {ev.get('node_count')} |"
        )

    lines.extend([
        "",
        "## 5. Human Playtest Controls (`L_CleanDistillHub` — Open `.uproject` and press PIE)",
        "Zero conflict with UE Editor keys (NO `F1–F12`, `` ` ``, `Escape`, or `Shift+F1` bindings).",
        "",
        "| Key | Action |",
        "| --- | --- |",
        "| `WASD` | Move / Swim forward-back-strafe |",
        "| `Mouse` | Look Yaw / Pitch |",
        "| `Shift` | Sprint / Gallop / Swim Burst |",
        "| `Space` | Jump / Traversal / Fish Ascend (+Z) |",
        "| `C` / `Left Ctrl` | Crouch / Sprint-Slide under low red beam (`Z=128 cm`) / Fish Dive (-Z) |",
        "| `RMB` | Aim / Strafe |",
        "| `7` / `8` / `9` | Switch Architecture **`GASP` / `ALS` / `ALS-GASP`** (preserves species, transform & yaw) |",
        "| `U` / `I` / `O` | Switch Species **`Human` / `Dog` / `Fish`** (safe land ↔ `SwimVolume` transition) |",
        "| `[` / `]` | Previous / Next Overlay Pose (13 Human weapons / Dog Patrol-Alert-Attack-Carry / Fish Cruise-Alert-Bite) |",
        "| `Tab` | Toggle mouse cursor to click the top UMG switcher bar (`WBP_CleanDistillHub`) |",
        "",
    ])
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"ok": overall_pass, "json": str(out_json), "md": str(out_md)}, indent=2))
    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
