import json
import types
import unittest
from unittest.mock import patch

import ad5x_universal as agent


class DiscoveryTests(unittest.TestCase):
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
