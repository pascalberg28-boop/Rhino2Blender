"""Keep SHoP's invalid transforms from rejecting an otherwise usable GLB."""

import json
import math
import os
import struct
import tempfile


def repair(path):
    """Return (import path, temporary path); never modify the original GLB."""
    with open(path, "rb") as stream:
        content = stream.read()
    if (len(content) < 20 or content[:4] != b"glTF"
            or struct.unpack_from("<I", content, 4)[0] != 2
            or struct.unpack_from("<I", content, 8)[0] != len(content)):
        raise ValueError("Invalid GLB header")
    length, kind = struct.unpack_from("<I4s", content, 12)
    if kind != b"JSON" or length + 20 > len(content):
        raise ValueError("Invalid GLB JSON chunk")

    document = json.loads(content[20:20 + length])
    nodes = document.get("nodes", [])
    invalid = set()
    for index, node in enumerate(nodes):
        for key, size in (("translation", 3), ("rotation", 4),
                          ("scale", 3), ("matrix", 16)):
            if key not in node:
                continue
            values = node[key]
            if (not isinstance(values, list) or len(values) != size or any(
                    not isinstance(value, (int, float)) or isinstance(value, bool)
                    or not math.isfinite(value) for value in values)):
                invalid.add(index)
    if not invalid:
        return path, None

    # Keep indices stable for glTF mesh, animation and material references.
    # Neutralize the detached nodes as Blender parses every node, including
    # those that are not reachable from a scene.
    for index in invalid:
        for key in ("translation", "rotation", "scale", "matrix"):
            nodes[index].pop(key, None)
    for node in nodes:
        if "children" in node:
            node["children"] = [index for index in node["children"] if index not in invalid]
    for scene in document.get("scenes", []):
        if "nodes" in scene:
            scene["nodes"] = [index for index in scene["nodes"] if index not in invalid]

    encoded = json.dumps(document, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    tail = content[20 + length:]
    repaired = struct.pack("<4sII", b"glTF", 2, 20 + len(encoded) + len(tail))
    repaired += struct.pack("<I4s", len(encoded), b"JSON") + encoded + tail
    handle, temporary = tempfile.mkstemp(
        prefix="_rhino_sync_repaired_", suffix=".glb", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "wb") as output:
            output.write(repaired)
    except BaseException:
        os.unlink(temporary)
        raise
    print("RhinoBlenderSync: skipping {} invalid SHoP node(s): {}".format(
        len(invalid), ", ".join(nodes[i].get("name", str(i))
                                for i in sorted(invalid))))
    return temporary, temporary