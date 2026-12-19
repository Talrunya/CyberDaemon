
pkgname=cyberdaemon
pkgver=0.1.0_beta
pkgrel=1
pkgdesc="Linux control software for CORSAIR HS80 MAX Wireless"
arch=('any')
url="https://github.com/Talrunya/CyberDaemon"
license=('LicenseRef-CyberDaemon')
packager="Frank Theismann"

depends=(
    'python'
    'pyside6'
    'qt6-svg'
    'python-hidapi'
    'pipewire'
    'wireplumber'
    'libpulse'
)

source=(
    "Archive.zip::file://$startdir/Archive.zip"
    "native-app.py::file://$startdir/app.py"
    "LICENSE::file://$startdir/LICENSE"
)

sha256sums=(
    'cf5541e652a14b5694a717718027fb4514799fd6f79713131b787271fc7f72e3'
    '13d9f8ca7ea94020db4b50d737c9a1fcac7c95d907f9655e7f8d63948ba04598'
    '13b737d357262bc7921d2a65ff289e126f9482a7f9052d290c713274d5d640e9'
)

package() {
    local appdir="$pkgdir/opt/cyberdaemon"
    local sourcedir="$srcdir"

    install -d "$appdir"

    install -Dm644 "$sourcedir/native-app.py" \
        "$appdir/app.py"

    cp -a "$sourcedir/hardware" "$appdir/"
    rm -f "$appdir/hardware/profiles/profiles.json"
    cp -a "$sourcedir/ui" "$appdir/"

    find "$appdir" -type d -name '__pycache__' \
        -prune -exec rm -rf {} +

    find "$appdir" -type f \
        \( -name '*.pyc' -o -name '*.bak*' \) \
        -delete

    install -Dm644 "$srcdir/LICENSE" \
        "$pkgdir/usr/share/licenses/$pkgname/LICENSE"

    install -d "$pkgdir/usr/bin"

    cat > "$pkgdir/usr/bin/cyberdaemon" <<'EOF'
#!/bin/sh
cd /opt/cyberdaemon || exit 1
exec /usr/bin/python app.py "$@"
EOF

    chmod 755 "$pkgdir/usr/bin/cyberdaemon"

    install -d "$pkgdir/usr/share/applications"

    cat > "$pkgdir/usr/share/applications/cyberdaemon.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=CyberDaemon
Comment=CORSAIR HS80 MAX Wireless Control
Exec=cyberdaemon
Icon=cyberdaemon
Terminal=false
Categories=AudioVideo;Audio;Utility;
StartupNotify=true
EOF

    install -Dm644 \
        "$appdir/ui/assets/cyberdaemon_emblem.png" \
        "$pkgdir/usr/share/pixmaps/cyberdaemon.png"

    install -d "$pkgdir/usr/lib/udev/rules.d"

    cat > "$pkgdir/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules" <<'EOF'
SUBSYSTEM=="hidraw", KERNEL=="hidraw*", ATTRS{idVendor}=="1b1c", ATTRS{idProduct}=="0a97", TAG+="uaccess"
EOF
}
