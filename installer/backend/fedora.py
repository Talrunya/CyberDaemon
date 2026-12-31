from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable


class FedoraBackend:
    """Install CyberDaemon RPM packages on Fedora-family systems."""

    RELEASE_API = "https://api.github.com/repos/Talrunya/CyberDaemon/releases/tags/v0.1.0-beta.7"
    PACKAGE_NAME = "cyberdaemon-0.1.0~beta7-1.noarch.rpm"
    RELEASE_DOWNLOAD_PREFIX = "https://github.com/Talrunya/CyberDaemon/releases/download/"

    def __init__(self):
        self.project_dir = Path(__file__).resolve().parents[2]
        self.package_manager = shutil.which("dnf5") or shutil.which("dnf")
        self.log_callback: Callable[[str], None] | None = None
        self.progress_callback: Callable[[int], None] | None = None

    def log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)
        else:
            print(message, flush=True)

    def progress(self, value: int) -> None:
        if self.progress_callback:
            self.progress_callback(max(0, min(100, value)))

    def check(self) -> tuple[bool, str]:
        if os.geteuid() == 0:
            return False, "Installer nicht als root starten."
        if self.package_manager is None:
            return False, "Weder dnf5 noch dnf wurde gefunden."
        if not shutil.which("pkexec"):
            return False, "pkexec fehlt. Bitte PolicyKit installieren."
        if not shutil.which("rpm"):
            return False, "rpm fehlt."
        return True, "Fedora-Backend bereit ({}).".format(Path(self.package_manager).name)

    def installed_version(self) -> str | None:
        result = subprocess.run(
            ["rpm", "-q", "--qf", "%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}", "cyberdaemon"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            return None
        version = result.stdout.strip()
        return version or None

    def download_package(self) -> Path:
        self.log("Rufe GitHub-Beta-7-Release ab ...")
        request = urllib.request.Request(
            self.RELEASE_API,
            headers={
                "User-Agent": "CyberDaemon-Installer",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            release = json.loads(response.read().decode("utf-8"))

        asset = next(
            (item for item in release.get("assets", []) if item.get("name") == self.PACKAGE_NAME),
            None,
        )
        if asset is None:
            raise RuntimeError("Das Fedora-RPM fehlt im GitHub-Release: " + self.PACKAGE_NAME)

        expected = asset.get("digest", "")
        if not expected.startswith("sha256:"):
            raise RuntimeError("GitHub-Release enthält keine SHA-256-Prüfsumme für das RPM.")

        download_url = asset.get("browser_download_url", "")
        if not download_url.startswith(self.RELEASE_DOWNLOAD_PREFIX):
            raise RuntimeError("Unerwartete Download-Adresse im GitHub-Release.")

        self.log("Lade {} herunter ...".format(self.PACKAGE_NAME))
        self.progress(20)
        digest = hashlib.sha256()
        temporary = tempfile.NamedTemporaryFile(
            prefix="cyberdaemon-",
            suffix=".rpm",
            delete=False,
        )
        package = Path(temporary.name)
        try:
            request = urllib.request.Request(
                download_url,
                headers={"User-Agent": "CyberDaemon-Installer"},
            )
            with temporary:
                with urllib.request.urlopen(request, timeout=90) as response:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        temporary.write(chunk)
                        digest.update(chunk)

            if digest.hexdigest() != expected.removeprefix("sha256:"):
                raise RuntimeError("SHA-256-Prüfung des Fedora-RPM fehlgeschlagen.")
            if package.stat().st_size == 0:
                raise RuntimeError("GitHub hat eine leere RPM-Datei geliefert.")

            self.log("Download abgeschlossen. SHA-256-Prüfung erfolgreich.")
            self.progress(45)
            return package
        except Exception:
            package.unlink(missing_ok=True)
            raise

    def get_package(self) -> tuple[Path, bool]:
        """Always download and verify the pinned GitHub release package."""
        return self.download_package(), True

    def run_privileged(self, arguments: list[str]) -> None:
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            raise RuntimeError("pkexec wurde nicht gefunden.")

        command = [pkexec, *arguments]
        self.log("Starte Systemaktion: {}".format(" ".join(arguments)))
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise RuntimeError("pkexec konnte nicht gestartet werden: {}".format(exc)) from exc

        if process.stdout is not None:
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    self.log(line)
        return_code = process.wait()
        if return_code != 0:
            raise RuntimeError("Systemaktion fehlgeschlagen (Exit-Code {}).".format(return_code))

    def install(self) -> str:
        ready, reason = self.check()
        if not ready:
            raise RuntimeError(reason)
        package, temporary = self.get_package()
        try:
            self.progress(55)
            self.log("Installiere bzw. aktualisiere CyberDaemon mit {} ...".format(Path(self.package_manager).name))
            self.run_privileged([self.package_manager, "install", "-y", str(package)])
        finally:
            if temporary:
                package.unlink(missing_ok=True)

        self.progress(90)
        version = self.installed_version()
        if version is None:
            raise RuntimeError("Installation konnte nicht bestätigt werden.")
        self.log("Installierte Version: {}".format(version))
        self.progress(100)
        return version

    def repair(self) -> str:
        ready, reason = self.check()
        if not ready:
            raise RuntimeError(reason)
        package, temporary = self.get_package()
        try:
            self.progress(55)
            self.log("Repariere CyberDaemon durch erneute RPM-Installation ...")
            rpm = shutil.which("rpm")
            if rpm is None:
                raise RuntimeError("rpm wurde nicht gefunden.")
            self.run_privileged([rpm, "-Uvh", "--replacepkgs", str(package)])
        finally:
            if temporary:
                package.unlink(missing_ok=True)

        self.progress(90)
        version = self.installed_version()
        if version is None:
            raise RuntimeError("Reparatur konnte nicht bestätigt werden.")
        self.log("Installierte Version: {}".format(version))
        self.progress(100)
        return version

    def uninstall(self) -> None:
        ready, reason = self.check()
        if not ready:
            raise RuntimeError(reason)
        if self.installed_version() is None:
            raise RuntimeError("CyberDaemon ist nicht installiert.")

        self.progress(15)
        self.log("Entferne CyberDaemon mit {} ...".format(Path(self.package_manager).name))
        self.run_privileged([self.package_manager, "remove", "-y", "cyberdaemon"])
        if self.installed_version() is not None:
            raise RuntimeError("Deinstallation konnte nicht bestätigt werden.")
        self.progress(100)
        self.log("Benutzerprofile und eigene Sounds bleiben erhalten.")
