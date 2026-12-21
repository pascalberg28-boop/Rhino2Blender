# Native toolbar gate

Actual left buttons in order (| is a separator):

MaterialLibrary | BlenderStart BlenderSync BlenderPush BlenderMaterialsPush BlenderBlocksPush | BlenderDock BlenderFloating | UVShuffle |

No right macros are linked. CLDStart and MCPStart are unused macro records, not requirements. The nine SVGs in `icons` match the embedded button images; no separate import is required.

1. Back up the current UI per `docs/recovery.md`. Run `python -B -m unittest discover -s tests -p test_toolbar.py` from checkout. Confirm the nine aliases per install skill in an isolated Rhino 8 scheme.
2. Resolve `toolbar/Rhino2Blender.rui` from the permanent checkout. Open it in Rhino's toolbar manager. Reuse an existing matching library; never load the same GUID twice. Resolve stale references before switching paths. Do not rebuild, edit RUI XML or use the empty legacy file.
3. Show **Rendering Pipeline** in the existing container in **00 General** and **01 BlenderDock**. If missing, add the toolbar to the intended container. Save each layout without changing unrelated panels. Check the library path and both IDs against `manifest.json`.
4. Repeat in a clean scheme without overrides. Verify nine visible icons and working buttons on disposable data, switch layouts and restart twice. Report untested steps. If startup stalls, stop and follow `docs/recovery.md`.