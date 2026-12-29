"""Adds the regions of one CSC pack to another."""
import copy
import json
import re
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".db", ".zip", ".apk", ".so", ".ogg", ".mp3", ".mp4", ".ttf"}

# SAOMC_SM-S901B_OXM_EUX_16_0033
VERSION = re.compile(rb"SAOMC_([A-Z0-9-]+?)_([A-Z0-9]{3})_")


class Tree:
    """An unpacked pack: configs/ is optics, etc/ is prism."""

    def __init__(self, path):
        self.path = Path(path)
        self.configs = self.path / "configs"
        self.etc = self.path / "etc"

    @staticmethod
    def _regions(folder):
        found = {}
        for base in (folder / "carriers", folder / "carriers" / "single"):
            if base.is_dir():
                for d in sorted(base.iterdir()):
                    if d.is_dir() and d.name != "single":
                        found.setdefault(d.name, d)
        return found

    def regions(self):
        """{code: [folders in optics and prism]}"""
        optics, prism = self._regions(self.configs), self._regions(self.etc)
        return {c: [t[c] for t in (optics, prism) if c in t] for c in sorted(optics)}

    def identity(self):
        """Model name and multi-CSC code most regions use, for example SM-S901B and OXM."""
        found = Counter()
        for folders in self.regions().values():
            info = folders[0] / "conf" / "omc.info"
            if info.is_file():
                m = VERSION.search(info.read_bytes())
                if m:
                    found[m[1].decode(), m[2].decode()] += 1
        return found.most_common(1)[0][0] if found else (None, None)


def add(base, other, target):
    """Copies the regions base does not have yet and gives them the target name.

    target is the identity() of the base before anything was added. Files and
    entries which were in the base already are not changed. Returns the new codes.
    """
    have = base.regions()
    new = {c: f for c, f in other.regions().items() if c not in have}
    if not new:
        return []

    names = _names(new, target)
    for folders in new.values():
        for src in folders:
            dst = base.path / src.relative_to(other.path)
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            for f in dst.rglob("*"):
                if f.is_file() and f.suffix.lower() not in BINARY:
                    data = f.read_bytes()
                    out = _rename(data, names, target)
                    # NUL = encoded file, leave those alone
                    if out != data and b"\0" not in data:
                        f.write_bytes(out)

    _sales_codes(base.etc / "sales_code_list.dat", other.etc / "sales_code_list.dat")
    _b2b(base.etc / "omc_b2b_list", other.etc / "omc_b2b_list")
    _omc_data(base.etc / "omc_data.json", other.etc / "omc_data.json")
    _sw_config(base.etc / "SW_Configuration.xml", other.etc / "SW_Configuration.xml", set(new),
               lambda text: _rename(text.encode(), names, target).decode())
    return list(new)


def _names(regions, target):
    """Finds the model names used in omc.info. One pack can have more than one."""
    models = set()
    for folders in regions.values():
        info = folders[0] / "conf" / "omc.info"
        if info.is_file():
            data = info.read_bytes()
            models.update(m[1] for m in VERSION.finditer(data))
            models.update(re.findall(rb"<name>\s*(S[MC][A-Z0-9-]{3,})\s*</name>", data))
    models.discard(target[0].encode())
    if not models:
        return None
    return re.compile(rb"(?<![0-9A-Za-z-])(?:" + b"|".join(map(re.escape, sorted(models))) + rb")(?![0-9A-Za-z])")


def _rename(data, names, target):
    """All regions get the model name of the base, like in a stock multi-CSC."""
    model, multi = (x.encode() for x in target)
    data = VERSION.sub(b"SAOMC_" + model + b"_" + multi + b"_", data)
    return names.sub(model, data) if names else data


def _lines(path):
    return [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _merge_lines(a, b, key):
    if not (a.is_file() and b.is_file()):
        return
    text = a.read_text(encoding="utf-8")
    have = {key(l) for l in _lines(a)}
    out = [text.rstrip("\r\n")]
    for line in _lines(b):
        if key(line) not in have:
            have.add(key(line))
            out.append(line)
    a.write_text("\n".join(out) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")


def _sales_codes(a, b):
    # EUX, single/EUX and exclude/EUX are the same region
    _merge_lines(a, b, lambda l: l.rpartition("/")[2])


def _b2b(a, b):
    # N14-XAA
    _merge_lines(a, b, lambda l: l.partition("-")[0])


def _omc_data(a, b):
    if not (a.is_file() and b.is_file()):
        return
    ours, theirs = (json.loads(p.read_text(encoding="utf-8")) for p in (a, b))
    codes = ours.get("sales_code_list")
    if isinstance(codes, dict):
        have = {c for group in codes.values() if isinstance(group, list) for c in group}
        for name, group in (theirs.pop("sales_code_list", None) or {}).items():
            if isinstance(group, list):
                codes.setdefault(name, []).extend(c for c in group if c not in have)
    a.write_text(json.dumps(_join(ours, theirs), indent=4, ensure_ascii=False), encoding="utf-8")


def _join(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        for k, v in b.items():
            a[k] = _join(a[k], v) if k in a else v
    elif isinstance(a, list) and isinstance(b, list):
        a += [v for v in b if v not in a]
    return a


def _sw_config(a, b, codes, rename):
    if not (a.is_file() and b.is_file()):
        return
    tree, other = ET.parse(a), ET.parse(b)
    root = tree.getroot()

    def merge(section, tag, code_of):
        ours, theirs = root.find(section), other.getroot().find(section)
        if theirs is None:
            return
        if ours is None:
            ours = ET.SubElement(root, section)
        have = {code_of(n) for n in ours.findall(tag)}
        for node in theirs.findall(tag):
            if code_of(node) in codes and code_of(node) not in have:
                node = copy.deepcopy(node)
                version = node.find("Version")
                if version is not None:
                    version.text = rename(version.text or "")
                ours.append(node)
        # the lists are sorted in stock files
        nodes = sorted(ours.findall(tag), key=lambda n: code_of(n) or "")
        for n in nodes:
            ours.remove(n)
        ours.extend(nodes)

    merge("CustomerDataSet", "CustomerData", lambda n: (n.get("src") or "").split("/")[-2:][0])
    merge("OmcInfo", "OmcCode", lambda n: n.findtext("CustomerCode"))
    merge("TssInfo", "TssCluster", lambda n: n.findtext("SalesCode"))
    count = root.find("CustomerDataSet/NbCustomer")
    if count is not None:
        count.text = str(len(root.findall("CustomerDataSet/CustomerData")))
    ET.indent(tree, "    ")
    a.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
                 encoding="utf-8")


def debloat(tree):
    """Everything outside of etc/ was never copied, this handles what points to it."""
    listing = tree.etc / "omc_apks_list.txt"
    if listing.exists():
        listing.write_text("")
    for apk in tree.etc.rglob("*.apk"):
        apk.unlink()
