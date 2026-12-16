import io
import os
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HygieneTests(unittest.TestCase):
    def test_no_comments_in_python(self):
        for sub in ("scripts", "tests"):
            for base, dirs, names in os.walk(os.path.join(ROOT, sub)):
                dirs[:] = [x for x in dirs if x != "__pycache__"]
                for n in names:
                    if not n.endswith(".py"):
                        continue
                    p = os.path.join(base, n)
                    for tok in tokenize.generate_tokens(io.StringIO(open(p, encoding="utf-8").read()).readline):
                        if tok.start[0] == 1 and tok.string.startswith("#!"):
                            continue
                        self.assertNotEqual(tok.type, tokenize.COMMENT, p)

    def test_g20_files_never_hold_script_or_markup(self):
        d = os.path.join(ROOT, "data", "aisc", "g20")
        if not os.path.isdir(d):
            return
        for n in os.listdir(d):
            text = open(os.path.join(d, n), encoding="utf-8").read().lower()
            for bad in ("<script", "javascript:", "data:text", "onerror=", "<iframe"):
                self.assertNotIn(bad, text, n)
