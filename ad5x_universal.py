# /// script
# requires-python = ">=3.12"
# dependencies = ["zeroconf>=0.148,<0.155"]
# [tool.orcaslicer.plugin]
# name = "AD5X Universal"
# description = "AD5X discovery, IFS printing and the Brasa monitoring tab."
# author = "Danilo Monteiro"
# version = "0.2.6"
# type = "printer-connection"
# ///
"""Local LAN agent with an optional check for plugin releases.

Protocol references: OrcaSlicer v2.5.3 Flashforge.cpp and PrinterAgent API.
Flashforge upload uses logical tool IDs and one-based IFS slots. Moonraker
uploads receive explicitly remapped physical T commands. Neutral AD5X markers
allow a single slicing preset to produce firmware-specific start/end commands.
"""
import base64
import codecs
import hashlib
import http.client
import io
import ipaddress
import json
import os
import pathlib
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

try:
    import orca
except ImportError:  # Pure protocol tests do not need the embedded application.
    orca = None

# The import machinery otherwise opens anonymous descriptors to cache these
# modules. Orca cannot associate those writes with a file permission.
previous_cache_setting = sys.dont_write_bytecode
try:
    sys.dont_write_bytecode = True
    codecs.lookup("idna")
    from zeroconf import (
        DNSQuestionType, InterfaceChoice, IPVersion,
        ServiceBrowser, ServiceStateChange, Zeroconf,
    )
except ImportError:
    Zeroconf = None
finally:
    sys.dont_write_bytecode = previous_cache_setting

AGENT_ID = "ad5x_universal"
VERSION = "0.2.6"
CONFIG = pathlib.Path(__file__).with_name("printers.json")
PANEL = pathlib.Path(__file__).with_name("brasa.html")
PANEL_HTML = None  # Replaced by build_package.py in the installable package.
TIMELINE_FILE = pathlib.Path(__file__).with_name("print-timelines.json")
BRASA_SERVICE = "_brasa-ad5x._tcp.local."
DISCOVERY_SOCKETS = ("('0.0.0.0', 0)", "('224.0.0.251', 5353)")
RELEASE_REPO = "https://github.com/dmonteirosouza/ad5x-universal"
RELEASE_API = "https://api.github.com/repos/dmonteirosouza/ad5x-universal/releases/latest"
PACKAGE_NAME = "ad5x_universal.py"
PACKAGE_LIMIT = 2 * 1024 * 1024


def plugin_data():
    """Keep settings beside the installation so Orca can replace the package."""
    root = CONFIG.parent.parent / ".ad5x-universal"
    root.mkdir(mode=0o700, exist_ok=True)
    for legacy in (CONFIG, TIMELINE_FILE):
        destination = root / legacy.name
        if legacy.is_file() and not destination.exists():
            write_atomic(destination, legacy.read_bytes())
    return root


def write_atomic(destination, data):
    temporary = destination.with_name("." + destination.name + "-" + uuid.uuid4().hex)
    try:
        temporary.write_bytes(data)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def release_version(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{1,6}\.\d{1,6}\.\d{1,6}", text):
        raise ValueError("Invalid release version")
    return tuple(map(int, text.split(".")))


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if (req.full_url.startswith(RELEASE_REPO + "/releases/download/")
                and url.scheme == "https"
                and url.netloc in ("release-assets.githubusercontent.com", "objects.githubusercontent.com")):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def release_read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "AD5X-Universal/" + VERSION})
    with urllib.request.build_opener(ReleaseRedirect()).open(request, timeout=8) as response:
        data = response.read(PACKAGE_LIMIT + 1)
    if len(data) > PACKAGE_LIMIT:
        raise ValueError("Release response too large")
    return data


def offered_release():
    try:
        release = json.loads(release_read(RELEASE_API))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return "unpublished", None
        raise
    if release.get("draft") or release.get("prerelease"):
        return "unpublished", None
    tag = release["tag_name"]
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("Invalid release tag")
    version = tag[1:]
    if release_version(version) <= release_version(VERSION):
        return "current", None
    url = f"{RELEASE_REPO}/releases/download/{tag}/{PACKAGE_NAME}"
    for asset in release["assets"]:
        digest, size = asset.get("digest"), asset.get("size")
        if (asset.get("name") == PACKAGE_NAME and asset.get("browser_download_url") == url
                and isinstance(digest, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
                and type(size) is int and 0 < size <= PACKAGE_LIMIT):
            return "available", (version, url, digest[7:], size)
    return "missing_package", None


class PluginUpdates:
    def __init__(self, root, legacy=False):
        self.root = root
        self.lock = threading.Lock()
        self.preference = root / "check-releases"
        self.checked = False
        self.offer = None
        self.legacy = legacy
        self.state = {"status": "idle", "installed": VERSION}

    def status(self):
        with self.lock:
            return dict(self.state)

    def check(self, manual=False):
        with self.lock:
            if self.state["status"] in ("checking", "downloading", "downloaded"):
                return
            if not manual and (self.checked or not self.preference.is_file()):
                return
            self.checked = True
            self.offer = None
            self.start("checking", self.check_release)

    def download(self, version):
        with self.lock:
            if (not self.offer or version != self.offer[0]
                    or self.state["status"] not in ("available", "download_error")):
                return
            self.start("downloading", self.download_package, self.offer)

    def start(self, status, operation, *args):
        self.state = {**self.state, "status": status}
        try:
            threading.Thread(target=operation, args=args, daemon=True,
                             name="AD5X plugin update").start()
        except (OSError, RuntimeError):
            self.state = {**self.state, "status": "download_error" if args else "check_error"}

    def check_release(self):
        try:
            status, offer = offered_release()
            if not self.preference.is_file():
                write_atomic(self.preference, b"1\n")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            status, offer = "check_error", None
        with self.lock:
            self.offer = offer
            self.state = {"status": status, "installed": VERSION,
                          "version": offer[0] if offer else None}

    def download_package(self, offer):
        version, url, checksum, size = offer
        try:
            data = release_read(url)
            if len(data) != size or hashlib.sha256(data).hexdigest() != checksum:
                raise ValueError("Invalid package checksum")
            header = data.split(b"# ///", 2)[1:2]
            marker = f'# version = "{version}"'.encode()
            metadata = header[0].splitlines() if header else []
            if marker not in metadata or b'# name = "AD5X Universal"' not in metadata:
                raise ValueError("Package version differs from the release")
            folder = self.root / f"update-{version}"
            folder.mkdir(mode=0o700, exist_ok=True)
            package = folder / PACKAGE_NAME
            write_atomic(package, data)
            state = {"status": "downloaded", "path": str(package), "legacy": self.legacy}
        except (OSError, ValueError):
            state = {"status": "download_error"}
        with self.lock:
            self.state = {**self.state, **state}


def orca_job_directory():
    """The macOS OrcaSlicer temporary model folder, excluding the rest of TMPDIR."""
    temp = os.environ.get("TMPDIR")
    if sys.platform != "darwin" or not temp:
        return None
    root = pathlib.Path(temp)
    if not root.is_absolute():
        return None
    return root / f"orcaslicer_{os.getuid()}" / "orcaslicer_model"


def rgb(value):
    value = str(value or "FFFFFF").lstrip("#")[:6].upper()
    if not re.fullmatch(r"[0-9A-F]{6}", value):
        raise ValueError("Cor de filamento inválida")
    return "#" + value


def request_json(printer, path, body=None, *, timeout=5, method=None):
    host = printer["host"]
    port = 8898 if printer["firmware"] == "flashforge" else 80
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://{host}:{port}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    # Local transport must never follow a redirect carrying credentials.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as response:
        result = json.load(response)
    if result.get("code", 0) != 0 or "error" in result:
        raise ValueError("Impressora recusou a solicitação")
    return result


def brasa_version(printer):
    try:
        version = request_json(printer, "/machine/kiln_os/info", timeout=2)["result"]["os_version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return version if isinstance(version, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,79}", version) else None


def webcam_url(printer, value):
    if not isinstance(value, str) or not value:
        return None
    origin = f"http://{printer['host']}"
    try:
        base = urllib.parse.urlsplit(origin)
        url = urllib.parse.urlsplit(urllib.parse.urljoin(origin + '/', value))
        if (url.scheme != base.scheme or url.netloc != base.netloc
                or not url.path.startswith('/') or url.fragment
                or urllib.parse.unquote(url.path).lower().split('/', 2)[1] == 'screen'):
            return None
        return url.geturl()
    except (ValueError, IndexError):
        return None


def chamber_camera(printer, *, timeout=2, preferred=None, require_snapshot=False):
    webcams = request_json(printer, '/server/webcams/list', timeout=timeout)['result']['webcams']
    for camera in sorted(webcams, key=lambda item: item.get('name') != preferred):
        service = camera.get('service')
        name = str(camera.get('name') or '')
        if (not camera.get('enabled') or service == 'iframe'
                or name.strip().lower() == 'screen'):
            continue
        stream = (webcam_url(printer, camera.get('stream_url'))
                  if service in ('mjpegstreamer', 'mjpegstreamer-adaptive') else None)
        image = webcam_url(printer, camera.get('snapshot_url'))
        if image or stream and not require_snapshot:
            rotation = camera.get('rotation', 0)
            return {'name': name, 'stream': stream, 'snapshot': image,
                    'rotation': rotation if rotation in (0, 90, 180, 270) else 0,
                    'flip_x': bool(camera.get('flip_horizontal')),
                    'flip_y': bool(camera.get('flip_vertical'))}
    return None


def timelapse_path(name):
    if not isinstance(name, str) or '/' in name or '\\' in name:
        raise ValueError('Arquivo de timelapse inválido')
    return '/server/files/timelapse/' + urllib.parse.quote(name, safe='')


def timelapse_videos(printer, *, timeout=2):
    files = request_json(printer, '/server/files/list?root=timelapse', timeout=timeout)['result']
    local = {item['path']: item for item in files if item.get('size', 0) > 0
             and '/' not in item['path'] and '\\' not in item['path']}
    origin = f"http://{printer['host']}"
    videos = []
    for name, item in sorted(local.items(), key=lambda entry: entry[1]['modified'], reverse=True):
        if not name.lower().endswith('.mp4'):
            continue
        preview = name[:-4] + '.jpg'
        videos.append({'name': name, 'url': origin + timelapse_path(name),
                       'preview': origin + timelapse_path(preview) if preview in local else None,
                       'modified': item['modified'], 'size': item['size']})
    return videos


def remove_timelapse(printer, name, modified):
    videos = timelapse_videos(printer)
    video = next((item for item in videos if item['name'] == name and item['modified'] == modified), None)
    if video is None:
        raise ValueError('Vídeo removido ou alterado desde a seleção')
    request_json(printer, timelapse_path(name), timeout=5, method='DELETE')
    if video['preview']:
        try:
            request_json(printer, timelapse_path(name[:-4] + '.jpg'), timeout=5, method='DELETE')
        except (OSError, ValueError):
            pass  # The video was removed. A remaining thumbnail is not listed.


PRINT_STEPS = ('home', 'heat_bed', 'heat_nozzle', 'soak', 'clean', 'check_z', 'mesh', 'purge', 'layers')
HISTORY_STATES = {'RUNNING': ('in_progress',), 'PAUSE': ('in_progress',), 'FINISH': ('completed',),
                  'CANCELLED': ('cancelled',), 'FAILED': ('error', 'klippy_shutdown', 'klippy_disconnect')}


def print_phase(status):
    stats = status['print_stats']
    message = (status.get('display_status', {}).get('message') or '').lower()
    if 'heating bed and nozzle' in message:
        return ('heat_bed', 'heat_nozzle')
    names = (('homing', 'home'), ('heat soak', 'soak'), ('clean', 'clean'), ('brush', 'clean'),
             ('checking z', 'check_z'), ('bed mesh', 'mesh'), ('heating bed', 'heat_bed'),
             ('heating', 'heat_nozzle'), ('purging', 'purge'), ('loading first', 'purge'),
             ('prime line', 'purge'))
    for signal, step in names:
        if signal in message:
            return (step,)
    layer = (stats.get('info') or {}).get('current_layer')
    prime_line = status.get('gcode_macro _KILN_START_DONE', {}).get('line', -1)
    if (isinstance(layer, int) and layer > 0 or isinstance(prime_line, (int, float)) and prime_line >= 0
            or status.get('motion_report', {}).get('live_extruder_velocity', 0) > 0):
        return ('layers',)
    return ()


def print_history_key(printer, reading):
    expected = HISTORY_STATES.get(reading['job_state'])
    if not expected:
        return None
    try:
        jobs = request_json(printer, '/server/history/list?limit=1&order=desc', timeout=2)['result']['jobs']
        job = jobs[0] if jobs else {}
        if job.get('filename') != reading['filename'] or job.get('status') not in expected:
            return None
        if job['status'] != 'in_progress' and abs(job['total_duration'] - reading['elapsed_seconds']) > 3:
            return None
        if isinstance(job['job_id'], str) and type(job['start_time']) in (int, float):
            return [job['job_id'], job['start_time']]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


class PrintTimeline:
    def __init__(self, saved=None):
        self.file = self.elapsed = None
        self.started = self.state = None
        self.job = self.previous_job = None
        self.next_identity_check = 0
        self.saved = saved if isinstance(saved, dict) else {}
        self.focus = ()
        self.observed = set()

    def checkpoint(self):
        if self.job is not None:
            return {'job': self.job, 'focus': list(self.focus),
                    'observed': [step for step in PRINT_STEPS if step in self.observed]}
        return None

    def update(self, reading, printer=None):
        filename, elapsed = reading['filename'], reading.get('elapsed_seconds')
        state = reading['job_state']
        started = reading.get('started_at')
        active = started is not None or state in ('RUNNING', 'PAUSE')
        restarted = (started is not None and self.started is not None and abs(started - self.started) > .25
                     or started is not None and self.started is None and self.state in ('CANCELLED', 'FINISH', 'FAILED')
                     or elapsed is not None and self.elapsed is not None and elapsed < self.elapsed - .25)
        terminal_changed = (not active and self.started is None and self.state in HISTORY_STATES
                            and self.state not in ('RUNNING', 'PAUSE') and (state != self.state or elapsed != self.elapsed))
        if filename != self.file or restarted or terminal_changed:
            self.focus = ()
            self.observed.clear()
            self.previous_job = self.job if restarted and active and filename == self.file else None
            self.job = None
            self.next_identity_check = 0
        if state != self.state and self.job is None:
            self.next_identity_check = 0
        self.file, self.elapsed = filename, elapsed
        self.started, self.state = started, state
        if not filename:
            return []
        now = time.monotonic()
        if printer is not None and self.job is None and now >= self.next_identity_check:
            self.next_identity_check = now + 10
            job = print_history_key(printer, reading)
            if job is not None and job != self.previous_job:
                self.job = job
                if job == self.saved.get('job'):
                    observed = self.saved.get('observed')
                    if isinstance(observed, list):
                        self.observed.update(step for step in PRINT_STEPS if step in observed)
                    focus = self.saved.get('focus')
                    if not self.focus and isinstance(focus, list):
                        self.focus = tuple(step for step in PRINT_STEPS if step in focus and step in self.observed)
        if state in ('RUNNING', 'PAUSE', 'CANCELLED', 'FAILED') and reading['phase']:
            self.focus = reading['phase']
            self.observed.update(self.focus)
        if state == 'FINISH':
            self.observed.add('layers')
        if reading.get('mesh_ready'):
            self.observed.add('mesh')
        active = {'RUNNING': 'running', 'PAUSE': 'paused', 'CANCELLED': 'stopped', 'FAILED': 'failed'}.get(state)
        missing = 'unobserved' if 'layers' in self.observed else 'pending'
        return [{'step': step, 'status': active if active and step in self.focus
                 else 'done' if step in self.observed else missing} for step in PRINT_STEPS]


def snapshot(printer, *, timeout=5):
    if printer["firmware"] == "flashforge":
        d = request_json(printer, "/detail", {"serialNumber": printer["serial"], "checkCode": printer["access_code"]}, timeout=timeout)["detail"]
        slots = [{"id": int(s["slotId"]) - 1, "loaded": bool(s["hasFilament"]),
                  "material": s["materialName"], "color": rgb(s["materialColor"])}
                 for s in d.get("matlStationInfo", {}).get("slotInfos", [])]
        state = {"ready": "IDLE", "printing": "RUNNING", "busy": "PREPARE", "heating": "PREPARE", "calibrate_doing": "PREPARE", "pausing": "PAUSE", "pause": "PAUSE", "paused": "PAUSE", "completed": "FINISH", "cancel": "FAILED", "error": "FAILED"}.get(str(d["status"]).lower(), "UNKNOWN")
        return {"slots": slots, "state": state, "version": d["firmwareVersion"],
                "nozzle": d["rightTemp"], "nozzle_target": d["rightTargetTemp"],
                "bed": d["platTemp"], "bed_target": d["platTargetTemp"],
                "progress": 100 * d["printProgress"], "filename": d["printFileName"],
                "current": int(d.get("matlStationInfo", {}).get("currentSlot", 0)) - 1}
    result = request_json(
        printer,
        "/printer/objects/query?print_stats&virtual_sdcard&extruder&heater_bed"
        "&webhooks&ifs&ifs_materials&fan_generic%20fanM106=speed"
        "&display_status=progress,message&gcode_macro%20_KILN_START_DONE=line,mesh"
        "&motion_report=live_extruder_velocity&brasa_timelapse=phase",
        timeout=timeout,
    )["result"]
    d = result["status"]
    ifs = d.get("ifs", {})
    present = set(ifs.get("loaded_channels") or ()) if ifs.get("connected") else set()
    materials = d.get("ifs_materials", {}).get("slots", {})
    slots = []
    for channel in range(1, 5):
        material = materials.get(str(channel), {})
        slots.append({"id": channel - 1, "loaded": channel in present,
                      "material": material.get("type") or "",
                      "color": rgb(material.get("color")), "filament_id": material.get("filament_id") or ""})
    ps, e, b = d["print_stats"], d["extruder"], d["heater_bed"]
    layers = ps.get("info") or {}
    progress = d.get('display_status', {}).get('progress', d['virtual_sdcard']['progress'])
    elapsed = ps.get('total_duration')
    eventtime = result.get('eventtime')
    started_at = (eventtime - elapsed if ps['state'] in ('printing', 'paused')
                  and type(eventtime) in (int, float) and type(elapsed) in (int, float) else None)
    print_start = d.get('gcode_macro _KILN_START_DONE', {}).get('line', -1)
    # Brasa records the prime-line time. Exclude homing, heating and leveling
    # from the pace estimate so a slow start does not inflate the whole job.
    remaining = ((elapsed - print_start) * (1 - progress) / progress
                 if ps['state'] == 'printing' and type(elapsed) in (int, float)
                 and type(print_start) in (int, float) and 0 <= print_start <= elapsed - 60
                 and .12 <= progress < 1 else None)
    part_fan = d.get("fan_generic fanM106", {}).get("speed")
    state = {'printing': 'RUNNING', 'paused': 'PAUSE', 'complete': 'FINISH', 'standby': 'IDLE',
             'error': 'FAILED', 'cancelled': 'CANCELLED'}.get(ps['state'], 'UNKNOWN')
    if d.get('webhooks', {}).get('state', 'ready') != 'ready':
        state = 'FAILED'
    return {"slots": slots, "state": "IDLE" if state == 'CANCELLED' else state, "job_state": state,
            "phase": print_phase(d), "mesh_ready": d.get('gcode_macro _KILN_START_DONE', {}).get('mesh', -1) >= 0,
            "support_timelapse": 'brasa_timelapse' in d,
            "version": "Brasa / Kiln OS", "nozzle": e["temperature"], "nozzle_target": e["target"],
            "bed": b["temperature"], "bed_target": b["target"],
            "progress": progress * 100, "filename": ps["filename"],
            "elapsed_seconds": elapsed, "started_at": started_at,
            "remaining_seconds": remaining,
            "current_layer": layers.get("current_layer"), "total_layers": layers.get("total_layer"),
            "part_fan": round(part_fan * 100) if type(part_fan) in (int, float) and 0 <= part_fan <= 1 else None,
            "current": (ifs.get("channel") or 0) - 1 if ifs.get("connected") else -1}


def load_targets(config=None):
    try:
        return json.loads((config or CONFIG).read_text(encoding="utf-8"))["printers"]
    except FileNotFoundError:
        return []


def device_id(printer):
    return printer.get("discovery_id") or printer["host"]


def status_request(message):
    try:
        payload = json.loads(message)
        return isinstance(payload, dict) and (
            "info" in payload or payload.get("pushing", {}).get("command") in ("pushall", "start", "stop")
        )
    except (ValueError, AttributeError, TypeError):
        return False


def verify_ad5x(info):
    """An mDNS announcement is a candidate, not a compatible print destination."""
    if info.port != 80 or info.properties.get(b"model") != b"AD5X":
        return None
    ident = str(uuid.UUID(info.properties[b"uuid"].decode("ascii")))
    name = info.properties.get(b"name", b"").decode("utf-8").strip()
    for address in info.parsed_addresses():
        ip = ipaddress.ip_address(address)
        if ip.version != 4 or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            continue
        target = {"name": name[:64] or "AD5X " + ident[:6].upper(), "host": str(ip),
                  "firmware": "moonraker", "discovery_id": "brasa-" + ident}
        try:
            result = request_json(target, "/server/info", timeout=2)["result"]
            if "kiln_os" not in result.get("components", ()):
                continue
            objects = request_json(target, "/printer/objects/list", timeout=2)["result"]["objects"]
            if not {"ifs", "ifs_materials"}.issubset(objects):
                continue
            return target
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


class PrinterDirectory:
    def __init__(self, targets, timeline_path=None):
        self.manual = tuple(targets)
        self.discovered = {}
        self.readings = {}
        self.brasa_versions = {}
        self.print_timelines = {}
        self.timeline_path = timeline_path
        self.saved_timelines = {}
        if timeline_path is not None:
            try:
                saved = json.loads(timeline_path.read_text(encoding='utf-8'))
                if isinstance(saved, dict):
                    self.saved_timelines = saved
            except (OSError, ValueError):
                pass
        self.panel_media = {}
        self.media_actions = queue.SimpleQueue()
        self.media_results = {}
        self.lock = threading.RLock()
        self.worker = None
        self.agent = None
        self.panel_until = 0
        self.panel_printer = None
        self.discovery_available = None

    def targets(self):
        with self.lock:
            registered = {p["host"] for p in self.manual}
            return (*self.manual, *(p for p in self.discovered.values() if p["host"] not in registered))

    def target(self, destination):
        for printer in self.targets():
            if destination and destination in (device_id(printer), printer["host"], printer.get("id")):
                return printer
        raise ValueError("Destino AD5X não cadastrado")

    def ensure_worker(self):
        with self.lock:
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self.run, daemon=True, name="AD5X local printers")
                self.worker.start()

    def attach(self, agent, active):
        with self.lock:
            if active:
                self.agent = agent
                self.ensure_worker()
            elif self.agent is agent:
                self.agent = None

    def panel_state(self, panel_printer=None):
        with self.lock:
            now = time.monotonic()
            self.panel_until = now + 12
            targets = self.targets()
            self.panel_printer = next((p for p in targets if device_id(p) == panel_printer), None)
            if self.panel_printer is None:
                self.panel_printer = next((p for p in targets if p['firmware'] == 'moonraker'), None)
            self.ensure_worker()
            printers = []
            selected = None
            for printer in targets:
                ident = device_id(printer)
                measured = self.readings.get(ident)
                reading = measured[1] if measured and time.monotonic() - measured[0] < 15 else None
                if self.agent and self.agent.selected in (ident, printer["host"]):
                    selected = ident
                media = self.panel_media.get(printer['host']) if printer is self.panel_printer else None
                firmware_version = None
                if reading is not None:
                    if printer["firmware"] == "moonraker":
                        measured_version = self.brasa_versions.get(ident)
                        firmware_version = measured_version[1] if measured_version else None
                    else:
                        firmware_version = reading.get("version")
                # Camera descriptors and read-only status. No printer credentials.
                printers.append({"id": ident, "name": printer["name"], "firmware": printer["firmware"],
                                 "firmware_version": firmware_version,
                                 "camera": media[1] if media else None,
                                 "camera_checked": bool(media),
                                 "videos": media[2] if media else None,
                                 "videos_checked": bool(media),
                                 "seen": measured is not None, "reading": reading})
            return {"type": "printers", "printers": printers, "discovery": self.discovery_available,
                    "selected": selected, "video_removal": self.media_results.get(panel_printer)
                    if isinstance(panel_printer, str) else None}

    def queue_video_removal(self, ident, name, modified):
        if (not isinstance(ident, str) or not isinstance(name, str)
                or type(modified) not in (int, float)):
            return
        with self.lock:
            printer = self.panel_printer
            if not printer or device_id(printer) != ident or printer['firmware'] != 'moonraker':
                return
            media = self.panel_media.get(printer['host'])
            known = media and any(v['name'] == name and v['modified'] == modified for v in media[2] or [])
            if not known:
                self.media_results[ident] = {'name': name, 'status': 'error'}
                return
            if self.media_results.get(ident, {}).get('status') == 'pending':
                return
            self.media_results[ident] = {'name': name, 'status': 'pending'}
            self.media_actions.put((printer, name, modified))
            self.ensure_worker()

    def process_media_actions(self):
        while not self.media_actions.empty():
            printer, name, modified = self.media_actions.get_nowait()
            ident = device_id(printer)
            try:
                if self.target(ident) != printer:
                    raise ValueError('A impressora mudou de endereço')
                remove_timelapse(printer, name, modified)
                status = 'success'
            except (OSError, ValueError, KeyError, TypeError):
                status = 'error'
            with self.lock:
                if status == 'success':
                    media = self.panel_media.get(printer['host'])
                    if media and media[2] is not None:
                        self.panel_media[printer['host']] = (0, media[1], [
                            item for item in media[2] if item['name'] != name])
                self.media_results[ident] = {'name': name, 'status': status}

    def update_discovery(self, events, resolver):
        for service, present in events.items():
            printer = resolver(service) if present else None
            with self.lock:
                previous = self.discovered.pop(service, None)
                if printer:
                    self.discovered[service] = printer
                if previous and previous != printer:
                    self.readings.pop(device_id(previous), None)
                    self.brasa_versions.pop(device_id(previous), None)
                    self.print_timelines.pop(device_id(previous), None)
                    self.panel_media.pop(previous['host'], None)
                agent = self.agent
            if printer and printer != previous and agent and printer in self.targets():
                agent.announce(printer)

    def observe_print(self, printer, reading):
        ident = device_id(printer)
        timeline = self.print_timelines.get(ident)
        if timeline is None:
            timeline = self.print_timelines[ident] = PrintTimeline(self.saved_timelines.get(ident))
        reading['timeline'] = timeline.update(reading, printer if self.timeline_path is not None else None)
        checkpoint = timeline.checkpoint()
        if checkpoint is None or checkpoint == self.saved_timelines.get(ident):
            return
        saved = {**self.saved_timelines, ident: checkpoint}
        temporary = self.timeline_path.with_suffix('.tmp')
        try:
            with temporary.open('w', encoding='utf-8') as stream:
                json.dump(saved, stream)
            temporary.replace(self.timeline_path)
        except OSError:
            return
        self.saved_timelines = saved
        timeline.saved = checkpoint

    def run(self):
        events = queue.SimpleQueue()
        zc = browser = None
        with self.lock:
            self.discovery_available = None
        try:
            if Zeroconf:
                try:
                    def on_service(zeroconf, service_type, name, state_change):
                        events.put((name, state_change is not ServiceStateChange.Removed))

                    # Request unicast replies on a temporary port. The OS
                    # retains its multicast listener on port 5353.
                    zc = Zeroconf(interfaces=InterfaceChoice.Default, ip_version=IPVersion.V4Only, unicast=True)
                    browser = ServiceBrowser(zc, BRASA_SERVICE, handlers=[on_service], question_type=DNSQuestionType.QU)
                except (OSError, RuntimeError):
                    pass
            with self.lock:
                self.discovery_available = browser is not None

            def resolve(name):
                info = zc.get_service_info(BRASA_SERVICE, name, timeout=1200)
                try:
                    return verify_ad5x(info) if info else None
                except (ValueError, KeyError, TypeError):
                    return None

            while True:
                self.process_media_actions()
                with self.lock:
                    if not self.agent and self.panel_until <= time.monotonic():
                        break
                changes = {}
                while not events.empty():
                    service, present = events.get_nowait()
                    changes[service] = present
                self.update_discovery(changes, resolve)
                for printer in self.targets():
                    try:
                        reading = snapshot(printer, timeout=2)
                    except (OSError, ValueError, KeyError, TypeError):
                        reading = None
                    if reading is not None and printer['firmware'] == 'moonraker':
                        self.observe_print(printer, reading)
                    with self.lock:
                        ident = device_id(printer)
                        now = time.monotonic()
                        self.readings[ident] = (now, reading)
                        agent = self.agent
                        media = self.panel_media.get(printer['host'])
                        if reading is None:
                            self.brasa_versions.pop(ident, None)
                        showing_brasa = (reading is not None and printer == self.panel_printer
                                         and printer['firmware'] == 'moonraker' and self.panel_until > now)
                        measured_version = self.brasa_versions.get(ident)
                        poll_version = showing_brasa and (measured_version is None or now - measured_version[0] > 30)
                        poll_media = showing_brasa and (media is None or now - media[0] > 12)
                    if agent:
                        agent.report(printer, reading)
                    if poll_version:
                        version = brasa_version(printer)
                        with self.lock:
                            self.brasa_versions[ident] = (time.monotonic(), version)
                    if poll_media:
                        try:
                            camera = chamber_camera(printer)
                        except (OSError, ValueError, KeyError, TypeError):
                            camera = None
                        try:
                            videos = timelapse_videos(printer)
                        except (OSError, ValueError, KeyError, TypeError):
                            videos = None
                        with self.lock:
                            self.panel_media[printer['host']] = (time.monotonic(), camera, videos)
                time.sleep(2.5)
        finally:
            if browser:
                browser.cancel()
            if zc:
                zc.close()
            with self.lock:
                for target in self.discovered.values():
                    self.readings.pop(device_id(target), None)
                self.discovered.clear()
                self.worker = None
                if self.agent or self.panel_until > time.monotonic():
                    self.ensure_worker()


def status_payload(s):
    trays, bits = [], 0
    for slot in sorted(s["slots"], key=lambda x: x["id"]):
        i = slot["id"]
        if not 0 <= i <= 3:
            raise ValueError("IFS fora da faixa de quatro slots")
        if slot["loaded"]:
            bits |= 1 << i
        trays.append({"id": str(i), "tag_uid": "0000000000000000", "tray_info_idx": slot.get("filament_id") or ("GFG99" if slot["material"] == "PETG" else "GFL99"),
                      "tray_type": slot["material"] if slot["loaded"] else "", "tray_color": rgb(slot["color"])[1:] + "FF",
                      "cols": [rgb(slot["color"])[1:] + "FF"], "ctype": 1, "nozzle_temp_min": "180", "nozzle_temp_max": "280"})
    timelapse_feature = {'support_timelapse': s['support_timelapse']} if 'support_timelapse' in s else {}
    return {"info": {"command": "get_version", "module": [{"name": "ota", "sw_ver": s["version"]}]},
            "print": {"command": "push_status", "msg": 0, "sequence_id": "0", "support_mqtt_alive": True,
                      **timelapse_feature,
                      "gcode_state": s["state"], "mc_percent": int(s["progress"]), "mc_remaining_time": 0,
                      "gcode_file": s["filename"], "subtask_name": s["filename"],
                      "nozzle_temper": s["nozzle"], "nozzle_target_temper": s["nozzle_target"],
                      "bed_temper": s["bed"], "bed_target_temper": s["bed_target"],
                      "sdcard": True, "home_flag": 256, "print_error": 0, "mc_print_error_code": 0,
                      "support_bed_leveling": 1,
                      "nozzle_diameter": "0.4", "nozzle_type": "hardened_steel",
                      "upgrade_state": {"status": "UPGRADE_SUCCESS", "progress": "100", "force_upgrade": False},
                      "ams": {"ams": [{"id": "0", "info": "0002", "display_name": "IFS", "tray": trays}],
                              "ams_exist_bits": "1", "tray_exist_bits": format(bits, "X"), "tray_is_bbl_bits": "0", "tray_read_done_bits": format(bits, "X"),
                              "tray_now": str(s["current"] if s["current"] >= 0 else 255), "ams_status": 0}}}


def mapping_from_params(params, slots):
    mapping = json.loads(params.ams_mapping or "[]")
    info = json.loads(params.ams_mapping_info or "[]")
    if not isinstance(mapping, list) or not isinstance(info, list):
        raise ValueError("Mapeamento IFS inválido")
    by_id = {s["id"]: s for s in slots}
    result = []
    for tool, tray in enumerate(mapping):
        if type(tray) is not int:
            raise ValueError("Slot IFS inválido")
        if tray == -1:  # Unused project filaments keep their original index.
            continue
        if tray not in by_id or not by_id[tray]["loaded"]:
            raise ValueError(f"Slot {tray + 1} vazio ou indisponível")
        s = by_id[tray]
        project = info[tool] if tool < len(info) and isinstance(info[tool], dict) else {}
        material = str(project.get("filamentType", "")).upper()
        if material and material != s["material"].upper():
            raise ValueError(f"Material do slot {tray + 1} não corresponde ao projeto")
        result.append({"toolId": tool, "slotId": tray + 1, "materialName": s["material"],
                       "toolMaterialColor": rgb(project.get("sourceColor") or s["color"]), "slotMaterialColor": rgb(s["color"])})
    if not result:
        raise ValueError("Selecione os slots do IFS antes de enviar")
    return result


def read_source(filename):
    try:
        return pathlib.Path(filename).read_bytes()
    except PermissionError as error:
        raise ValueError("Autorize a leitura dos arquivos temporários do OrcaSlicer para o plugin AD5X Universal e tente novamente") from error


def plate_entry(plate_index):
    return f"Metadata/plate_{max(1, int(plate_index))}.gcode"


def decode_job(data, plate_index):
    if data.startswith(b"PK"):
        # Only ASCII plate paths are used. Decode other legacy names without
        # loading a codec that may try to write a bytecode cache on first use.
        with zipfile.ZipFile(io.BytesIO(data), metadata_encoding="latin-1") as z:
            target = plate_entry(plate_index)
            if target not in z.namelist():
                raise ValueError("Placa fatiada não encontrada no 3MF; fatie novamente")
            data = z.read(target)
    return data.removeprefix(codecs.BOM_UTF8).decode("utf-8")


def flashforge_archive(source, plate_index, gcode):
    target = plate_entry(plate_index)
    digest_file = target + ".md5"
    digest = hashlib.md5(gcode, usedforsecurity=False).hexdigest().encode("ascii")
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source), metadata_encoding="latin-1") as original:
        plates = [entry for entry in original.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", entry)]
        if plates != [target]:
            raise ValueError("Na Flashforge, envie uma placa fatiada por vez para identificar a impressão correta.")
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for entry in original.infolist():
                if entry.filename == target:
                    data = gcode
                elif entry.filename == digest_file:
                    data = digest
                else:
                    data = original.read(entry)
                package.writestr(entry, data)
            if digest_file not in original.namelist():
                package.writestr(digest_file, digest)
    return output.getvalue()


def embed_plate_thumbnail(gcode, source, plate_index):
    if re.search(rb"(?m)^; thumbnail(?:_[A-Za-z0-9]+)? begin ", gcode):
        return gcode
    stem = plate_entry(plate_index).removesuffix(".gcode")
    with zipfile.ZipFile(io.BytesIO(source), metadata_encoding="latin-1") as archive:
        for name in (stem + "_small.png", stem + ".png"):
            try:
                entry = archive.getinfo(name)
                if not 33 <= entry.file_size <= 512 * 1024:
                    continue
                image = archive.read(entry)
            except (KeyError, zipfile.BadZipFile, RuntimeError):
                continue
            if not image.startswith(b"\x89PNG\r\n\x1a\n") or image[12:16] != b"IHDR":
                continue
            width = int.from_bytes(image[16:20], "big")
            height = int.from_bytes(image[20:24], "big")
            if not (0 < width <= 512 and 0 < height <= 512):
                continue
            encoded = base64.b64encode(image)
            header = f"; thumbnail begin {width}x{height} {len(encoded)}".encode("ascii")
            lines = [b"; " + encoded[i:i + 78] for i in range(0, len(encoded), 78)]
            return b"\n".join([header, *lines, b"; thumbnail end", b"", gcode])
    return gcode


STOCK_PROFILE_BLOCK = re.compile(
    r"^AD5X_STOCK_(START|END)_BEGIN\r?\n(.*?)^AD5X_STOCK_\1_END(?:\r?\n|$)",
    re.M | re.S,
)


def extract_stock_profile(text, neutral):
    blocks = {}

    def collect(match):
        phase, gcode = match.groups()
        if phase in blocks:
            raise ValueError("Bloco de G-code Flashforge duplicado. Fatie novamente com o perfil Universal.")
        blocks[phase] = gcode.splitlines()
        return ""

    remaining = STOCK_PROFILE_BLOCK.sub(collect, text)
    if re.search(r"^AD5X_STOCK_", remaining, re.M) or (
        blocks and (not neutral or blocks.keys() != {"START", "END"})
    ):
        raise ValueError("Blocos de G-code Flashforge incompletos. Fatie novamente com o perfil Universal.")
    return remaining, blocks


def adapt_gcode(text, firmware, mapping, *, bed_leveling=None):
    assigned = {}
    for item in mapping:
        slot, tool = item["slotId"], item["toolId"]
        if slot in assigned:
            raise ValueError(
                f"Slot A{slot} selecionado para os filamentos {assigned[slot] + 1} e {tool + 1}. "
                "Escolha um slot por filamento. Para trocar bobina, prepare a pausa no OrcaSlicer "
                "e reutilize o mesmo filamento lógico após a pausa."
            )
        assigned[slot] = tool
    tools = {m["toolId"]: m["slotId"] - 1 for m in mapping}
    neutral = bool(re.search(r"^AD5X_START\s", text, re.M))
    text, stock_profile = extract_stock_profile(text, neutral)
    has_kiln = bool(re.search(r"^PRINT_START\s", text, re.M))
    if not neutral and ((firmware == "flashforge" and has_kiln) or (firmware == "moonraker" and not has_kiln)):
        raise ValueError("Projeto de outro firmware: selecione o perfil AD5X Universal e fatie novamente")
    if not neutral and firmware == "flashforge":
        return text.encode()  # Existing original jobs use API tool-to-slot mappings.
    lines = text.splitlines()
    layer_markers = {}
    if neutral and firmware == "moonraker" and not re.search(r"^[ \t]*SET_PRINT_STATS_INFO\b", text, re.M | re.I):
        declared = re.search(r"^;[ \t]*total layer number:[ \t]*(\d+)[ \t]*$", text, re.M)
        if declared:
            markers = [index for index, line in enumerate(lines) if line.strip() in (";LAYER_CHANGE", "; LAYER_CHANGE")]
            if declared[1] == str(len(markers)):
                layer_markers = {index: layer for layer, index in enumerate(markers, start=1)}

    out = []
    if firmware == "moonraker":
        seen = set()
        for item in mapping:
            tool = item["slotId"] - 1
            material = item["materialName"].upper()
            if tool in seen or not re.fullmatch(r"[A-Z0-9_-]{1,20}", material):
                continue
            seen.add(tool)
            out.append(f"; brasa_tool: T{tool} {material} {rgb(item['toolMaterialColor'])}")
    tracking_layers = False
    for index, line in enumerate(lines):
        if tracking_layers and index in layer_markers:
            out.extend((line, f"SET_PRINT_STATS_INFO CURRENT_LAYER={layer_markers[index]}"))
            continue
        command = line.split(";", 1)[0].strip()
        if command.startswith(("AD5X_START ", "PRINT_START ")):
            args = dict(re.findall(r"([A-Z_]+)=(-?[\d.]+)", command))
            tool = int(args.get("TOOL", "0"))
            if tool not in tools:
                raise ValueError(f"Filamento inicial {tool + 1} sem slot selecionado")
            bed, temp = float(args["BED"]), float(args["EXTRUDER"])
            if not 0 <= bed <= 120 or not 0 <= temp <= 300:
                raise ValueError("Temperatura fora dos limites AD5X")
            if firmware == "moonraker":
                if "TRASH" in args:
                    if args["TRASH"] not in ("0", "1"):
                        raise ValueError("Seleção inválida de purga no perfil Universal")
                    out.append(f"SAVE_VARIABLE VARIABLE=use_trash_on_print VALUE={args['TRASH']}")
                start = f"PRINT_START BED={bed:g} EXTRUDER={temp:g} TOOL={tools[tool]}"
                if bed_leveling is not None:
                    start += f" LEVEL={int(bed_leveling)}"
                out.append(start)
                if layer_markers:
                    out.append(f"SET_PRINT_STATS_INFO TOTAL_LAYER={len(layer_markers)}")
                    tracking_layers = True
            elif stock_profile:
                out.extend(stock_profile["START"])
            else:
                out += [f"M190 S{bed:g}", f"M109 S{temp:g}", f"T{tool}", "G90", "M83", "G1 Z2 F6000", "G1 X50 Y1 Z0.25 F4800", "G1 X70 E3 F900", "G1 X200 E10 F1800", "G0 Y1.4", "G1 X130 E5 F1800", "G92 E0"]
        elif command == "AD5X_END":
            tracking_layers = False
            if firmware == "moonraker":
                out.append("PRINT_END")
            elif stock_profile:
                out.extend(stock_profile["END"])
            else:
                out.extend(("G1 E-3 F3600", "G0 X50 Y50 F30000", "M104 S0", "M140 S0", "M107", "M84"))
        elif command == "AD5X_PAUSE":
            out.append("PAUSE" if firmware == "moonraker" else "M25")
        else:
            match = re.fullmatch(r"AD5X_TOOL TOOL=(\d+)|T(\d+)", command)
            if match:
                tool = int(match.group(1) or match.group(2))
                if tool not in tools:
                    raise ValueError(f"Filamento {tool + 1} sem slot selecionado")
                out.append(f"T{tools[tool] if firmware == 'moonraker' else tool}")
            else:
                out.append(line)
    result = "\n".join(out) + "\n"
    if re.search(r"^AD5X_", result, re.M):
        raise ValueError("Comando Universal não reconhecido")
    return result.encode()


TIMELAPSE_EXTRUDER_MOVE = re.compile(rb'G[01]\s+E(-?[0-9]*\.?[0-9]+)(?:\s+F[0-9]*\.?[0-9]+)?', re.I)
TIMELAPSE_WIPE_MOVE = re.compile(rb'G[01](?:\s+(?:[XY]-?|F|E-)[0-9]*\.?[0-9]+)+', re.I)
TIMELAPSE_TRANSITION = re.compile(
    rb'(?:M73|M10[467]|M140|M204|SET_VELOCITY_LIMIT|EXCLUDE_OBJECT_(?:START|END))(?:\s|$)', re.I)


def timelapse_retract_move(command):
    match = TIMELAPSE_EXTRUDER_MOVE.fullmatch(command)
    return bool(match and float(match[1]) < 0)


def timelapse_after_layer_wipe(lines, marker, limit):
    """Find the point after the slicer retracts and before it moves to the next layer."""
    for index in range(marker + 1, limit):
        command = lines[index].split(b';', 1)[0].strip()
        if not command or command.startswith(b'SET_PRINT_STATS_INFO CURRENT_LAYER='):
            continue
        if not timelapse_retract_move(command):
            return None
        next_index = index + 1
        if next_index == limit or lines[next_index].strip() != b';WIPE_START':
            return next_index
        for wipe_index in range(next_index + 1, limit):
            if lines[wipe_index].strip() == b';WIPE_END':
                return wipe_index + 1
            wipe = lines[wipe_index].split(b';', 1)[0].strip()
            if wipe and not TIMELAPSE_WIPE_MOVE.fullmatch(wipe):
                return None
        return None
    return None


def timelapse_end_retracted(lines, last_layer, end):
    """Check whether the final layer ends with a retract followed only by travel and end commands."""
    for index in range(end - 1, last_layer, -1):
        command = lines[index].split(b';', 1)[0].strip()
        if not command or re.match(rb'(?:EXCLUDE_OBJECT_END|M10[67])(?:\s|$)', command, re.I):
            continue
        if timelapse_retract_move(command):
            return True
        if not TIMELAPSE_WIPE_MOVE.fullmatch(command):
            return False
    return False


def timelapse_unretract(lines, first, limit):
    """Return the next explicit relative unretract if no other command can change filament first."""
    for index in range(first, limit):
        command = lines[index].split(b';', 1)[0].strip()
        if not command or TIMELAPSE_TRANSITION.match(command):
            continue
        match = TIMELAPSE_EXTRUDER_MOVE.fullmatch(command)
        if match:
            return index if float(match[1]) > 0 else None
        if not re.fullmatch(rb'G[0-3](?:\s+[XYZFIJR]-?[0-9]*\.?[0-9]+)+', command, re.I):
            return None
    return None


def add_timelapse_commands(gcode, enabled):
    lines = [line for line in gcode.splitlines() if not re.match(
        rb'^\s*(?:BRASA_TIMELAPSE_FRAME|TIMELAPSE_TAKE_FRAME|HYPERLAPSE)\b', line, re.I)]
    if not enabled:
        return b'\n'.join(lines) + b'\n'
    start = [i for i, line in enumerate(lines) if re.match(rb'^\s*PRINT_START\b', line, re.I)]
    end = [i for i, line in enumerate(lines) if re.match(rb'^\s*PRINT_END\b', line, re.I)]
    markers = [i for i, line in enumerate(lines) if line.strip() in (b';LAYER_CHANGE', b'; LAYER_CHANGE')]
    declared = re.search(rb'^;[ \t]*total layer number:[ \t]*(\d+)[ \t]*\r?$', gcode, re.M)
    if (len(start) != 1 or len(end) != 1 or not markers
            or not start[0] < markers[0] <= markers[-1] < end[0]
            or declared is not None and int(declared[1]) != len(markers)):
        raise ValueError('Marcas de camada do timelapse ausentes ou incompletas. Fatie novamente com o perfil AD5X Universal.')
    relative = (re.search(rb'(?im)^[ \t]*M83(?:[ \t;]|$)', b'\n'.join(lines[:markers[0]]))
                and not re.search(rb'(?im)^[ \t]*M82(?:[ \t;]|$)', gcode))
    before = {}
    for layer, (marker, limit) in enumerate(zip(markers[1:], markers[2:] + end), 1):
        retracted_at = timelapse_after_layer_wipe(lines, marker, limit) if relative else None
        command = f'BRASA_TIMELAPSE_FRAME LAYER={layer}'
        recover_at = None
        if retracted_at is not None:
            command += ' RETRACTED=1'
            recover_at = timelapse_unretract(lines, retracted_at, limit)
            if recover_at is not None:
                command += ' TRAVEL_RETRACT=1'
        before.setdefault(marker if retracted_at is None else retracted_at, []).append(command.encode('ascii'))
        if recover_at is not None:
            before.setdefault(recover_at, []).append(f'BRASA_TIMELAPSE_FRAME LAYER={layer} RECOVER=1'.encode('ascii'))
    final = f'BRASA_TIMELAPSE_FRAME LAYER={len(markers)}'
    if relative and timelapse_end_retracted(lines, markers[-1], end[0]):
        final += ' RETRACTED=1'
    before.setdefault(end[0], []).append(final.encode('ascii'))
    out = []
    for index, line in enumerate(lines):
        out.extend(before.get(index, ()))
        out.append(line)
    return b'\n'.join(out) + b'\n'


def prepare_job(filename, plate_index, firmware, mapping, *, bed_leveling, start, timelapse=None):
    source = read_source(filename)
    gcode = adapt_gcode(decode_job(source, plate_index), firmware, mapping, bed_leveling=bed_leveling)
    if firmware == "flashforge":
        if source.startswith(b"PK"):
            return flashforge_archive(source, plate_index, gcode), ".gcode.3mf"
        if not start:
            raise ValueError("Para salvar na Flashforge, abra o projeto no OrcaSlicer e fatie novamente para enviar o pacote 3MF.")
    elif firmware == 'moonraker':
        if timelapse is not None:
            gcode = add_timelapse_commands(gcode, timelapse)
        if source.startswith(b'PK'):
            gcode = embed_plate_thumbnail(gcode, source, plate_index)
    return gcode, ".gcode"


def job_filename(project_name, extension):
    stem = re.sub(r"(?:\.gcode)?\.3mf$|\.gcode$", "", project_name, flags=re.IGNORECASE)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", stem)[:90].strip("._") or "AD5X"
    return name + extension


def start_brasa_job(printer, filename, timelapse):
    endpoint = '/machine/timelapse/settings'
    if timelapse and 'BRASA_TIMELAPSE_FRAME' not in request_json(printer, '/printer/gcode/help')['result']:
        raise ValueError('Ative o plugin brasa-timelapse na impressora')
    try:
        previous = request_json(printer, endpoint)['result']
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        if timelapse:
            raise ValueError('O serviço de timelapse está indisponível na impressora') from error
        # The Klipper status can exist without the optional Moonraker service.
        previous = None
    settings = {'enabled': timelapse}
    if timelapse:
        camera = chamber_camera(printer, preferred=previous.get('camera'), require_snapshot=True)
        if not camera:
            raise ValueError('Configure uma câmera com captura de fotos no Brasa OS')
        settings.update(mode='layermacro', parkhead=False, autorender=True, camera=camera['name'])
    before = request_json(printer, '/printer/objects/query?print_stats=state&virtual_sdcard=is_active')['result']['status']
    if before['print_stats']['state'] not in ('standby', 'complete', 'cancelled') or before['virtual_sdcard']['is_active']:
        raise ValueError('A impressora selecionada não está livre')
    try:
        if previous is not None and any(previous.get(key) != value for key, value in settings.items()):
            request_json(printer, endpoint, settings)
        if request_json(printer, '/printer/print/start', {'filename': filename})['result'] != 'ok':
            raise ValueError('A impressora recusou o início')
    except (OSError, ValueError, KeyError):
        # The start request may have reached the printer even if its reply did not.
        latest = request_json(printer, '/printer/objects/query?print_stats=state,filename&virtual_sdcard=is_active')['result']['status']
        if latest['virtual_sdcard']['is_active']:
            if latest['print_stats']['filename'] == filename:
                return
        elif previous is not None:
            request_json(printer, endpoint, {key: previous[key] for key in settings if key in previous})
        raise


def multipart_upload(printer, filename, data, mappings, start, params, cancel=None):
    if cancel and cancel():
        raise ValueError("Envio cancelado")
    boundary = "ad5x" + uuid.uuid4().hex
    field = "gcodeFile" if printer["firmware"] == "flashforge" else "file"
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    tail = b"\r\n"
    if printer["firmware"] == "moonraker":
        for key, value in [("root", "gcodes"), ("print", "true" if start else "false")]:
            tail += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    tail += f"--{boundary}--\r\n".encode()
    headers = {"Content-Type": "multipart/form-data; boundary=" + boundary, "Content-Length": str(len(head) + len(data) + len(tail))}
    ff = printer["firmware"] == "flashforge"
    if ff:
        headers.update(serialNumber=printer["serial"], checkCode=printer["access_code"], fileSize=str(len(data)),
                       printNow="true" if start else "false", levelingBeforePrint="true" if params.task_bed_leveling else "false",
                       flowCalibration="false", firstLayerInspection="false", timeLapseVideo="true" if params.task_record_timelapse else "false",
                       useMatlStation="true", gcodeToolCnt=str(len(mappings)),
                       materialMappings=base64.b64encode(json.dumps(mappings, separators=(",", ":")).encode()).decode())
    conn = http.client.HTTPConnection(printer["host"], 8898 if ff else 80, timeout=45)
    try:
        conn.putrequest("POST", "/uploadGcode" if ff else "/server/files/upload")
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders()
        conn.send(head)
        for i in range(0, len(data), 65536):
            if cancel and cancel():
                raise ValueError("Envio cancelado")
            conn.send(data[i:i + 65536])
        conn.send(tail)
        response = conn.getresponse()
        result = json.loads(response.read())
        if not 200 <= response.status < 300 or result.get("code", 0) != 0 or "error" in result:
            raise ValueError("Impressora recusou o arquivo")
        job_result = result.get("result", result)
        if not start and isinstance(job_result, dict) and (job_result.get("print_started") or job_result.get("print_queued")):
            raise ValueError("Resposta inesperada ao envio sem impressão")
        return result
    finally:
        conn.close()


if orca:
    pa = orca.printer_agent
    directory = None
    updates = None

    class AD5XAgent(pa.PrinterAgentBase):
        def __init__(self):
            super().__init__()
            self.callbacks = {}
            self.selected = ""
            self._connected = ""

        def get_name(self): return "AD5X Universal"
        def get_agent_info(self): return pa.AgentInfo(AGENT_ID, "AD5X Universal", VERSION, "Flashforge e Brasa OS com IFS")
        def _store(self, key, fn): self.callbacks[key] = fn; return 0
        def set_on_ssdp_msg_fn(self, fn): return self._store("ssdp", fn)
        def set_on_local_connect_fn(self, fn): return self._store("local_connect", fn)
        def set_on_local_message_fn(self, fn): return self._store("local_message", fn)
        def set_on_message_fn(self, fn): return self._store("message", fn)
        def set_on_user_message_fn(self, fn): return self._store("user", fn)
        def set_on_printer_connected_fn(self, fn): return self._store("connected", fn)
        def set_on_subscribe_failure_fn(self, fn): return self._store("failure", fn)
        def set_server_callback(self, fn): return self._store("server", fn)
        def set_queue_on_main_fn(self, fn): return self._store("queue", fn)
        def _emit(self, key, *args):
            fn = self.callbacks.get(key)
            if fn: fn(*args)
        def _target(self, dev):
            return directory.target(dev)
        def announce(self, p):
            # Orca keys a preset's existing LAN binding by the host address.
            # Keep the Bonjour UUID for the directory and Brasa dashboard.
            self._emit("ssdp", json.dumps({"dev_id": p["host"], "dev_name": p["name"],
                       "dev_ip": p["host"], "dev_type": "Flashforge-AD5X", "dev_signal": "",
                       "connect_type": "lan", "bind_state": "free"}))
        def report(self, printer, reading):
            ident = printer["host"]
            if reading is None:
                # Orca's LAN loss callback clears its current selection. Let its
                # status timeout signal an outage while polling for recovery.
                if self._connected == ident:
                    self._connected = ""
                return
            payload = json.dumps(status_payload(reading))
            if self.selected == ident and self._connected != ident:
                self._connected = ident
                self._emit("local_connect", 0, ident, "")
            self._emit("local_message", ident, payload)
        def start_discovery(self, start, sending):
            if start:
                for printer in directory.targets():
                    self.announce(printer)
            directory.attach(self, start)
            return True
        def on_unload(self): directory.attach(self, False)
        def get_user_selected_machine(self): return self.selected
        def set_user_selected_machine(self, dev_id): self.selected = dev_id; return 0
        def connect_printer(self, params):
            self._connected = ""
            try:
                self.selected = self._target(params.dev_id)["host"]
            except ValueError:
                # Orca can select its saved host before Bonjour has resolved it.
                self.selected = params.dev_id
                self.start_discovery(True, False)
                return -1
            self.start_discovery(True, False)
            return 0
        def disconnect_printer(self):
            self.selected = ""
            self._connected = ""
            return 0
        def get_filament_sync_mode(self): return pa.FilamentSyncMode.Subscription
        def fetch_filament_info(self, dev_id, sync_mode=None):
            with directory.lock:
                try:
                    ident = device_id(self._target(dev_id))
                except ValueError:
                    return False
                measurement = directory.readings.get(ident)
                return bool(measurement and measurement[1] and time.monotonic() - measurement[0] < 15)
        def send_message(self, *args): return -7010
        def send_message_to_printer(self, dev_id, json_str, qos, flag):
            # Orca starts and stops a status subscription with the pushing
            # envelope. The worker already polls, so just acknowledge it.
            return 0 if status_request(json_str) else -7010
        def _job(self, params, start, update_fn, cancel_fn):
            try:
                p = self._target(params.dev_id or params.dev_ip)
                s = snapshot(p)  # Re-read the actual destination, never cached slot assignments.
                if params.project_name == "verify_job": return 0
                if start and s["state"] not in ("IDLE", "FINISH"):
                    raise ValueError("A impressora selecionada não está livre")
                mappings = mapping_from_params(params, s["slots"])
                timelapse = bool(params.task_record_timelapse)
                data, extension = prepare_job(
                    params.filename, params.plate_index, p["firmware"], mappings,
                    bed_leveling=params.task_bed_leveling, start=start, timelapse=timelapse,
                )
                if update_fn: update_fn(1, 0, "Enviando para " + p["name"])
                filename = job_filename(params.project_name, extension)
                start_with_setting = start and p['firmware'] == 'moonraker' and (timelapse or s.get('support_timelapse'))
                multipart_upload(p, filename, data, mappings, start and not start_with_setting, params, cancel_fn)
                if start_with_setting:
                    if cancel_fn and cancel_fn():
                        raise ValueError('Envio cancelado')
                    start_brasa_job(p, filename, timelapse)
                if update_fn: update_fn(6, 100, "Enviado para " + p["name"])
                return 0
            except Exception as e:
                if update_fn: update_fn(7, -1, str(e))
                return -1
        def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn): return self._job(params, False, update_fn, cancel_fn)
        def start_local_print(self, params, update_fn, cancel_fn): return self._job(params, True, update_fn, cancel_fn)
        def start_local_print_with_record(self, params, update_fn, cancel_fn, wait_fn): return self._job(params, True, update_fn, cancel_fn)
        def start_print(self, *args): return -7010
        def start_sdcard_print(self, *args): return -7010
        def bind_detect(self, dev_ip, sec_link, detect):
            p = self._target(dev_ip); snapshot(p)
            detect.dev_id = p["host"]; detect.dev_name = p["name"]; detect.model_id = "Flashforge-AD5X"; detect.connect_type = "lan"; detect.bind_state = "free"
            return 0
        def check_cert(self): return 0
        def ping_bind(self, ping_code): return 0
        def bind(self, *args): return 0
        def unbind(self, dev_id): return 0
        def request_bind_ticket(self): return (0, "")

    if hasattr(orca, "pages"):
        class BrasaPage(orca.pages.PagesPluginCapabilityBase):
            def get_name(self):
                return "Brasa"

            def get_ui(self):
                return PANEL_HTML if PANEL_HTML is not None else PANEL.read_text(encoding="utf-8")

            def on_message(self, data):
                if not isinstance(data, dict):
                    return
                kind = data.get("type")
                if kind == "refresh":
                    updates.check()
                    self.post_message({**directory.panel_state(data.get('printer')),
                                       "plugin_update": updates.status()})
                elif kind == "check_plugin_update":
                    updates.check(manual=True)
                    self.post_message({"type": "plugin_update", "update": updates.status()})
                elif kind == "download_plugin_update":
                    updates.download(data.get("version"))
                    self.post_message({"type": "plugin_update", "update": updates.status()})
                elif kind == 'remove_timelapse':
                    directory.queue_video_removal(data.get('printer'), data.get('name'), data.get('modified'))

            def on_unload(self):
                with directory.lock:
                    directory.panel_until = 0

    @orca.plugin
    class AD5XPackage(orca.base):
        def register_capabilities(self):
            global directory, updates
            data = plugin_data()
            directory = PrinterDirectory(load_targets(data / CONFIG.name), data / TIMELINE_FILE.name)
            updates = PluginUpdates(data, legacy=CONFIG.parent.name != PACKAGE_NAME)
            job_dir = orca_job_directory()
            orca.request_permissions(
                fs_read=[str(job_dir / "*")] if job_dir else [],
                threading=True,
                network_http=["http://" + p["host"] for p in directory.manual],
                network_socket=list(DISCOVERY_SOCKETS) if Zeroconf else [],
            )
            orca.register_capability(AD5XAgent)
            if hasattr(orca, "pages"):
                orca.register_capability(BrasaPage)
