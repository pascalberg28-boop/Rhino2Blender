# Rhino2Blender

Windows source checkout for Rhino 8 and Blender 5.2.5 LTS. Migration candidate, not a validated installer. No IPD, Cline or MCP service is needed to exchange geometry. Read `manifest.json` for the target environment. Do not mix the original deployment and this checkout in the same process.

## Agent prompts

* Install: “Read skills/rhino2blender-install/SKILL.md. Inventory and back up this machine, then stage in isolated profiles. Stop before replacing any existing installation.”
* Update: “Follow skills/rhino2blender-update/SKILL.md for the specified reviewed revision; report conflicts before switching.”
* Check: “Follow skills/rhino2blender-validate/SKILL.md. Report pass, fail or not tested with evidence per gate.”

Use a trusted local checkout. Run `python -B tools/configure.py` under Python 3.12 and `python -B -m unittest discover -s tests -v` from its root. See `docs/recovery.md` before deployment. `local/paths.json` holds executable paths. Both hosts use the checkout's `local/transfers` (dedicated disposable queue, consumed after success). Only `assets/materials` is trusted for local textures. Existing Rhino documents may still reference old absolute texture paths: relink in copies before testing. Keep user-owned material and plant libraries outside Git.

`BlenderSync` replaces **all** contents of RHINO SYNC; `BlenderPush` adds selections. Keep authored content under PERMANENT. `BlenderMaterialsPush` updates materials, `BlenderBlocksPush` updates block definitions. `BlenderStart`, `BlenderDock` and `BlenderFloating` coordinate windows; `MaterialLibrary` and `UVShuffle` are separate Rhino utilities.

Sync and both geometry pushes use Rhino placements, mesh UVs and slot assignments; existing identified Blender shaders are retained. The block definition name determines update scope. Only MaterialsPush explicitly edits existing supported Principled inputs. Use the paired Rhino and Blender code together and restart both hosts after an update. The import hooks target Blender 5.2's bundled glTF importer; retest before changing Blender versions.

Load the native `toolbar/Rhino2Blender.rui` following [toolbar setup](toolbar/README.md). All nine button icons are embedded and also supplied in `toolbar/icons`. No private workspace is required.

Not shipped: third-party packages, startup scene, UI profile overrides, executable binaries, scene assets or credentials. In a clean Blender scene run `tools/blender_collections.py` to add missing collection branches without saving. No asset library is required for installation. Validate the toolbar and template locally. Never distribute vendor assets without permission.