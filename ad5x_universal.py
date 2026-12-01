# /// script
# requires-python = ">=3.12"
# dependencies = ["zeroconf>=0.148,<0.155"]
# [tool.orcaslicer.plugin]
# name = "AD5X Universal"
# description = "AD5X discovery, IFS printing and the Brasa monitoring tab."
# author = "Danilo Monteiro"
# version = "0.2.2"
# type = "printer-connection"
# ///
"""Local LAN agent. No cloud, firmware writes or automatic print on discovery.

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
VERSION = "0.2.2"
CONFIG = pathlib.Path(__file__).with_name("printers.json")
PANEL = pathlib.Path(__file__).with_name("brasa.html")
BRASA_SERVICE = "_brasa-ad5x._tcp.local."
DISCOVERY_SOCKETS = ("('0.0.0.0', 0)", "('224.0.0.251', 5353)")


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


def request_json(printer, path, body=None, *, timeout=5):
    host = printer["host"]
    port = 8898 if printer["firmware"] == "flashforge" else 80
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://{host}:{port}{path}", data=data,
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
    d = request_json(
        printer,
        "/printer/objects/query?print_stats&virtual_sdcard&extruder&heater_bed"
        "&webhooks&ifs&ifs_materials&fan_generic%20fanM106=speed",
        timeout=timeout,
    )["result"]["status"]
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
    part_fan = d.get("fan_generic fanM106", {}).get("speed")
    return {"slots": slots, "state": "FAILED" if d.get("webhooks", {}).get("state", "ready") != "ready" else {"printing": "RUNNING", "paused": "PAUSE", "complete": "FINISH", "standby": "IDLE", "error": "FAILED"}.get(ps["state"], "UNKNOWN"),
            "version": "Brasa / Kiln OS", "nozzle": e["temperature"], "nozzle_target": e["target"],
            "bed": b["temperature"], "bed_target": b["target"],
            "progress": d["virtual_sdcard"]["progress"] * 100, "filename": ps["filename"],
            "elapsed_seconds": ps.get("total_duration"),
            "current_layer": layers.get("current_layer"), "total_layers": layers.get("total_layer"),
            "part_fan": round(part_fan * 100) if type(part_fan) in (int, float) and 0 <= part_fan <= 1 else None,
            "current": (ifs.get("channel") or 0) - 1 if ifs.get("connected") else -1}


def load_targets():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))["printers"]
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
    def __init__(self, targets):
        self.manual = tuple(targets)
        self.discovered = {}
        self.readings = {}
        self.lock = threading.RLock()
        self.worker = None
        self.agent = None
        self.panel_until = 0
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

    def panel_state(self):
        with self.lock:
            self.panel_until = time.monotonic() + 12
            self.ensure_worker()
            printers = []
            selected = None
            for printer in self.targets():
                ident = device_id(printer)
                measured = self.readings.get(ident)
                reading = measured[1] if measured and time.monotonic() - measured[0] < 15 else None
                if self.agent and self.agent.selected in (ident, printer["host"]):
                    selected = ident
                # Send only the public name, endpoint and status to the page.
                printers.append({"id": ident, "name": printer["name"], "firmware": printer["firmware"],
                                 "web": "http://" + printer["host"] if printer["firmware"] == "moonraker" else None,
                                 "seen": measured is not None, "reading": reading})
            return {"type": "printers", "printers": printers, "discovery": self.discovery_available,
                    "selected": selected}

    def update_discovery(self, events, resolver):
        for service, present in events.items():
            printer = resolver(service) if present else None
            with self.lock:
                previous = self.discovered.pop(service, None)
                if printer:
                    self.discovered[service] = printer
                if previous and previous != printer:
                    self.readings.pop(device_id(previous), None)
                agent = self.agent
            if printer and printer != previous and agent and printer in self.targets():
                agent.announce(printer)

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
                    with self.lock:
                        self.readings[device_id(printer)] = (time.monotonic(), reading)
                        agent = self.agent
                    if agent:
                        agent.report(printer, reading)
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
    return {"info": {"command": "get_version", "module": [{"name": "ota", "sw_ver": s["version"]}]},
            "print": {"command": "push_status", "msg": 0, "sequence_id": "0", "support_mqtt_alive": True,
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
                start = f"PRINT_START BED={bed:g} EXTRUDER={temp:g} TOOL={tools[tool]}"
                if bed_leveling is not None:
                    start += f" LEVEL={int(bed_leveling)}"
                out.append(start)
                if layer_markers:
                    out.append(f"SET_PRINT_STATS_INFO TOTAL_LAYER={len(layer_markers)}")
                    tracking_layers = True
            else:
                out += [f"M190 S{bed:g}", f"M109 S{temp:g}", f"T{tool}", "G90", "M83", "G1 Z2 F6000", "G1 X50 Y1 Z0.25 F4800", "G1 X70 E3 F900", "G1 X200 E10 F1800", "G0 Y1.4", "G1 X130 E5 F1800", "G92 E0"]
        elif command == "AD5X_END":
            tracking_layers = False
            out += (["PRINT_END"] if firmware == "moonraker" else ["G1 E-3 F3600", "G0 X50 Y50 F30000", "M104 S0", "M140 S0", "M107", "M84"])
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


def prepare_job(filename, plate_index, firmware, mapping, *, bed_leveling, start):
    source = read_source(filename)
    gcode = adapt_gcode(decode_job(source, plate_index), firmware, mapping, bed_leveling=bed_leveling)
    if firmware == "flashforge":
        if source.startswith(b"PK"):
            return flashforge_archive(source, plate_index, gcode), ".gcode.3mf"
        if not start:
            raise ValueError("Para salvar na Flashforge, abra o projeto no OrcaSlicer e fatie novamente para enviar o pacote 3MF.")
    return gcode, ".gcode"


def job_filename(project_name, extension):
    stem = re.sub(r"(?:\.gcode)?\.3mf$|\.gcode$", "", project_name, flags=re.IGNORECASE)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", stem)[:90].strip("._") or "AD5X"
    return name + extension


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

    class AD5XAgent(pa.PrinterAgentBase):
        def __init__(self):
            super().__init__()
            self.callbacks = {}
            self.selected = ""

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
                self._emit("local_connect", 2, ident, "AD5X indisponível")
                return
            if self.selected == ident:
                self._emit("local_connect", 0, ident, "")
            self._emit("local_message", ident, json.dumps(status_payload(reading)))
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
            try:
                self.selected = self._target(params.dev_id)["host"]
            except ValueError:
                # Orca can select its saved host before Bonjour has resolved it.
                self.selected = params.dev_id
                self.start_discovery(True, False)
                return -1
            self.start_discovery(True, False)
            return 0
        def disconnect_printer(self): directory.attach(self, False); self.selected = ""; return 0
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
                data, extension = prepare_job(
                    params.filename, params.plate_index, p["firmware"], mappings,
                    bed_leveling=params.task_bed_leveling, start=start,
                )
                if update_fn: update_fn(1, 0, "Enviando para " + p["name"])
                multipart_upload(p, job_filename(params.project_name, extension), data, mappings, start, params, cancel_fn)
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
                return PANEL.read_text(encoding="utf-8")

            def on_message(self, data):
                if isinstance(data, dict) and data.get("type") == "refresh":
                    self.post_message(directory.panel_state())

            def on_unload(self):
                with directory.lock:
                    directory.panel_until = 0

    @orca.plugin
    class AD5XPackage(orca.base):
        def register_capabilities(self):
            global directory
            directory = PrinterDirectory(load_targets())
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
