#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
VERSION="0.1.0~beta7"
RELEASE="1"
TOPDIR="${HOME}/rpmbuild"
SOURCE_DIR="${TOPDIR}/SOURCES"
SPEC_DIR="${TOPDIR}/SPECS"
RPM_FILE="${TOPDIR}/RPMS/noarch/cyberdaemon-${VERSION}-${RELEASE}.noarch.rpm"

required_files=(
    "${PROJECT_DIR}/app.py"
    "${PROJECT_DIR}/hardware/assets/hrir/sadie-d1-ku100-7.1-48khz.wav"
    "${PROJECT_DIR}/debian/70-cyberdaemon.rules"
    "${PROJECT_DIR}/licenses/third-party/sadie-d1/LICENSE-2.0.txt"
    "${PROJECT_DIR}/licenses/third-party/sadie-d1/NOTICE.txt"
    "${PROJECT_DIR}/ui/assets/cyberdaemon_emblem.png"
    "${SCRIPT_DIR}/cyberdaemon.spec"
)

for required in "${required_files[@]}"; do
    [[ -f "$required" ]] || {
        printf 'FEHLER: erforderliche Datei fehlt: %s\n' "$required" >&2
        exit 1
    }
done

for command_name in rpmbuild rpm rpm2cpio cpio sha256sum tar; do
    command -v "$command_name" >/dev/null 2>&1 || {
        printf 'FEHLER: benötigtes Build-Werkzeug fehlt: %s\n' "$command_name" >&2
        exit 1
    }
done

mkdir -p \
    "$SOURCE_DIR" "$SPEC_DIR" \
    "$TOPDIR/BUILD" "$TOPDIR/BUILDROOT" \
    "$TOPDIR/RPMS" "$TOPDIR/SRPMS"

SOURCE_TAR="${SOURCE_DIR}/cyberdaemon-${VERSION}.tar.gz"
SPEC_TARGET="${SPEC_DIR}/cyberdaemon.spec"

printf 'Erzeuge sauberes Beta-7-Quellarchiv ...\n'
tar -C "$PROJECT_DIR" \
    --exclude='./.git' \
    --exclude='./backups' \
    --exclude='./debian/cyberdaemon' \
    --exclude='*/__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.pyo' \
    --exclude='*.bak' \
    --exclude='*.bak.*' \
    --exclude='*.backup-*' \
    --exclude='*.pre-*' \
    --exclude='*.old' \
    --exclude='*.pkg.tar.zst' \
    --exclude='*.deb' \
    --exclude='*.rpm' \
    --transform="s,^,cyberdaemon-${VERSION}/," \
    -czf "$SOURCE_TAR" .

install -m 0644 "${SCRIPT_DIR}/cyberdaemon.spec" "$SPEC_TARGET"

printf 'Baue RPM nativ mit rpmbuild ...\n'
rpmbuild -bb --define "_topdir ${TOPDIR}" "$SPEC_TARGET"

[[ -s "$RPM_FILE" ]] || {
    printf 'FEHLER: erwartetes RPM wurde nicht erzeugt: %s\n' "$RPM_FILE" >&2
    exit 1
}

printf 'Prüfe RPM-Integrität und Paketinhalt ...\n'
rpm -K "$RPM_FILE"

rpm -qpl "$RPM_FILE" | grep -Fx \
    '/opt/cyberdaemon/hardware/assets/hrir/sadie-d1-ku100-7.1-48khz.wav' >/dev/null
rpm -qpl "$RPM_FILE" | grep -Fx \
    '/usr/lib/udev/rules.d/70-cyberdaemon-hs80.rules' >/dev/null
rpm -qpl "$RPM_FILE" | grep -Fx \
    "/usr/share/licenses/cyberdaemon/LICENSE-2.0.txt" >/dev/null
rpm -qpl "$RPM_FILE" | grep -Fx \
    "/usr/share/licenses/cyberdaemon/NOTICE.txt" >/dev/null
rpm -qpl "$RPM_FILE" | grep -Fx \
    "/usr/share/licenses/cyberdaemon/LICENSE" >/dev/null

VERIFY_DIR="$(mktemp -d)"
trap 'rm -rf "$VERIFY_DIR"' EXIT

(
    cd "$VERIFY_DIR"
    rpm2cpio "$RPM_FILE" | cpio -id --quiet \
        './opt/cyberdaemon/hardware/assets/hrir/sadie-d1-ku100-7.1-48khz.wav'
)

SOURCE_HRIR="${PROJECT_DIR}/hardware/assets/hrir/sadie-d1-ku100-7.1-48khz.wav"
PACKAGED_HRIR="${VERIFY_DIR}/opt/cyberdaemon/hardware/assets/hrir/sadie-d1-ku100-7.1-48khz.wav"
SOURCE_SHA="$(sha256sum "$SOURCE_HRIR" | awk '{print $1}')"
PACKAGE_SHA="$(sha256sum "$PACKAGED_HRIR" | awk '{print $1}')"

[[ "$SOURCE_SHA" == "$PACKAGE_SHA" ]] || {
    printf 'FEHLER: Sadie-HRIR SHA-256 stimmt nicht mit der Quelle überein.\n' >&2
    exit 1
}

OUTPUT="${PROJECT_DIR}/$(basename "$RPM_FILE")"
install -m 0644 "$RPM_FILE" "$OUTPUT"

printf 'Sadie-HRIR SHA-256: %s\n' "$SOURCE_SHA"
printf '\nRPM erfolgreich gebaut und geprüft:\n%s\n' "$OUTPUT"
sha256sum "$OUTPUT"

printf '\nPaketinhalt (relevante Dateien):\n'
rpm -qpl "$OUTPUT" | grep -E \
    'sadie-d1-ku100|70-cyberdaemon|sadie-d1/(LICENSE|NOTICE)|cyberdaemon.desktop|pixmaps/cyberdaemon.png|/LICENSE$'
