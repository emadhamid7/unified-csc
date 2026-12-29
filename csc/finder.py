"""Finds which regions exist for a model and which firmware they have."""
import hashlib
import http.client
import re
import secrets
import threading
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .util import Error, log, warn

FOTA = "fota-cloud-dn.ospserver.net"
FUS = "neofussvr.sslcs.cdngc.net"

# One UI 4 (Android 12) and older keep the CSC in a different way
MIN_ANDROID = 13

_local = threading.local()


@dataclass(frozen=True)
class Firmware:
    model: str
    region: str
    version: str    # PDA/CSC/MODEM
    android: int

    @property
    def csc(self):
        return self.version.split("/")[1]

    @property
    def locked(self):
        """USA and Canada, their regions have the most carrier locks."""
        return bool(re.search(r"(U1?|W)$", self.model))

    @property
    def pack(self):
        """S901BOXMPGZK3 -> S901BOXM, every region of a pack ships the same CSC file."""
        return self.csc[:-5]

    @property
    def age(self):
        """PGZK3 -> GZK3 (major version, year, month, build)."""
        return self.csc[-4:]


def _request(host, method, path, body=None, headers=None):
    conns = _local.__dict__.setdefault("conns", {})
    for attempt in range(4):
        try:
            if host not in conns:
                conns[host] = http.client.HTTPSConnection(host, timeout=30)
            conns[host].request(method, path, body, headers or {})
            resp = conns[host].getresponse()
            data = resp.read()
            if resp.status < 500 and resp.status != 429:
                return resp.status, data.decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):
            pass
        old = conns.pop(host, None)
        if old:
            old.close()
        time.sleep(1 + attempt * 2)
    return 0, ""


def _android(text):
    m = re.search(r"\d+", text or "")
    return int(m[0]) if m else 0


def _clean(version):
    parts = (version or "").strip().split("/")
    if len(parts) < 2 or len(parts[1]) < 9:
        return None
    modem = parts[2] if len(parts) > 2 and parts[2] else parts[0]
    return f"{parts[0]}/{parts[1]}/{modem}"


def latest(model, region):
    """Newest firmware of a region. None = no such region, False = server problem."""
    status, text = _request(FOTA, "GET", f"/firmware/{region}/{model}/version.xml",
                            headers={"User-Agent": "Kies2.0_FUS"})
    if status == 404 or (status == 403 and re.search("AccessDenied|NoSuchKey", text)):
        return None
    if status != 200:
        return False
    try:
        node = ET.fromstring(text.encode()).find(".//latest")
    except ET.ParseError:
        return False
    version = _clean(node.text) if node is not None else None
    return Firmware(model, region, version, _android(node.get("o"))) if version else None


def history(model, region):
    """Every public firmware of a region, newest first. Betas are left out."""
    md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
    nonce = secrets.token_hex(8)
    sign = md5(f"{md5(f'auth:{nonce}:00000001')}:FUS:{md5(f'interface:{model}')}")
    status, text = _request(FUS, "POST", "/SmartHistory.do", (
        "<FUSMsg><FUSHdr><ProtoVer>1.0</ProtoVer><SessionID>0</SessionID><MsgID>1</MsgID></FUSHdr>"
        "<FUSBody><Put><CmdID>1</CmdID><ACCESS_MODE><Data>1</Data></ACCESS_MODE>"
        f"<BINARY_LOCAL_CODE><Data>{region}</Data></BINARY_LOCAL_CODE>"
        f"<BINARY_MODEL_NAME><Data>{model}</Data></BINARY_MODEL_NAME></Put></FUSBody></FUSMsg>"
    ), {
        "User-Agent": "SMART 2.0",
        "Authorization": f'FUS nonce="{nonce}", signature="{sign}", nc="00000001", '
                         'type="auth", realm="interface"',
    })
    if status != 200:
        return []
    try:
        root = ET.fromstring(text.encode())
    except ET.ParseError:
        return []
    found = set()
    for node in root.iter("BINARY_INFO"):
        get = lambda tag: node.findtext(f"{tag}/Data") or ""
        version = _clean(get("BINARY_SW_VERSION"))
        os_name = re.search(r"Android (\d+)", get("BINARY_OS_NAME"))
        if version and os_name and get("BINARY_INDEX") != "90":
            found.add(Firmware(model, region, version, int(os_name[1])))
    return sorted(found, key=lambda f: f.age, reverse=True)


def read_list(path):
    text = "\n".join(l.split("#")[0] for l in path.read_text().splitlines())
    return list(dict.fromkeys(text.split()))


def expand(names, models_file):
    """S901 -> every model name worth trying, S901B or SC-51C -> only that one."""
    endings, extra = [""], defaultdict(list)
    for line in models_file.read_text().splitlines():
        key, _, value = line.split("#")[0].partition(":")
        if key.strip() == "endings":
            endings += value.split()
        elif value:
            extra[key.strip()] += value.split()
    out = []
    for name in re.split(r"[\s,]+", names.strip().upper()):
        if not re.fullmatch(r"[A-Z0-9-]{4,12}", name):
            raise Error(f"'{name}' is not a model number")
        short = name.removeprefix("SM-")
        if re.fullmatch(r"[A-Z]\d{3}", short):
            out += [f"SM-{short}{e}" for e in endings] + extra[short]
        elif re.match(r"SC-|SCG|SCV", name):
            out.append(name)
        else:
            out.append(f"SM-{short}")
    return list(dict.fromkeys(out))


def find(models, regions, android=0):
    """Returns the firmware to download for every CSC pack: {pack: [best, fallback, ...]}"""
    jobs = [(m, r) for m in models for r in regions]
    log(f"Checking {len(models)} model names x {len(regions)} regions")
    with ThreadPoolExecutor(32) as pool:
        results = list(pool.map(lambda j: latest(*j), jobs))
        errors = results.count(False)
        found = [f for f in results if f]
        if errors > len(jobs) // 10:
            raise Error(f"Samsung's server did not answer {errors} of {len(jobs)} checks, try again later")
        if errors:
            warn(f"{errors} checks got no answer and were skipped")
        if not found:
            raise Error("No firmware found, check the model number")
    if android:
        log(f"Looking for the newest builds up to Android {android}")
        with ThreadPoolExecutor(8) as pool:
            lists = pool.map(lambda f: history(f.model, f.region), found)
            picked = []
            for new, old in zip(found, lists):
                if MIN_ANDROID <= new.android <= android:
                    picked.append(new)
                else:
                    # not every phone got every version, take the closest older one
                    picked += [f for f in old if MIN_ANDROID <= f.android <= android][:2]
        if not picked:
            raise Error(f"No firmware up to Android {android} found for these models")
    else:
        picked = [f for f in found if not f.android or f.android >= MIN_ANDROID]
        if not picked:
            raise Error(f"All firmware found is older than Android {MIN_ANDROID}")

    packs = defaultdict(list)
    for f in picked:
        packs[f.pack].append(f)
    for name in packs:
        packs[name].sort(key=lambda f: f.age, reverse=True)
    return dict(packs)
