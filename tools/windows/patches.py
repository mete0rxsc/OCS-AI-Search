"""Build and replay file patches against previously published Windows bundles."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app import __version__
from app.services.delta import APP, MANIFEST, apply_patch, digest, patch_name, safe_path


def inventory(root):
    return {
        file.relative_to(root).as_posix(): digest(file)
        for file in sorted(root.rglob("*"))
        if file.is_file()
    }


def build_patch(previous, current, destination, source, target, after):
    before = inventory(previous)
    if APP not in before:
        raise ValueError("Missing previous Windows application")
    if any(
        n.startswith("python/") and before.get(n) != after.get(n)
        for n in before.keys() | after.keys()
    ):
        print(f"v{source}: runtime changed, using the full installer")
        return None
    plan = {"format": 1, "from": source, "to": target, "before": before, "after": after}
    path = destination / patch_name(source, target)
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(plan, sort_keys=True))
        for name, checksum in after.items():
            if before.get(name) != checksum:
                archive.write(current / name, name)
    # The extracted baseline is disposable. Test the exact updater used on clients.
    with ZipFile(path) as archive:
        apply_patch(previous, archive, source, target)
    if inventory(previous) != after:
        raise ValueError(f"Patch replay failed: {path.name}")
    print(f"Verified {path.name}: {path.stat().st_size:,} bytes")
    return path


def version_key(number):
    return tuple(map(int, number.split(".")))


def baselines():
    raw = subprocess.check_output(
        [
            "gh",
            "api",
            f"repos/{os.environ['GITHUB_REPOSITORY']}/releases?per_page=50",
        ]
    )
    for release in json.loads(raw):
        tag = release["tag_name"]
        if release["draft"] or release["prerelease"] or not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
            continue
        source = tag[1:]
        if version_key(source) >= version_key(__version__):
            continue
        for asset in release["assets"]:
            if asset["name"] == f"OCS-AI-Search-{source}-windows-x64.zip" and asset.get("digest"):
                yield source, asset


def main():
    current = Path("build/windows/payload/OCS-AI-Search")
    after = inventory(current)
    for source, asset in list(baselines())[:3]:
        with tempfile.TemporaryDirectory(dir="build") as tmp:
            folder = Path(tmp)
            subprocess.run(
                [
                    "gh",
                    "release",
                    "download",
                    f"v{source}",
                    "--repo",
                    os.environ["GITHUB_REPOSITORY"],
                    "--pattern",
                    asset["name"],
                    "--dir",
                    str(folder),
                ],
                check=True,
            )
            bundle = folder / asset["name"]
            if "sha256:" + digest(bundle) != asset["digest"]:
                raise ValueError(f"Invalid SHA-256 for {bundle.name}")
            previous = folder / "baseline"
            with ZipFile(bundle) as archive:
                for entry in archive.infolist():
                    if entry.is_dir():
                        continue
                    name = entry.filename.removeprefix("OCS-AI-Search/")
                    path = safe_path(previous, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as src, path.open("xb") as dest:
                        shutil.copyfileobj(src, dest)
            build_patch(previous, current, Path("dist"), source, __version__, after)


if __name__ == "__main__":
    main()
