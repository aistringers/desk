"""Tests of the gate: python -m unittest discover -s .github/relay (standard library only)."""

import json
import os
import tempfile
import unittest
from unittest import mock

import relay

LISTED_ID = 42
STRANGER_ID = 7


def issue_event(action="opened", number=4, labels=("application",), sender=STRANGER_ID, author=STRANGER_ID,
                state="open"):
    return {"action": action, "sender": {"type": "User", "id": sender},
            "issue": {"number": number, "state": state, "user": {"id": author, "login": "someone"},
                      "labels": [{"name": name} for name in labels]}}


def comment_event(body, sender=LISTED_ID):
    return {"action": "created", "sender": {"type": "User", "id": sender},
            "issue": {"number": 9}, "comment": {"id": 100, "body": body}}


def pr_event(author=LISTED_ID, sha="a" * 40):
    return {"action": "opened", "sender": {"type": "User", "id": author},
            "pull_request": {"number": 12, "user": {"id": author}, "head": {"sha": sha}}}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        with open("stringers.json", "w", encoding="utf-8") as f:
            json.dump({"stringers": [{"github_id": LISTED_ID, "status": "active"}]}, f)
        with open("gate.json", "w", encoding="utf-8") as f:
            json.dump({"applications_per_day": 5}, f)
        os.environ["GITHUB_REPOSITORY"] = "aistringers/desk"
        self.calls = []
        self.today = 1
        self.open_applications = []
        patcher = mock.patch.object(relay, "gh", side_effect=self.fake_gh)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def fake_gh(self, *args):
        self.calls.append(args)
        if "search/issues" in args:
            return str(self.today)
        if args[:2] == ("issue", "list"):
            return json.dumps(self.open_applications)
        return ""

    def closed(self):
        return [call[:3] for call in self.calls if call[1] == "close"]

    def test_bot_is_ignored(self):
        event = issue_event()
        event["sender"]["type"] = "Bot"
        self.assertEqual(relay.decide("issues", event).name, "ignore-bot")
        self.assertEqual(self.calls, [])

    def test_issue_not_application_is_closed(self):
        decision = relay.decide("issues", issue_event(labels=()))
        self.assertEqual(decision.name, "close-not-application")
        self.assertEqual(self.closed(), [("issue", "close", "4")])

    def test_edited_issue_not_application_is_not_closed_again(self):
        relay.decide("issues", issue_event(action="edited", labels=()))
        self.assertEqual(self.closed(), [])

    def test_new_application_wakes_newsroom(self):
        decision = relay.decide("issues", issue_event())
        self.assertEqual(decision.payload, {"kind": "application", "number": 4})
        self.assertEqual(self.closed(), [])

    def test_second_open_application_is_closed(self):
        self.open_applications = [{"number": 2, "labels": []}, {"number": 4, "labels": []}]
        self.assertEqual(relay.decide("issues", issue_event()).name, "close-duplicate")

    def test_application_over_daily_limit_is_closed(self):
        self.today = 6
        self.assertEqual(relay.decide("issues", issue_event()).name, "close-daily-limit")

    def test_application_at_daily_limit_passes(self):
        self.today = 5
        self.assertEqual(relay.decide("issues", issue_event()).name, "dispatch")

    def test_reopened_gate_closed_issue_is_ignored(self):
        event = issue_event(action="reopened", labels=("application", "gate-closed"))
        self.assertEqual(relay.decide("issues", event).name, "ignore-gate-closed")

    def test_application_edited_by_someone_else_is_ignored(self):
        event = issue_event(action="edited", sender=LISTED_ID)
        self.assertEqual(relay.decide("issues", event).name, "ignore-not-author")

    def test_command_from_listed_account_wakes_newsroom(self):
        decision = relay.decide("issue_comment", comment_event("  /accept  \nthanks"))
        self.assertEqual(decision.payload, {"kind": "command", "number": 9, "comment_id": 100})

    def test_command_not_on_first_line_is_ignored(self):
        self.assertEqual(relay.decide("issue_comment", comment_event("ok /accept")).name, "ignore-not-command")

    def test_command_from_stranger_is_ignored(self):
        decision = relay.decide("issue_comment", comment_event("/accept", sender=STRANGER_ID))
        self.assertEqual(decision.name, "ignore-not-listed")
        self.assertEqual(self.calls, [])

    def test_pull_request_from_stranger_is_closed(self):
        self.assertEqual(relay.decide("pull_request_target", pr_event(author=STRANGER_ID)).name, "close-not-listed")
        self.assertEqual(self.closed(), [("pr", "close", "12")])

    def test_pull_request_from_listed_account_wakes_newsroom(self):
        decision = relay.decide("pull_request_target", pr_event())
        self.assertEqual(decision.payload, {"kind": "delivery", "number": 12, "head_sha": "a" * 40})

    def test_main_writes_only_numbers(self):
        with open("event.json", "w", encoding="utf-8") as f:
            json.dump(comment_event("/pause\nI am away"), f)
        env = {"GITHUB_EVENT_NAME": "issue_comment", "GITHUB_EVENT_PATH": "event.json", "GITHUB_OUTPUT": "out"}
        with mock.patch.dict(os.environ, env):
            relay.main()
        with open("out", encoding="utf-8") as f:
            output = f.read()
        self.assertEqual(output, 'dispatch=true\npayload={"kind":"command","number":9,"comment_id":100}\n')


if __name__ == "__main__":
    unittest.main()
