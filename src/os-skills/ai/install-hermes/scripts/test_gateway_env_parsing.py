#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regression tests for Hermes installer .env gateway detection."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("install.sh")
MESSAGING = "Messaging platform token detected!"
WHATSAPP_PAIRING = "WhatsApp pairing skipped (non-interactive)"


class GatewayEnvParsingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.hermes_home = self.root / "hermes"
        self.hermes_home.mkdir()

        body = SCRIPT.read_text(encoding="utf-8").rstrip()
        self.assertTrue(body.endswith("main"), "installer must end in a bare main invocation")
        body = body[: -len("main")]
        body += (
            '\nIS_INTERACTIVE=false\n'
            'can_use_tty() { return 1; }\n'
            'maybe_start_gateway\n'
        )
        self.scenario = self.root / "scenario.sh"
        self.scenario.write_text(body, encoding="utf-8")

    def run_gateway(self, env_text):
        (self.hermes_home / ".env").write_bytes(env_text.encode("utf-8"))
        result = subprocess.run(
            ["bash", str(self.scenario)],
            capture_output=True,
            text=True,
            env=dict(os.environ, HERMES_HOME=str(self.hermes_home)),
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_disabled_whatsapp_values_do_not_trigger_gateway(self):
        for value in ("false", "0", "no", "off", "FALSE", '"Off"', "'NO'"):
            with self.subTest(value=value):
                output = self.run_gateway(f"WHATSAPP_ENABLED={value}\n")
                self.assertNotIn(MESSAGING, output)
                self.assertNotIn(WHATSAPP_PAIRING, output)

    def test_empty_token_values_do_not_trigger_gateway(self):
        cases = (
            'TELEGRAM_BOT_TOKEN=""\n',
            "SLACK_BOT_TOKEN=''\n",
            "DISCORD_BOT_TOKEN=   \n",
            "SLACK_APP_TOKEN= # configured later\n",
            'TELEGRAM_BOT_TOKEN="your-token-here"\n',
            "# TELEGRAM_BOT_TOKEN=not-a-real-setting\n",
        )
        for env_text in cases:
            with self.subTest(env_text=env_text):
                output = self.run_gateway(env_text)
                self.assertNotIn(MESSAGING, output)

    def test_last_definition_wins_for_tokens(self):
        output = self.run_gateway(
            'TELEGRAM_BOT_TOKEN="first-token"\n'
            'TELEGRAM_BOT_TOKEN=""\n'
        )
        self.assertNotIn(MESSAGING, output)

        output = self.run_gateway(
            'TELEGRAM_BOT_TOKEN=""\n'
            'export TELEGRAM_BOT_TOKEN = "last-token" # active\n'
        )
        self.assertIn(MESSAGING, output)

    def test_last_definition_wins_for_whatsapp_boolean(self):
        output = self.run_gateway(
            "WHATSAPP_ENABLED=false\n"
            "WHATSAPP_ENABLED=true\n"
        )
        self.assertIn(MESSAGING, output)
        self.assertIn(WHATSAPP_PAIRING, output)

        output = self.run_gateway(
            "WHATSAPP_ENABLED=true\n"
            "WHATSAPP_ENABLED=false\n"
        )
        self.assertNotIn(MESSAGING, output)
        self.assertNotIn(WHATSAPP_PAIRING, output)

    def test_export_quotes_case_and_crlf_are_supported(self):
        output = self.run_gateway('export WHATSAPP_ENABLED="TRUE"\r\n')
        self.assertIn(MESSAGING, output)
        self.assertIn(WHATSAPP_PAIRING, output)

    def test_quoted_token_with_inline_comment_triggers_gateway(self):
        output = self.run_gateway(
            'export TELEGRAM_BOT_TOKEN = "real-token" # bot token\n'
        )
        self.assertIn(MESSAGING, output)
        self.assertNotIn(WHATSAPP_PAIRING, output)

    def test_hash_inside_unquoted_token_is_preserved(self):
        output = self.run_gateway("TELEGRAM_BOT_TOKEN=abc#def\n")
        self.assertIn(MESSAGING, output)

    def test_whatsapp_true_alone_triggers_pairing_but_false_does_not(self):
        output = self.run_gateway("WHATSAPP_ENABLED=yes\n")
        self.assertIn(MESSAGING, output)
        self.assertIn(WHATSAPP_PAIRING, output)

        output = self.run_gateway(
            "WHATSAPP_ENABLED=false\n"
            'TELEGRAM_BOT_TOKEN="real-token"\n'
        )
        self.assertIn(MESSAGING, output)
        self.assertNotIn(WHATSAPP_PAIRING, output)


if __name__ == "__main__":
    unittest.main()
