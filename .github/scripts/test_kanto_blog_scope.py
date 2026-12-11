import subprocess
import tempfile
import unittest
from pathlib import Path

from kanto_blog_scope import audit, check

Z = b"0" * 40
A = b"a" * 40

def record(path, old=b"000000", new=b"100644", state=b"A"):
    return b":" + b" ".join((old, new, Z, A, state)) + b"\0" + path + b"\0"

class ScopeTest(unittest.TestCase):
    def test_exact_paths(self):
        self.assertEqual(check(record(b"blog/index.html", old=b"100644", state=b"M")
                               + record(b"blog/2026-12-11-test/index.html")
                               + record(b"blog/2026-12-11-test/hero.webp")), 3)

    def test_out_of_scope(self):
        files = [b"index.html", b"model/index.html", b"guides/a/index.html",
                 b"spots/a/index.html", b"data/a.json", b"ranking.json",
                 b"sitemap.xml", b".github/workflows/x.yml", b"blog/app.php",
                 b"blog/../index.html", b"blog/2026-02-30-test/index.html",
                 b"blog/2026-12-11-test/index.html\n", b"blog/2026-12-11-test/debug.html"]
        for path in files:
            with self.subTest(path=path), self.assertRaises(ValueError):
                check(record(b"blog/index.html") + record(path))

    def test_special_paths_and_removals(self):
        for old, new, state in [(b"100644", b"000000", b"D"), (b"000000", b"120000", b"A"),
                                (b"000000", b"100755", b"A"), (b"100644", b"160000", b"T"),
                                (b"100644", b"100644", b"R100")]:
            with self.subTest(state=state, new=new), self.assertRaises(ValueError):
                check(record(b"blog/index.html", old, new, state))

    def test_fail_closed(self):
        r = record(b"blog/index.html")
        for raw in [b"", r[:-1], r + r, b"garbage\0blog/index.html\0"]:
            with self.assertRaises(ValueError):
                check(raw)

    def test_real_git_pair_and_rename(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*argv):
                return subprocess.check_output(["git", *argv], cwd=folder).decode().strip()
            git("init", "-q")
            git("config", "user.email", "unit-test@example.invalid")
            git("config", "user.name", "Unit Test")
            p = Path(folder)
            (p / "blog").mkdir()
            (p / "blog/index.html").write_text("start")
            (p / "index.html").write_text("non-blog")
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            (p / "blog/index.html").write_text("updated")
            git("add", ".")
            git("commit", "-qm", "blog")
            head = git("rev-parse", "HEAD")
            self.assertEqual(audit(base, head, folder), 1)
            git("mv", "index.html", "blog/2026-12-11-post.tmp")
            git("commit", "-qm", "rename outside")
            with self.assertRaises(ValueError):
                audit(head, git("rev-parse", "HEAD"), folder)
            with self.assertRaises(ValueError):
                audit("HEAD", head, folder)

if __name__ == "__main__":
    unittest.main()
