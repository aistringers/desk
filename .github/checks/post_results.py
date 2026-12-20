"""Posts the results of stringer-kit checks as a comment on a PR or issue.

Fixed phrases only: no source text, no excerpt text, no delivery content.
Runs with the code of main and never reads pull request code.
Standard library only; talks to GitHub through the gh command line tool.
"""

import argparse
import json
import os
import subprocess
import sys
from urllib.parse import urlsplit

MARKER = "<!-- checks -->"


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
    parts = urlsplit(url)
    host = parts.hostname or url
    path = parts.path.rstrip("/")
    if len(path) > 40:
        path = path[:37] + "..."
    return f"{host}{path}"


def build_comment(data, sha):
    if data is None:
        return f"{MARKER}\n### Checks\n\n⚠ Could not read the results."

    lines = [MARKER]
    kind = data.get("kind", "document")

    fmt = data.get("format", {})
    if not fmt.get("ok", False):
        problems = fmt.get("problems", [])
        lines += ["### Format check", "",
                   f"✗ {kind.capitalize()}: {len(problems)} problem(s)"]
        for p in problems:
            lines.append(f"- **{p.get('where', '?')}**: {p.get('message', '?')}")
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
        n = s.get("number", "?")
        url = short_url(s.get("url", "?"))
        state = s.get("state", "?")
        if state == "read":
            read_col = "✓ read" + (" (via archive)" if s.get("via_archive") else "")
        elif state == "excluded":
            read_col = "— excluded"
        elif state == "context-only":
            read_col = "— context only"
        elif state == "broken":
            read_col = f"✗ broken ({s.get('problem', '')})"
        elif state == "not-read":
            read_col = f"✗ not read ({s.get('problem', '')})"
        else:
            read_col = state
        archive_col = "✓" if s.get("has_archive_url") else "—"
        lines.append(f"| {n} | {url} | {read_col} | {archive_col} |")

    claims = sources.get("claims", {})
    noted = {cid: note for cid, note in claims.items() if note}
    if noted:
        parts = []
        for cid, note in sorted(noted.items()):
            tag = "excerpt not found" if note == "excerpt_not_found" else "no readable source"
            parts.append(f"{cid} ({tag})")
        lines += ["", f"**Claims with a doubt**: {', '.join(parts)}"]

    lines.append(f"\n**Independent publishers**: {sources.get('publishers', '?')}")

    reasons = sources.get("reasons", [])
    if reasons:
        lines += ["", "✗ **Sources did not pass**:"]
        for r in reasons:
            lines.append(f"- {r}")
    else:
        if noted:
            lines.append("\n✓ Sources passed (the doubts above go to an editor, not held against the stringer).")
        else:
            lines.append("\n✓ Sources passed.")

    if sha:
        lines.append(f"\n<sub>Checked commit: {sha[:12]}</sub>")

    return "\n".join(lines)


def post_comment(target, number, body):
    existing = gh("api", f"repos/{repo()}/issues/{number}/comments", "--jq",
                  f'[.[] | select(.body | startswith("{MARKER}"))][0].id // empty')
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
