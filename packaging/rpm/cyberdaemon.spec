Name:           cyberdaemon
Version:        0.1.0~beta7
Release:        1
Summary:        Linux control software for CORSAIR HS80 MAX Wireless
License:        LicenseRef-CyberDaemon AND Apache-2.0
URL:            https://github.com/Talrunya/CyberDaemon
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3 >= 3.13
Requires:       python3-pyside6
Requires:       python3-hid
Requires:       qt6-qtsvg
Requires:       pipewire
Requires:       wireplumber
Requires:       pulseaudio-utils
Requires:       polkit

%description
CyberDaemon provides headset control, equalizer, 7.1 surround, sidetone,
RGB lighting and profile management for the CORSAIR HS80 MAX Wireless.

%prep
%autosetup -n %{name}-%{version}

%build

%install
rm -rf %{buildroot}

install -d -m 0755 %{buildroot}/opt/cyberdaemon
install -D -m 0644 app.py %{buildroot}/opt/cyberdaemon/app.py
cp -a hardware ui %{buildroot}/opt/cyberdaemon/

# Never ship user-specific profiles.
rm -f %{buildroot}/opt/cyberdaemon/hardware/profiles/profiles.json

# Remove development artefacts without touching runtime assets.
find %{buildroot}/opt/cyberdaemon -type d \
    \( -name __pycache__ -o -name .pytest_cache \) \
    -prune -exec rm -rf {} +

find %{buildroot}/opt/cyberdaemon -type f \
    \( -name '*.pyc' -o -name '*.pyo' -o -name '*.bak' \
       -o -name '*.bak.*' -o -name '*.bak-*' \
       -o -name '*.backup-*' -o -name '*.pre-*' \
       -o -name '*.old' -o -name '*.orig' \) \
    -delete

install -D -m 0755 /dev/stdin %{buildroot}/usr/bin/cyberdaemon <<'LAUNCHER'
#!/bin/sh
set -eu
cd /opt/cyberdaemon
exec /usr/bin/python3 /opt/cyberdaemon/app.py "$@"
LAUNCHER

install -D -m 0644 /dev/stdin %{buildroot}/usr/share/applications/cyberdaemon.desktop <<'DESKTOP'
[Desktop Entry]
Version=1.0
Type=Application
Name=CyberDaemon
Comment=Control CORSAIR HS80 MAX Wireless
Exec=cyberdaemon
Icon=cyberdaemon
Terminal=false
Categories=Audio;AudioVideo;Utility;
StartupNotify=true
DESKTOP

install -D -m 0644 \
    ui/assets/cyberdaemon_emblem.png \
    %{buildroot}/usr/share/pixmaps/cyberdaemon.png

# Install both the hidraw and USB uaccess rules.
install -D -m 0644 \
    debian/70-cyberdaemon.rules \
    %{buildroot}/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules

%files
/opt/cyberdaemon
/usr/bin/cyberdaemon
/usr/share/applications/cyberdaemon.desktop
/usr/share/pixmaps/cyberdaemon.png
/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules
%license LICENSE
%license licenses/third-party/sadie-d1/LICENSE-2.0.txt
%license licenses/third-party/sadie-d1/NOTICE.txt

%post
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules >/dev/null 2>&1 || :
fi

%posttrans
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules >/dev/null 2>&1 || :
fi

%postun
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules >/dev/null 2>&1 || :
fi

%changelog
* Thu Dec 31 2026 Frank Theismann <info@aquastudio-pro.de> - 0.1.0~beta7-1
- Add native Fedora/Nobara RPM packaging.
- Include Sadie D1 HRIR data and third-party license notices.
- Install HS80 MAX HIDRAW and USB udev access rules.
- Preserve user profiles and custom sounds on upgrades and removal.
