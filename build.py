#!/usr/bin/env python3
import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path
from subprocess import TimeoutExpired
from tarfile import TarError

from csc import features, fetch, finder, image, merge
from csc.util import Error, log, warn

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config"
INSTALLER = HERE / "installer"
ONEUI = {5: 13, 6: 14, 7: 15, 8: 16, 9: 17}


def arguments():
    p = argparse.ArgumentParser(description="Makes one CSC with every region of a Samsung model")
    p.add_argument("model", help="S901 for all versions, S901B for one, commas for more")
    p.add_argument("-b", "--base", default="", help="MODEL/REGION the result is made for, like SM-S901B/EUX")
    p.add_argument("-u", "--oneui", default="latest", help="latest, 5, 6, 7, 8 or 9")
    p.add_argument("-l", "--links", default="", help="direct links to more firmware zips, base first")
    p.add_argument("-o", "--out", type=Path, default=Path("out"))
    p.add_argument("-w", "--work", type=Path, default=Path("work"))
    p.add_argument("--no-esim", action="store_true", help="hide eSIM options, for phones without one")
    p.add_argument("--only-links", action="store_true", help="do not use Samsung's server")
    p.add_argument("--list", action="store_true", help="show what would be downloaded and stop")
    return p.parse_args()


def order(packs, base):
    """Picks the base pack and puts the others after it."""
    if base:
        model, _, region = base.upper().partition("/")
        model = model if model.startswith(("SM-", "SC")) else f"SM-{model}"
        if not region:
            region = "EUX"
        for name, list_ in packs.items():
            for fw in list_:
                if (fw.model, fw.region) == (model, region):
                    list_.sort(key=lambda f: f is not fw)
                    return [name] + rest(packs, name)
        raise Error(f"base {model}/{region} was not found for this One UI version")
    # EUX is what most ports use, otherwise take the pack with the most regions
    name = max(packs, key=lambda n: (not packs[n][0].locked, any(f.region == "EUX" for f in packs[n]),
                                     len(packs[n]), n))
    packs[name].sort(key=lambda f: f.region != "EUX")
    return [name] + rest(packs, name)


def rest(packs, base):
    """If two packs have the same region the first one is used, so USA and Canada go last."""
    model = packs[base][0].model
    return sorted((n for n in packs if n != base),
                  key=lambda n: (packs[n][0].model != model, packs[n][0].locked, -len(packs[n]), n))


def tries(list_):
    """The same CSC file is on many regions, use another one if a download fails."""
    return list(dict.fromkeys(list_))[:4]


def unpack(getters, tmp):
    """Runs the getters until one works, returns the unpacked pack."""
    problem = None
    for get in getters:
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            tar = get(tmp / "dl")
            fetch.unpack(tar, tmp / "csc")
            name = tar.name
            shutil.rmtree(tmp / "dl")
            return merge.Tree(tmp / "csc"), name
        except (Error, OSError, EOFError, ValueError, TimeoutExpired, TarError) as e:
            problem = e
            warn(e)
    raise Error(f"giving up: {str(problem).splitlines()[0]}")


def package(out, model, version, titles):
    script = (INSTALLER / "updater-script").read_text()
    for key, value in titles.items():
        script = script.replace(f"@{key}@", str(value))
    target = out / f"Unified_CSC_{model}_{version}.zip"
    binary = "META-INF/com/google/android/update-binary"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(INSTALLER / binary, binary)
        z.writestr("META-INF/com/google/android/updater-script", script)
        for part in fetch.PARTS:
            z.write(out / f"{part}.img", f"{part}.img")
    return target


def main():
    args = arguments()
    if args.oneui != "latest" and not (args.oneui.isdigit() and int(args.oneui) in ONEUI):
        raise Error("One UI has to be latest, 5, 6, 7, 8 or 9")
    wanted = features.read_config(CONFIG / "features.conf")
    if args.no_esim:
        wanted.update(features.read_config(CONFIG / "no_esim.conf"))
    links = args.links.split()
    tag = None
    work, out = args.work.resolve() / "csc", args.out.resolve()

    sources = [(f"link {i}", [lambda d, u=u: fetch.from_link(u, d)]) for i, u in enumerate(links, 1)]
    if not args.only_links:
        models = finder.expand(args.model, CONFIG / "models.txt")
        regions = finder.read_list(CONFIG / "regions.txt")
        base_region = args.base.upper().partition("/")[2]
        if base_region and base_region not in regions:
            regions.append(base_region)
        packs = finder.find(models, regions, ONEUI.get(int(args.oneui), 0) if args.oneui != "latest" else 0)
        names = order(packs, args.base)
        log(f"\nFound {len(names)} CSC packs:")
        for n in names:
            fw = packs[n][0]
            log(f"  {n:<10} {fw.csc:<15} Android {fw.android or '?':<3} {fw.model}/{fw.region} "
                f"({len({f.region for f in packs[n]})} regions)")
        fw = packs[names[0]][0]
        ui = next((u for u, a in ONEUI.items() if a == fw.android), None)
        if ui:
            tag = f"{fw.model}-{fw.region}-oneui{ui}{'-noesim' if args.no_esim else ''}"
        found = [(n, [lambda d, f=f: fetch.from_samsung(f, d) for f in tries(packs[n])]) for n in names]
        # the first Samsung pack stays the base, links only add regions
        sources = found[:1] + sources + found[1:]
    if args.list:
        return
    if not sources:
        raise Error("nothing to download")

    shutil.rmtree(work, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    report, failed, base, identity = [], [], None, None
    for i, (name, getters) in enumerate(sources):
        log(f"\n[{i + 1}/{len(sources)}] {name}")
        try:
            tree, file = unpack(getters, work / ("base" if base is None else "next"))
        except Error as e:
            if base is None:
                raise Error(f"the base CSC could not be downloaded, {e}") from e
            failed.append(name)
            continue
        if base is None:
            base, new = tree, list(tree.regions())
            # has to be read before other regions are added
            identity = base.identity()
            if not identity[0]:
                raise Error("the base CSC has no model name in omc.info")
            log(f"  base is {'/'.join(identity)}")
        else:
            new = merge.add(base, tree, identity)
            shutil.rmtree(tree.path)
        log(f"  {file}: {len(new)} regions added")
        report.append((name, file, new))

    model, multi = identity
    merge.debloat(base)
    regions = base.regions()
    for code, folders in regions.items():
        if not (folders[0] / "conf" / "customer.xml").is_file():
            warn(f"{code} has no customer.xml")
    log("\nPatching features")
    for name, value in wanted.items():
        log(f"  {name}: {value or 'removed'}")
    log(f"  {features.apply(base.configs, wanted)} files patched")

    log("Building images")
    for part, folder in fetch.PARTS.items():
        stage = work / part
        stage.mkdir()
        shutil.move(base.path / folder, stage / folder)
        image.build(part, stage, out / f"{part}.img")
        log(f"  {part}.img {(out / f'{part}.img').stat().st_size / 2**20:.1f} MB")

    version = re.search(r"CSC_[A-Z0-9]+_([A-Z0-9]+)", report[0][1])
    version = version[1] if version else multi
    target = package(out, model, version, {"MODEL": model, "VERSION": version, "REGIONS": len(regions)})

    text = [f"Model:   {model}", f"Version: {version}", f"One UI:  {args.oneui}",
            f"Regions: {len(regions)}", ""]
    for name, file, new in report:
        text += [f"{name}: {file}", f"  {' '.join(new) or 'nothing new'}", ""]
    if failed:
        text += [f"Could not be downloaded: {' '.join(failed)}", ""]
    (out / "report.txt").write_text("\n".join(text))
    # ROM builds look for this name, see the readme
    (out / "tag.txt").write_text(tag or "")
    log(f"\n{target.name}: {len(regions)} regions, {target.stat().st_size / 2**20:.1f} MB")
    if failed:
        warn(f"missing packs: {' '.join(failed)}")
    shutil.rmtree(work)


if __name__ == "__main__":
    try:
        main()
    except Error as e:
        sys.exit(f"ERROR: {e}")
