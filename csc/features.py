"""Reads, edits and writes cscfeature.xml.

Samsung stores it gzipped, with every byte shifted and xored. The tables are from
https://github.com/fei-ke/OmcTextDecoder (Apache 2.0).
"""
import gzip
import re
import xml.etree.ElementTree as ET
import zlib

from .util import Error

_XOR = bytes.fromhex(
    "41c521de6b1c95374e11af06b087dde9487ac1d54477b291c41f3c395ca89cbb965b455d6e175d35d4cd40b02e02fc0c"
    "d350d4dd91e4be8c2702e5d3cc7d2742a63f97bd54c7fcfc65a6510adf0143c7b912b66660a740ef36a2acbe0e777902"
    "b2b1593f5d6db2cd42dc205603c6f15c3a02a7b0f3ff7afc303fd43b64d6d33bf9efca22ca47c0e6a9b0efd4da90460a"
    "965fe8fc8a2dabf355199a890ddb742ebb3b2aa6da976589dc61fdc2a59f83110e6ab889636f1412e57140e84ac49c1a"
    "38d4ba0ccd9ce0f51a308b62a333e7b1e1615797c007f39b2186059859d48b3fb0fab992e397746ba35bd7f3148db22b"
    "4f860666e0348acd489829da7c4882dd"
)
_SHIFT = [int(c) for c in (
    "110224504716533125062242230212434000353165611100327756735107636545351331541002666640110554246171"
    "211654765167026317117404253115603536572566223604320223533255513111451624714606432616321673211567"
    "2227467531427162415654501163720250133267725604125376525201314342"
)]


def decode(data):
    if data.lstrip()[:1] == b"<" or data.startswith(b"\xef\xbb\xbf"):
        return data
    out = bytearray()
    for i, c in enumerate(data):
        k = _SHIFT[i & 255]
        out.append((((c << k) | (c >> (8 - k))) & 255) ^ _XOR[i & 255])
    try:
        return zlib.decompress(bytes(out), 31)
    except zlib.error as e:
        raise Error(f"cannot decode it: {e}") from e


def encode(data):
    packed = bytearray(gzip.compress(data, 9, mtime=0))
    packed[8] = packed[9] = 0
    out = bytearray()
    for i, c in enumerate(packed):
        k = _SHIFT[i & 255]
        c ^= _XOR[i & 255]
        out.append(((c >> k) | (c << (8 - k))) & 255)
    return bytes(out)


def read_config(path):
    """Returns {feature: value}, the value is None for features to remove."""
    wanted = {}
    for line in path.read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(r"(-?)(CscFeature_\w+)\s*(?:=\s*([^<>&]+))?", line)
        if not m or bool(m[1]) == bool(m[3]):
            raise Error(f"{path.name}: cannot understand '{line}'")
        wanted[m[2]] = m[3]
    return wanted


def patch(text, wanted):
    for name in wanted:
        text = re.sub(rf"[ \t]*<{name}>.*?</{name}>[ \t]*\r?\n?|[ \t]*<{name}\s*/>[ \t]*\r?\n?", "", text, flags=re.S)
    lines = "".join(f"    <{n}>{v}</{n}>\n" for n, v in wanted.items() if v is not None)
    if not lines:
        return text
    text = re.sub(r"<FeatureSet((?:\s[^<>]*?)?)\s*/>", r"<FeatureSet\1>\n  </FeatureSet>", text)
    text, sets = re.subn(r"[ \t]*</FeatureSet>", lambda m: f"{lines}  </FeatureSet>", text)
    if not sets:
        text = text.replace("</SamsungMobileFeature>", f"  <FeatureSet>\n{lines}  </FeatureSet>\n</SamsungMobileFeature>")
    return text


def apply(configs, wanted):
    """Patches every region and reads the result back. Returns the number of files."""
    files = sorted(configs.rglob("cscfeature.xml"))
    for f in files:
        try:
            raw = f.read_bytes()
            text = decode(raw).decode("utf-8-sig")
            new = patch(text, wanted).encode()
            f.write_bytes(new if decode(raw) == raw else encode(new))
            root = ET.fromstring(decode(f.read_bytes()))
            for group in root.iter("FeatureSet"):
                for name, value in wanted.items():
                    if group.findtext(name) != value:
                        raise Error(f"{name} was not applied")
        except (Error, ET.ParseError, UnicodeDecodeError) as e:
            raise Error(f"{f.relative_to(configs)}: {e}") from e
    return len(files)
