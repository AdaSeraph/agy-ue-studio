"""Stage 0 (In-Editor): Import pure external Slide FBX from _distill/supplied/fbx and retarget onto ALS_Mannequin_Skeleton.

Produces zero-dependency AnimSequences under /Game/_AnimBuild/DistilledALS/Extensions/Slide/:
  - AS_Slide_Into
  - AS_Slide_Loop
  - AS_Slide_Exit_Crouch
"""
import json
import os
import unreal

P = PARAMS
TARGET_ROOT = P["target_root"].rstrip("/")
if not TARGET_ROOT.startswith("/Game/_AnimBuild/"):
    raise RuntimeError(f"Refusing to write outside /Game/_AnimBuild/: {TARGET_ROOT}")

SLIDE_DIR = f"{TARGET_ROOT}/Extensions/Slide"
SRC_IMPORT_DIR = f"{SLIDE_DIR}/ImportSrc"
TARGET_SKEL_PATH = "/Game/AdvancedLocomotionV4/CharacterAssets/MannequinSkeleton/ALS_Mannequin_Skeleton"
TARGET_MESH_PATH = "/Game/AdvancedLocomotionV4/CharacterAssets/MannequinSkeleton/Meshes/AnimMan"
FBX_DIR = P.get("fbx_dir", "D:/AnmationBP/_distill/supplied/fbx")
FBX_FILES = [
    ("M_Neutral_Slide_KneesOut_Into_Lfoot.fbx", "AS_Slide_Into"),
    ("M_Neutral_Slide_KneesOut_Loop.fbx", "AS_Slide_Loop"),
    ("M_Neutral_Slide_KneesOut_Out_Idle_Crouch.fbx", "AS_Slide_Exit_Crouch"),
]

EA = unreal.EditorAssetLibrary
AT = unreal.AssetToolsHelpers.get_asset_tools()
target_skel = unreal.load_asset(TARGET_SKEL_PATH)
target_mesh = unreal.load_asset(TARGET_MESH_PATH)

EA.make_directory(SLIDE_DIR)
EA.make_directory(SRC_IMPORT_DIR)

# Check if we also have a UEFN skeletal mesh FBX to bind the imported animations for IKRetargeting,
# OR import directly onto target_skel with FBX retargeting / auto-skeleton creation!
def import_anim_fbx(fbx_path, dest_pkg, dest_name, skeleton=None):
    full = f"{dest_pkg}/{dest_name}"
    if EA.does_asset_exist(full):
        EA.delete_asset(full)
    task = unreal.AssetImportTask()
    task.filename = fbx_path
    task.destination_path = dest_pkg
    task.destination_name = dest_name
    task.automated = True
    task.replace_existing = True
    task.save = True
    opts = unreal.FbxImportUI()
    opts.import_mesh = False
    opts.import_textures = False
    opts.import_materials = False
    opts.import_animations = True
    opts.mesh_type_to_import = unreal.FBXImportType.FBXIT_ANIMATION
    if skeleton:
        opts.skeleton = skeleton
        opts.create_physics_asset = False
    anim_data = opts.anim_sequence_import_data
    anim_data.set_editor_property("import_meshes_in_bone_hierarchy", False)
    anim_data.set_editor_property("animation_length", unreal.FBXAnimationLengthImportType.FBXALIT_EXPORTED_TIME)
    anim_data.set_editor_property("use_default_sample_rate", True)
    task.options = opts
    AT.import_asset_tasks([task])
    imported = unreal.load_asset(full)
    return imported, [str(p) for p in task.imported_object_paths]

results = {}
# Try direct import onto ALS_Mannequin_Skeleton (UE4 Mannequin and UEFN share core bone names root/pelvis/spine_01..03/thigh_l..foot_l).
# Then measure pelvis height & foot swing at t=0.5s to verify it imported real Slide motion (NOT ref pose!).
opts_eval = unreal.AnimPoseEvaluationOptions()
opts_eval.set_editor_property("extract_root_motion", False)
opts_eval.set_editor_property("incorporate_root_motion_into_pose", True)
opts_eval.set_editor_property("should_retarget", False)

def inspect_seq_motion(seq):
    L = float(seq.get_play_length())
    p_zs, f_zs = [], []
    n = 15
    for i in range(n):
        t = L * i / max(1, n - 1)
        pose = unreal.AnimPoseExtensions.get_anim_pose_at_time(seq, t, opts_eval)
        pz = unreal.AnimPoseExtensions.get_bone_pose(pose, "pelvis", unreal.AnimPoseSpaces.WORLD).translation.z
        flz = unreal.AnimPoseExtensions.get_bone_pose(pose, "foot_l", unreal.AnimPoseSpaces.WORLD).translation.z
        p_zs.append(round(float(pz), 2))
        f_zs.append(round(float(flz), 2))
    return {"length": round(L, 3), "pelvis_z_min": min(p_zs), "pelvis_z_max": max(p_zs), "foot_l_z_range": round(max(f_zs) - min(f_zs), 2), "pelvis_z_samples": p_zs[:5] + p_zs[-3:]}

for fname, dst_name in FBX_FILES:
    fbx_p = os.path.join(FBX_DIR, fname).replace("\\", "/")
    if not os.path.isfile(fbx_p):
        results[dst_name] = {"ok": False, "error": f"Missing FBX: {fbx_p}"}
        continue
    try:
        seq, paths = import_anim_fbx(fbx_p, SLIDE_DIR, dst_name, skeleton=target_skel)
        if seq and isinstance(seq, unreal.AnimSequence):
            seq.set_editor_property("enable_root_motion", False)
            seq.set_editor_property("force_root_lock", True)
            EA.save_asset(f"{SLIDE_DIR}/{dst_name}", only_if_is_dirty=False)
            results[dst_name] = {"ok": True, "path": f"{SLIDE_DIR}/{dst_name}", "motion": inspect_seq_motion(seq), "imported_paths": paths}
        else:
            results[dst_name] = {"ok": False, "error": f"Imported asset not AnimSequence: {seq}", "imported_paths": paths}
    except Exception as exc:
        results[dst_name] = {"ok": False, "error": str(exc)}

# If Loop imported cleanly and has real slide pose (pelvis_z < 65cm), also check if we need a trimmed crisp 1.1s slide clip
# from Into/Loop for responsive gameplay!
print(json.dumps({"ok": all(v.get("ok") for v in results.values()), "slide_dir": SLIDE_DIR, "results": results}, indent=2))
