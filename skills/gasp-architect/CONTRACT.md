# GASP architecture contract

Generated assets stay below `/Game/_AnimBuild/gasp/`. Source assets remain read-only. A mutating editor call must be live and save a package. Dry runs describe a call and are diagnostic only.

The base graph is native Motion Matching with trajectory generation, PoseHistory, BlendStack sample steering, root and stride/orientation warping, foot placement, leg IK, and MotionWarping traversal. A report may be accepted only when every requested gate has a concrete result.
