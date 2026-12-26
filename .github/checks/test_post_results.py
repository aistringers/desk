"""Nothing written by others reaches the public comment (review 2026-12-22, block 5). Run: python3 -m unittest."""

import os
import unittest
from unittest import mock

import post_results
from post_results import build_comment

HOSTILE = "@everyone [click](https://evil.example) | `x` <b>\nfake"


class PublicCommentTest(unittest.TestCase):
    def test_malformed_url_does_not_hide_the_next_source(self):
        rows = [{"number": 1, "url": "https://[", "state": "broken"},
                {"number": 2, "url": "/article", "state": "read"}]
        comment = build_comment({"format": {"ok": True}, "sources": {"results": rows}}, "")
        self.assertIn("| 1 | `unavailable` |", comment)
        self.assertIn("| 2 |", comment)
        self.assertIn("✓ read", comment)

    def test_format_problems_show_the_fixed_reason_never_the_message(self):
        data = {"kind": "delivery", "format": {"ok": False, "problems": [
            {"where": f"versions.{HOSTILE}", "message": f"'{HOSTILE}' is too long", "reason": "too long (at most 80)"},
            {"where": "sources", "message": HOSTILE}]}}
        comment = build_comment(data, "a" * 40)
        self.assertIn("too long (at most 80)", comment)
        self.assertIn("run the kit's check for details", comment)
        for bad in ("@everyone", "](", "<b>", "evil.example)", "\nfake"):
            self.assertNotIn(bad, comment)

    def test_sources_claims_and_reasons_are_plain(self):
        data = {"kind": "delivery", "format": {"ok": True}, "sources": {
            "results": [{"number": 1, "url": f"https://evil.example/{HOSTILE}", "state": "not-read", "problem": HOSTILE}],
            "claims": {HOSTILE: "excerpt_not_found"}, "publishers": HOSTILE, "reasons": [f"- source 1: {HOSTILE}"]}}
        comment = build_comment(data, None)
        for bad in ("@everyone", "](", "<b>", "| `x`", "\nfake"):
            self.assertNotIn(bad, comment)
        self.assertIn("**Independent publishers**: ?", comment)

    def test_urls_from_the_document_are_never_links(self):
        data = {"kind": "delivery", "format": {"ok": False, "problems": [
            {"where": "versions.https://evil.example/login", "reason": "not a language code"},
            {"where": "versions.x https://evil.example/login", "reason": "not a language code"}]}}
        comment = build_comment(data, None)
        import re
        for line in comment.splitlines():
            for match in re.finditer(r"https?://\S+", line):
                before = line[:match.start()]
                self.assertEqual(before.count("`") % 2, 1, line)  # inside a code span


class ResultsAreDataTest(unittest.TestCase):
    def test_an_unknown_kind_and_many_problems(self):
        problems = [{"where": "x" * 200, "reason": "y" * 300}] * 2000
        comment = build_comment({"kind": HOSTILE, "format": {"ok": False, "problems": problems}}, "a" * 40)
        self.assertIn("Document: 2000 problem(s)", comment)
        self.assertIn("and 1950 more", comment)
        self.assertNotIn("@everyone", comment)
        self.assertLess(len(comment), 65536)


class OwnCommentTest(unittest.TestCase):
    def posted(self, found):
        calls = []

        def gh(*args):
            calls.append(args)
            return found if "--jq" in args else ""

        with mock.patch.object(post_results, "gh", gh), mock.patch.dict(os.environ, GITHUB_REPOSITORY="o/desk"):
            post_results.post_comment("pr", "7", "body")
        return calls

    def test_only_the_workflow_s_own_comment_is_updated_on_any_page(self):
        find, write = self.posted("11\n22")
        self.assertIn("--paginate", find)
        self.assertIn('.user.login == "github-actions[bot]"', find[-1])
        self.assertEqual(write[2:4], ("PATCH", "repos/o/desk/issues/comments/11"))

    def test_without_one_a_new_comment_is_written(self):
        _, write = self.posted("")
        self.assertEqual(write[2:4], ("POST", "repos/o/desk/issues/7/comments"))


if __name__ == "__main__":
    unittest.main()
