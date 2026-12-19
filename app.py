
import sys

from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)

    # Keep CyberDaemon alive while the editor is hidden in the tray.
    app.setQuitOnLastWindowClosed(False)

    window = MainWindow()

    # Optional tray-only start.
    if "--tray" in sys.argv:
        window.hide()
    else:
        window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
