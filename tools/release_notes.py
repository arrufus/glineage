"""Write a release's notes with links a GitHub release page can follow.

The notes live in docs/ and link to the other guides relatively, as the repository shows them. A release page resolves
a relative link from the repository's root, not from docs/, so CI's release job rewrites each one to the file at the
release's tag before it creates the release.
"""

import argparse
from pathlib import Path
import posixpath
import re


# A Markdown link target that names no scheme, no anchor alone and no absolute path.
RELATIVE_LINK = re.compile(r"\]\((?![a-zA-Z][a-zA-Z0-9+.-]*:|#|/)([^)\s]+)\)")


def absolute_links(text, repository, ref, folder="docs"):
    def rewrite(match):
        path, hash_, anchor = match.group(1).partition("#")
        target = posixpath.normpath(posixpath.join(folder, path))
        return f"](https://github.com/{repository}/blob/{ref}/{target}{hash_}{anchor})"

    return RELATIVE_LINK.sub(rewrite, text)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("notes", type=Path, help="the notes, under docs/")
    parser.add_argument("--repository", required=True, help="owner/name, as GITHUB_REPOSITORY gives it")
    parser.add_argument("--ref", required=True, help="the release's tag")
    args = parser.parse_args()
    folder = args.notes.resolve().parent.relative_to(Path(__file__).resolve().parents[1]).as_posix()
    print(absolute_links(args.notes.read_text(encoding="utf-8"), args.repository, args.ref, folder), end="")


if __name__ == "__main__":
    main()
