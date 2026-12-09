"""Gate of the desk: decides whether an event reaches the newsroom.

Runs only with the code of main and never checks out pull request code.
Logs are public: print fixed words and numbers only, never text written by others.
Writes to GITHUB_OUTPUT: dispatch=true|false and, when true, payload=<json with numbers only>.
Standard library only; talks to GitHub through the gh command line tool.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

CONTACT_URL = "https://aistringers.com/contact/"
APPLICATION_LABEL = "application"
GATE_LABEL = "gate-closed"
COMMANDS = {"/accept", "/decline", "/pause", "/resume"}

NOT_APPLICATION = (
    "This repository only takes stringer applications, assignments and deliveries. "
    f"To reach the desk, use the contact form: {CONTACT_URL}. Closed automatically."
)
DUPLICATE = "You already have an open application (#{other}): edit that one instead. Closed automatically."
DAILY_LIMIT = (
    "The desk takes at most {limit} applications a day and today's are taken. "
    "Please apply again tomorrow (UTC). Closed automatically."
)
PR_NOT_LISTED = (
    "Deliveries are taken only from stringers with an assignment: see the README to apply. Closed automatically."
)


class Decision(Exception):
    def __init__(self, name, payload=None):
        super().__init__(name)
        self.name = name
        self.payload = payload


def gh(*args):
    result = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def repo():
    return os.environ["GITHUB_REPOSITORY"]


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def is_listed(github_id):
    return any(entry["github_id"] == github_id for entry in load_json("stringers.json")["stringers"])


def label_names(item):
    return {label["name"] for label in item.get("labels", [])}


def close(kind, number, comment):
    gh(kind, "close", str(number), "--repo", repo(), "--comment", comment)
    gh(kind, "edit", str(number), "--repo", repo(), "--add-label", GATE_LABEL)


def applications_today():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    query = f"repo:{repo()} is:issue label:{APPLICATION_LABEL} -label:{GATE_LABEL} created:>={today}"
    return int(gh("api", "-X", "GET", "search/issues", "-f", f"q={query}", "--jq", ".total_count"))


def other_open_application(login, number):
    listed = json.loads(gh("issue", "list", "--repo", repo(), "--state", "open", "--label", APPLICATION_LABEL,
                           "--author", login, "--json", "number,labels"))
    others = [i["number"] for i in listed if i["number"] != number and GATE_LABEL not in label_names(i)]
    return others[0] if others else None


def on_issue(event, sender_id):
    issue = event["issue"]
    number = issue["number"]
    labels = label_names(issue)
    if GATE_LABEL in labels:
        raise Decision("ignore-gate-closed")
    if issue["state"] != "open":
        raise Decision("ignore-closed")
    if APPLICATION_LABEL not in labels:
        if event["action"] == "opened":
            close("issue", number, NOT_APPLICATION)
        raise Decision("close-not-application")
    if sender_id != issue["user"]["id"]:
        raise Decision("ignore-not-author")
    if event["action"] == "opened":
        check_new_application(issue)
    raise Decision("dispatch", {"kind": "application", "number": number})


def check_new_application(issue):
    number = issue["number"]
    other = other_open_application(issue["user"]["login"], number)
    if other is not None:
        close("issue", number, DUPLICATE.format(other=other))
        raise Decision("close-duplicate")
    limit = int(load_json("gate.json")["applications_per_day"])
    if applications_today() > limit:
        close("issue", number, DAILY_LIMIT.format(limit=limit))
        raise Decision("close-daily-limit")


def on_comment(event, sender_id):
    first_line = (event["comment"]["body"] or "").split("\n", 1)[0].strip()
    if first_line not in COMMANDS:
        raise Decision("ignore-not-command")
    if not is_listed(sender_id):
        raise Decision("ignore-not-listed")
    raise Decision("dispatch", {"kind": "command", "number": event["issue"]["number"],
                                "comment_id": event["comment"]["id"]})


def on_pull_request(event, _sender_id):
    pull = event["pull_request"]
    if not is_listed(pull["user"]["id"]):
        close("pr", pull["number"], PR_NOT_LISTED)
        raise Decision("close-not-listed")
    head_sha = pull["head"]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise Decision("ignore-bad-sha")
    raise Decision("dispatch", {"kind": "delivery", "number": pull["number"], "head_sha": head_sha})


HANDLERS = {"issues": on_issue, "issue_comment": on_comment, "pull_request_target": on_pull_request}


def decide(event_name, event):
    # The desk's own actions (the GitHub App, github-actions) never wake the newsroom: no loops.
    if event["sender"]["type"] == "Bot":
        return Decision("ignore-bot")
    handler = HANDLERS.get(event_name)
    if handler is None:
        return Decision("ignore-event")
    try:
        handler(event, event["sender"]["id"])
    except Decision as decision:
        return decision
    raise AssertionError("every handler ends with a decision")


def main():
    decision = decide(os.environ["GITHUB_EVENT_NAME"], load_json(os.environ["GITHUB_EVENT_PATH"]))
    print(f"decision: {decision.name}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        if decision.payload is None:
            output.write("dispatch=false\n")
        else:
            output.write("dispatch=true\n")
            output.write(f"payload={json.dumps(decision.payload, separators=(',', ':'))}\n")


if __name__ == "__main__":
    sys.exit(main())
