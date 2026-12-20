"""Atomic, versioned GLB transfer publishing (IronPython compatible)."""

import hashlib
import json
import os
import uuid
import shutil

PROTOCOL_VERSION = 1
PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.join(PROJECT, 'local', 'transfers')
config = os.path.join(PROJECT, 'local', 'paths.json')
if os.path.isfile(config):
    with open(config) as stream:
        ROOT = os.path.abspath(os.path.join(PROJECT, json.load(stream).get('transfers', ROOT)))


def new_transfer():
    if not os.path.isdir(ROOT):
        os.makedirs(ROOT)
    transfer_id = str(uuid.uuid4())
    directory = os.path.join(ROOT, transfer_id)
    os.makedirs(directory)
    # Rhino selects the GLB writer by the final .glb extension. The manifest,
    # published only after closing the export, is the readiness marker.
    return transfer_id, directory, os.path.join(directory, "scene.glb")


def publish(transfer_id, directory, partial_path, materials=None, mode="sync"):
    if mode not in ("sync", "push", "materials", "blocks"):
        raise ValueError("Invalid Blender transfer mode")
    manifest = {
        "protocol_version": PROTOCOL_VERSION,
        "transfer_id": transfer_id,
        "status": "ready",
        "mode": mode,
        "file": "materials.json" if mode == "materials" else "scene.glb",
    }
    if mode == "materials" and materials is None:
        raise ValueError("Material-only transfer requires materials")
    if mode != "materials":
        size = os.path.getsize(partial_path)
        if size < 12:
            raise ValueError("Exported GLB is empty or incomplete")
        with open(partial_path, "rb") as stream:
            if stream.read(4) != b"glTF":
                raise ValueError("Export is not a GLB file")
            stream.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        manifest["size"] = size
        manifest["sha256"] = digest.hexdigest()
        if mode in ("push", "blocks") or os.path.isfile(os.path.join(directory, 'instances.json')):
            for name in (("instances.json", "definitions.glb") if mode == "push"
                         else ("instances.json",)):
                supplemental = os.path.join(directory, name)
                if not os.path.isfile(supplemental):
                    if name == "instances.json":
                        raise ValueError("Missing block instance metadata")
                    continue
                digest = hashlib.sha256()
                with open(supplemental, "rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                manifest[name + "_sha256"] = digest.hexdigest()
    if materials is not None:
        material_path = os.path.join(directory, "materials.json")
        with open(material_path + ".partial", "w") as stream:
            json.dump(materials, stream, sort_keys=True)
        os.rename(material_path + ".partial", material_path)
        manifest["materials_version"] = materials["version"]
        with open(material_path, "rb") as stream:
            manifest["materials_sha256"] = hashlib.sha256(stream.read()).hexdigest()
    pending = os.path.join(directory, "manifest.partial.json")
    with open(pending, "w") as stream:
        json.dump(manifest, stream, sort_keys=True)
    os.rename(pending, os.path.join(directory, "manifest.json"))


def abort(directory):
    if os.path.isdir(directory):
        shutil.rmtree(directory)