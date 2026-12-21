# Maintainer: CyberDaemon

pkgname=cyberdaemon
pkgver=0.1.0_beta
pkgrel=2
pkgdesc="Linux control software for CORSAIR HS80 MAX Wireless"
arch=('any')
url="https://github.com/Talrunya/CyberDaemon"
license=('LicenseRef-CyberDaemon')
install="cyberdaemon.install"

# Keep the dependencies from the previously installed Arch package.
depends=(
    'python'
    'pyside6'
    'qt6-svg'
    'python-hidapi'
    'pipewire'
    'wireplumber'
    'libpulse'
)

# This package is built directly from the current project directory.
# No old Archive.zip is used: the complete current hardware/ and ui/
# trees, including newly added modules, pages, icons and sound assets,
# are copied from beside this PKGBUILD.
source=()
sha256sums=()

package() {
    local projectdir="$startdir"
    local appdir="$pkgdir/opt/cyberdaemon"

    for required in app.py hardware ui LICENSE; do
        if [[ ! -e "$projectdir/$required" ]]; then
            error "Required project item is missing: $projectdir/$required"
            return 1
        fi
    done

    install -d "$appdir"

    # Current application entry point from the project root.
    install -Dm644 "$projectdir/app.py" "$appdir/app.py"

    # Copy the complete current source directories, not a stale file list.
    cp -a "$projectdir/hardware" "$appdir/"
    cp -a "$projectdir/ui" "$appdir/"

    # User profile data must never be shipped inside the system package.
    rm -f "$appdir/hardware/profiles/profiles.json"

    # Remove local development artefacts while retaining all application
    # assets, including WAV files in ui/assets/sounds/.
    find "$appdir" -type d \( -name '__pycache__' -o -name '.pytest_cache' \) \
        -prune -exec rm -rf {} +
    find "$appdir" -type f \
        \( -name '*.pyc' -o -name '*.pyo' -o -name '*.bak' -o -name '*.bak.*' \) \
        -delete

    install -Dm644 "$projectdir/LICENSE" \
        "$pkgdir/usr/share/licenses/$pkgname/LICENSE"

    install -d "$pkgdir/usr/bin"
    cat > "$pkgdir/usr/bin/cyberdaemon" <<'LAUNCHER'
#!/bin/sh
cd /opt/cyberdaemon || exit 1
exec /usr/bin/python app.py "$@"
LAUNCHER
    chmod 755 "$pkgdir/usr/bin/cyberdaemon"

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

    install -d "$pkgdir/usr/lib/udev/rules.d"
    cat > "$pkgdir/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules" <<'UDEV'
SUBSYSTEM=="hidraw", KERNEL=="hidraw*", ATTRS{idVendor}=="1b1c", ATTRS{idProduct}=="0a97", TAG+="uaccess"
UDEV
}
