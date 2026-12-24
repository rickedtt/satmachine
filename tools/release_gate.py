"""Decide whether this CI run publishes a release: prints the version, or nothing.

A release is published by a pushed v* tag, or by a merge to main that sets packaging/RELEASE to
the program version while that version has no tag yet. Any other merge publishes nothing.
"""
import os,re,subprocess,sys,tomllib
from pathlib import Path

REPO=Path(__file__).resolve().parents[1]

def wanted(ref,version,requested,tags):
    """The version to publish for this Git ref, or ''. Raises when a release is requested wrongly."""
    if ref.startswith("refs/tags/v"):
        if ref!="refs/tags/v"+version:raise ValueError(f"tag {ref[10:]} does not match program version {version}")
        return version
    if ref!="refs/heads/main" or requested!=version or "v"+version in tags:return ""
    return version

def main():
    version=tomllib.loads((REPO/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    package=re.search(r'__version__="(.+?)"',(REPO/"satmachine/__init__.py").read_text(encoding="utf-8"))[1]
    listing=subprocess.run(["git","ls-remote","--tags","origin"],cwd=REPO,capture_output=True,text=True,encoding="utf-8",check=True).stdout
    try:version=wanted(os.environ["GITHUB_REF"],version,(REPO/"packaging/RELEASE").read_text(encoding="utf-8").strip(),set(re.findall(r"refs/tags/(\S+)",listing)))
    except ValueError as exc:sys.exit(str(exc))
    if version and package!=version:sys.exit(f"satmachine/__init__.py version {package} differs from pyproject.toml ({version})")
    print(version)

if __name__=="__main__":main()
