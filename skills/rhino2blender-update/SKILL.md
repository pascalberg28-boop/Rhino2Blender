---
name: rhino2blender-update
description: Stage a reviewed Rhino2Blender revision and roll back failed validation.
---

Include UI layouts, overrides and loaded RUI paths in backups. Validate `toolbar/Rhino2Blender.rui` and `toolbar/icons` per toolbar/README.md. Switch the RUI path with the aliases in both layouts, never loading duplicate library IDs; restore both on rollback.

1. Resolve repository two levels above. Read docs/recovery.md. Record HEAD, branch, remote, dirty and ignored state. Never reset, clean or stash user work. Confirm the trusted target revision and review diff including manifest, skills, add-on entry points and protocol compatibility. Do not pull into a live checkout.
2. Back up both hosts, queue state and machine paths with verified hashes. Stage a detached git worktree at the approved revision. Configure it using the install skill with a new private queue and disposable profiles. Never bring pending transfers across revisions or mix host versions. Preserve licensed resources and reconcile config keys individually. No automatic MCP or vendor upgrades.
3. Run validation. On failure keep original bindings, report failing revision and preserve evidence. On success obtain approval, drain the old queue, close both hosts normally and switch alias paths, search path, controller and add-on junction together. Do not remove the previous checkout. Restart and revalidate. On regression restore old bindings and configuration per recovery guide.