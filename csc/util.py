import subprocess
import sys


class Error(Exception):
    pass


def log(msg):
    print(msg, flush=True)


def warn(msg):
    print(f"! {msg}", file=sys.stderr, flush=True)


def run(cmd, ok=(0,), **kwargs):
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, errors="replace", **kwargs)
    if r.returncode not in ok:
        tail = "\n".join(r.stdout.strip().splitlines()[-8:])
        raise Error(f"{cmd[0]} failed ({r.returncode})\n{tail}")
    return r.stdout
