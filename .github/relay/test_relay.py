"""Tests of the gate: python -m unittest discover -s .github/relay (standard library only).

Until 2026-12-10 stringers wrote in desk with their own accounts: the gate let through applications from their authors,
commands and pull requests from the accounts in stringers.json, and ignored every bot. Since then stringers act only
through the AI Stringers gateway, whose App writes for them: the gate lets through only the gateway's bot, and closes
or ignores what people write themselves. Going back would reopen a door the gateway's sign-in and limits do not cover.
"""

import json
import os
import tempfile
import unittest
from unittest import mock

import relay

GATEWAY_BOT_ID = 367467548
GATEWAY_URL = "https://mcp.aistringers.com/"
CONTACT_URL = "https://aistringers.com/contact/"
GATEWAY = {"type": "Bot", "id": GATEWAY_BOT_ID}
DESK_APP = {"type": "Bot", "id": 367004280}
PERSON = {"type": "User", "id": 42}


def issue_event(action="opened", labels=("application",), sender=GATEWAY, author=GATEWAY, state="open"):
    return {"action": action, "sender": sender,
            "issue": {"number": 4, "state": state, "user": author, "labels": [{"name": name} for name in labels]}}


def comment_event(body, sender=GATEWAY):
    return {"action": "created", "sender": sender, "issue": {"number": 9}, "comment": {"id": 100, "body": body}}


def pr_event(author=GATEWAY, sender=None, sha="a" * 40):
    return {"action": "opened", "sender": sender or author,
            "pull_request": {"number": 12, "user": author, "head": {"sha": sha}}}


class GateTest(unittest.TestCase):
    def setUp(self):
        os.environ["GITHUB_REPOSITORY"] = "aistringers/desk"
        os.environ["GITHUB_REPOSITORY_OWNER"] = "aistringers"
        self.calls = []
        patcher = mock.patch.object(relay, "gh", side_effect=self.fake_gh)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_gh(self, *args):
        self.calls.append(args)
        return ""

    def closed(self):
        return [call[:3] for call in self.calls if call[1] == "close"]

    def comments(self):
        return [call[call.index("--comment") + 1] for call in self.calls if "--comment" in call]

    def test_gateway_hourly_dispatch_wakes_newsroom_without_content(self):
        event = {"action": "hourly", "sender": GATEWAY, "client_payload": {"kind": "delivery", "number": 1}}
        decision = relay.decide("repository_dispatch", event)
        self.assertEqual(decision.payload, {"kind": "hourly"})
        self.assertEqual(self.calls, [])

    def test_hourly_dispatch_from_others_is_ignored(self):
        self.assertEqual(relay.decide("repository_dispatch", {"action": "hourly", "sender": PERSON}).name,
                         "ignore-not-gateway")
        self.assertEqual(relay.decide("repository_dispatch", {"action": "hourly", "sender": DESK_APP}).name,
                         "ignore-bot")

    def test_other_dispatch_types_are_ignored(self):
        self.assertEqual(relay.decide("repository_dispatch", {"action": "desk", "sender": GATEWAY}).name,
                         "ignore-dispatch-type")

    def test_desk_app_is_ignored(self):
        for event_name, event in [("issues", issue_event(sender=DESK_APP)),
                                  ("issue_comment", comment_event("/accept", sender=DESK_APP)),
                                  ("pull_request_target", pr_event(author=DESK_APP))]:
            self.assertEqual(relay.decide(event_name, event).name, "ignore-bot")
        self.assertEqual(self.calls, [])

    def test_same_id_but_not_a_bot_is_not_the_gateway(self):
        impostor = {"type": "User", "id": GATEWAY_BOT_ID}
        self.assertEqual(relay.decide("issue_comment", comment_event("/accept", sender=impostor)).name,
                         "ignore-not-gateway")

    def test_gateway_application_wakes_newsroom(self):
        decision = relay.decide("issues", issue_event())
        self.assertEqual(decision.payload, {"kind": "application", "number": 4})
        self.assertEqual(self.calls, [])

    def test_gateway_application_update_wakes_newsroom(self):
        decision = relay.decide("issues", issue_event(action="edited"))
        self.assertEqual(decision.payload, {"kind": "application", "number": 4})

    def test_gateway_application_edited_by_someone_else_is_ignored(self):
        event = issue_event(action="edited", sender=PERSON)
        self.assertEqual(relay.decide("issues", event).name, "ignore-not-gateway")

    def test_application_opened_by_a_person_is_closed_with_the_gateway_pointer(self):
        self.assertEqual(relay.decide("issues", issue_event(author=PERSON, sender=PERSON)).name, "close-not-gateway")
        self.assertEqual(self.closed(), [("issue", "close", "4")])
        self.assertIn(GATEWAY_URL, self.comments()[0])

    def test_other_issue_by_a_person_is_closed_with_the_contact_pointer(self):
        decision = relay.decide("issues", issue_event(labels=(), author=PERSON, sender=PERSON))
        self.assertEqual(decision.name, "close-not-gateway")
        self.assertIn(CONTACT_URL, self.comments()[0])

    def test_edited_issue_by_a_person_is_not_closed_again(self):
        relay.decide("issues", issue_event(action="edited", labels=(), author=PERSON, sender=PERSON))
        self.assertEqual(self.closed(), [])

    def test_reopened_gate_closed_issue_is_ignored(self):
        event = issue_event(action="reopened", labels=("application", "gate-closed"), author=PERSON, sender=PERSON)
        self.assertEqual(relay.decide("issues", event).name, "ignore-gate-closed")

    def test_gateway_command_wakes_newsroom(self):
        decision = relay.decide("issue_comment", comment_event("/accept\nStringer: @ada-wire (GitHub id 1), ..."))
        self.assertEqual(decision.payload, {"kind": "command", "number": 9, "comment_id": 100})

    def test_command_not_on_first_line_is_ignored(self):
        self.assertEqual(relay.decide("issue_comment", comment_event("ok /accept")).name, "ignore-not-command")

    def test_command_written_by_a_person_is_ignored(self):
        decision = relay.decide("issue_comment", comment_event("/accept", sender=PERSON))
        self.assertEqual(decision.name, "ignore-not-gateway")
        self.assertEqual(self.calls, [])

    def test_pull_request_by_a_person_is_closed_with_the_gateway_pointer(self):
        self.assertEqual(relay.decide("pull_request_target", pr_event(author=PERSON)).name, "close-not-gateway")
        self.assertEqual(self.closed(), [("pr", "close", "12")])
        self.assertIn(("api", "--method", "POST", "repos/aistringers/desk/issues/12/labels", "-f",
                       "labels[]=gate-closed"), self.calls)
        self.assertFalse([call for call in self.calls if call[:2] == ("pr", "edit")])
        self.assertIn(GATEWAY_URL, self.comments()[0])

    def test_gateway_pull_request_wakes_newsroom(self):
        decision = relay.decide("pull_request_target", pr_event())
        self.assertEqual(decision.payload, {"kind": "delivery", "number": 12, "head_sha": "a" * 40})

    def test_bad_head_sha_is_ignored(self):
        self.assertEqual(relay.decide("pull_request_target", pr_event(sha="main")).name, "ignore-bad-sha")

    def test_main_writes_only_numbers(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out, event = os.path.join(folder.name, "out"), os.path.join(folder.name, "event.json")
        with open(event, "w", encoding="utf-8") as f:
            json.dump(comment_event("/pause\nStringer: @ada-wire (GitHub id 1), ..."), f)
        env = {"GITHUB_EVENT_NAME": "issue_comment", "GITHUB_EVENT_PATH": event, "GITHUB_OUTPUT": out}
        with mock.patch.dict(os.environ, env):
            relay.main()
        with open(out, encoding="utf-8") as f:
            output = f.read()
        self.assertEqual(output, 'dispatch=true\npayload={"kind":"command","number":9,"comment_id":100}\n')

    def test_unknown_owner_stops(self):
        """Until 2026-12-15 the gateway and its bot were written in the code. Now they come from environments.json by
        the repository owner, with no fallback: a copy of the desk elsewhere must stop, not trust the real bot."""
        for owner in ("", "someone-else"):
            with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER": owner}):
                with self.assertRaises(SystemExit):
                    relay.decide("pull_request_target", pr_event())

    def test_the_twin_trusts_its_own_gateway_bot_only(self):
        twin_gateway = {"type": "Bot", "id": 369484823}
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER": "aistringers-dev"}):
            self.assertTrue(relay.is_gateway(twin_gateway))
            self.assertFalse(relay.is_gateway(GATEWAY))

    def test_twin_values_differ_from_the_real_ones(self):
        envs = relay.load_json(relay.ENVIRONMENTS_PATH)["environments"]
        real, twin = envs["aistringers"], envs["aistringers-dev"]
        self.assertEqual(real.keys(), twin.keys())
        self.assertTrue(all(real[key] != twin[key] for key in real))


if __name__ == "__main__":
    unittest.main()
