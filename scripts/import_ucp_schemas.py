"""Import the official UCP schemas at a pinned tag into the package, with checksums and license.

    python scripts/import_ucp_schemas.py --ucp-repo vendor/ucp --tag v2026-08-25

Files are read from the tag's git objects, not the working tree, so the checkout state does not matter.
Re-running for the same tag must produce no diff (schema reproducibility gate).
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/Universal-Commerce-Protocol/ucp"
# Everything under source/schemas (the full $ref closure lives there) plus the MCP binding's method params.
SOURCES = ["source/schemas/", "source/services/shopping/mcp.openrpc.json", "LICENSE"]
EXAMPLE_DOCS = ["docs/specification/shopping/catalog/mcp.md", "docs/specification/shopping/catalog/search.md"]
EXAMPLE_RE = re.compile(r"<!-- ucp:example ([^>]*)-->\s*```json\n(.*?)\n\s*```", re.S)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def import_schemas(repo, tag):
    version = tag.removeprefix("v")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", version):
        raise SystemExit(f"tag {tag!r} is not a dated UCP release")
    commit = git(repo, "rev-list", "-n1", tag).decode().strip()
    paths = git(repo, "ls-tree", "-r", "--name-only", tag, "--", *SOURCES).decode().split()

    package_dir = ROOT / "src/django_mcp_ucp/schemas" / f"v{version.replace('-', '_')}"
    official = package_dir / "official"
    shutil.rmtree(official, ignore_errors=True)
    files = {}
    for path in sorted(paths):
        data = git(repo, "show", f"{tag}:{path}")
        relative = path.removeprefix("source/")
        (official / relative).parent.mkdir(parents=True, exist_ok=True)
        (official / relative).write_bytes(data)
        files[relative] = sha256(data)
    manifest = {
        "ucp_version": version,
        "repository": REPOSITORY,
        "tag": tag,
        "commit": commit,
        "license": "Apache-2.0",
        "files": files,
    }
    (package_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    fixtures = ROOT / "tests/fixtures" / f"ucp_v{version.replace('-', '_')}"
    shutil.rmtree(fixtures, ignore_errors=True)
    fixtures.mkdir(parents=True)
    examples = []
    for doc in EXAMPLE_DOCS:
        text = git(repo, "show", f"{tag}:{doc}").decode()
        for match in EXAMPLE_RE.finditer(text):
            attributes = dict(re.findall(r"(\w+)=(\S+)", match.group(1)))
            if attributes.get("schema") != "shopping/catalog_search":
                continue
            try:  # documentation examples may elide content with `...`; keep only complete JSON
                payload = json.loads(match.group(2).replace("{{ ucp_version }}", version))
            except json.JSONDecodeError:
                continue
            line = text[: match.start()].count("\n") + 1
            name = f"{Path(doc).stem}_L{line}_{attributes.get('direction', 'any')}.json"
            (fixtures / name).write_text(json.dumps(payload, indent=2) + "\n")
            examples.append({"file": name, "source": f"{doc}#L{line}", **attributes})
    (fixtures / "manifest.json").write_text(
        json.dumps({"tag": tag, "commit": commit, "license": "Apache-2.0", "examples": examples}, indent=2) + "\n"
    )
    print(f"{len(files)} files, {len(examples)} examples from {tag} ({commit})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ucp-repo", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    import_schemas(args.ucp_repo, args.tag)
