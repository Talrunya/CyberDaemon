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


class ArchBackend:
    RELEASE_API = "https://api.github.com/repos/Talrunya/CyberDaemon/releases/tags/v0.1.0-beta.5"

    def __init__(self):
        self.project_dir = Path(__file__).resolve().parents[2]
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
        if not shutil.which("pacman"):
            return False, "pacman fehlt."
        if not shutil.which("pkexec"):
            return False, "pkexec fehlt."
        return True, "Arch-Backend bereit."

    def installed_version(self) -> str | None:
        result = subprocess.run(
            ["pacman", "-Q", "cyberdaemon"],
            capture_output=True, text=True, check=False
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def local_package(self) -> Path | None:
        packages = list(self.project_dir.glob("cyberdaemon-*.pkg.tar.zst"))
        packages = [path for path in packages if path.is_file()]
        return max(packages, key=lambda path: path.stat().st_mtime) if packages else None

    def download_package(self) -> Path:
        self.log("Rufe GitHub-Release ab ...")
        request = urllib.request.Request(
            self.RELEASE_API, headers={"User-Agent": "CyberDaemon-Installer"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            release = json.loads(response.read().decode("utf-8"))

        asset = next(
            (item for item in release.get("assets", []) if item.get("name", "").endswith(".pkg.tar.zst")),
            None
        )
        if asset is None:
            raise RuntimeError("Im GitHub-Release ist noch kein Arch-Paket angehängt.")

        expected = asset.get("digest", "")
        if not expected.startswith("sha256:"):
            raise RuntimeError("SHA-256-Prüfsumme im Release fehlt.")

        self.log("Lade {} herunter ...".format(asset["name"]))
        self.progress(20)
        digest = hashlib.sha256()
        temporary = tempfile.NamedTemporaryFile(
            prefix="cyberdaemon-", suffix=".pkg.tar.zst", delete=False
        )
        package = Path(temporary.name)
        try:
            with temporary:
                request = urllib.request.Request(
                    asset["browser_download_url"],
                    headers={"User-Agent": "CyberDaemon-Installer"}
                )
                with urllib.request.urlopen(request, timeout=60) as response:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        temporary.write(chunk)
                        digest.update(chunk)
            if digest.hexdigest() != expected.removeprefix("sha256:"):
                raise RuntimeError("SHA-256-Prüfung fehlgeschlagen.")
        except Exception:
            package.unlink(missing_ok=True)
            raise

        self.log("Download und SHA-256-Prüfung erfolgreich.")
        self.progress(40)
        return package

    def get_package(self) -> tuple[Path, bool]:
        package = self.local_package()
        if package is not None:
            self.log("Verwende lokales Paket: {}".format(package.name))
            return package, False
        return self.download_package(), True

    def run_privileged(self, arguments: list[str]) -> None:
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            raise RuntimeError("pkexec wurde nicht gefunden.")

        command = [pkexec, *arguments]
        self.log("Starte Systemaktion: {}".format(" ".join(arguments)))
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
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

        self.progress(5)
        self.log("Prüfe Installationspaket ...")
        package, temporary = self.get_package()
        try:
            self.progress(45)
            self.log("Installiere CyberDaemon mit pacman ...")
            self.run_privileged([
                shutil.which("pacman"), "-U", "--noconfirm", str(package)
            ])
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

    def uninstall(self) -> None:
        ready, reason = self.check()
        if not ready:
            raise RuntimeError(reason)
        if self.installed_version() is None:
            raise RuntimeError("CyberDaemon ist nicht installiert.")

        self.progress(15)
        self.log("Entferne CyberDaemon mit pacman ...")
        self.run_privileged([
            shutil.which("pacman"), "-R", "--noconfirm", "cyberdaemon"
        ])
        self.progress(100)
        self.log("Benutzerprofile und eigene Sounds bleiben erhalten.")
