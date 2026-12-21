"""Cloud account validation without live credentials or Home Assistant."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class CloudDevicesTests(unittest.TestCase):
    def setUp(self):
        self.cloud = Mock()
        self.tinytuya = types.ModuleType("tinytuya")
        self.tinytuya.Cloud = type("Cloud", (), {"_tuyaplatform": Mock()})
        spec = importlib.util.spec_from_file_location(
            "charger_client",
            Path(__file__).resolve().parents[1]
            / "custom_components/sinotek_tuya/client.py",
        )
        self.client = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, tinytuya=self.tinytuya):
            spec.loader.exec_module(self.client)
        self.diagnostic_cloud = self.client._DiagnosticCloud
        self.client._DiagnosticCloud = Mock(return_value=self.cloud)

    def fetch(self, response):
        self.cloud.cloudrequest.return_value = response
        return self.client.cloud_devices("cn", "access", "secret", "uid")

    def test_empty_account_succeeds(self):
        self.assertEqual(self.fetch({"success": True, "result": []}), {})
        self.cloud.cloudrequest.assert_called_once_with("/v1.0/users/uid/devices")

    def test_original_token_error_code_is_logged_without_payload(self):
        response = {"success": False, "code": 1114, "msg": "sensitive payload"}
        self.tinytuya.Cloud._tuyaplatform.return_value = response
        cloud = self.diagnostic_cloud()
        cloud.apiRegion = "us"
        with self.assertLogs("charger_client", level="WARNING") as captured:
            self.assertIs(cloud._tuyaplatform("token?grant_type=1"), response)
        self.assertIn("code=1114", captured.output[0])
        self.assertNotIn("sensitive payload", captured.output[0])

    def test_api_failures_and_malformed_results_are_rejected(self):
        for response in (
            None, {"success": False, "result": []},
            {"success": True}, {"success": True, "result": None},
            {"success": True, "result": {}},
        ):
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.fetch(response)

    def test_nonempty_list_without_usable_keys_is_rejected(self):
        with self.assertRaises(ValueError):
            self.fetch({"success": True, "result": [{"id": "device"}]})

    def test_devices_can_be_fetched_after_empty_account(self):
        self.assertEqual(self.fetch({"success": True, "result": []}), {})
        devices = self.fetch({"success": True, "result": [{
            "id": "device", "local_key": "0123456789abcdef",
            "name": "Charger", "ip": "203.0.113.1",
        }]})
        self.assertEqual(devices["device"]["local_key"], "0123456789abcdef")
        self.assertEqual(devices["device"]["host"], "")

    def test_manual_import_still_requires_keys(self):
        with self.assertRaises(ValueError):
            self.client.import_devices("[]")


if __name__ == "__main__":
    unittest.main()
