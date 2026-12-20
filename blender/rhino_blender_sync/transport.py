"""Versioned file transport, validation, and atomic status updates."""

import hashlib
import json
import os
import shutil
from contextlib import contextmanager

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
if not os.path.isfile(os.path.join(PROJECT, 'manifest.json')):
    raise RuntimeError('Link the add-on directory to the Rhino2Blender checkout, do not copy it')
ROOT = os.path.join(PROJECT, 'local', 'transfers')
config = os.path.join(PROJECT, 'local', 'paths.json')
PREVIOUS_LIBRARY = None
if os.path.isfile(config):
    with open(config, encoding='utf-8') as stream:
        settings = json.load(stream)
        ROOT = os.path.abspath(os.path.join(PROJECT, settings.get('transfers', ROOT)))
        PREVIOUS_LIBRARY = settings.get('previous_material_library')
VERSION = 1


def material_path(filename):
    """Map a former prefix without reading any files outside the current library."""
    if not os.path.isabs(filename):
        return None
    library = os.path.realpath(os.path.join(PROJECT, 'assets', 'materials'))
    path = os.path.abspath(filename)
    if PREVIOUS_LIBRARY and os.path.isabs(PREVIOUS_LIBRARY):
        try:
            suffix = os.path.relpath(path, PREVIOUS_LIBRARY)
        except ValueError:
            pass  # Different drives.
        else:
            if suffix.split(os.sep)[0] != os.pardir:
                path = os.path.join(library, suffix)
    path = os.path.realpath(path)
    try:
        if os.path.normcase(os.path.commonpath((library, path))) == os.path.normcase(library):
            return path
    except ValueError:
        pass
    return None


@contextmanager
def claim(directory):
    """Atomically reserve a transfer across multiple Blender processes."""
    lock = os.path.join(directory, "import.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    try:
        os.close(fd)
        yield True
    finally:
        if os.path.isdir(directory) and os.path.isfile(lock):
            os.remove(lock)


def ready_transfers():
    if not os.path.isdir(ROOT):
        return
    for name in sorted(os.listdir(ROOT)):
        directory = os.path.join(ROOT, name)
        if not os.path.isdir(directory):
            continue
        path = os.path.join(directory, "manifest.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as stream:
                manifest = json.load(stream)
            if (manifest.get("status") == "ready"
                    and manifest.get("protocol_version") == VERSION
                    and manifest.get("transfer_id") == name
                    and manifest.get("file") == (
                        "materials.json" if manifest.get("mode") == "materials" else "scene.glb")):
                yield directory, manifest
        except (OSError, ValueError):
            continue


def validate(directory, manifest):
    mode = manifest.get("mode", "sync")
    if mode not in ("sync", "push", "materials", "blocks"):
        raise ValueError("Unsupported Blender transfer mode")
    path = os.path.join(directory, "scene.glb")
    if mode != "materials":
        if not os.path.isfile(path) or os.path.getsize(path) != manifest["size"]:
            raise ValueError("GLB size does not match manifest")
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            if stream.read(4) != b"glTF":
                raise ValueError("Invalid GLB header")
            stream.seek(0)
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != manifest["sha256"]:
            raise ValueError("GLB checksum does not match manifest")
        for name in ("instances.json", "definitions.glb"):
            expected = manifest.get(name + "_sha256")
            if expected is None:
                if os.path.exists(os.path.join(directory, name)):
                    raise ValueError('Unverified transfer file: ' + name)
                continue
            supplemental = os.path.join(directory, name)
            digest = hashlib.sha256()
            with open(supplemental, "rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(name + " checksum does not match manifest")
        if mode == "blocks" and "instances.json_sha256" not in manifest:
            raise ValueError("Block transfer lacks instance metadata checksum")
    if mode == "materials" or "materials_version" in manifest:
        if manifest.get("materials_version") not in (2, 3):
            raise ValueError("Unsupported materials version")
        material_path = os.path.join(directory, "materials.json")
        with open(material_path, "rb") as stream:
            if hashlib.sha256(stream.read()).hexdigest() != manifest.get("materials_sha256"):
                raise ValueError("Materials checksum does not match manifest")
    return os.path.join(directory, "materials.json") if mode == "materials" else path


def status(directory, manifest, value, error=None):
    manifest["status"] = value
    if error is not None:
        manifest["error"] = str(error)
    tmp = os.path.join(directory, "manifest.update.json")
    with open(tmp, "w", encoding="utf-8") as stream:
        json.dump(manifest, stream, sort_keys=True)
    os.replace(tmp, os.path.join(directory, "manifest.json"))


def cleanup(directory):
    shutil.rmtree(directory)