#!/usr/bin/env python3
"""Print one version's section of CHANGELOG.md (used as the GitHub release description).

    python tools/changelog_section.py 0.4.5 [CHANGELOG.md]

Exits 1 when the version has no section or the section is empty, so a release
cannot go out without a change log.
"""
import re,sys
from pathlib import Path

def section(text,version):
    """Body of '## [version]' (heading excluded), or '' when missing."""
    out=[];inside=False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:break
            inside=re.match(r"## \[?v?"+re.escape(version)+r"\]?(\s|$)",line) is not None;continue
        if inside:out.append(line)
    return "\n".join(out).strip()

def main(argv):
    if len(argv) not in (2,3):print(__doc__.strip(),file=sys.stderr);return 2
    version=argv[1].lstrip("v");path=Path(argv[2] if len(argv)==3 else Path(__file__).resolve().parents[1]/"CHANGELOG.md")
    body=section(path.read_text(encoding="utf-8"),version)
    if not body:print(f"CHANGELOG.md has no entries for {version}",file=sys.stderr);return 1
    print(body);return 0

if __name__=="__main__":sys.exit(main(sys.argv))
