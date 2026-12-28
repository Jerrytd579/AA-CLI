"""Check delivery with a fake HTTPS connection. Tests never play a sound or contact Discord."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aa_cli.config.alerts import VARIABLE, Alerts, configure, webhook_path
from aa_cli.config.commands import RunOptions
from aa_cli.config.settings import Settings
from aa_cli.gameplay.alerts import AlertChannel, deliver, post_discord, summary
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.session import Live


class SessionAlerts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings = Settings.load(self.root)
        self.hook = "https://discord.com/api/webhooks/" + ("1" * 18) + "/" + ("a" * 60)
        self.enterContext(patch.dict(os.environ, {VARIABLE: self.hook}))
        self.transport = self.enterContext(patch("aa_cli.gameplay.alerts.HTTPSConnection"))
        self.client = self.transport.return_value
        self.client.getresponse.return_value.status = 200
        self.r = Run(
            self.settings, "Summer Hunt", threading.Event(), "repeat", options=RunOptions(loss_streak=2)
        )

    def test_off_by_default_and_url_never_saved(self):
        self.assertIsNone(AlertChannel.open(self.settings))
        configure(self.root, ["discord", "matches"])
        self.assertEqual(
            json.loads((self.root / "alerts.json").read_text()), {"channel": "discord", "events": "matches"}
        )
        self.assertNotIn(self.hook, configure(self.root, []))
        self.transport.assert_not_called()
        configure(self.root, ["off"])
        self.assertIsNone(AlertChannel.open(self.settings))

    def test_bad_destination_cannot_be_enabled(self):
        for raw in (
            "",
            self.hook.replace("https:", "http:"),
            self.hook.replace("discord.com", "discord.com.invalid"),
            self.hook + "?wait=false",
            self.hook + "\r\nInvalid: x",
            self.hook + "/more",
        ):
            with self.subTest(raw=raw), patch.dict(os.environ, {VARIABLE: raw}):
                self.assertIsNone(webhook_path())
                with self.assertRaises(ValueError):
                    configure(self.root, ["discord"])
                self.assertFalse(post_discord("ignored"))
        self.transport.assert_not_called()

    def test_only_selected_numbers_are_sent_and_mentions_are_disabled(self):
        self.r.message = "private failure with secret text"
        self.r.level = "secret custom route @everyone"
        self.r.queue_position = (2, 3)
        self.r.completed = 5
        self.assertTrue(post_discord(summary(self.r, "Needs attention")))
        self.transport.assert_called_once_with("discord.com", timeout=4)
        args, kwargs = self.client.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("?wait=true"))
        message = json.loads(kwargs["body"])
        self.assertNotIn("secret", message["content"])
        self.assertNotIn("@everyone", message["content"])
        self.assertIn("Task 2/3", message["content"])
        self.assertEqual(message["allowed_mentions"], {"parse": []})
        self.client.close.assert_called_once()

    def test_network_failure_and_redirect_do_not_escape_or_log_secrets(self):
        with self.assertLogs("aa_cli.gameplay.alerts", level="WARNING") as captured:
            self.client.getresponse.return_value.status = 302
            deliver(Alerts("discord"), "Test", False)
            self.client.request.side_effect = OSError(self.hook)
            deliver(Alerts("discord"), "Test", False)
        self.assertEqual(self.client.request.call_count, 2)
        self.assertNotIn(self.hook, str(captured.output))
        self.assertEqual(self.client.close.call_count, 2)

    def test_issue_only_ignores_success_and_f8_but_reports_loss_guard(self):
        sender = AlertChannel(Alerts("sound", "issues"))
        self.addCleanup(sender.close)
        self.r.task_complete = True
        with patch("aa_cli.gameplay.alerts.deliver") as send:
            sender.ended(self.r, True)
            send.assert_not_called()
            self.r.progress.loss_streak = 2
            sender.ended(self.r, True)
            sender.pending.result(timeout=2)
            self.assertTrue(send.call_args.args[2])
            self.assertIn("Loss streak", send.call_args.args[1])
            self.r.cancel.set()
            sender.ended(self.r, False)
            self.assertEqual(send.call_count, 1)

    def test_live_worker_and_queue_share_sender_but_recordings_are_offline(self):
        live = Live(self.settings)
        live.session = self.r
        alerts = Mock()
        self.r.worker = Mock(return_value=True)
        with patch.object(AlertChannel, "open", return_value=alerts) as configure_alerts:
            self.r.recording = Mock()
            live._worker()
            configure_alerts.assert_not_called()
            self.r.recording = None
            live._worker()
            alerts.ended.assert_called_once_with(self.r, True)
            alerts.close.assert_called_once()

    def test_intermediate_match_then_goal_has_just_one_final_summary(self):
        sender = AlertChannel(Alerts("discord", "matches"))
        self.addCleanup(sender.close)
        self.r.progress.pearls = 27000
        with patch("aa_cli.gameplay.alerts.deliver") as send:
            sender.match(self.r)
            sender.pending.result(timeout=2)
            self.r.progress.reason = "Goal"
            self.r.mode = "play"
            self.r.task_complete = True
            sender.match(self.r)
            sender.ended(self.r, True)
            sender.pending.result(timeout=2)
            self.assertEqual(send.call_count, 2)
            self.assertIn("27,000 confirmed pearls", send.call_args.args[1])
            self.assertIn("Run complete", send.call_args.args[1])
