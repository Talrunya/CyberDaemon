#!/bin/sh
set -eu

APP_NAME="CyberDaemon"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)

log() {
    printf "[%s] %s\n" "$APP_NAME" "$*"
}

fail() {
    printf "[%s] FEHLER: %s\n" "$APP_NAME" "$*" >&2
    exit 1
}

[ "$(id -u)" -ne 0 ] || fail "Bitte als normaler Benutzer starten, nicht als root."
[ -r /etc/os-release ] || fail "/etc/os-release fehlt."
. /etc/os-release

OS_ID=${ID:-unknown}
OS_LIKE=${ID_LIKE:-}
ARCH=$(uname -m)

case "$ARCH" in
    x86_64|aarch64) ;;
    *) fail "Nicht unterstützte Architektur: $ARCH" ;;
esac

case " $OS_ID $OS_LIKE " in
    *" arch "*|*" cachyos "*|*" manjaro "*|*" endeavouros "*|*" garuda "*) DISTRO_FAMILY="arch" ;;
    *" debian "*|*" ubuntu "*|*" linuxmint "*|*" pop "*) DISTRO_FAMILY="debian" ;;
    *" nobara "*|*" fedora "*|*" rhel "*|*" centos "*|*" rocky "*|*" almalinux "*) DISTRO_FAMILY="fedora" ;;
    *) fail "Nicht unterstützte Distribution: $OS_ID ($OS_LIKE)" ;;
esac

log "Betriebssystem: ${PRETTY_NAME:-$OS_ID}"
log "Distributionsfamilie: $DISTRO_FAMILY"
log "Architektur: $ARCH"

case "$DISTRO_FAMILY" in
    arch)
        command -v pacman >/dev/null 2>&1 || fail "pacman fehlt."
        command -v sudo >/dev/null 2>&1 || fail "sudo fehlt."
        log "Prüfe Installationsvoraussetzungen."
        sudo -v
        log "Installiere bzw. prüfe Python, Qt, HID, Audio und PolicyKit."
        sudo pacman -S --needed python pyside6 qt6-svg python-hidapi pipewire wireplumber libpulse polkit
        ;;
    debian)
        command -v apt-get >/dev/null 2>&1 || fail "apt-get fehlt."
        log "Installiere Debian-Voraussetzungen für GUI und HID."

        DEBIAN_SETUP_COMMAND="apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-pyside6.qtcore python3-pyside6.qtgui python3-pyside6.qtwidgets python3-pyside6.qtsvgwidgets python3-hid pipewire pipewire-bin wireplumber pulseaudio-utils pkexec"

        if command -v pkexec >/dev/null 2>&1; then
            if ! pkexec sh -c "$DEBIAN_SETUP_COMMAND"; then
                log "Polkit-Autorisierung nicht verfügbar. Verwende Root-Passwort im Terminal."
                command -v su >/dev/null 2>&1 || fail "Weder pkexec noch su verfügbar."
                su -c "$DEBIAN_SETUP_COMMAND"
            fi
        elif command -v sudo >/dev/null 2>&1; then
            if sudo -v; then
                sudo sh -c "$DEBIAN_SETUP_COMMAND"
            else
                command -v su >/dev/null 2>&1 || fail "sudo nicht verfügbar und su fehlt."
                su -c "$DEBIAN_SETUP_COMMAND"
            fi
        else
            command -v su >/dev/null 2>&1 || fail "Weder pkexec, sudo noch su verfügbar."
            su -c "$DEBIAN_SETUP_COMMAND"
        fi
        ;;
    fedora)
        DNF=$(command -v dnf5 || command -v dnf || true)
        [ -n "$DNF" ] || fail "Weder dnf5 noch dnf wurde gefunden."
        log "Installiere Fedora/Nobara-Voraussetzungen mit $(basename "$DNF")."
        FEDORA_PACKAGES="python3 python3-pyside6 python3-hid qt6-qtsvg pipewire wireplumber pulseaudio-utils polkit"
        if command -v pkexec >/dev/null 2>&1; then
            if ! pkexec "$DNF" install -y $FEDORA_PACKAGES; then
                log "PolicyKit-Autorisierung fehlgeschlagen. Verwende sudo, falls verfügbar."
                if command -v sudo >/dev/null 2>&1; then
                    sudo "$DNF" install -y $FEDORA_PACKAGES
                else
                    command -v su >/dev/null 2>&1 || fail "Weder pkexec, sudo noch su verfügbar."
                    su -c "$DNF install -y $FEDORA_PACKAGES"
                fi
            fi
        elif command -v sudo >/dev/null 2>&1; then
            sudo "$DNF" install -y $FEDORA_PACKAGES
        else
            command -v su >/dev/null 2>&1 || fail "Weder pkexec, sudo noch su verfügbar."
            su -c "$DNF install -y $FEDORA_PACKAGES"
        fi
        ;;
esac

PYTHON=$(command -v python || command -v python3 || true)
[ -n "$PYTHON" ] || fail "Python fehlt nach der Abhängigkeitsprüfung."
command -v pkexec >/dev/null 2>&1 || fail "pkexec fehlt trotz PolicyKit-Installation."

log "Prüfe Python- und Qt-Module."
"$PYTHON" -c "import PySide6; import hid" || fail "PySide6 oder HIDAPI kann nicht importiert werden."

[ -f "$SCRIPT_DIR/main.py" ] || fail "Installer-GUI fehlt: $SCRIPT_DIR/main.py"
[ -f "$PROJECT_DIR/ui/assets/cyberdaemon_emblem.png" ] || fail "CyberDaemon-Emblem fehlt."

log "Alle Voraussetzungen erfüllt."
log "Starte den grafischen CyberDaemon-Installer."
cd "$PROJECT_DIR"
exec "$PYTHON" -m installer.main "$@"
