import logging
import os
import sys

from PySide6.QtCore import Qt, QLockFile
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen

from motionprint import config
from motionprint.context import AppContext


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="motionprint", add_help=True)
    ap.add_argument("--version", action="store_true", help="print the version and exit")
    ap.add_argument("--selftest", action="store_true", help="check this installation (imposition, database, PDF, printing backend) and exit")
    ap.add_argument("--print-test", metavar="PRINTER", help="with --selftest: also send a real 2-page job to PRINTER")
    ap.add_argument("--json", action="store_true", help="machine-readable --selftest output")
    ap.add_argument("--portable", action="store_true", help="keep all data next to the program (./data)")
    args, rest = ap.parse_known_args()
    if args.version:
        print(f"Motion Print {config.APP_VERSION}")
        return 0
    if args.portable:
        os.environ["MOTIONPRINT_PORTABLE"] = "1"
    if args.selftest:
        from motionprint.selftest import run
        return run(args.print_test, args.json)
    app = QApplication([sys.argv[0]] + rest)
    app.setApplicationName(config.APP_NAME)
    app.setWindowIcon(QIcon(str(config.resource_path("assets/icon.ico"))))
    data = config.data_dir()
    logging.basicConfig(filename=str(data / "logs" / "motionprint.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    lock = QLockFile(str(data / "motionprint.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.warning(None, config.APP_NAME, "Motion Print is already running.\nTwo copies could print the same pages twice.")
        return 1
    pm = QPixmap(str(config.resource_path("assets/logo_small.png")))
    splash = QSplashScreen(pm, Qt.WindowType.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()
    ctx = AppContext(data)
    ctx.init_qt()
    report = ctx.recovery.start_session()
    from motionprint.ui.main_window import MainWindow
    win = MainWindow(ctx, report)
    win.show()
    splash.finish(win)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
