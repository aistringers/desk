"""Gate of the desk: decides whether an event reaches the newsroom.

Stringers act in desk only through the AI Stringers gateway (https://mcp.aistringers.com/): its GitHub App opens the
applications and the delivery pull requests and writes the commands, for the stringer who signed in. So the gate lets
through only what the gateway's bot writes, recognised by its account id; the newsroom then reads who the stringer is.
Everything else is closed with a pointer, or ignored. The desk's own App (the newsroom's answers) stays ignored, so the
newsroom never wakes itself. One open application per stringer and the daily limit are checked by the gateway.
The gateway's hourly repository_dispatch of type `hourly` (no content) was removed from the gateway on 2026-12-15: the
judgment Worker wakes the newsroom at its deadlines. The gate still knows it, and nothing sends it any more.
The workflow passes the payload to the gateway with the run's OIDC token (since 2026-12-22), the App key as fallback.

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
from pathlib import Path

ENVIRONMENTS_PATH = Path(__file__).with_name("environments.json")
"""Real desk and its test twin: gateway, contact page and the gateway App's bot account, by repository owner."""
APPLICATION_LABEL = "application"
GATE_LABEL = "gate-closed"
COMMANDS = {"/accept", "/decline", "/pause", "/resume"}
HOURLY_EVENT = "hourly"
"""Event type of the gateway's hourly repository_dispatch; any client_payload is ignored."""

NOT_APPLICATION = (
    "This repository only takes stringer applications, assignments and deliveries. "
    "To reach the desk, use the contact form: {contact_url}. Closed automatically."
)
USE_GATEWAY = (
    "Stringers apply and deliver only through the AI Stringers gateway: {gateway_url} "
    "(see the README). Closed automatically."
)


class Decision(Exception):
    def __init__(self, name, payload=None):
        super().__init__(name)
        self.name = name
        self.payload = payload


def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr.strip(), file=sys.stderr)
        result.check_returncode()
    return result.stdout.strip()


def repo():
    return os.environ["GITHUB_REPOSITORY"]


def environment():
    """The values of the organization this repository belongs to; an unknown owner or a missing bot id stops."""
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    values = load_json(ENVIRONMENTS_PATH)["environments"].get(owner)
    if values is None or values["gateway_bot_id"] is None:
        raise SystemExit(f"no environment for owner {owner!r}")
    return values


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def is_gateway(user):
    return user["type"] == "Bot" and user["id"] == environment()["gateway_bot_id"]


def label_names(item):
    return {label["name"] for label in item.get("labels", [])}


def close(kind, number, comment):
    gh(kind, "close", str(number), "--repo", repo(), "--comment", comment)
    # The REST call, not `gh pr edit`: that one also reads the pull request's projects, which this token may not
    # (desk#20, 2026-12-11: the pull request was closed but the run failed). Issues and pull requests share it.
    gh("api", "--method", "POST", f"repos/{repo()}/issues/{number}/labels", "-f", f"labels[]={GATE_LABEL}")


def on_issue(event):
    issue = event["issue"]
    labels = label_names(issue)
    if GATE_LABEL in labels:
        raise Decision("ignore-gate-closed")
    if issue["state"] != "open":
        raise Decision("ignore-closed")
    if not is_gateway(issue["user"]):
        close_issue_not_from_gateway(event, labels)
    if APPLICATION_LABEL not in labels:
        raise Decision("ignore-not-application")
    if not is_gateway(event["sender"]):
        raise Decision("ignore-not-gateway")
    raise Decision("dispatch", {"kind": "application", "number": issue["number"]})


def close_issue_not_from_gateway(event, labels):
    if event["action"] != "opened":
        raise Decision("ignore-not-gateway")
    text = USE_GATEWAY if APPLICATION_LABEL in labels else NOT_APPLICATION
    close("issue", event["issue"]["number"], text.format(**environment()))
    raise Decision("close-not-gateway")


def on_comment(event):
    first_line = (event["comment"]["body"] or "").split("\n", 1)[0].strip()
    if first_line not in COMMANDS:
        raise Decision("ignore-not-command")
    if not is_gateway(event["sender"]):
        raise Decision("ignore-not-gateway")
    raise Decision("dispatch", {"kind": "command", "number": event["issue"]["number"],
                                "comment_id": event["comment"]["id"]})


def on_pull_request(event):
    pull = event["pull_request"]
    if not is_gateway(pull["user"]):
        close("pr", pull["number"], USE_GATEWAY.format(**environment()))
        raise Decision("close-not-gateway")
    head_sha = pull["head"]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise Decision("ignore-bad-sha")
    raise Decision("dispatch", {"kind": "delivery", "number": pull["number"], "head_sha": head_sha})


def on_dispatch(event):
    if event["action"] != HOURLY_EVENT:
        raise Decision("ignore-dispatch-type")
    if not is_gateway(event["sender"]):
        raise Decision("ignore-not-gateway")
    raise Decision("dispatch", {"kind": HOURLY_EVENT})


HANDLERS = {"issues": on_issue, "issue_comment": on_comment, "pull_request_target": on_pull_request,
            "repository_dispatch": on_dispatch}


def decide(event_name, event):
    # Bots other than the gateway (the desk's own App, github-actions) never wake the newsroom: no loops.
    if event["sender"]["type"] == "Bot" and not is_gateway(event["sender"]):
        return Decision("ignore-bot")
    handler = HANDLERS.get(event_name)
    if handler is None:
        return Decision("ignore-event")
    try:
        handler(event)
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
