"""MkDocs hooks for the OpenGovMail documentation website.

The Markdown in docs/ is written to be read on GitHub, so some pages link to files
outside docs/, such as ../CONTRIBUTING.md or ../charts/opengovmail/values.yaml. Those
files aren't part of the website, so this hook points such links at the file on
GitHub instead. Links between pages inside docs/ are left alone, and MkDocs checks
them.
"""

import os
import posixpath
import re

REPO_URL = "https://github.com/OpenGovMail/OpenGovMail"
BRANCH = "main"

# Inline links and images: [text](target) or [text](target "title").
INLINE_LINK = re.compile(r"(\]\()(<[^>]+>|[^)\s]+)((?:\s+\"[^\"]*\")?\))")
# Reference definitions: [label]: target
REFERENCE_LINK = re.compile(r"^(\s{0,3}\[[^\]]+\]:\s*)(\S+)", re.MULTILINE)
# Fenced code blocks, which are left untouched.
FENCE = re.compile(r"^(```|~~~).*?^\1\s*$", re.MULTILINE | re.DOTALL)
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def _github_url(target, page_path, docs_dir, repo_root):
    """Return the GitHub URL for a target outside docs/, or None to leave it."""
    bare = target[1:-1] if target.startswith("<") else target
    if not bare or bare.startswith(("#", "/")) or SCHEME.match(bare):
        return None

    path, sep, anchor = bare.partition("#")
    page_dir = posixpath.dirname(page_path)
    repo_path = posixpath.normpath(posixpath.join("docs", page_dir, path))
    if repo_path == "docs" or repo_path.startswith("docs/"):
        return None
    if repo_path.startswith(".."):
        return None

    kind = "tree" if os.path.isdir(os.path.join(repo_root, repo_path)) else "blob"
    return f"{REPO_URL}/{kind}/{BRANCH}/{repo_path}{sep}{anchor}"


def on_page_markdown(markdown, page, config, files, **kwargs):
    docs_dir = config["docs_dir"]
    repo_root = os.path.dirname(os.path.abspath(config["config_file_path"]))
    page_path = page.file.src_uri

    def inline(match):
        url = _github_url(match.group(2), page_path, docs_dir, repo_root)
        return match.group(0) if url is None else f"{match.group(1)}{url}{match.group(3)}"

    def reference(match):
        url = _github_url(match.group(2), page_path, docs_dir, repo_root)
        return match.group(0) if url is None else f"{match.group(1)}{url}"

    def rewrite(text):
        return REFERENCE_LINK.sub(reference, INLINE_LINK.sub(inline, text))

    # Rewrite the text between fenced code blocks only.
    out, last = [], 0
    for fence in FENCE.finditer(markdown):
        out.append(rewrite(markdown[last:fence.start()]))
        out.append(fence.group(0))
        last = fence.end()
    out.append(rewrite(markdown[last:]))
    return "".join(out)
