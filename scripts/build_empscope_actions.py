"""Rebuild E.M.P. Scope's Kodi packages from the checked-in add-on sources."""
import argparse
import hashlib
import json
import re
import shutil
from io import BytesIO
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_kodi_github_source import REPOSITORY_ID, build as build_seed


SKIN_ID = "skin.emp.embuary"
HELPER_PREFIX = "script.embuary.scope."
ADDON_ID = re.compile(r"[A-Za-z0-9._-]+")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*")
EMBYCON = "plugin.video.embycon"
EMBYCON_REPOSITORY = "repository.embycon"
EMBYCON_BOOTSTRAP = "repository.embycon-0.0.2.zip"
EMBYCON_BOOTSTRAP_SHA256 = "4df77089f080ef90b82374303870ede863715dbc6c811b9c8e3cdd3fd4e5e5be"
ARROW_ID = "script.module.arrow"
ARROW_VERSION = "1.3.2"
ARROW_ZIP = f"{ARROW_ID}-{ARROW_VERSION}.zip"
ARROW_SHA256 = "b1ba5dd03e30de609e479cd8868c575d3f387169c715ffc61895a8cc05582f0d"


def sources_manifest(folder):
    manifest = ET.fromstring((folder / "addon.xml").read_bytes())
    if manifest.get("id") != folder.name or not ADDON_ID.fullmatch(folder.name):
        raise ValueError(f"{folder}: name and add-on ID must match")
    if not VERSION.fullmatch(manifest.get("version", "")):
        raise ValueError(f"{folder}: invalid version")
    return manifest


def unpack_sources(bundle, src):
    """Create the editable source checkout once from the published release."""
    src.mkdir(parents=True, exist_ok=True)
    if any(src.iterdir()):
        raise ValueError("The source directory is already populated")
    with ZipFile(bundle) as outer:
        catalog_entry = next(name for name in outer.namelist() if name.endswith("/packages/addons.xml"))
        prefix = catalog_entry.removesuffix("addons.xml")
        for addon in ET.fromstring(outer.read(catalog_entry)):
            addon_id, version = addon.get("id"), addon.get("version")
            if addon_id != SKIN_ID and not addon_id.startswith(HELPER_PREFIX):
                continue
            with ZipFile(BytesIO(outer.read(f"{prefix}{addon_id}/{addon_id}-{version}.zip"))) as archive:
                for entry in archive.infolist():
                    if entry.is_dir():
                        continue
                    relative = PurePosixPath(entry.filename)
                    if relative.parts[0] != addon_id or ".." in relative.parts or "\\" in str(relative):
                        raise ValueError(f"Unexpected archive path: {relative}")
                    out = src / relative
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as source, out.open("wb") as target:
                        shutil.copyfileobj(source, target)
            sources_manifest(src / addon_id)


def package_files(folder):
    return {path.relative_to(folder.parent).as_posix(): path.read_bytes()
            for path in sorted(folder.rglob("*")) if path.is_file()
            and "__pycache__" not in path.relative_to(folder).parts
            and path.suffix not in (".pyc", ".pyo")}


def fingerprint(files):
    entries = [(name, hashlib.sha256(data).hexdigest()) for name, data in sorted(files.items())]
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def version_tuple(version):
    return tuple(int(part) for part in version.split("."))


def add_embycon_repository(catalog, packages):
    source = Path(__file__).resolve().parents[1] / "vendor" / EMBYCON_BOOTSTRAP
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != EMBYCON_BOOTSTRAP_SHA256:
        raise ValueError("Unexpected EmbyCon repository bootstrap checksum")
    target = packages / EMBYCON_REPOSITORY
    assets = target / "resources"
    assets.mkdir(parents=True, exist_ok=True)
    with ZipFile(BytesIO(data)) as archive:
        manifest = ET.fromstring(archive.read(f"{EMBYCON_REPOSITORY}/addon.xml"))
        if manifest.get("id") != EMBYCON_REPOSITORY:
            raise ValueError("Unexpected EmbyCon repository add-on ID")
        for name in ("icon.png", "fanart.jpg"):
            (assets / name).write_bytes(archive.read(f"{EMBYCON_REPOSITORY}/resources/{name}"))
    (target / EMBYCON_BOOTSTRAP).write_bytes(data)
    catalog.remove(catalog.find(f"./addon[@id='{EMBYCON}']"))
    catalog.append(manifest)


def add_arrow_package(src, catalog, packages):
    """Publish the explicitly checked-in Arrow archive, including its catalog entry."""
    data = (src / ARROW_ZIP).read_bytes()
    if hashlib.sha256(data).hexdigest() != ARROW_SHA256:
        raise ValueError("Unexpected Arrow archive checksum")
    target = packages / ARROW_ID
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(BytesIO(data)) as archive:
        manifest = ET.fromstring(archive.read(f"{ARROW_ID}/addon.xml"))
        if (archive.testzip() or manifest.get("id") != ARROW_ID
                or manifest.get("version") != ARROW_VERSION
                or not any(name.startswith(f"{ARROW_ID}/lib/arrow/") for name in archive.namelist())):
            raise ValueError("Invalid Arrow package")
        icon = manifest.findtext("./extension[@point='xbmc.addon.metadata']/assets/icon")
        if icon:
            path = target / icon
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(f"{ARROW_ID}/{icon}"))
    for entry in catalog.findall(f"./addon[@id='{ARROW_ID}']"):
        catalog.remove(entry)
    catalog.append(manifest)
    (target / ARROW_ZIP).write_bytes(data)
    for dependency in manifest.findall("./requires/import"):
        required = dependency.get("addon")
        if required.startswith("xbmc."):
            continue
        available = catalog.find(f"./addon[@id='{required}']")
        if available is None or version_tuple(available.get("version")) < version_tuple(dependency.get("version")):
            raise ValueError(f"Arrow: missing or outdated dependency {required}")


def build_site(bundle, src, site):
    if not (src / SKIN_ID / "addon.xml").is_file():
        raise ValueError("The E.M.P. Scope sources must be checked in")
    if site.exists() and any(site.iterdir()):
        raise ValueError("The build output directory must be empty")
    build_seed(bundle, site)
    packages = site / "packages"
    catalog = ET.parse(packages / "addons.xml").getroot()
    add_embycon_repository(catalog, packages)
    add_arrow_package(src, catalog, packages)
    known = {addon.get("id"): addon for addon in catalog}
    fingerprints = {}

    for folder in sorted(src.iterdir()):
        if not folder.is_dir():
            continue
        addon_id = folder.name
        manifest = sources_manifest(folder)
        version = manifest.get("version")
        current = known[addon_id]
        initial_version = current.get("version")
        files = package_files(folder)
        package_dir = packages / addon_id
        seed_zip = package_dir / f"{addon_id}-{initial_version}.zip"
        with ZipFile(seed_zip) as previous:
            seed_files = {item.filename: previous.read(item) for item in previous.infolist() if not item.is_dir()}
        if files != seed_files:
            if version_tuple(version) <= version_tuple(initial_version):
                raise ValueError(f"{addon_id}: a changed add-on needs a version higher than {initial_version}")
            with ZipFile(package_dir / f"{addon_id}-{version}.zip", "w", ZIP_DEFLATED) as archive:
                for name, data in files.items():
                    entry = ZipInfo(name)
                    entry.compress_type = ZIP_DEFLATED
                    archive.writestr(entry, data)
            assets = manifest.find("./extension[@point='xbmc.addon.metadata']/assets")
            if assets is not None:
                for asset in assets:
                    if asset.text and f"{addon_id}/{asset.text}" in files:
                        target = package_dir / asset.text
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(files[f"{addon_id}/{asset.text}"])
            catalog.remove(current)
            catalog.append(manifest)
            known[addon_id] = manifest
        fingerprints[addon_id] = {"version": version, "digest": fingerprint(files)}

    missing_sources = {key for key in known if key == SKIN_ID or key.startswith(HELPER_PREFIX)} - fingerprints.keys()
    if missing_sources:
        raise ValueError(f"Missing add-on sources: {sorted(missing_sources)}")
    for addon_id, addon in known.items():
        version = addon.get("version")
        with ZipFile(packages / addon_id / f"{addon_id}-{version}.zip") as archive:
            bad = archive.testzip()
            if bad or f"{addon_id}/addon.xml" not in archive.namelist():
                raise ValueError(f"Invalid add-on archive: {addon_id}: {bad}")
        for imp in addon.findall("./requires/import"):
            required = imp.get("addon")
            if (imp.get("optional") != "true" and required not in known
                    and not required.startswith(("xbmc.", "kodi."))
                    and required != "script.module.pil"):
                raise ValueError(f"{addon_id}: missing dependency {required}")
    index = ET.tostring(catalog, encoding="utf-8", xml_declaration=True)
    (packages / "addons.xml").write_bytes(index)
    (packages / "addons.xml.sha256").write_text(hashlib.sha256(index).hexdigest(), encoding="ascii")
    (site / "build-manifest.json").write_text(json.dumps(fingerprints, indent=2) + "\n", encoding="utf-8")

    installer = site / f"{REPOSITORY_ID}.zip"
    generated = next(site.glob(f"{REPOSITORY_ID}-*.zip"))
    shutil.copyfile(generated, installer)
    kodi_dir = site / "kodi"
    kodi_dir.mkdir()
    for path in (installer, generated):
        shutil.copyfile(path, kodi_dir / path.name)
    index_html = ('<!doctype html>\n<html lang="de"><head><meta charset="utf-8">'
                  '<title>E.M.P. Scope für Kodi</title></head><body>\n'
                  '<h1>E.M.P. Scope für Kodi</h1>\n<table><tr><td>'
                  f'<a href="{installer.name}">{installer.name}</a>'
                  '</td><td>Repository-ZIP</td></tr></table>\n</body></html>\n')
    for folder in (site, kodi_dir):
        (folder / "index.html").write_text(index_html, encoding="utf-8")


def check_publication(site, previous):
    old = json.loads(previous.read_bytes())
    new = json.loads((site / "build-manifest.json").read_bytes())
    for addon_id, released in old.items():
        candidate = new[addon_id]
        candidate_version, released_version = map(version_tuple, (candidate["version"], released["version"]))
        if (candidate_version < released_version
                or candidate_version == released_version and candidate["digest"] != released["digest"]):
            raise ValueError(f"{addon_id}: increase the version before replacing the published package")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    handlers = parser.add_subparsers(dest="action", required=True)
    for name in ("snapshot", "build"):
        sub = handlers.add_parser(name)
        sub.add_argument("bundle", type=Path)
        sub.add_argument("sources", type=Path)
        if name == "build":
            sub.add_argument("site", type=Path)
    check = handlers.add_parser("check-publication")
    check.add_argument("site", type=Path)
    check.add_argument("previous", type=Path)
    args = parser.parse_args()
    if args.action == "snapshot":
        unpack_sources(args.bundle, args.sources)
    elif args.action == "build":
        build_site(args.bundle, args.sources, args.site)
    else:
        check_publication(args.site, args.previous)
