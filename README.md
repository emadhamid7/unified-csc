# Unified CSC

Puts every region of a Samsung model into one CSC.

Give it a model like `S901`. It finds all versions of that phone (S901B, S901E, S901U, S901N...) and all their regions, downloads the CSC files from Samsung, merges them, removes the bloatware and turns on call recording everywhere. You get a zip with `optics.img` and `prism.img` that can be flashed in TWRP.

Made for ports, where the ROM comes from another device and only knows the regions of that one firmware.

## How to use

1. Go to **Actions > Build Unified CSC > Run workflow**
2. Type the model and run it
3. When it is done, open the run. The GoFile link and the list of regions are on the summary page

| Option | What it does |
|---|---|
| Model | `S901` takes all versions, `S901B` takes only that one. More than one works too: `S901B, S901E` |
| One UI version | `latest`, or 5 to 9. Phones which never got that version use their last one before it. One UI 4 and older are not supported, they store the CSC differently |
| Base | The firmware your ROM is made from, like `SM-S901B/EUX`. Empty picks the EUX one, or the one with the most regions. USA and Canada are never picked by themselves |
| No eSIM | Hides the eSIM options. Turn it off if your phone has eSIM |
| Extra links | Direct links to firmware zips, for example from SamFw. See below |
| Only links | Skips Samsung's server and uses only your links |

Nothing has to be set up. If you want the files in your own GoFile account, add your token as a secret called `GOFILE_TOKEN`.

## What is in the zip

| Image | Kept | Removed |
|---|---|---|
| `optics.img` | `configs` | everything else |
| `prism.img` | `etc` | `app`, `priv-app`, media, everything else |

The preinstalled apps are what makes a stock prism so big. The list which tells the phone to install them is emptied too.

## Features

`config/features.conf` has the CscFeatures which are written to every region:

- Call recording
- Network speed in the status bar
- Hardware version in About phone
- Power menu when holding the power button
- Smart Tutor hidden, Bixby on
- Wi-Fi can be skipped in the setup wizard
- Carrier apps can be disabled and stopped like any other app
- SIM contacts and import/export are not hidden

Some of them also need support in the ROM, like the network speed. To add one:

```
CscFeature_Name=VALUE
```

To remove one from all regions, put a `-` in front of it:

```
-CscFeature_Name
```

## Older One UI versions and SamFw

Samsung's server lists older firmware, but may refuse to send some of it. If that happens, get the direct link from SamFw and paste it in **Extra links**. Only the CSC part of the file is downloaded, not the whole firmware.

SamFw has no way to download without its website, so the links have to be copied by hand. They expire, so run the workflow soon after copying them.

## Use it in a ROM build

The last result is also kept as a release, so a ROM build can get it in seconds. The name has the base, the One UI version and `noesim` if that was turned on:

```
https://github.com/emadhamid7/unified-csc/releases/download/SM-S901B-EUX-oneui8-noesim/Unified_CSC.zip
```

Running the workflow again with the same options replaces it.

## Run it on a PC

Needs Linux with Python 3.9 or newer.

```
sudo apt install lz4 e2fsprogs erofs-utils android-sdk-libsparse-utils
cargo install samloader --version 3.0.0 --locked --no-default-features --features nusb

python3 build.py S901 --list                       # only show what it finds
python3 build.py S901 --base SM-S901B/EUX --no-esim
python3 build.py S901 --oneui 7
```

The result is in `out/`.

## Flashing

- Make a backup of optics and prism first
- The zip writes to `/dev/block/bootdevice/by-name/optics` and `prism`. Check that your device has both and that the images fit
- If the region does not change after flashing, a factory reset is needed

## More

[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) explains each step, and what to do if something fails.

## Credits

- [topjohnwu/samloader-rs](https://github.com/topjohnwu/samloader-rs) for the downloader
- [fei-ke/OmcTextDecoder](https://github.com/fei-ke/OmcTextDecoder) for the cscfeature.xml encoding

License: GPL-3.0. Firmware files belong to Samsung.
