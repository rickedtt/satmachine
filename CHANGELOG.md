# Changelog

Every change to SATMACHINE is listed here. Each pull request adds a line under
**Unreleased**. When a version is released, the Unreleased heading is renamed to
`## [X.Y.Z] - YYYY-MM-DD`, and that section becomes the GitHub release description
(the release job in `.github/workflows/build.yml` copies it with
`tools/changelog_section.py`), which "Check for updates" shows in the program.

Receive only: SATMACHINE never transmits.

## [Unreleased]

## [0.5.2] - 2026-12-24

### Fixed
- **Closing the program kept the SDR in use, so other programs could not open it until a restart.** Closing the window now asks whether to keep receiving in the background or stop the station and release the SDR, and can remember the answer (Station tab, "When this window closes"). (#26)
- "Stop engine" and `satmachine stop` report success only once the SDR is free, and also stop receiver processes left behind by an engine that crashed. (#26)

## [0.5.1] - 2026-12-23

### Changed
- Releases can be published by merging a change to `packaging/RELEASE`; other merges publish nothing. (#24)

### Fixed
- When a new release's install files are still being built, the update window and `satmachine update` say so instead of "Automatic install is not available", and the daily check waits until they are ready before it notifies. (#25)
- **Updating on Linux with "Check for updates" left a program that would not open.** The Linux package in every release up to 0.5.0 lacked the station engine. The package is complete now, and GitHub installs and opens it before a release. The updater also refuses an incomplete package and keeps the working version. Windows and `install.sh` installs were not affected. (#25)
- To repair a copy that no longer opens: `pipx runpip satmachine install --force-reinstall --no-deps "git+https://github.com/rickedtt/satmachine@main"`. Settings, images and recordings are kept. (#25)

## [0.5.0] - 2026-12-23

### Added
- **MARINA (NORAD 69920) and IMGDROP packet images:** quick-select, pass prediction, and reception on 436.680 MHz of 9,600 baud GFSK (G3RUH) AX.25 frames with a built-in modem. The MARINA team's own decoder rebuilds the picture (downloaded once from their repository at a fixed, checksum-verified version). Repeats, and other passes in the last 7 days, fill each other's missing packets. Pictures appear in the gallery and arrive by the usual email, labelled IMGDROP, with the packet count and the link to file a reception report yourself. SSTV reception is unchanged. (#23)
- `satmachine station imgdrop [files]` fetches that decoder and rebuilds images from SatNOGS data files, pass audio or TNC logs; `--alert` also sends the email. (#23)

### Changed
- The recording switch is now labelled **Recording On/Off** and says that images are still decoded when recording is off; only the pass audio is not saved. (#21)
- Every update now carries a change log: this file, required for each pull request, is used as the release description and shown by "Check for updates" and `satmachine update`. (#22)

### Fixed
- Offline tests no longer fail once the bundled orbit snapshot is a week old; they run at the snapshot's date. (#23)

## [0.4.4] - 2026-12-17

### Security
- The dashboard control token (`/api/controls`), pass audio and every control action accept only requests from this computer's own dashboard page: loopback client, dashboard Host, and no foreign Origin, Referer or cross-site fetch. (#19)
- Each station engine start gets a random instance ID, and the engine refuses any queued command that does not carry the current engine's exact ID, so stale commands can no longer act on a restarted engine. (#19, #20)

## [0.4.3] - 2026-12-17

### Added
- **Bias-T (LNA power):** Settings checkbox, off by default. RTL-SDR V3/V4 use `-T` (or `rtl_biast` with older tools); Airspy, SDRplay, HackRF and bladeRF use their driver's switch. Switched off every time the receiver stops. (#17)
- **SDRplay (RSP1/1A/1B/2/duo/dx/dx-R2):** the Windows build carries the SoapySDRPlay3 module; on Linux, `install.sh` builds it once the SDRplay API is installed. `satmachine sdr` and Run checks say what an SDRplay still needs. (#18)

## [0.4.2] - 2026-12-17

### Changed
- Satellite data refreshes once a day instead of every 6 hours, because CelesTrak blocks addresses that download too often. Each satellite is downloaded at most once a day however the refresh starts; one with no usable orbit is retried after 2 hours. (#16)
- One CelesTrak request per refresh (the amateur satellite list), with AMSAT and SatNOGS as backups. (#16)

## [0.4.1] - 2026-12-17

### Fixed
- Windows startup crash (`'charmap' codec can't decode byte`): every text file is read and written as UTF-8, and a test checks every Python file in the repository. Users of v0.3.x must install this version by hand. (#10, #15)
- No error dialog without a receiver; controls and frequency changes work without one. (#12)
- Satellite data is filled in on first start. (#12)
- Omarchy installer installs only the missing packages and no longer forces a full system update. (#11, #13)
- CI retries the conda-forge SoapySDR download. (#14)

## [0.4.0] - 2026-12-16

### Added
- Any SDR receiver, detected automatically. RTL-SDR still uses rtl_tcp/rtl_fm and is preferred; other receivers work through SoapySDR. Setting `[receiver] sdr_driver`, default `auto`; `satmachine sdr` shows what was found. (#8)

### Fixed
- Windows: the program closed at start with a `'charmap'` codec error (0.3.1 and 0.3.2). (#10)

## [0.3.2] - 2026-12-16

### Fixed
- Linux installer on Arch-based systems runs one full `pacman -Syu --needed` instead of a partial upgrade. Fedora/RHEL use `dnf --refresh`; openSUSE runs `zypper refresh` first. (#9)

## [0.3.1] - 2026-12-16

### Added
- Station location from your Maidenhead grid square, asked by `install.sh`, the Windows setup wizard or at first start; also `satmachine location EM10dg`. (#6)
- Check for updates: install the latest verified release from GitHub (checked against SHA256SUMS.txt). (#7)

## [0.3.0] - 2026-12-16

### Added
- First installable desktop release for Linux and Windows. (#3)
- Sample-data screenshots and README for outside users. (#4, #5)
