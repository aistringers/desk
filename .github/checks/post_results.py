"""Posts the results of stringer-kit checks as a comment on a PR or issue.

Fixed phrases only: no source text, no excerpt text, no delivery content. A format problem shows the kit's `reason`
(a fixed phrase of ours, never the document's text; its `message` may quote the document and is not shown), and every
value taken from the document (field paths, claim ids, sites) keeps only plain characters, so no markdown, mention or
link of someone else's reaches the public comment (review 2026-12-22, block 5).
Runs with the code of main and never reads pull request code.
Standard library only; talks to GitHub through the gh command line tool.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

MARKER = "<!-- checks -->"
BOT = "github-actions[bot]"
MAX_PROBLEMS = 50  # GitHub refuses a comment over 65 536 characters
NO_REASON = "does not follow the rules (run the kit's check for details)"
PLAIN = re.compile(r"[^A-Za-z0-9._~/:-]")


def plain(text, limit=80):
    """Only letters, digits and . _ ~ / : - (anything else becomes `_`), inside a code span: no markdown, @mention or
    new line, and GitHub never makes a link of a code span (review of the fix, 2026-12-22: a key like
    `https://evil.example/login` was linked)."""
    text = PLAIN.sub("_", str(text))
    text = text if len(text) <= limit else text[:limit - 3] + "..."
    return f"`{text}`"


def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr.strip(), file=sys.stderr)
        result.check_returncode()
    return result.stdout.strip()


def repo():
    return os.environ["GITHUB_REPOSITORY"]


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"warning: could not read {path}: {e}", file=sys.stderr)
        return None


def short_url(url):
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return "`unavailable`"
    host = PLAIN.sub("_", parts.hostname or "?")[:60]
    path = PLAIN.sub("_", parts.path.rstrip("/"))
    path = path if len(path) <= 40 else path[:37] + "..."
    return f"`{host}{path}`"


def plain_reason(reason):
    """The kit's fixed phrase, with the same characters as `plain` plus spaces, commas and brackets."""
    text = re.sub(r"[^A-Za-z0-9 ._~/:,()'-]", "_", str(reason))
    return text[:200]


def build_comment(data, sha):
    if data is None:
        return f"{MARKER}\n### Checks\n\n⚠ Could not read the results."

    lines = [MARKER]
    kind = data.get("kind") if data.get("kind") in ("delivery", "application") else "document"

    fmt = data.get("format", {})
    if not fmt.get("ok", False):
        problems = fmt.get("problems", [])
        lines += ["### Format check", "",
                   f"✗ {kind.capitalize()}: {len(problems)} problem(s)"]
        for p in problems[:MAX_PROBLEMS]:
            lines.append(f"- {plain(p.get('where', '?'))}: {p.get('reason') and plain_reason(p['reason']) or NO_REASON}")
        if len(problems) > MAX_PROBLEMS:
            lines.append(f"- and {len(problems) - MAX_PROBLEMS} more")
        if sha:
            lines.append(f"\n<sub>Checked commit: {sha[:12]}</sub>")
        return "\n".join(lines)

    sources = data.get("sources")
    if sources is None:
        lines += [f"### Format check", "", f"✓ {kind.capitalize()} format OK."]
        if sha:
            lines.append(f"\n<sub>Checked commit: {sha[:12]}</sub>")
        return "\n".join(lines)

    lines += ["### Source check", "", "**Sources**", "",
              "| # | Site | Read | Archive |",
              "|---|------|------|---------|"]
    for s in sources.get("results", []):
        n = s.get("number") if isinstance(s.get("number"), int) else "?"
        url = short_url(s.get("url", "?"))
        state = s.get("state", "?")
        if state == "read":
            read_col = "✓ read" + (" (via archive)" if s.get("via_archive") else "")
        elif state == "excluded":
            read_col = "— excluded"
        elif state == "context-only":
            read_col = "— context only"
        elif state == "broken":
            read_col = f"✗ broken ({plain(s.get('problem', ''), 30)})"
        elif state == "not-read":
            read_col = f"✗ not read ({plain(s.get('problem', ''), 30)})"
        else:
            read_col = plain(state, 20)
        archive_col = "✓" if s.get("has_archive_url") else "—"
        lines.append(f"| {n} | {url} | {read_col} | {archive_col} |")

    claims = sources.get("claims", {})
    noted = {cid: note for cid, note in claims.items() if note}
    if noted:
        parts = []
        for cid, note in sorted(noted.items()):
            tag = "excerpt not found" if note == "excerpt_not_found" else "no readable source"
            parts.append(f"{plain(cid, 20)} ({tag})")
        lines += ["", f"**Claims with a doubt**: {', '.join(parts)}"]

    lines.append(f"\n**Independent publishers**: {sources.get('publishers') if isinstance(sources.get('publishers'), int) else '?'}")

    reasons = sources.get("reasons", [])
    if reasons:
        lines += ["", "✗ **Sources did not pass**:"]
        for r in reasons:
            lines.append(f"- {plain_reason(str(r).removeprefix('- '))}")
    else:
        if noted:
            lines.append("\n✓ Sources passed (the doubts above go to an editor, not held against the stringer).")
        else:
            lines.append("\n✓ Sources passed.")

    if sha:
        lines.append(f"\n<sub>Checked commit: {sha[:12]}</sub>")

    return "\n".join(lines)


def own_comment(number):
    """The id of the checks comment already there, or "": only one written by this workflow. The marker alone is not
    enough, anyone can write it (review 2026-12-22): the run failed on it, or its author could change our text later."""
    ids = gh("api", "--paginate", f"repos/{repo()}/issues/{number}/comments?per_page=100", "--jq",
             f'.[] | select(.user.login == "{BOT}" and (.body | startswith("{MARKER}"))) | .id')
    return ids.split("\n")[0].strip()


def post_comment(target, number, body):
    existing = own_comment(number)
    if existing:
        gh("api", "--method", "PATCH", f"repos/{repo()}/issues/comments/{existing}", "-f", f"body={body}")
        print(f"Updated comment {existing} on {target} #{number}")
    else:
        gh("api", "--method", "POST", f"repos/{repo()}/issues/{number}/comments", "-f", f"body={body}")
        print(f"Posted comment on {target} #{number}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, help="path to the check results JSON")
    parser.add_argument("--target", required=True, choices=["pr", "issue"], help="where to post")
    parser.add_argument("--number", required=True, help="PR or issue number")
    parser.add_argument("--sha", default="", help="head commit SHA (for the footer)")
    args = parser.parse_args()

    data = load(args.results)
    body = build_comment(data, args.sha)
    post_comment(args.target, args.number, body)


if __name__ == "__main__":
    main()
