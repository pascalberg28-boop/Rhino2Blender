"""Browse ambientCG and import downloaded ZIPs as native Rhino PBR materials."""

import ntpath
import hashlib
import os
import shutil
import scriptcontext as sc
import System
import uuid
import zipfile
import Eto.Drawing as drawing
import Eto.Forms as forms
from Microsoft.Web.WebView2.Core import CoreWebView2DownloadState
from Rhino import RhinoApp, RhinoDoc, Render
from Rhino.UI import RhinoEtoApp


WINDOW_KEY = "MaterialLibrary.ambientCG.window"
HANDLER_KEY = "MaterialLibrary.ambientCG.download_handler"
QUEUE_KEY = "MaterialLibrary.ambientCG.import_queue"
REFRESH_TIMER_KEY = "MaterialLibrary.ambientCG.refresh_timer"
# Increment when the download/import callbacks change: existing Eto windows
# retain their Python callback objects even after this script is run again.
CODE_VERSION = 2
URL = "https://ambientcg.com/"
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOAD_DIR = os.path.join(PROJECT, 'local', 'downloads')
LIBRARY_DIR = os.path.join(PROJECT, 'assets', 'materials')
TEXTURE_DIR = os.path.join(LIBRARY_DIR, "Texturen")
NOTE_PREFIX = "MaterialLibrary-ID:"
TEXTURE_SLOTS = (
    ("Color", "PbrBaseColor", False),
    ("Roughness", "PbrRoughness", True),
    ("Displacement", "PbrDisplacement", True),
    ("NormalGL", "Bump", True),
    ("AmbientOcclusion", "PbrAmbientOcclusion", True),
    ("Metalness", "PbrMetallic", True),
    ("Metallic", "PbrMetallic", True),
    ("Opacity", "PbrOpacity", True),
    ("Emission", "PbrEmission", False),
)


def material_identifier(material):
    for line in (material.Notes or "").splitlines():
        if line.startswith(NOTE_PREFIX):
            return line[len(NOTE_PREFIX):]
    return None


def document_has_material(doc, material_id):
    for material in doc.RenderMaterials:
        identifier = material_identifier(material)
        if identifier == material_id or (identifier is None and material.Name == material_id):
            return True
    return False


def attach_identifier(material, material_id):
    identifier = material_identifier(material)
    if identifier and identifier != material_id:
        raise ValueError("RMTL-Kennung stimmt nicht mit dem Dateinamen überein")
    if identifier is None:
        notes = (material.Notes or "").rstrip()
        material.Notes = (notes + "\n" if notes else "") + NOTE_PREFIX + material_id
    if material_identifier(material) != material_id:
        raise RuntimeError("Materialkennung konnte nicht gespeichert werden")


def create_pbr_from_zip(material_id, zip_path):
    """Build the native PBR used in the isolated ZIP-to-RMTL test."""
    texture_dir = os.path.join(TEXTURE_DIR, material_id)
    os.makedirs(texture_dir, exist_ok=True)
    material = Render.RenderContentType.NewContentFromTypeId(Render.ContentUuids.PhysicallyBasedMaterialType)
    if material is None:
        raise RuntimeError("Rhino konnte kein natives PBR-Material erzeugen")
    material.Name = material_id
    attach_identifier(material, material_id)
    with zipfile.ZipFile(zip_path) as archive:
        # Ignore thumbnails, alternative DX normal maps and non-texture assets.
        images = {os.path.splitext(os.path.basename(name))[0]: name
                  for name in archive.namelist()
                  if not name.endswith("/") and os.path.splitext(name)[1].lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".exr")
                  and os.path.basename(name).startswith(material_id + "_")}
        used_slots = set()
        for suffix, slot_name, linear in TEXTURE_SLOTS:
            name = images.get(material_id + "_" + suffix)
            if name is None or slot_name in used_slots:
                continue
            filename = os.path.basename(name)
            destination = os.path.join(texture_dir, filename)
            if not os.path.isfile(destination):
                with archive.open(name) as source, open(destination, "xb") as target:
                    shutil.copyfileobj(source, target)
            texture = Render.RenderContentType.NewContentFromTypeId(Render.ContentUuids.BitmapTextureType)
            if texture is None or not texture.SetParameter("filename", destination):
                raise RuntimeError("Bitmap-Textur konnte nicht erzeugt werden: " + filename)
            if linear and not texture.SetParameter("treat-as-linear", True):
                raise RuntimeError("Linearer Texturmodus fehlgeschlagen: " + filename)
            slot = material.TextureChildSlotName(getattr(Render.RenderMaterial.StandardChildSlots, slot_name))
            if not material.SetChild(texture, slot):
                raise RuntimeError("Texturkanal konnte nicht belegt werden: " + slot_name)
            material.SetChildSlotOn(slot, True, Render.RenderContent.ChangeContexts.Program)
            used_slots.add(slot_name)
    if "PbrBaseColor" not in used_slots:
        raise RuntimeError("ZIP enthält keine Base-Color-Textur für " + material_id)
    return material, len(used_slots)


def ensure_permanent_textures(material, material_id, zip_path):
    """Keep live project references valid after the temporary ZIP is removed."""
    texture_dir = os.path.join(TEXTURE_DIR, material_id)
    os.makedirs(texture_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        members = {os.path.basename(name): name for name in archive.namelist()
                   if not name.endswith("/")}
        for texture in iter_textures(material):
            filename = os.path.basename(texture.Filename)
            if filename not in members:
                raise RuntimeError("ZIP enthält die RMTL-Textur nicht: " + filename)
            destination = os.path.join(texture_dir, filename)
            if not os.path.isfile(destination):
                with archive.open(members[filename]) as source, open(destination, "xb") as target:
                    shutil.copyfileobj(source, target)
            if not os.path.isfile(destination):
                raise RuntimeError("Permanente Textur fehlt: " + destination)
            with archive.open(members[filename]) as source, open(destination, "rb") as target:
                source_hash = hashlib.sha256()
                target_hash = hashlib.sha256()
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    source_hash.update(block)
                for block in iter(lambda: target.read(1024 * 1024), b""):
                    target_hash.update(block)
            if source_hash.digest() != target_hash.digest():
                raise RuntimeError("Vorhandene permanente Textur unterscheidet sich von der ZIP: " + destination)
            if os.path.normcase(os.path.abspath(texture.Filename)) != os.path.normcase(os.path.abspath(destination)):
                if not texture.SetParameter("filename", destination):
                    raise RuntimeError("Texturreferenz konnte nicht aktualisiert werden: " + filename)
            if not os.path.isfile(texture.Filename):
                raise RuntimeError("Texturreferenz verweist auf fehlende Datei: " + texture.Filename)


def iter_textures(material):
    child = material.FirstChild
    while child is not None:
        if isinstance(child, Render.RenderTexture):
            yield child
        child = child.NextSibling


def validate_material(material, material_id, expected_textures=None):
    if material is None or not isinstance(material, Render.RenderMaterial):
        raise RuntimeError("RMTL enthält kein Render-Material")
    if material.TypeId != Render.ContentUuids.PhysicallyBasedMaterialType:
        raise RuntimeError("RMTL enthält kein natives PBR-Material")
    attach_identifier(material, material_id)
    textures = list(iter_textures(material))
    if not textures or (expected_textures is not None and len(textures) != expected_textures):
        raise RuntimeError("Texturkanäle fehlen in der RMTL")
    for texture in textures:
        if not list(texture.GetEmbeddedFilesList()):
            raise RuntimeError("RMTL enthält eine nicht eingebettete Textur: " + texture.Filename)
    return textures


def cleanup_download(zip_path):
    folder = os.path.dirname(os.path.abspath(zip_path))
    if os.path.dirname(folder) != os.path.abspath(DOWNLOAD_DIR) or len(os.path.basename(folder)) != 32:
        raise RuntimeError("Unsicherer Downloadordner; Bereinigung verweigert: " + folder)
    uuid.UUID(hex=os.path.basename(folder))
    if os.path.basename(zip_path) not in os.listdir(folder):
        raise RuntimeError("ZIP nicht im erwarteten Downloadordner")
    shutil.rmtree(folder)


def process_completed_download(material_id, file_path, document_serial):
    """Process one download in its original Rhino document on the UI thread."""
    if not RhinoApp.IsOnMainThread:
        raise RuntimeError("Materialimport muss im Rhino-UI-Thread laufen")
    if not material_id or material_id in (".", "..") or os.path.basename(material_id) != material_id or ntpath.basename(material_id) != material_id:
        raise ValueError("Ungültige Materialkennung")
    if os.path.basename(file_path) != material_id + ".zip":
        raise ValueError("ZIP-Dateiname und Materialkennung stimmen nicht überein")
    doc = next((d for d in RhinoDoc.OpenDocuments() if d.RuntimeSerialNumber == document_serial), None)
    if doc is None or doc.IsClosing:
        raise RuntimeError("Zugehöriges Rhino-Dokument ist geschlossen; ZIP bleibt erhalten")
    if not os.path.isfile(file_path):
        raise RuntimeError("ZIP-Datei fehlt: " + file_path)
    if document_has_material(doc, material_id):
        RhinoApp.WriteLine("Material already exists in this project.")
        cleanup_download(file_path)
        RhinoApp.WriteLine("MaterialLibrary: Duplikat {} – temporärer Download entfernt.".format(material_id))
        return "C"

    library_path = os.path.join(LIBRARY_DIR, material_id + ".rmtl")
    if os.path.isfile(library_path):
        material = Render.RenderContent.LoadFromFile(library_path)
        validate_material(material, material_id)
        ensure_permanent_textures(material, material_id, file_path)
        case = "B"
    else:
        os.makedirs(LIBRARY_DIR, exist_ok=True)
        source, count = create_pbr_from_zip(material_id, file_path)
        # Save to a unique file first; hard-link publication refuses to overwrite a
        # material another process may have added in the meantime.
        staging = os.path.join(LIBRARY_DIR, "." + material_id + "-" + uuid.uuid4().hex + ".rmtl")
        try:
            if not source.SaveToFile(staging, Render.RenderContent.EmbedFilesChoice.AlwaysEmbed):
                raise RuntimeError("Speichern der eingebetteten RMTL fehlgeschlagen")
            saved = Render.RenderContent.LoadFromFile(staging)
            validate_material(saved, material_id, count)
            try:
                os.link(staging, library_path)
            except FileExistsError:
                # Another process won the race; never overwrite its RMTL.
                pass
        finally:
            if os.path.exists(staging):
                os.unlink(staging)
        material = Render.RenderContent.LoadFromFile(library_path)
        validate_material(material, material_id)
        ensure_permanent_textures(material, material_id, file_path)
        case = "A"

    # Notes on legacy RMTLs are added only to the project copy; library files
    # must never be silently rewritten.
    if document_has_material(doc, material_id):
        raise RuntimeError("Projektduplikat während des Imports erkannt; ZIP bleibt erhalten")
    if not doc.RenderMaterials.Add(material):
        raise RuntimeError("Material konnte dem Rhino-Dokument nicht hinzugefügt werden")
    inserted = doc.RenderMaterials.Find(material.Id)
    if inserted is None or material_identifier(inserted) != material_id:
        raise RuntimeError("Importierte Materialkennung ist nicht in der Materialtabelle lesbar")
    validate_material(inserted, material_id)
    for texture in iter_textures(inserted):
        if not os.path.isfile(texture.Filename):
            raise RuntimeError("Projektmaterial verliert nach Bereinigung eine Textur: " + texture.Filename)
    cleanup_download(file_path)
    RhinoApp.WriteLine("MaterialLibrary: Fall {} – {} importiert ({}).".format(case, material_id, library_path))
    return case


class ImportQueue(object):
    code_version = CODE_VERSION

    def __init__(self):
        self.pending = []
        self.scheduled = False
        self.running = False

    def enqueue(self, material_id, file_path, document_serial):
        self.pending.append((material_id, file_path, document_serial))
        if not self.scheduled:
            self.scheduled = True
            forms.Application.Instance.AsyncInvoke(System.Action(self.drain))

    def drain(self):
        if self.running:
            return
        self.running = True
        try:
            while self.pending:
                material_id, file_path, serial = self.pending.pop(0)
                try:
                    process_completed_download(material_id, file_path, serial)
                except Exception as error:
                    RhinoApp.WriteLine("MaterialLibrary: Importfehler {}: {}. ZIP bleibt erhalten: {}".format(
                        material_id, error, file_path))
        finally:
            self.running = False
            self.scheduled = False
            if self.pending:
                self.scheduled = True
                forms.Application.Instance.AsyncInvoke(System.Action(self.drain))


def get_import_queue():
    if QUEUE_KEY not in sc.sticky:
        sc.sticky[QUEUE_KEY] = ImportQueue()
    return sc.sticky[QUEUE_KEY]


class DownloadHandler(object):
    code_version = CODE_VERSION

    def __init__(self, form):
        self.form = form
        self.control = form.Content.Handler.Control
        self.core = None
        self.transfers = {}
        self.closed_callback = self.on_form_closed
        form.Closed += self.closed_callback
        # Subscribe before navigating: WebView2 initialization may be asynchronous.
        self.initialized_callback = self.on_initialized
        self.start_callback = self.on_download_starting
        self.control.CoreWebView2InitializationCompleted += self.initialized_callback
        self.attach_core()

    def attach_core(self):
        core = self.control.CoreWebView2
        if core is not None and (self.core is None or not core.Equals(self.core)):
            if self.core is not None:
                self.core.DownloadStarting -= self.start_callback
            self.core = core
            self.core.DownloadStarting += self.start_callback

    def on_initialized(self, sender, event):
        if event.IsSuccess:
            self.attach_core()
        else:
            RhinoApp.WriteLine("MaterialLibrary: WebView2 konnte nicht initialisiert werden: {}".format(event.InitializationException))

    def on_download_starting(self, sender, event):
        # ResultFilePath is WebView2's proposed filename, not a URL to parse.
        filename = ntpath.basename(event.ResultFilePath)
        if not filename.lower().endswith(".zip") or not filename[:-4]:
            return
        if filename in (".", "..") or ntpath.basename(filename) != filename:
            return

        try:
            os.makedirs(DOWNLOAD_DIR, exist_ok=True)
            # A separate directory prevents WebView2 from overwriting an existing ZIP.
            while True:
                download_dir = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex)
                try:
                    os.mkdir(download_dir)
                    break
                except FileExistsError:
                    continue

            file_path = os.path.join(download_dir, filename)
            material_id = filename[:-4]
            document = RhinoDoc.ActiveDoc
            if document is None:
                raise RuntimeError("Kein aktives Rhino-Dokument beim Downloadstart")
            document_serial = document.RuntimeSerialNumber
            operation = event.DownloadOperation

            def on_state_changed(sender, args):
                if operation.State == CoreWebView2DownloadState.Completed:
                    operation.StateChanged -= on_state_changed
                    self.transfers.pop(operation, None)
                    if os.path.isfile(file_path):
                        get_import_queue().enqueue(material_id, file_path, document_serial)
                    else:
                        RhinoApp.WriteLine("MaterialLibrary: ZIP abgeschlossen, Datei fehlt: {}".format(file_path))
                elif operation.State == CoreWebView2DownloadState.Interrupted:
                    operation.StateChanged -= on_state_changed
                    self.transfers.pop(operation, None)
                    RhinoApp.WriteLine("MaterialLibrary: ZIP-Download unterbrochen: {}".format(filename))

            event.ResultFilePath = file_path
            self.transfers[operation] = on_state_changed
            operation.StateChanged += on_state_changed
            event.Handled = True
        except Exception as error:
            RhinoApp.WriteLine("MaterialLibrary: Downloadumleitung fehlgeschlagen: {}".format(error))

    def detach(self):
        self.control.CoreWebView2InitializationCompleted -= self.initialized_callback
        if self.core is not None:
            self.core.DownloadStarting -= self.start_callback
            self.core = None

    def replace(self):
        """Unsubscribe the old handler without closing the browser window."""
        if self.transfers:
            raise RuntimeError("Ein Download läuft noch")
        self.form.Closed -= self.closed_callback
        self.detach()

    def on_form_closed(self, sender, event):
        if sc.sticky.get(HANDLER_KEY) is self:
            sc.sticky.pop(HANDLER_KEY, None)
        self.detach()


def refresh_existing_window(form):
    """Replace stale callbacks only after all older downloads have finished."""
    handler = sc.sticky.get(HANDLER_KEY)
    queue = sc.sticky.get(QUEUE_KEY)
    busy = (handler is not None and bool(handler.transfers)) or (
        queue is not None and (queue.running or queue.pending or queue.scheduled))
    if busy:
        if REFRESH_TIMER_KEY not in sc.sticky:
            timer = forms.UITimer()
            timer.Interval = 0.5

            def on_tick(sender, event):
                if not form.Visible:
                    timer.Stop()
                    sc.sticky.pop(REFRESH_TIMER_KEY, None)
                elif not refresh_existing_window(form):
                    return
                else:
                    timer.Stop()
                    sc.sticky.pop(REFRESH_TIMER_KEY, None)

            timer.Tick += on_tick
            sc.sticky[REFRESH_TIMER_KEY] = timer
            timer.Start()
            RhinoApp.WriteLine("MaterialLibrary: laufenden Download abwarten; Import-Handler wird danach aktualisiert.")
        return False

    if handler is not None and getattr(handler, "code_version", None) != CODE_VERSION:
        # Older handlers have no replace() method, but carry the same callback
        # and detach() fields; remove both subscriptions before installing ours.
        if hasattr(handler, "replace"):
            handler.replace()
        else:
            handler.form.Closed -= handler.closed_callback
            handler.detach()
        sc.sticky.pop(HANDLER_KEY, None)
    if queue is not None and getattr(queue, "code_version", None) != CODE_VERSION:
        sc.sticky.pop(QUEUE_KEY, None)
    if HANDLER_KEY not in sc.sticky:
        sc.sticky[HANDLER_KEY] = DownloadHandler(form)
        RhinoApp.WriteLine("MaterialLibrary: Download-Handler aktualisiert.")
    return True


def open_material_library():
    existing = sc.sticky.get(WINDOW_KEY)
    if existing is not None:
        if existing.Visible:
            refresh_existing_window(existing)
            existing.WindowState = forms.WindowState.Normal
            existing.BringToFront()
            return existing
        sc.sticky.pop(WINDOW_KEY, None)

    form = forms.Form()
    form.Owner = RhinoEtoApp.MainWindowForDocument(sc.doc)
    form.Title = "Material Library - ambientCG"
    form.ClientSize = drawing.Size(1100, 750)
    form.MinimumSize = drawing.Size(480, 360)
    form.Resizable = True

    browser = forms.WebView()
    form.Content = browser

    def on_closed(sender, event):
        if sc.sticky.get(WINDOW_KEY) is form:
            sc.sticky.pop(WINDOW_KEY, None)

    form.Closed += on_closed
    sc.sticky[WINDOW_KEY] = form
    try:
        sc.sticky[HANDLER_KEY] = DownloadHandler(form)
        form.Show()
        browser.Url = System.Uri(URL)
    except Exception:
        sc.sticky.pop(WINDOW_KEY, None)
        form.Close()
        raise
    return form


if __name__ == "__main__":
    open_material_library()