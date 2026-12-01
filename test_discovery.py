import json
import importlib.util
import sys
import types
import unittest
from unittest.mock import patch

import ad5x_universal as agent


class DiscoveryTests(unittest.TestCase):
    def test_status_subscription_is_distinct_from_printer_control(self):
        for command in ("start", "stop", "pushall"):
            self.assertTrue(agent.status_request(json.dumps({"pushing": {"command": command}})))
        self.assertTrue(agent.status_request('{"info":{"command":"get_version"}}'))
        self.assertFalse(agent.status_request('{"print":{"command":"stop"}}'))
        self.assertFalse(agent.status_request('{"print":{"command":"gcode_line"}}'))
        self.assertFalse(agent.status_request('[]'))

    def service(self, **properties):
        values = {"uuid": "153dc66a-c8f4-479d-be19-b4ece9506ffe",
                  "name": "AD5X 2", "model": "AD5X"}
        values.update(properties)
        return types.SimpleNamespace(
            port=80, properties={k.encode(): v.encode() for k, v in values.items()},
            parsed_addresses=lambda: ["192.0.2.20"],
        )

    def compatible(self):
        return [{"result": {"components": ["kiln_os"]}},
                {"result": {"objects": ["ifs", "ifs_materials"]}}]

    def test_discovery_verifies_brasa_and_ifs_before_listing_a_target(self):
        with patch.object(agent, "request_json", side_effect=self.compatible()):
            printer = agent.verify_ad5x(self.service())
        self.assertEqual(printer["name"], "AD5X 2")
        self.assertEqual(printer["firmware"], "moonraker")
        self.assertEqual(agent.device_id(printer), "brasa-153dc66a-c8f4-479d-be19-b4ece9506ffe")
        with patch.object(agent, "request_json", return_value={"result": {"components": []}}):
            self.assertIsNone(agent.verify_ad5x(self.service()))
        with patch.object(agent, "request_json", side_effect=[self.compatible()[0], {"result": {"objects": []}}]):
            self.assertIsNone(agent.verify_ad5x(self.service()))
        with patch.object(agent, "request_json") as request:
            self.assertIsNone(agent.verify_ad5x(self.service(model="Another printer")))
            request.assert_not_called()

    def test_discovery_tracks_address_changes_and_deduplicates_manual_addresses(self):
        manual = {"name": "AD5X 1", "host": "192.0.2.10", "firmware": "flashforge",
                  "serial": "private-serial", "access_code": "private-code"}
        directory = agent.PrinterDirectory([manual])
        with patch.object(agent, "request_json", side_effect=self.compatible()):
            printer = agent.verify_ad5x(self.service())
        ident = agent.device_id(printer)
        directory.update_discovery({"test": True}, lambda _: printer)
        self.assertEqual(directory.target(ident)["host"], "192.0.2.20")
        directory.update_discovery({"test": True}, lambda _: {**printer, "host": "192.0.2.21"})
        self.assertEqual(directory.target(ident)["host"], "192.0.2.21")
        directory.update_discovery({"test": True}, lambda _: {**printer, "host": manual["host"]})
        self.assertEqual(directory.targets(), (manual,))
        with patch.object(directory, "ensure_worker"):
            exported = json.dumps(directory.panel_state())
        self.assertNotIn("private-code", exported)
        self.assertNotIn("private-serial", exported)
        directory.update_discovery({"test": False}, lambda _: self.fail("Removed services need no lookup"))
        self.assertFalse(directory.discovered)

    def test_orca_device_messages_use_the_saved_host_binding(self):
        orca = types.ModuleType("orca")
        orca.printer_agent = types.SimpleNamespace(PrinterAgentBase=object)
        orca.plugin = lambda cls: cls
        orca.base = object
        spec = importlib.util.spec_from_file_location("native_agent_for_test", agent.__file__)
        native = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"orca": orca}):
            spec.loader.exec_module(native)
        native.directory = native.PrinterDirectory([])
        printer = {"name": "AD5X 2", "host": "192.0.2.20", "firmware": "moonraker",
                   "discovery_id": "brasa-153dc66a-c8f4-479d-be19-b4ece9506ffe"}
        native.directory.discovered["service"] = printer
        native.directory.readings[printer["discovery_id"]] = (native.time.monotonic(), {"state": "IDLE"})
        connection = native.AD5XAgent()
        announced, reports = [], []
        connection.set_on_ssdp_msg_fn(lambda data: announced.append(json.loads(data)))
        connection.set_on_local_message_fn(lambda host, data: reports.append(host))
        with patch.object(native.directory, "ensure_worker"), patch.object(native, "status_payload", return_value={}):
            self.assertEqual(connection.connect_printer(types.SimpleNamespace(dev_id=printer["host"])), 0)
            connection.report(printer, {"state": "IDLE"})
            self.assertTrue(connection.fetch_filament_info(printer["host"]))
            self.assertEqual(native.directory.panel_state()["selected"], printer["discovery_id"])
        self.assertEqual(announced[0]["dev_id"], printer["host"])
        self.assertEqual(reports, [printer["host"]])
