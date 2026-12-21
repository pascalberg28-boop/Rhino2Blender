---
name: rhino2blender-validate
description: Validate portable paths, SHoP exports, Blender synchronization and recovery without touching production geometry.
---

Resolve checkout two levels above. Record revision, host versions and evidence per gate as PASS, FAIL or NOT TESTED. Never infer live compatibility from a manifest. Use an isolated queue, disposable scenes and confirmed test slot only.

1. Run `python -B -m unittest discover -s tests -v`. Invoke configured Blender with `--background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_smoke.py`. Check exit and PASS marker. These do not prove actual GLB interoperability.
2. Verify active package files, both resolved transfer roots and no old script shadowing. Confirm agent connections separately. Check enabled add-ons, exact collection parents, layouts, startup and device. An empty asset library is valid. Test a small render using disposable geometry.
3. Inspect native and SHoP export GUID protection and loaded state after restart. Export an asymmetric block twice, one mirrored, plus nested layer and PBR object with known metadata, using the actual generic _-Export command into a new GLB. Verify writer provenance through loaded modules and generator or exporter diagnostics. Inspect GLB mesh reuse, transforms and metadata plus instances.json from push. Confirm original selection and objects survive. Fail ambiguous provenance.
4. Sync twice, push additions, edit one material and one block definition separately. Verify instance counts, transforms, normals, textures, material IDs, unrelated objects and PERMANENT invariants. Test invalid payload rejection and single consumer locking. Confirm no need for MCP during sync.
5. Test BlenderStart once and duplicate refusal, dock, resize, float, close, restart, canceled layout restore and no orphan controller. Follow toolbar/README.md restart checks. Repeat on a second clean machine with different user and checkout path. Report missing licensed resources and untested steps; never promote on partial evidence.

## Toolbar

Require the native toolbar test to pass. In Rhino compare the loaded RUI path and both GUIDs with manifest.json. Verify each of the nine icons and aliases in both layouts after restart; do not infer UI success from the file test.

## Repeated imports

In a disposable meter-based test scheme, capture the same six top-level blocks with nested and reflected instances via all four aliases. Stop automatic consumption first. Copy each complete checked transfer to a private fixture folder under its mode (sync, push, blocks, materials). Use only textured mesh blocks; select all six for both pushes. Run factory Blender with `--background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_regression.py -- FIXTURE` using absolute paths. Require stable image and material identities through ten syncs, UV and slot restoration on existing instances during both pushes, identical signed world matrices and stable repeated MaterialsPush. Inspect warnings separately. Neither fixture nor report belongs in Git.

## Optional paired comparison

In each disposable queue stage one ready push with neutral definitions and instance metadata from the same small fixture. Run factory Blender separately per implementation with `--background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_compare.py -- ADDONS_PARENT QUEUE` using absolute paths. Compare the two private comparison.json reports. A match proves parity only for measured quantities, not image fidelity. Compare negative determinants against Rhino independently: both legacy and migrated Sync can lose reflections. Check packed image growth on repeated imports. Never run this harness on a live queue.
