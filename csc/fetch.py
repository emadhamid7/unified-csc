"""Downloads only the CSC file of a firmware and takes the CSC folders out of it."""
import io
import os
import re
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from .util import Error, run

PARTS = {"optics": "configs", "prism": "etc"}


def from_samsung(fw, folder):
    run([os.environ.get("SAMLOADER") or "samloader", "download", "-m", fw.model, "-r", fw.region, "-v", fw.version,
         "--select", "csc", "-d", folder], timeout=3 * 3600)
    return _only_csc(folder)


class _WebFile(io.RawIOBase):
    """Lets zipfile read a zip on a server without downloading all of it."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        with self._open("bytes=0-0") as r:
            total = r.headers.get("Content-Range", "").rpartition("/")[2]
            if r.status != 206 or not total.isdigit():
                raise Error("this server does not allow partial downloads")
            self.size = int(total)

    def _open(self, byte_range):
        req = urllib.request.Request(self.url, headers={"Range": byte_range, "User-Agent": "Mozilla/5.0"})
        return urllib.request.urlopen(req, timeout=60)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, buf):
        end = min(self.pos + len(buf), self.size)
        if end <= self.pos:
            return 0
        with self._open(f"bytes={self.pos}-{end - 1}") as r:
            data = r.read()
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


def from_link(url, folder):
    """Direct link to a full firmware zip, or to a zip with the CSC file."""
    if not url.startswith("https://"):
        raise Error("only https links work")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(io.BufferedReader(_WebFile(url), 16 << 20)) as z:
            names = [n for n in z.namelist() if Path(n).name.startswith("CSC_")]
            if len(names) != 1:
                raise Error("no CSC file in this zip")
            with z.open(names[0]) as src, open(folder / Path(names[0]).name, "wb") as dst:
                shutil.copyfileobj(src, dst, 4 << 20)
    except (OSError, zipfile.BadZipFile) as e:
        raise Error(f"link does not work: {e}") from e
    return _only_csc(folder)


def _only_csc(folder):
    files = [f for f in Path(folder).rglob("CSC_*") if f.is_file() and not f.name.endswith(".part")]
    if len(files) != 1:
        raise Error("the download has no CSC file")
    return files[0]


def unpack(csc_tar, out):
    """CSC_*.tar.md5 -> out/configs (from optics.img) and out/etc (from prism.img)"""
    out.mkdir(parents=True)
    with tarfile.open(csc_tar, "r:") as tar:
        for entry in tar:
            m = re.fullmatch(r"(optics|prism)\.img(\.ext4)?(\.lz4)?", Path(entry.name).name)
            if m and entry.isfile():
                with open(out / f"{m[1]}.img{m[3] or ''}", "wb") as f:
                    shutil.copyfileobj(tar.extractfile(entry), f, 4 << 20)
    for part, wanted in PARTS.items():
        img = out / f"{part}.img"
        if (out / f"{part}.img.lz4").exists():
            run(["lz4", "-d", "-f", "--rm", out / f"{part}.img.lz4", img])
        if not img.exists():
            raise Error(f"no {part}.img in {csc_tar.name}")
        _extract(img, wanted, out)
        img.unlink()


def _extract(img, wanted, out):
    with open(img, "rb") as f:
        head = f.read(4096)
    if head[:4] == b"\x3a\xff\x26\xed":
        raw = img.with_suffix(".raw")
        run(["simg2img", img, raw])
        raw.replace(img)
        with open(img, "rb") as f:
            head = f.read(4096)

    if head[0x438:0x43a] == b"\x53\xef":
        run(["debugfs", "-R", f"rdump /{wanted} {out}", img])
    elif head[1024:1028] == b"\xe2\xe1\xf5\xe0":
        tmp = out / "erofs"
        run(["fsck.erofs", "--no-preserve", f"--extract={tmp}", img])
        shutil.move(tmp / wanted, out / wanted)
        shutil.rmtree(tmp)
    else:
        raise Error(f"{img.name} has an unknown filesystem")
    if not (out / wanted / "carriers").is_dir():
        raise Error(f"{img.name} has no /{wanted}/carriers folder")
