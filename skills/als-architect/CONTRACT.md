# ALS architecture contract

Generated assets stay below `/Game/_AnimBuild/als/`. Curves, sync markers, state transitions, and overlay clips are authored on generated copies. The source mount is never edited.

The contract requires a real state machine and does not accept an empty helper graph, a static hotkey asset, or an unconnected extension node as completion.
