# CyberDaemon

### Native Linux control software for the CORSAIR HS80 MAX Wireless

CyberDaemon is a native Linux control suite for the **CORSAIR HS80 MAX Wireless** headset.

The project was created to provide Linux users with an alternative to Windows-only control software and to bring proper headset integration to the Linux desktop.

> **BETA SOFTWARE**
>
> CyberDaemon is currently in public beta.
>
> The Arch Linux / CachyOS package has been installed and tested successfully. The Debian package has been built and its contents checked, but has not yet been tested on a real Debian installation.
>
> Feedback, bug reports and testing are very welcome.

---

## Features

### 🎧 Headset

- CORSAIR HS80 MAX Wireless support
- USB HID communication
- Battery status
- Firmware information
- Microphone mute status
- Hardware status monitoring
- Receiver communication

### 🎚 Equalizer

- Native PipeWire integration
- Real-time EQ control
- Preset support
- Custom EQ settings
- Dynamic headset sink detection
- EQ status monitoring

### 🔊 7.1 Surround

- PipeWire-based surround processing
- HeSuVi / HRIR support
- Automatic audio graph handling
- Surround enable / disable from CyberDaemon
- Designed to work without Windows-only software

### 🎤 Sidetone

- Hardware sidetone control
- Adjustable sidetone level
- Direct HID communication with the headset
- Profile integration

### 💡 RGB Lighting

- RGB control for the headset
- Brightness control
- Color selection
- Preset colors
- Custom RGB colors
- Lighting effects
- Profile integration

### 👤 Profiles

Profiles can store headset settings, including:

- Equalizer
- Lighting
- Sidetone
- Surround configuration

Profiles are stored in the user's configuration directory:

```text
~/.config/CyberDaemon/profiles.json
```

### ⚙ Settings

- Headset auto power-off timer
- Firmware information
- Firmware update checking
- System integration

### 🖥 System Integration

- Linux system tray
- Start with the desktop
- Minimize to tray
- Profile switching
- Tray notifications

---

## Installation

Prebuilt native packages are provided through the GitHub Releases page.

**Download:** [CyberDaemon Releases](https://github.com/Talrunya/CyberDaemon/releases)

### Arch Linux / CachyOS

Download the Arch package from the latest beta release.

Install it using:

```bash
sudo pacman -U cyberdaemon-0.1.0_beta-1-any.pkg.tar.zst
```

Start CyberDaemon from your application menu or by running:

```bash
cyberdaemon
```

The Arch Linux / CachyOS package has been installed and tested successfully.

### Debian-based distributions

Download the Debian package from the latest beta release.

Install it using:

```bash
sudo apt install ./cyberdaemon_0.1.0~beta-1_all.deb
```

Start CyberDaemon from your application menu.

**Testing status:** The Debian package has been built and its package metadata and contents have been checked. Installation and runtime testing on a real Debian system are still pending.

Please report installation problems and missing dependencies through GitHub Issues.

---

## Requirements

CyberDaemon is designed for Linux and currently targets the CORSAIR HS80 MAX Wireless.

### Hardware

- CORSAIR HS80 MAX Wireless
- USB access to the headset receiver

### Audio features

For Equalizer and Surround functionality:

- PipeWire
- WirePlumber
- `wpctl`
- `pw-cli`

For 7.1 surround processing:

- HeSuVi-compatible HRIR data

The availability and configuration of audio components can vary between Linux distributions.

---

## Supported Hardware

Currently, the main supported device is:

- CORSAIR HS80 MAX Wireless

Other CORSAIR devices are not guaranteed to work.

---

## Development

CyberDaemon is written in Python using:

- Python
- PySide6
- hidapi
- PipeWire
- Qt

The project is developed primarily on Arch Linux / CachyOS.

The application source code and development files are maintained in this repository.

---

## Configuration

User-specific configuration is stored outside the application directory.

**Profiles:**

```text
~/.config/CyberDaemon/profiles.json
```

**Autostart:**

```text
~/.config/autostart/cyberdaemon.desktop
```

This keeps user configuration separate from the application itself.

---

## Beta Testing

CyberDaemon is currently being developed as a public beta.

If you own a CORSAIR HS80 MAX Wireless and use Linux, please help test CyberDaemon.

We are particularly interested in feedback from users running different distributions and desktop environments.

### Useful information when reporting a problem

Please include:

- Linux distribution and version
- Desktop environment
- CyberDaemon version
- PipeWire version
- Headset and receiver state
- Steps to reproduce the problem
- Relevant error messages

Please do not post private information, authentication tokens or personal configuration files.

### Reporting issues

Bug reports and suggestions are welcome through the GitHub issue tracker:

[Report a problem on GitHub](https://github.com/Talrunya/CyberDaemon/issues)

The goal of this beta is to improve compatibility and make CyberDaemon reliable on as many Linux systems as possible.

---

## Known Limitations

CyberDaemon is still beta software.

Some functionality may depend on:

- Linux distribution
- PipeWire configuration
- USB/HID permissions
- Desktop environment
- HeSuVi / HRIR configuration
- CORSAIR firmware version

Firmware update functionality is still under development.

Not every feature has been tested on every Linux distribution.

---

## Project

**CyberDaemon // HS80 MAX**

Native Linux control software for the CORSAIR HS80 MAX Wireless.

**Version:** 0.1.0-beta

**Status:** Public Beta
