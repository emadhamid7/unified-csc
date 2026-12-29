"""Makes flashable optics.img and prism.img, no root needed."""
import os
import uuid
from pathlib import Path

from .util import Error, run

ROOT_LABEL = {"optics": "vendor_file", "prism": "system_file"}
STAMP = 1230768000  # 2009-01-01, stock files have a fixed date too


def label(part, path):
    """SELinux label, same as in the stock images."""
    if path == "/configs" or path.startswith(("/configs/", "/etc/carriers/")) or path == "/etc/carriers":
        return "vendor_configs_file"
    return ROOT_LABEL[part]


def build(part, src, img):
    src = Path(src)
    # paths go into a debugfs script, one with a quote or newline would break it
    paths = ["/"] + sorted("/" + p.relative_to(src).as_posix() for p in src.rglob("*"))
    bad = [p for p in paths if '"' in p or "\n" in p]
    if bad:
        raise Error(f"strange file name: {bad[0]!r}")
    size = 0
    for p in paths:
        f = src / p[1:]
        os.chmod(f, 0o755 if f.is_dir() else 0o644)
        os.utime(f, (STAMP, STAMP))
        size += (f.stat().st_size + 8191) // 4096 * 4096

    img.unlink(missing_ok=True)
    uid = uuid.uuid5(uuid.NAMESPACE_DNS, part)
    run(["mke2fs", "-q", "-F", "-t", "ext4", "-b", "4096", "-I", "256", "-m", "0", "-N", len(paths) + 64,
         "-L", part, "-U", uid, "-M", f"/{part}",
         "-O", "^has_journal,^metadata_csum,^64bit,^resize_inode,uninit_bg",
         "-E", f"hash_seed={uid},lazy_itable_init=0", "-d", src, img, f"{size // 1024 + 32768}k"],
        env={**os.environ, "SOURCE_DATE_EPOCH": str(STAMP), "E2FSPROGS_FAKE_TIME": str(STAMP)})

    script, labels = img.with_suffix(".cmds"), {}
    for name in {label(part, p) for p in paths}:
        labels[name] = img.with_suffix(f".{name}")
        labels[name].write_bytes(f"u:object_r:{name}:s0\0".encode())
    with open(script, "w") as f:
        for p in paths + ["/lost+found"]:
            f.write(f'sif "{p}" uid 0\nsif "{p}" gid 0\n')
            f.write(f'ea_set -f "{labels[label(part, p)]}" "{p}" security.selinux\n')
    out = run(["debugfs", "-w", "-f", script, img])
    for f in [script, *labels.values()]:
        f.unlink()
    errors = [l for l in out.splitlines() if l and not l.startswith("debugfs")]
    if errors:
        raise Error(f"debugfs: {errors[0]}")

    run(["e2fsck", "-fy", img], ok=(0, 1))
    run(["resize2fs", "-M", img])
    info = dict(l.split(":", 1) for l in run(["dumpe2fs", "-h", img]).splitlines() if ":" in l)
    os.truncate(img, int(info["Block count"]) * int(info["Block size"]))
    run(["e2fsck", "-fn", img])
