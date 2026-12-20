"""Restore reflected Rhino instance matrices lost by the SHoP GLB writer."""

import json
import math
import os
import struct

import Rhino
import System


def _multiply(a, b):
    return [[sum(a[row][k] * b[k][col] for k in range(4))
             for col in range(4)] for row in range(4)]


_TO_GLTF = [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]
_FROM_GLTF = [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]


def _rhino_matrix(instance):
    xform = instance.InstanceXform
    return [[float(getattr(xform, "M{}{}".format(row, col)))
             for col in range(4)] for row in range(4)]


def _gltf_matrix(matrix):
    return _multiply(_multiply(_TO_GLTF, matrix), _FROM_GLTF)


def _determinant(matrix):
    a, b, c = matrix[0][:3]
    d, e, f = matrix[1][:3]
    g, h, i = matrix[2][:3]
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _node_matrix(node):
    if "matrix" in node:
        values = node["matrix"]
        return [[values[col * 4 + row] for col in range(4)] for row in range(4)]
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    scale = node.get("scale", [1, 1, 1])
    rotation = [[1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
                [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
                [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)]]
    offset = node.get("translation", [0, 0, 0])
    return [[rotation[row][col] * scale[col] for col in range(3)] + [offset[row]]
            for row in range(3)] + [[0, 0, 0, 1]]


def _near(a, b):
    return all(isinstance(a[i][j], (int, float))
               and not (math.isnan(a[i][j]) or math.isinf(a[i][j]))
               and abs(a[i][j] - b[i][j]) < 0.0005
               for i in range(3) for j in range(4))


def _broken_matches(actual, wanted):
    # SHoP's decomposition may choose any odd number of sign flips to turn
    # an improper matrix into a proper rotation. Do not guess its axis.
    for signs in ((-1, 1, 1), (1, -1, 1), (1, 1, -1), (-1, -1, -1)):
        candidate = [[wanted[row][col] * (signs[col] if col < 3 else 1)
                      for col in range(4)] for row in range(4)]
        if _near(actual, candidate):
            return True
    return False


def repair(doc, object_ids, path):
    """Repair only uniquely identified top-level reflected block nodes in-place."""
    reflected = []
    for object_id in object_ids:
        obj = doc.Objects.FindId(object_id)
        if not isinstance(obj, Rhino.DocObjects.InstanceObject):
            continue
        matrix = _rhino_matrix(obj)
        if _determinant(matrix) < -1e-8:
            reflected.append((obj.InstanceDefinition.Name, matrix))
    if not reflected:
        return 0
    with open(path, "rb") as stream:
        content = stream.read()
    if content[:4] != b"glTF" or struct.unpack_from("<I", content, 8)[0] != len(content):
        raise ValueError("Invalid SHoP GLB header")
    length, kind = struct.unpack_from("<I4s", content, 12)
    if kind != b"JSON" or length + 20 > len(content):
        raise ValueError("Invalid SHoP GLB JSON")
    data = json.loads(content[20:20 + length].decode("utf-8"))
    nodes = data.get("nodes", [])
    parents = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            parents[child] = index
    used = set()
    already_correct = 0
    skipped = 0
    for name, rhino_matrix in reflected:
        wanted = _gltf_matrix(rhino_matrix)
        matches = []
        correct = []
        for index, node in enumerate(nodes):
            if index in used or node.get("extras", {}).get("instanceOf") != name:
                continue
            parent = parents.get(index)
            if any(nodes[ancestor].get("extras", {}).get("instanceOf")
                   for ancestor in _ancestors(parent, parents)):
                continue
            try:
                actual = _node_matrix(node)
            except (TypeError, ValueError, IndexError, OverflowError):
                # The Blender importer handles invalid SHoP transforms
                # separately; do not let one break every reflected instance.
                continue
            if _near(actual, wanted):
                correct.append(index)
            elif _broken_matches(actual, wanted):
                matches.append(index)
        if len(matches) + len(correct) != 1:
            skipped += 1
            continue
        if correct:
            used.add(correct[0])
            already_correct += 1
            continue
        index = matches[0]
        used.add(index)
        node = nodes[index]
        for key in ("translation", "rotation", "scale"):
            node.pop(key, None)
        node["matrix"] = [wanted[row][col] for col in range(4) for row in range(4)]
    if already_correct == len(used):
        if skipped:
            print("BlenderSync: WARNING: {} reflected instances ambiguous; unchanged".format(skipped))
        return 0
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    tail = content[20 + length:]
    result = struct.pack("<4sII", b"glTF", 2, 20 + len(encoded) + len(tail))
    result += struct.pack("<I4s", len(encoded), b"JSON") + encoded + tail
    temporary = path + ".mirror.partial"
    try:
        with open(temporary, "wb") as stream:
            stream.write(result)
        System.IO.File.Replace(temporary, path, None)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    repaired_count = len(used) - already_correct
    print("BlenderSync: restored {} reflected block instance transforms".format(repaired_count))
    if skipped:
        print("BlenderSync: WARNING: {} reflected instances ambiguous; unchanged".format(skipped))
    return repaired_count


def _ancestors(parent, parents):
    while parent is not None:
        yield parent
        parent = parents.get(parent)