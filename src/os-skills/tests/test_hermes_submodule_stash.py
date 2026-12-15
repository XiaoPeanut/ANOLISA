"""Hermes updates must not touch a user's stash for submodule-only changes."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ai/install-hermes/scripts/install.sh"
BASH = shutil.which("bash")
GIT = shutil.which("git")


@unittest.skipUnless(BASH and GIT, "requires Bash and Git")
class HermesSubmoduleStashTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            GIT_AUTHOR_NAME="audit",
            GIT_AUTHOR_EMAIL="audit@example.com",
            GIT_COMMITTER_NAME="audit",
            GIT_COMMITTER_EMAIL="audit@example.com",
        )
        self.env.pop("BASH_ENV", None)
        self.env.pop("CDPATH", None)

    def git(self, cwd, *args, check=True):
        return subprocess.run(
            [GIT, "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            check=check,
            env=self.env,
        )

    def init_bare(self, path):
        subprocess.run(
            [GIT, "init", "--bare", "-q", "-b", "main", str(path)],
            check=True,
            capture_output=True,
            env=self.env,
        )

    def commit(self, cwd, message):
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-q", "-m", message)

    def make_checkout(self, case):
        case.mkdir()
        sub_remote = case / "sub.git"
        self.init_bare(sub_remote)
        sub_seed = case / "sub-seed"
        self.git(case, "clone", "-q", str(sub_remote), str(sub_seed))
        self.git(sub_seed, "checkout", "-q", "-B", "main")
        (sub_seed / "sub.txt").write_text("sub base\n", encoding="utf-8")
        self.commit(sub_seed, "sub base")
        self.git(sub_seed, "push", "-q", "origin", "main")

        remote = case / "parent.git"
        self.init_bare(remote)
        seed = case / "seed"
        self.git(case, "clone", "-q", str(remote), str(seed))
        self.git(seed, "checkout", "-q", "-B", "main")
        (seed / "file.txt").write_text("base\n", encoding="utf-8")
        self.git(
            seed,
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            "-q",
            str(sub_remote),
            "sub",
        )
        self.commit(seed, "base")
        self.git(seed, "push", "-q", "origin", "main")

        install = case / "install"
        self.git(
            case,
            "-c",
            "protocol.file.allow=always",
            "clone",
            "-q",
            str(remote),
            str(install),
        )
        self.git(install, "checkout", "-q", "-B", "main")
        self.git(
            install,
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "update",
            "--init",
            "-q",
        )

        # Advance origin after the checkout exists so clone_repo fast-forwards.
        (seed / "file2.txt").write_text("new\n", encoding="utf-8")
        self.commit(seed, "ahead")
        self.git(seed, "push", "-q", "origin", "main")
        return install

    def dirty_submodule(self, install, mode):
        if mode == "modified":
            (install / "sub" / "sub.txt").write_text("sub edit\n", encoding="utf-8")
        else:
            (install / "sub" / "extra.txt").write_text("untracked\n", encoding="utf-8")

    def run_clone_repo(self, install):
        source = SCRIPT.read_text(encoding="utf-8").rstrip()
        self.assertTrue(source.endswith("\nmain"))
        harness = source.removesuffix("main") + (
            f'\nINSTALL_DIR="{install}"\n'
            'BRANCH="main"\n'
            "clone_repo\n"
            'echo "HARNESS-COMPLETED"\n'
        )
        script = self.root / "scenario.sh"
        script.write_text(harness, encoding="utf-8")
        return subprocess.run(
            [BASH, str(script)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=60,
        )

    def assert_submodule_edit_preserved(self, install, mode):
        if mode == "modified":
            self.assertEqual(
                (install / "sub" / "sub.txt").read_text(encoding="utf-8"),
                "sub edit\n",
            )
        else:
            self.assertTrue((install / "sub" / "extra.txt").is_file())

    def test_update_keeps_existing_stash_for_submodule_only_changes(self):
        for mode in ("modified", "untracked"):
            with self.subTest(mode=mode):
                case = self.root / f"with-draft-{mode}"
                install = self.make_checkout(case)
                (install / "file.txt").write_text("user draft\n", encoding="utf-8")
                self.git(install, "stash", "push", "-q", "-m", "draft")
                draft_oid = self.git(
                    install, "rev-parse", "--verify", "refs/stash"
                ).stdout.strip()
                self.assertTrue(draft_oid)
                self.dirty_submodule(install, mode)

                result = self.run_clone_repo(install)

                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                self.assertIn("HARNESS-COMPLETED", result.stdout)
                self.assertTrue((install / "file2.txt").is_file())
                self.assertEqual(
                    (install / "file.txt").read_text(encoding="utf-8"), "base\n"
                )
                self.assertEqual(
                    self.git(install, "rev-parse", "--verify", "refs/stash")
                    .stdout.strip(),
                    draft_oid,
                )
                stash_list = self.git(install, "stash", "list").stdout
                self.assertIn("draft", stash_list)
                self.assert_submodule_edit_preserved(install, mode)

    def test_update_succeeds_without_stash_for_submodule_only_changes(self):
        for mode in ("modified", "untracked"):
            with self.subTest(mode=mode):
                case = self.root / f"without-draft-{mode}"
                install = self.make_checkout(case)
                self.dirty_submodule(install, mode)

                result = self.run_clone_repo(install)

                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                self.assertIn("HARNESS-COMPLETED", result.stdout)
                self.assertTrue((install / "file2.txt").is_file())
                self.assertEqual(
                    (install / "file.txt").read_text(encoding="utf-8"), "base\n"
                )
                self.assertEqual(
                    self.git(install, "stash", "list").stdout, ""
                )
                self.assert_submodule_edit_preserved(install, mode)


if __name__ == "__main__":
    unittest.main()
