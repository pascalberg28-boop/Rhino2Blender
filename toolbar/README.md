# Native toolbar gate

Actual left buttons in order (| is a separator):

MaterialLibrary | BlenderStart BlenderSync BlenderPush BlenderMaterialsPush BlenderBlocksPush | BlenderDock BlenderFloating | UVShuffle |

No right macros were linked. CLDStart and MCPStart were unused macro records, not toolbar requirements. Original light icons are private local/icons SVG files (one per alias). Check redistribution rights before release.

Start Rhino 8 in a fresh named test scheme, confirm scheme and empty document. Use Rhino's toolbar editor to create a new toolbar file and toolbar, import authorized icons and assign the aliases in order. Save/export with Rhino itself, never generate/edit RUI XML. Do not use the historical empty RUI. Close and reopen the saved file in a second clean scheme without the first scheme's overrides. Verify nine working buttons and icons, then restart twice and check startup and layout restore. Only promote an independently loadable file with user approval. If startup stalls, stop and follow docs/recovery.md.