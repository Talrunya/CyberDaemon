# CyberDaemon

### Native Linux control software for the CORSAIR HS80 MAX Wireless

CyberDaemon is a native Linux control suite for the **CORSAIR HS80 MAX Wireless** headset. It provides Linux users with an alternative to Windows-only control software and integrates headset controls with the Linux desktop.

> **Beta software — version 0.1.0-beta.7**
>
> Beta 7 has been built and functionally tested on Arch Linux/CachyOS, Debian 13 and Nobara 44. The graphical installer and distribution-specific package backends have also been tested on these systems. Compatibility with other distributions and hardware revisions is not guaranteed.

Feedback, bug reports and testing are welcome.

---

## Features

### Headset

- CORSAIR HS80 MAX Wireless support
- USB HID communication and receiver integration
- Battery, firmware and microphone-mute status
- Hardware status monitoring

### Equalizer

- Native PipeWire integration
- Real-time EQ control
- Presets and custom settings
- Dynamic headset sink detection and EQ status monitoring

### 7.1 Surround

- PipeWire-based surround processing
- HeSuVi / HRIR support, including bundled SADIE D1 HRIR data
- Automatic audio graph handling
- Enable or disable surround processing from CyberDaemon

### Sidetone and microphone

- Hardware sidetone control and adjustable level
- Microphone controls and boost
- Profile integration

### RGB lighting

- Brightness and color selection
- Preset and custom colors
- Lighting effects and profile integration

### Profiles and settings

- Store equalizer, lighting, sidetone and surround settings
- Headset auto power-off timer
- Firmware information and update checking
- Linux system tray, desktop autostart, minimize-to-tray and notifications

User profiles are stored outside the application directory:

```text
~/.config/CyberDaemon/profiles.json
```

---

## Supported distributions

The Beta 7 installer provides native package installation for these distribution families:

| Distribution | Installer backend | Package |
|---|---|---|
| Arch Linux, CachyOS and compatible Arch derivatives | pacman | `.pkg.tar.zst` |
| Debian 13 and compatible Debian/Ubuntu derivatives | APT | `.deb` |
| Fedora and Nobara | DNF / DNF5 | `.rpm` |

The installer detects the distribution, prepares required dependencies, downloads the matching package from GitHub Releases, verifies its SHA-256 digest and invokes the native package manager. Administrative actions are handled through the system's privilege escalation mechanism.

Other derivatives may be detected through `/etc/os-release` and `ID_LIKE`, but are not individually certified. Package availability and dependency names can differ between releases.

---

## Installation

### Recommended: graphical installer

The graphical installer is the recommended way to install or update CyberDaemon. It prepares the runtime requirements and then opens the installer interface.

1. Open a terminal in your home directory.
2. Download or clone the repository:

```bash
git clone https://github.com/Talrunya/CyberDaemon.git
cd CyberDaemon
```

3. Start the bootstrap installer as your normal desktop user (do **not** run it as root):

```bash
./install.sh
```

The bootstrap detects the Linux distribution and installs the GUI/runtime prerequisites using the distribution's package manager. It then starts the graphical CyberDaemon Installer. Inside the GUI, choose **Installieren / Aktualisieren**. The installer downloads the matching native package from the GitHub release and checks its SHA-256 digest before installation.

The first prerequisite setup may request administrator authentication. Keep the terminal open while `install.sh` is preparing the installer; the graphical package-installation workflow then continues in the installer window.

### Arch Linux / CachyOS

**Graphical installer (recommended):** follow the steps above. The installer uses `pacman` and the Arch package from the release.

**Manual package installation:** download the Arch `.pkg.tar.zst` asset from the [GitHub Releases](https://github.com/Talrunya/CyberDaemon/releases) page and run:

```bash
sudo pacman -U ./cyberdaemon-0.1.0_beta-7-any.pkg.tar.zst
```

Launch CyberDaemon from the application menu or run:

```bash
cyberdaemon
```

### Debian / Ubuntu and derivatives

**Graphical installer (recommended):** follow the steps above. The installer uses APT and the Debian package from the release.

**Manual package installation:** download the `.deb` asset from [GitHub Releases](https://github.com/Talrunya/CyberDaemon/releases) and run:

```bash
sudo apt install ./cyberdaemon_0.1.0~beta7-1_all.deb
```

Launch CyberDaemon from the application menu or run `cyberdaemon` where available.

### Fedora / Nobara

**Graphical installer (recommended):** follow the steps above. The installer uses DNF (or DNF5 where available) and the RPM package from the release.

**Manual package installation:** download the `.rpm` asset from [GitHub Releases](https://github.com/Talrunya/CyberDaemon/releases) and run:

```bash
sudo dnf install ./cyberdaemon-0.1.0~beta7-1.noarch.rpm
```

On Nobara systems using DNF5, `dnf5 install` may be used instead:

```bash
sudo dnf5 install ./cyberdaemon-0.1.0~beta7-1.noarch.rpm
```

Launch CyberDaemon from the application menu or run `cyberdaemon`.

---

## Requirements

- CORSAIR HS80 MAX Wireless headset and USB receiver
- Supported x86_64 or aarch64 Linux system (package availability may vary)
- Python and PySide6 for the graphical installer/runtime
- PipeWire and WirePlumber for audio integration
- `wpctl`, `pw-cli` and `pactl` for audio inspection/control
- USB/HID device access to the headset receiver

The availability and configuration of audio components can vary by distribution and desktop environment.

---

## Supported hardware

The primary supported device is the **CORSAIR HS80 MAX Wireless**. Other CORSAIR devices are not guaranteed to work.

---

## Configuration and data

User-specific data is stored separately from the system application files:

**Profiles**

```text
~/.config/CyberDaemon/profiles.json
```

**Desktop autostart**

```text
~/.config/autostart/cyberdaemon.desktop
```

Package removal does not intentionally delete user profiles or custom sounds in the user's configuration directory.

---

## Beta testing and issue reports

CyberDaemon is beta software. Some behavior may depend on the Linux distribution, PipeWire setup, USB/HID permissions, desktop environment and CORSAIR firmware version. Firmware update functionality is still under development, and not every feature has been tested on every supported derivative.

When reporting a problem, include:

- Linux distribution and version
- Desktop environment
- CyberDaemon version
- PipeWire version
- Headset and receiver state
- Steps to reproduce the problem
- Relevant error messages

Do not post passwords, authentication tokens or private configuration files.

Report bugs and suggestions through the [GitHub issue tracker](https://github.com/Talrunya/CyberDaemon/issues).

---

## Development

CyberDaemon is written in Python and uses PySide6/Qt, hidapi and PipeWire. The project is developed primarily on Arch Linux/CachyOS, with package builds and compatibility tests performed on the target distributions.

---

## Project

**CyberDaemon // HS80 MAX**
Native Linux control software for the CORSAIR HS80 MAX Wireless.

**Version:** 0.1.0-beta.7
**Status:** Public Beta
