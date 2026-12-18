"""Every update carries a change log (CHANGELOG.md).

FILE-ONLY: reads repository text files; no network, SDR, audio or systemd.
    python tests/test_changelog.py
"""
import re,sys,unittest
from pathlib import Path
REPO=Path(__file__).resolve().parents[1];sys.path[:0]=[str(REPO/"tools")]
import changelog_section as cs

TEXT=(REPO/"CHANGELOG.md").read_text(encoding="utf-8")
VERSION=re.search(r'__version__="([^"]+)"',(REPO/"satmachine"/"__init__.py").read_text(encoding="utf-8")).group(1)

class ChangelogTests(unittest.TestCase):
    def test_current_version_has_entries(self):
        self.assertTrue(cs.section(TEXT,VERSION),f"CHANGELOG.md needs a '## [{VERSION}] - date' section with entries")

    def test_unreleased_section_exists(self):
        self.assertIn("## [Unreleased]",TEXT)

    def test_version_headings_are_dated_and_unique(self):
        heads=re.findall(r"^## \[(.+?)\](.*)$",TEXT,re.M)
        versions=[v for v,_ in heads if v!="Unreleased"]
        self.assertEqual(len(versions),len(set(versions)))
        for v,rest in heads:
            if v!="Unreleased":self.assertRegex(rest,r"^ - \d{4}-\d{2}-\d{2}$",v)

    def test_section_extraction(self):
        sample="# C\n\n## [Unreleased]\n- next\n\n## [1.2.10] - 2026-01-02\n### Fixed\n- a\n\n## [1.2.1] - 2026-01-01\n- b\n"
        self.assertEqual(cs.section(sample,"1.2.10"),"### Fixed\n- a")
        self.assertEqual(cs.section(sample,"1.2.1"),"- b")
        self.assertEqual(cs.section(sample,"Unreleased"),"- next")
        self.assertEqual(cs.section(sample,"1.2"),"")

if __name__=="__main__":unittest.main()
