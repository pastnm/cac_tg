import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

import common
import monitor


class Tests(unittest.TestCase):
    def setUp(self):
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Path(temp.name)
        for p in [patch.object(monitor, "LIB", self.lib), patch.object(monitor, "DRY", False),
                  patch.object(common, "DRY", False), patch.dict(os.environ, {"_TOKEN": "1:dummy", "_CHAP_ID": "-42"})]:
            p.start()
            self.addCleanup(p.stop)

    @patch("common.time.sleep")
    @patch("common.subprocess.run")
    def test_throttle(self, call, sleep):
        call.side_effect = [Mock(stderr=b"429", returncode=22),
                            Mock(stderr=b"200", returncode=0, stdout=b"ok")]
        self.assertEqual(common.get("https://example.org"), b"ok")
        sleep.assert_called_once()

    @patch("common.http.client.HTTPSConnection")
    def test_telegram(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"ok":true,"result":{"message_id":123}}'
        common.notify("message")
        args = conn.request.call_args.args
        self.assertTrue(args[1].endswith("/sendMessage"))
        self.assertEqual(json.loads(args[2]), dict(chat_id="-42", text="message"))
        for raw in [b'{"ok":false}', b'{"ok":true,"result":{}}', b'<xml>']:
            response.read.return_value = raw
            with self.assertRaises(common.DeliveryError):
                common.notify("message")

    @patch("common.telegram")
    def test_verification_does_not_send(self, telegram):
        telegram.side_effect = [{"is_bot": True}, {"id": -42}]
        common.verify_destination()
        self.assertEqual([c.args[0] for c in telegram.call_args_list], ["getMe", "getChat"])

    @patch("common.DRY", True)
    @patch("monitor.DRY", True)
    @patch("common.telegram")
    @patch("monitor.lookup")
    def test_preview(self, lookup, telegram):
        lookup.return_value = dict(name="QQ", id=444934666, version="1.2", version_id=3,
                                   image="icon", price=None, bundle="qq")
        monitor.check(dict(name="QQ", url="https://apps.apple.com/cn/app/id444934666",
                           message={"cache": "app_name"}))
        telegram.assert_not_called()
        self.assertEqual(list(self.lib.rglob("*")), [])

    @patch("monitor.get", return_value=b'{"data":null}')
    def test_null(self, get):
        with self.assertRaises(common.Unavailable):
            monitor.lookup("cn", "123")

    @patch("monitor.lookup")
    @patch("monitor.notify")
    def test_cache_and_push(self, notify, lookup):
        cfg = {
            "name": "QQ",
            "url": "https://apps.apple.com/cn/app/id444934666",
            "message": {
                "cache": "app_name\\n当前最新版本：\\napp_version\\n版本 id 为：\\napp_version_id\\n已缓存到本地等待下一次对比",
                "del": "app_bundle\\n可能已下架，已连续 10 次获取信息失败，最后出现版本为：\\napp_version",
                "up": "app_name\\n发现版本变更：\\napp_version\\n新版本 id 为：\\napp_version_id"
            }
        }
        lookup.return_value = dict(name="QQ", id=444934666, version="1.2", version_id=3,
                                   image="icon", price=None, bundle="qq")
        monitor.check(cfg)
        cache = next(self.lib.rglob("*.js"))
        old = cache.read_text()
        monitor.check(cfg)
        notify.assert_called_once()
        lookup.return_value = dict(lookup.return_value, version="1.3", version_id=4)
        notify.side_effect = common.DeliveryError
        with self.assertRaises(common.DeliveryError):
            monitor.check(cfg)
        self.assertEqual(old, cache.read_text())
        notify.side_effect = None
        monitor.check(cfg)
        self.assertEqual(notify.call_args.args[0], "QQ\n发现版本变更：\n1.2 -> 1.3\n新版本 id 为：\n4")
        lookup.return_value = None
        for i in range(10):
            with self.assertRaises(common.Unavailable):
                monitor.check(cfg)
            self.assertEqual(cache.exists(), i < 9)

    def test_confirmations(self):
        path = self.lib / "x.up"
        for _ in range(9):
            self.assertFalse(monitor.confirmations(path, 123))
        self.assertTrue(monitor.confirmations(path, 123))
        self.assertFalse(monitor.confirmations(path, 456))
