# Maintainer: CyberDaemon

pkgname=cyberdaemon
pkgver=0.1.0_beta
pkgrel=5
pkgdesc="Linux control software for CORSAIR HS80 MAX Wireless"
arch=('any')
url="https://github.com/Talrunya/CyberDaemon"
license=('LicenseRef-CyberDaemon')
install="cyberdaemon.install"

depends=(
    'python'
    'pyside6'
    'qt6-svg'
    'python-hidapi'
    'pipewire'
    'wireplumber'
    'libpulse'
)

source=()
sha256sums=()

package() {
    local projectdir="$startdir"
    local appdir="$pkgdir/opt/cyberdaemon"
    local licensedir="$pkgdir/usr/share/licenses/$pkgname"

    local required=(
        app.py
        hardware
        ui
        LICENSE
        licenses/third-party/sadie-d1/LICENSE-2.0.txt
        licenses/third-party/sadie-d1/NOTICE.txt
    )

    for item in "${required[@]}"; do
        if [[ ! -e "$projectdir/$item" ]]; then
            error "Required project item is missing: $projectdir/$item"
            return 1
        fi
    done

    install -d "$appdir"

    install -Dm644 "$projectdir/app.py" "$appdir/app.py"

    cp -a "$projectdir/hardware" "$appdir/"
    cp -a "$projectdir/ui" "$appdir/"

    # Never ship user-specific profiles.
    rm -f "$appdir/hardware/profiles/profiles.json"

    # Remove development artefacts from the installed application.
    find "$appdir" -type d \
        \( -name '__pycache__' -o -name '.pytest_cache' \) \
        -prune -exec rm -rf {} +

    find "$appdir" -type f \
        \( -name '*.pyc' -o -name '*.pyo' -o -name '*.bak' -o -name '*.bak.*' -o -name '*.bak-*' -o -name '*.backup-*' -o -name '*.pre-*' \) \
        -delete

    # Main application license.
    install -Dm644 \
        "$projectdir/LICENSE" \
        "$licensedir/LICENSE"

    # SADIE D1 third-party license and attribution.
    install -Dm644 \
        "$projectdir/licenses/third-party/sadie-d1/LICENSE-2.0.txt" \
        "$licensedir/sadie-d1/LICENSE-2.0.txt"

    install -Dm644 \
        "$projectdir/licenses/third-party/sadie-d1/NOTICE.txt" \
        "$licensedir/sadie-d1/NOTICE.txt"

    # Application launcher.
    install -d "$pkgdir/usr/bin"

    cat > "$pkgdir/usr/bin/cyberdaemon" <<'LAUNCHER'
#!/bin/sh
cd /opt/cyberdaemon || exit 1
exec /usr/bin/python app.py "$@"
LAUNCHER

    chmod 755 "$pkgdir/usr/bin/cyberdaemon"

    # Desktop integration.
    install -d "$pkgdir/usr/share/applications"

    cat > "$pkgdir/usr/share/applications/cyberdaemon.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=CyberDaemon
Comment=CORSAIR HS80 MAX Wireless Control
Exec=cyberdaemon
Icon=cyberdaemon
Terminal=false
Categories=AudioVideo;Audio;Utility;
StartupNotify=true
DESKTOP

    install -Dm644 \
        "$appdir/ui/assets/cyberdaemon_emblem.png" \
        "$pkgdir/usr/share/pixmaps/cyberdaemon.png"

    # HS80 MAX USB/HID permissions.
    install -d "$pkgdir/usr/lib/udev/rules.d"

    cat > "$pkgdir/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules" <<'UDEV'
SUBSYSTEM=="hidraw", KERNEL=="hidraw*", ATTRS{idVendor}=="1b1c", ATTRS{idProduct}=="0a97", TAG+="uaccess"
UDEV
}