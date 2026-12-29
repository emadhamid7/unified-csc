# How it works

`build.py` runs the steps below in order. The code for each one is in `csc/`.

## 1. Finding the firmware (`finder.py`)

`config/models.txt` has the endings which are added to a short model name, and `config/regions.txt` has the sales codes. Every combination is checked on Samsung's update server (`version.xml`), which takes a few minutes. Most of them do not exist, that is normal.

Regions are then grouped by CSC pack. `S901BOXMPGZK3` is version `PGZK3` of pack `S901BOXM`, and all OXM regions ship the same file, so it is downloaded once and not a hundred times. The newest version of each pack is used.

For an older One UI version, the firmware history of every region is checked for the newest build of the matching Android version, or an older one if there is none:

| One UI | Android |
|---|---|
| 5 | 13 |
| 6 | 14 |
| 7 | 15 |
| 8 | 16 |
| 9 | 17 |

## 2. Downloading (`fetch.py`)

Only the `CSC_*.tar.md5` inside the firmware zip is downloaded. If a region fails, up to three other regions with the same pack are tried. A pack which still fails is skipped and shown in the report. If the base fails, the build stops.

From `optics.img` only `/configs` is taken, from `prism.img` only `/etc`.

## 3. Merging (`merge.py`)

The base comes first and is never changed, the others only add regions it does not have. Packs of the same model are next, USA and Canada (`U`, `U1`, `W`) are last, so an international version of a region always wins. A region is always taken whole from one pack, so its optics and prism files match.

These files in `prism/etc` list all regions and are merged:

- `sales_code_list.dat`
- `omc_data.json`
- `omc_b2b_list`
- `SW_Configuration.xml`

`omc.info` has the model name in it, so the added regions get the model and multi-CSC name of the base, like `SAOMC_SM-S901B_OXM_ATT_16_0001`. Their entries in `SW_Configuration.xml` too.

## 4. Features (`features.py`)

`cscfeature.xml` is encoded. It is decoded, changed and encoded again for every region. Regions with more than one country have a `FeatureSet` for each, all of them are changed. Every file is read back to make sure that it worked.

## 5. Images (`image.py`)

Two ext4 images are made with stock owners, permissions and SELinux labels, as small as possible. No root is needed.

## If something fails

| Message | What to do |
|---|---|
| No firmware found | Wrong model number, or a new version whose ending is missing in `config/models.txt` |
| Samsung's server did not answer | It blocks too many requests sometimes. Wait and run again |
| base ... was not found for this One UI version | That region never got this version, choose another base |
| the base CSC could not be downloaded | Try again, or use a SamFw link for it |
| has no optics.img | This device keeps its CSC somewhere else and is not supported |
| A region is missing | Add its code to `config/regions.txt` |
