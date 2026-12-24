"""AnimLoco Studio unified multi-port CLI.

Supports isolated Unreal Editor MCP ports ``8011..8029`` (never default port
``8000``). Every editor start/stop/status operation matches strictly on
``-ModelContextProtocolPort=<PORT>``. Every C++ plugin build delegates to
``safe_ubt_build.py`` under ``D:\\AnmationBP\\_distill\\.locks\\ubt_compile.lock``
with ``-Module=AnimBuildRuntime -Module=AnimBuildEditor``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Sequence


PROJECT_ID = "03-als-full"
DEFAULT_PORT = 8013
ALLOWED_PORTS = (8013, 8023)
ANIMLOCO_PORT_MIN = 8011
ANIMLOCO_PORT_MAX = 8029
ANIMLOCO_PORT = 8017
ANIMLOCO_ENGINE = Path(os.environ.get("ANIMLOCO_ENGINE", r"D:\UE_5.8"))
SCRIPT_DIR = Path(__file__).resolve().parent
LAUNCH_EDITOR = SCRIPT_DIR.parent / "als-reconstruction" / "scripts" / "pipeline" / "launch_editor.py"
UBT_BUILDER = SCRIPT_DIR / "safe_ubt_build.py"
PLUGIN_SYNCER = SCRIPT_DIR / "sync_animloco_plugin.py"
GOLDEN_EXTRACTOR = SCRIPT_DIR / "extract_v4_golden.py"
PLUGIN_CORE_DIR = SCRIPT_DIR.parent / "unreal-plugins" / "AnimLoco" / "Content" / "Python"


class Project03Error(ValueError):
    """Invalid project 03 CLI input."""


class AnimLocoCliError(ValueError):
    """Invalid AnimLoco Studio CLI input."""


def validate_port(port: int = DEFAULT_PORT) -> int:
    try:
        value = int(port)
    except (TypeError, ValueError) as exc:
        raise Project03Error("project 03 MCP port must be an integer") from exc
    if value not in ALLOWED_PORTS:
        raise Project03Error("project 03 requires exclusive MCP port 8013 or comparison port 8023")
    return value


def validate_animloco_port(port: int = ANIMLOCO_PORT) -> int:
    """Validate an isolated AnimLoco MCP port in the allowed 8011..8029 range."""
    try:
        value = int(port)
    except (TypeError, ValueError) as exc:
        raise AnimLocoCliError("AnimLoco MCP port must be an integer") from exc
    if value == 8000 or not (ANIMLOCO_PORT_MIN <= value <= ANIMLOCO_PORT_MAX):
        raise AnimLocoCliError(
            f"AnimLoco requires an isolated MCP port in {ANIMLOCO_PORT_MIN}..{ANIMLOCO_PORT_MAX} (got {value}; port 8000 is forbidden)"
        )
    return value


def resolve_project(value: str | Path) -> Path:
    path = Path(value).expanduser().resolve()
    if path.is_file():
        if path.suffix.lower() != ".uproject":
            raise Project03Error(f"project is not a .uproject file: {path}")
        return path
    if not path.is_dir():
        raise Project03Error(f"project directory does not exist: {path}")
    preferred = path / f"{path.name}.uproject"
    if preferred.is_file():
        return preferred
    candidates = sorted(path.glob("*.uproject"))
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise Project03Error(f"no .uproject file found in {path}")
    raise Project03Error(f"multiple .uproject files found in {path}; pass the file explicitly")


def endpoint(port: int, *, legacy: bool = False) -> str:
    if legacy:
        validate_port(port)
    else:
        validate_animloco_port(port)
    return f"http://127.0.0.1:{int(port)}/mcp"


def _editor_guard():
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import editor_port_Guard

    return editor_port_Guard


def _modern_project(value: str | Path) -> Path:
    try:
        return resolve_project(value)
    except Project03Error as exc:
        raise AnimLocoCliError(str(exc)) from exc


def _load_schema():
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    from recipes import schema

    return schema


def _load_plugin_core():
    if str(PLUGIN_CORE_DIR) not in sys.path:
        sys.path.insert(0, str(PLUGIN_CORE_DIR))
    from animloco.core import classify_anims, creature_synth, gate_audit, profile_rig

    return profile_rig, classify_anims, creature_synth, gate_audit


def _modern_deploy_plugin(args: argparse.Namespace) -> int:
    project = _modern_project(args.project)
    host_dir = project.parent
    mode_flag = "--copy" if args.copy else "--junction"
    command = [sys.executable, str(PLUGIN_SYNCER), "--hosts", str(host_dir), mode_flag]
    if args.plugins:
        command.extend(["--plugins", *args.plugins])
    if args.dry_run:
        print(json.dumps({"project": str(project), "host": str(host_dir), "mode": mode_flag, "command": command}, indent=2))
        return 0
    return _run(command)


def _modern_editor(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    guard = _editor_guard()
    project = _modern_project(args.project) if getattr(args, "project", None) else None
    if args.editor_action == "status":
        processes = guard.find_editor_processes(port=port, project=str(project) if project else None)
        payload = {
            "port": port,
            "running": bool(processes),
            "processes": [process.__dict__ for process in processes],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if processes else 1
    if args.editor_action == "stop":
        stopped = guard.stop_editor(port=port, project=str(project) if project else None)
        print(json.dumps({"port": port, "stopped": stopped}, indent=2))
        return 0
    if project is None:
        raise AnimLocoCliError("editor start requires --project")
    engine = Path(args.engine or ANIMLOCO_ENGINE)
    if args.dry_run:
        command = guard.build_editor_command(str(engine), str(project), port, args.extra_arg)
        print(json.dumps({"project": str(project), "port": port, "command": command}, indent=2))
        return 0
    pid = guard.start_editor(
        engine=str(engine), project=str(project), port=port,
        extra_args=args.extra_arg, wait_seconds=args.wait,
    )
    print(json.dumps({"port": port, "pid": pid, "project": str(project)}, indent=2))
    return 0


def _modern_build_plugin(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project)
    command = [
        sys.executable,
        str(UBT_BUILDER),
        "--project", str(project),
        "--engine", str(args.engine or ANIMLOCO_ENGINE),
        "--port", str(port),
        "--module", "AnimBuildRuntime",
        "--module", "AnimBuildEditor",
    ]
    if args.dry_run:
        print(json.dumps({"project": str(project), "port": port, "command": command}, indent=2))
        return 0
    return _run(command)


def _modern_scaffold(args: argparse.Namespace) -> int:
    source = _modern_project(args.source)
    destination = Path(args.destination).expanduser().resolve()
    output = destination / f"{destination.name}.uproject"
    if args.dry_run:
        print(json.dumps({"source": str(source), "destination": str(destination), "copy": [".uproject", "Config"], "target": str(output)}, indent=2))
        return 0
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, output)
    config = source.parent / "Config"
    if config.is_dir():
        shutil.copytree(config, destination / "Config", dirs_exist_ok=True)
    print(json.dumps({"project": str(output), "copied": [".uproject", "Config"]}, indent=2))
    return 0


def _modern_intake(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project) if args.project else None
    out_path = Path(args.out).expanduser().resolve()
    if args.dry_run:
        print(json.dumps({
            "project": str(project) if project else None,
            "port": port,
            "url": endpoint(port),
            "skeleton": args.skeleton,
            "anim_roots": args.anim_roots,
            "out": str(out_path),
        }, ensure_ascii=False, indent=2))
        return 0
    intake_script = SCRIPT_DIR / "intake" / "intake.py"
    out_dir = out_path.parent if out_path.suffix.lower() == ".json" else out_path
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(intake_script), "--url", endpoint(port), "--roots", args.anim_roots, "--out", str(out_dir)]
    if args.offline:
        command = [sys.executable, str(intake_script), "--offline", str(args.offline)]
    rc = _run(command)
    if rc != 0:
        return rc
    profiles_file = out_dir / "profiles.json"
    manifest_file = out_dir / "manifest.json"
    if profiles_file.is_file() and manifest_file.is_file():
        profile_rig, classify_anims, _synth, _audit = _load_plugin_core()
        profs = json.loads(profiles_file.read_text(encoding="utf-8")).get("profiles") or []
        anims = json.loads(manifest_file.read_text(encoding="utf-8")).get("anims") or []
        selected = profs[0] if (args.skeleton in ("AUTO", "", None) and profs) else next(
            (p for p in profs if p.get("path") == args.skeleton), profs[0] if profs else {}
        )
        pairing = classify_anims.build_pairing_manifest(selected, anims)
        target_file = out_path if out_path.suffix.lower() == ".json" else (out_dir / "pairing-manifest.json")
        target_file.write_text(json.dumps(pairing, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"pairing_manifest": str(target_file), "morphology": pairing.get("morphology")}, ensure_ascii=False, indent=2))
    return 0


def _modern_distill(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project)
    if args.script:
        command = [sys.executable, str(SCRIPT_DIR / "run_editor.py"), str(args.script), "--url", endpoint(port), "--may-write", "/Game/_AnimBuild/"]
        if args.params:
            command.extend(["--params", args.params])
        if args.dry_run:
            print(json.dumps({"arch": args.arch, "project": str(project), "port": port, "command": command}, indent=2))
            return 0
        return _run(command)
    payload = {
        "schema": "animloco.recipe/1",
        "architecture": args.arch,
        "port": port,
        "url": endpoint(port),
        "project": str(project),
        "rig_slots": {
            "propulsion_root": "@propulsion.root",
            "propulsion_body": "@propulsion.body",
            "propulsion_tips": "@propulsion.limb[*].tip",
            "overlay_root": "@overlay.root",
            "aim_head": "@aim.head",
        },
        "clips": [
            "@clip(role=idle)",
            "@clip(role=loop, gait=walk)",
            "@clip(role=loop, gait=run)",
            "@clip(role=start)",
            "@clip(role=stop)",
        ],
    }
    schema = _load_schema()
    schema.validate_recipe({k: payload[k] for k in ("schema", "architecture", "rig_slots", "clips")})
    out_recipe = Path(args.out_recipe).expanduser().resolve() if args.out_recipe else None
    if args.dry_run or not out_recipe:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    clean = {k: payload[k] for k in ("schema", "architecture", "rig_slots", "clips")}
    out_recipe.parent.mkdir(parents=True, exist_ok=True)
    out_recipe.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"arch": args.arch, "recipe": str(out_recipe), "port": port}, ensure_ascii=False, indent=2))
    return 0


def _modern_reconstruct(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project)
    schema = _load_schema()
    recipe = schema.load_recipe(args.recipe)
    pairing_data = json.loads(Path(args.pairing).expanduser().resolve().read_text(encoding="utf-8"))
    pairing = schema.validate_pairing_manifest(pairing_data)
    if args.arch and recipe.get("architecture") != args.arch:
        raise AnimLocoCliError(f"recipe architecture {recipe.get('architecture')!r} does not match --arch {args.arch!r}")
    if not str(args.target_root).startswith("/Game/_AnimBuild/"):
        raise AnimLocoCliError(f"--target-root must reside under /Game/_AnimBuild/, got {args.target_root}")
    plan = {
        "architecture": args.arch,
        "project": str(project),
        "port": port,
        "url": endpoint(port),
        "morphology": pairing.get("morphology"),
        "target_root": args.target_root,
        "recipe_path": str(Path(args.recipe).expanduser().resolve()),
        "pairing_path": str(Path(args.pairing).expanduser().resolve()),
        "recipe_clips": recipe.get("clips"),
        "paired_clip_count": len(pairing.get("clips") or []),
    }
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    if args.dry_run or not args.script:
        return 0
    command = [
        sys.executable, str(SCRIPT_DIR / "run_editor.py"), str(args.script),
        "--url", endpoint(port), "--may-write", args.target_root,
        "--params", json.dumps(plan, ensure_ascii=False),
    ]
    return _run(command)


def _modern_extend(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project)
    schema = _load_schema()
    spec_data = json.loads(Path(args.spec).expanduser().resolve().read_text(encoding="utf-8"))
    spec = schema.validate_extension_spec(spec_data)
    if not str(args.target_root).startswith("/Game/_AnimBuild/"):
        raise AnimLocoCliError(f"--target-root must reside under /Game/_AnimBuild/, got {args.target_root}")
    payload = {
        "architecture": args.arch,
        "project": str(project),
        "port": port,
        "url": endpoint(port),
        "target_root": args.target_root,
        "extension": spec.get("name"),
        "anim_roots": args.anim_roots,
        "clips": spec.get("clips"),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.dry_run or not args.script:
        return 0
    command = [
        sys.executable, str(SCRIPT_DIR / "run_editor.py"), str(args.script),
        "--url", endpoint(port), "--may-write", args.target_root,
        "--params", json.dumps(payload, ensure_ascii=False),
    ]
    return _run(command)


def _modern_bootstrap_clean_hub(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    dest = Path(args.destination).expanduser().resolve()
    ext_dog = getattr(args, "external_dog_dir", None)
    ext_fish = getattr(args, "external_fish_dir", None)
    summary = {
        "destination": str(dest),
        "port": port,
        "url": endpoint(port),
        "with_dog_and_fish": bool(args.with_dog_and_fish),
        "synthetic_species": [
            sp for sp, ext in (("dog", ext_dog), ("fish", ext_fish))
            if args.with_dog_and_fish and not ext
        ],
        "external_dog_dir": str(ext_dog) if ext_dog else None,
        "external_fish_dir": str(ext_fish) if ext_fish else None,
    }
    if args.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    if args.source:
        src = _modern_project(args.source)
        shutil.copy2(src, dest / f"{dest.name}.uproject")
        if (src.parent / "Config").is_dir():
            shutil.copytree(src.parent / "Config", dest / "Config", dirs_exist_ok=True)
    if args.with_dog_and_fish:
        profile_rig, classify_anims, creature_synth, _audit = _load_plugin_core()
        synth_dir = dest / "SyntheticManifests"
        synth_dir.mkdir(parents=True, exist_ok=True)
        for sp, ext_dir in (("dog", ext_dog), ("fish", ext_fish)):
            if ext_dir:
                summary.setdefault("external_imports_pending", {})[sp] = str(Path(ext_dir).expanduser().resolve())
                continue
            spec = creature_synth.synthesize_creature_spec(f"{sp}_stage4")
            prof = profile_rig.profile_skeleton(spec["skeleton"])
            clips = [classify_anims.classify_anim(c, prof) for c in spec["clips"]]
            pairing = classify_anims.build_pairing_manifest(prof, clips, species_hint=sp)
            (synth_dir / f"{sp}-pairing-manifest.json").write_text(
                json.dumps(pairing, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (synth_dir / f"{sp}-pack-spec.json").write_text(
                json.dumps(spec, ensure_ascii=False), encoding="utf-8"
            )
    summary["status"] = "BOOTSTRAPPED"
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _modern_script_command(args: argparse.Namespace, action: str) -> int:
    port = validate_animloco_port(args.port)
    project = _modern_project(args.project)
    if not args.script:
        raise AnimLocoCliError(f"{action} requires --script for editor-side execution")
    command = [sys.executable, str(SCRIPT_DIR / "run_editor.py"), str(args.script), "--url", endpoint(port), "--may-write", "/Game/_AnimBuild/"]
    if args.params:
        command.extend(["--params", args.params])
    if args.dry_run:
        print(json.dumps({"project": str(project), "port": port, "command": command}, indent=2))
        return 0
    return _run(command)


def _modern_synthesize(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    command = [sys.executable, str(SCRIPT_DIR / "traversal_synthesizer.py"), str(args.input)]
    if args.output:
        command.extend(["--output", str(args.output)])
    if args.dry_run:
        print(json.dumps({"port": port, "command": command}, indent=2))
        return 0
    return _run(command)


def _modern_verify(args: argparse.Namespace) -> int:
    port = validate_animloco_port(args.port)
    report = Path(args.report).expanduser().resolve()
    result: dict[str, object] = {
        "mode": args.mode,
        "port": port,
        "report": str(report),
    }
    if getattr(args, "log", None):
        log_path = Path(args.log).expanduser().resolve()
        if log_path.is_file():
            _p, _c, _s, gate_audit = _load_plugin_core()
            result["cold_boot_audit"] = gate_audit.audit_cold_boot_log(log_path.read_text(encoding="utf-8", errors="replace"))
    if not report.is_file():
        result["status"] = "UNTESTED"
        result["error"] = "report does not exist"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    try:
        payload = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result["status"] = "FAIL"
        result["error"] = str(exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    status = str(payload.get("status", payload.get("result", "UNTESTED"))).upper() if isinstance(payload, dict) else "UNTESTED"
    cb = result.get("cold_boot_audit")
    if isinstance(cb, dict) and cb.get("status") == "FAIL":
        status = "FAIL"
    result["status"] = status
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if status == "PASS" else 1


def endpoint_ready(port: int, timeout: float = 1.0) -> bool:
    """Check the MCP initialize endpoint without creating a session."""
    url = endpoint(port, legacy=True)
    request = urllib.request.Request(
        url,
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "project03-probe", "version": "1"}},
            }
        ).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _run(command: Sequence[str], *, json_output: bool = False) -> int:
    if json_output:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        payload = {"command": list(command), "returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return completed.returncode
    return subprocess.run(command, check=False).returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="animloco", description="AnimLoco Studio multi-port CLI (ports 8011..8029)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="MCP port (legacy 8013/8023; AnimLoco 8011..8029)")
    sub = parser.add_subparsers(dest="command", required=True)

    # Legacy project-03 commands
    status = sub.add_parser("status", help="probe the project 03 MCP endpoint")
    status.add_argument("--port", dest="port", type=int, default=argparse.SUPPRESS)
    status.add_argument("--json", action="store_true")

    launch = sub.add_parser("launch", help="start UnrealEditor with project 03 MCP settings")
    launch.add_argument("--port", dest="port", type=int, default=argparse.SUPPRESS)
    launch.add_argument("project", type=Path)
    launch.add_argument("--wait", action="store_true")
    launch.add_argument("--build-cache", action="store_true")
    launch.add_argument("--map")
    launch.add_argument("--lock", type=Path, help="compile lock path, default <project>/Saved/ALSR/compile.lock")
    launch.add_argument("--dry-run", action="store_true")

    build = sub.add_parser("build", help="run UBT under the per-project compile lock")
    build.add_argument("--port", dest="port", type=int, default=argparse.SUPPRESS)
    build.add_argument("project", type=Path)
    build.add_argument("--target")
    build.add_argument("--ubt")
    build.add_argument("--lock", type=Path)
    build.add_argument("--host-lock", type=Path)
    build.add_argument("--stale-after", type=float, default=6 * 60 * 60)
    build.add_argument("--wait-seconds", type=float, default=45 * 60)
    build.add_argument("--poll-seconds", type=float, default=5)
    build.add_argument("--break-stale", action="store_true")
    build.add_argument("--dry-run", action="store_true")
    build.add_argument("--json", action="store_true")

    # Modern multi-port AnimLoco commands
    deploy = sub.add_parser("deploy-plugin", help="deploy AnimLoco plugin to a host project (--copy or --junction)")
    deploy.add_argument("--project", required=True, type=Path)
    deploy_mode = deploy.add_mutually_exclusive_group()
    deploy_mode.add_argument("--copy", action="store_true", default=True)
    deploy_mode.add_argument("--junction", dest="copy", action="store_false")
    deploy.add_argument("--plugins", nargs="*", default=["AnimLoco"])
    deploy.add_argument("--dry-run", action="store_true")

    editor = sub.add_parser("editor", help="start, stop, or inspect an isolated editor on ports 8011..8029")
    editor_sub = editor.add_subparsers(dest="editor_action", required=True)
    editor_start = editor_sub.add_parser("start")
    editor_start.add_argument("--project", required=True, type=Path)
    editor_start.add_argument("--engine", type=Path)
    editor_start.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    editor_start.add_argument("--extra-arg", action="append", default=[])
    editor_start.add_argument("--wait", type=float, default=0.0)
    editor_start.add_argument("--dry-run", action="store_true")
    for action in ("stop", "status"):
        editor_action = editor_sub.add_parser(action)
        editor_action.add_argument("--project", type=Path)
        editor_action.add_argument("--port", type=int, default=ANIMLOCO_PORT)

    build_plugin = sub.add_parser("build-plugin", help="module-scoped locked AnimBuildRuntime/AnimBuildEditor build")
    build_plugin.add_argument("--project", required=True, type=Path)
    build_plugin.add_argument("--engine", type=Path)
    build_plugin.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    build_plugin.add_argument("--dry-run", action="store_true")

    intake = sub.add_parser("intake", help="geometry + kinematics scan emitting pairing-manifest.json")
    intake.add_argument("--project", type=Path)
    intake.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    intake.add_argument("--skeleton", default="AUTO")
    intake.add_argument("--anim-roots", default="/Game/RawAnims")
    intake.add_argument("--out", required=True, type=Path)
    intake.add_argument("--offline", type=Path)
    intake.add_argument("--dry-run", action="store_true")

    distill = sub.add_parser("distill", help="distill a zero-path-coupling universal recipe")
    distill.add_argument("--arch", choices=("gasp", "als", "als-gasp"), default="gasp")
    distill.add_argument("--project", required=True, type=Path)
    distill.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    distill.add_argument("--out-recipe", type=Path)
    distill.add_argument("--script", type=Path)
    distill.add_argument("--params", default="{}")
    distill.add_argument("--dry-run", action="store_true")

    reconstruct = sub.add_parser("reconstruct", help="reconstruct native animation architecture from recipe + pairing manifest")
    reconstruct.add_argument("--arch", choices=("gasp", "als", "als-gasp"), required=True)
    reconstruct.add_argument("--project", required=True, type=Path)
    reconstruct.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    reconstruct.add_argument("--recipe", required=True, type=Path)
    reconstruct.add_argument("--pairing", required=True, type=Path)
    reconstruct.add_argument("--target-root", required=True)
    reconstruct.add_argument("--script", type=Path)
    reconstruct.add_argument("--dry-run", action="store_true")

    extend = sub.add_parser("extend", help="incrementally inject a native capability extension (e.g. ALS Slide)")
    extend.add_argument("--arch", choices=("gasp", "als", "als-gasp"), required=True)
    extend.add_argument("--project", required=True, type=Path)
    extend.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    extend.add_argument("--target-root", required=True)
    extend.add_argument("--spec", required=True, type=Path)
    extend.add_argument("--anim-roots", default="")
    extend.add_argument("--script", type=Path)
    extend.add_argument("--dry-run", action="store_true")

    bootstrap = sub.add_parser("bootstrap-clean-hub", help="initialize a clean hub project + synthetic dog/fish manifests")
    bootstrap.add_argument("--destination", required=True, type=Path)
    bootstrap.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    bootstrap.add_argument("--source", type=Path)
    bootstrap.add_argument("--with-dog-and-fish", action="store_true")
    bootstrap.add_argument("--external-dog-dir", type=Path, help="optional directory of external quadruped FBX/raw assets overriding SK_CleanDog synthesis")
    bootstrap.add_argument("--external-fish-dir", type=Path, help="optional directory of external aquatic FBX/raw assets overriding SK_CleanFish synthesis")
    bootstrap.add_argument("--dry-run", action="store_true")

    scaffold = sub.add_parser("scaffold-sandbox", help="create a pure-blueprint sandbox shell from a source project")
    scaffold.add_argument("--source", required=True, type=Path)
    scaffold.add_argument("--destination", required=True, type=Path)
    scaffold.add_argument("--dry-run", action="store_true")

    inject = sub.add_parser("inject-combo", help="run an AnimLoco editor-side inject-combo script")
    inject.add_argument("--project", required=True, type=Path)
    inject.add_argument("--script", required=True, type=Path)
    inject.add_argument("--params", default="{}")
    inject.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    inject.add_argument("--dry-run", action="store_true")

    synthesize = sub.add_parser("synthesize", help="synthesize traversal geometry offline")
    synthesize.add_argument("input", type=Path)
    synthesize.add_argument("--output", type=Path)
    synthesize.add_argument("--port", type=int, default=ANIMLOCO_PORT)
    synthesize.add_argument("--dry-run", action="store_true")

    verify = sub.add_parser("verify", help="run verification gate or inspect a saved AnimLoco report")
    verify.add_argument("--mode", choices=("ab-parity", "clean-matrix", "full-gate"), default="full-gate")
    verify.add_argument("--project", type=Path)
    verify.add_argument("--report", required=True, type=Path)
    verify.add_argument("--log", type=Path)
    verify.add_argument("--port", type=int, default=ANIMLOCO_PORT)

    golden = sub.add_parser("golden", aliases=["manifest"], help="extract the v4 golden manifest")
    golden.add_argument("--port", dest="port", type=int, default=argparse.SUPPRESS)
    golden.add_argument("--output", "-o", type=Path)
    golden.add_argument("--check", type=Path)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    try:
        dispatch = {
            "deploy-plugin": _modern_deploy_plugin,
            "editor": _modern_editor,
            "build-plugin": _modern_build_plugin,
            "intake": _modern_intake,
            "distill": _modern_distill,
            "reconstruct": _modern_reconstruct,
            "extend": _modern_extend,
            "bootstrap-clean-hub": _modern_bootstrap_clean_hub,
            "scaffold-sandbox": _modern_scaffold,
            "synthesize": _modern_synthesize,
            "verify": _modern_verify,
        }
        if args.command in dispatch:
            return dispatch[args.command](args)
        if args.command == "inject-combo":
            return _modern_script_command(args, args.command)
        validate_port(args.port)
        if args.command == "status":
            ready = endpoint_ready(args.port)
            data = {"project": PROJECT_ID, "port": args.port, "url": endpoint(args.port, legacy=True), "ready": ready}
            if args.json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(f"project 03 MCP {'ready' if ready else 'not ready'} on {data['url']}")
            return 0 if ready else 1
        if args.command in {"golden", "manifest"}:
            command = [sys.executable, str(GOLDEN_EXTRACTOR)]
            if args.output:
                command.extend(["--output", str(args.output)])
            if args.check:
                command.extend(["--check", str(args.check)])
            return _run(command)
        project = resolve_project(args.project)
        if args.command == "launch":
            lock_path = args.lock.expanduser().resolve() if args.lock else project.parent / "Saved" / "ALSR" / "compile.lock"
            if lock_path.exists():
                raise Project03Error(f"compile lock exists at {lock_path}; wait for UBT or clear it with safe_ubt_build.py --break-stale")
            command = [sys.executable, str(LAUNCH_EDITOR), str(project), str(args.port)]
            if args.wait:
                command.append("--wait")
            if args.build_cache:
                command.append("--build-cache")
            if args.map:
                command.append(f"--map={args.map}")
            if args.dry_run:
                print(json.dumps({"project": str(project), "port": args.port, "command": command}, indent=2))
                return 0
            if endpoint_ready(args.port):
                raise Project03Error(f"MCP endpoint already answers on port {args.port}")
            return _run(command)
        command = [sys.executable, str(UBT_BUILDER), str(project)]
        if args.target:
            command.extend(["--target", args.target])
        if args.ubt:
            command.extend(["--ubt", args.ubt])
        if args.lock:
            command.extend(["--lock", str(args.lock)])
        if args.host_lock:
            command.extend(["--host-lock", str(args.host_lock)])
        command.extend(["--stale-after", str(args.stale_after)])
        command.extend(["--wait-seconds", str(args.wait_seconds), "--poll-seconds", str(args.poll_seconds)])
        if args.break_stale:
            command.append("--break-stale")
        if args.dry_run:
            command.append("--dry-run")
        if args.json:
            command.append("--json")
        command.extend(extra)
        return _run(command)
    except (Project03Error, AnimLocoCliError, ValueError) as exc:
        parser.error(str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
