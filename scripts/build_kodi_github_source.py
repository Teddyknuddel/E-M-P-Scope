"""Build the Kodi HTTPS file source from the verified GitHub release bundle."""
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import shutil
import sys


REPOSITORY_ID = "repository.empscope"
SITE_URL = "https://teddyknuddel.github.io/E-M-P-Scope/"


def build(bundle_path, site):
    site.mkdir(parents=True, exist_ok=True)
    with ZipFile(bundle_path) as bundle:
        manifests = [name for name in bundle.namelist()
                     if name.count("/") == 1 and name.endswith("/addon.xml")]
        if len(manifests) != 1:
            raise ValueError("Expected one repository manifest in the release bundle")
        manifest = manifests[0]
        root = ET.fromstring(bundle.read(manifest))
        package_prefix = manifest.split("/")[0] + "/packages/"
        for entry in bundle.infolist():
            if entry.is_dir() or not entry.filename.startswith(package_prefix):
                continue
            relative = PurePosixPath(entry.filename.removeprefix(package_prefix))
            if relative.is_absolute() or ".." in relative.parts or "\\" in str(relative):
                raise ValueError(f"Invalid package path: {relative}")
            target = site / "packages" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as source, target.open("wb") as target_file:
                shutil.copyfileobj(source, target_file)

        root.set("id", REPOSITORY_ID)
        for node in list(root):
            if node.tag == "requires" or node.get("point") == "xbmc.service":
                root.remove(node)

        directory = root.find("./extension[@point='xbmc.addon.repository']/dir")
        for tag, filename in (("info", "addons.xml"), ("checksum", "addons.xml.sha256"), ("datadir", "")):
            directory.find(tag).text = f"{SITE_URL}packages/{filename}"
        meta = root.find("./extension[@point='xbmc.addon.metadata']")
        description = "Installation von E.M.P. Scope über GitHub (Sualfreds Embuary Reboot)"
        meta.find("summary").text = description
        meta.find("description").text = description
        icon = meta.findtext("assets/icon")
        icon_bytes = bundle.read(f"{manifest.split('/')[0]}/{icon}")
        output = site / f"{REPOSITORY_ID}-{root.get('version')}.zip"
        with ZipFile(output, "w", ZIP_DEFLATED) as installer:
            files = {
                "addon.xml": ET.tostring(root, encoding="utf-8", xml_declaration=True),
                icon: icon_bytes,
            }
            for name, data in files.items():
                entry = ZipInfo(f"{REPOSITORY_ID}/{name}")
                entry.compress_type = ZIP_DEFLATED
                installer.writestr(entry, data)

    index = ET.parse(site / "packages" / "addons.xml").getroot()
    if not any(addon.get("id") == "skin.emp.embuary" for addon in index):
        raise ValueError("The published Kodi catalog does not contain E.M.P. Scope")
    for addon in index:
        addon_id, version = addon.get("id"), addon.get("version")
        if not (site / "packages" / addon_id / f"{addon_id}-{version}.zip").is_file():
            raise ValueError(f"Missing package: {addon_id} {version}")
    print(f"{output.name}: {output.stat().st_size} bytes, {len(index)} packages")


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
