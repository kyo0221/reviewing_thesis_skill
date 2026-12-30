import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_skill  # noqa: E402

GOOD = "---\nname: my-skill-1\ndescription: Use when testing.\n---\n\n# Body\n"


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class FrontmatterTest(RepoCase):
    def problems(self, text):
        self.write("SKILL.md", text)
        return check_skill.check_frontmatter(self.root)

    def skill(self, name="my-skill", description="Use when testing."):
        return f"---\nname: {name}\ndescription: {description}\n---\n"

    def assertProblem(self, problems, word):
        self.assertEqual(len(problems), 1, problems)
        self.assertRegex(problems[0], r"^SKILL\.md:\d+: ")
        self.assertIn(word, problems[0])

    def test_valid(self):
        self.assertEqual(self.problems(GOOD), [])

    def test_missing_skill_file(self):
        self.assertProblem(check_skill.check_frontmatter(self.root), "SKILL.md")

    def test_no_frontmatter(self):
        self.assertProblem(self.problems("# Title\n"), "frontmatter")

    def test_unterminated_frontmatter(self):
        self.assertProblem(self.problems("---\nname: a\n"), "frontmatter")

    def test_name_missing(self):
        self.assertProblem(self.problems("---\ndescription: Use when x.\n---\n"), "name")

    def test_description_missing(self):
        self.assertProblem(self.problems("---\nname: a\n---\n"), "description")

    def test_description_prefix(self):
        problems = self.problems(self.skill(description="Helps with x."))
        self.assertProblem(problems, "Use when")
        self.assertTrue(problems[0].startswith("SKILL.md:3: "))

    def test_description_1024_is_ok(self):
        text = "Use when " + "a" * (1024 - len("Use when "))
        self.assertEqual(self.problems(self.skill(description=text)), [])

    def test_description_1025_is_too_long(self):
        text = "Use when " + "a" * (1025 - len("Use when "))
        self.assertProblem(self.problems(self.skill(description=text)), "1024")

    def test_name_uppercase(self):
        self.assertProblem(self.problems(self.skill(name="My-skill")), "name")

    def test_name_underscore(self):
        self.assertProblem(self.problems(self.skill(name="my_skill")), "name")


class LinkTest(RepoCase):
    def test_existing_file(self):
        self.write("a.md", "[b](b.md)\n")
        self.write("b.md", "x\n")
        self.assertEqual(check_skill.check_links(self.root), [])

    def test_missing_file_reports_line(self):
        self.write("a.md", "one\ntwo\n[b](nope.md)\n")
        problems = check_skill.check_links(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("a.md:3: "))
        self.assertIn("nope.md", problems[0])

    def test_directory(self):
        self.write("a.md", "[t](templates/)\n")
        self.write("templates/x.md", "x\n")
        self.assertEqual(check_skill.check_links(self.root), [])

    def test_external_and_anchor_ignored(self):
        self.write("a.md", "[a](http://x.invalid) [b](https://x.invalid/y.md) "
                           "[c](mailto:a@x.invalid) [d](#sec)\n")
        self.assertEqual(check_skill.check_links(self.root), [])

    def test_anchor_checks_file_part_only(self):
        self.write("a.md", "[ok](b.md#sec)\n[ng](c.md#sec)\n")
        self.write("b.md", "x\n")
        problems = check_skill.check_links(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("a.md:2: "))

    def test_code_ignored_and_line_numbers_kept(self):
        self.write("a.md", "```\n[x](no1.md)\n```\n`[x](no2.md)` ``[x](no3.md)``\n"
                           "  ```md\n  [x](no4.md)\n  ```\n[x](real.md)\n")
        problems = check_skill.check_links(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("a.md:8: "))

    def test_templates_resolved_from_own_directory(self):
        self.write("root.md", "x\n")
        self.write("templates/y.md", "x\n")
        self.write("templates/x.md", "[a](../root.md) [b](y.md)\n[c](root.md)\n")
        problems = check_skill.check_links(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("templates/x.md:2: "))

    def test_references_dir_is_checked(self):
        self.write("SKILL.md", "[a](references/a.md)\n")
        self.write("references/a.md", "[x](missing.md) [t](../templates/t.md)\n")
        self.write("templates/t.md", "t\n")
        problems = check_skill.check_links(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("references/a.md:1: "), problems)
        self.assertIn("missing.md", problems[0])


class CloneUrlTest(RepoCase):
    README = "# t\n\n```\ngit clone https://github.com/owner/repo.git dest\n```\n"

    def test_match(self):
        self.write("README.md", self.README)
        self.assertEqual(check_skill.check_clone_url(self.root, "owner/repo"), [])

    def test_mismatch_reports_line(self):
        self.write("README.md", self.README)
        problems = check_skill.check_clone_url(self.root, "owner/other")
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("README.md:4: "))
        self.assertIn("owner/other", problems[0])

    def test_no_expected_value_skips(self):
        self.write("README.md", self.README)
        self.assertEqual(check_skill.check_clone_url(self.root, None), [])
        self.assertEqual(check_skill.check_clone_url(self.root, ""), [])

    def test_no_clone_line(self):
        self.write("README.md", "# t\n")
        self.assertEqual(check_skill.check_clone_url(self.root, "owner/repo"), [])


class MainTest(RepoCase):
    def run_main(self, argv, env=None):
        out = io.StringIO()
        with mock.patch.dict(os.environ, env or {}, clear=True), \
                contextlib.redirect_stdout(out):
            code = check_skill.main(argv)
        return code, out.getvalue()

    def test_problems_exit_1(self):
        self.write("SKILL.md", GOOD + "[x](nope.md)\n")
        code, out = self.run_main([str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("SKILL.md:7: ", out)

    def test_repo_from_environment_and_argument_priority(self):
        self.write("SKILL.md", GOOD)
        self.write("README.md", CloneUrlTest.README)
        env = {"GITHUB_REPOSITORY": "owner/other"}
        self.assertEqual(self.run_main([str(self.root)], env)[0], 1)
        argv = [str(self.root), "--repo", "owner/repo"]
        self.assertEqual(self.run_main(argv, env), (0, "OK\n"))

    def test_real_repository(self):
        argv = ["--repo", "kyo0221/reviewing_thesis_skill"]
        self.assertEqual(self.run_main(argv), (0, "OK\n"))


if __name__ == "__main__":
    unittest.main()
