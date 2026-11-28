import signal
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from omni.ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()

    # Clean GPU release even on Ctrl+C / app.quit()
    app.aboutToQuit.connect(win.server.stop)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    t = QTimer()
    t.start(300)
    t.timeout.connect(lambda: None)  # lets Python process signals

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
