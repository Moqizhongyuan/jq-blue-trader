import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trader import emulator
from trader.domain import Stop
from trader.journal import exclusive


class DesktopTests(unittest.TestCase):
    def test_device_lock_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with exclusive(directory):
                child = subprocess.run([sys.executable, "-B", "-c", """
import sys
from pathlib import Path
from trader.journal import exclusive
from trader.domain import Stop
try:
    with exclusive(Path(sys.argv[1])):
        sys.exit(1)
except Stop:
    sys.exit(0)
""", tmp], cwd=Path(__file__).resolve().parents[1], check=False)
                self.assertEqual(child.returncode, 0)
            with exclusive(directory):
                self.assertTrue((directory / "device.lock").exists())

    def test_windows_reconnect_checks_device(self):
        with patch.object(emulator, "WINDOWS", True), patch.object(emulator, "PID") as pid, \
                patch.object(emulator, "run") as run, patch.object(emulator, "check_device") as check:
            pid.exists.return_value = True
            self.assertTrue(emulator.running())
            run.assert_called_once_with("connect", "127.0.0.1:5573")
            check.side_effect = Stop("设备名不匹配")
            self.assertFalse(emulator.running())

    def test_windows_sdk_layout(self):
        subprocess.run([sys.executable, "-B", "-c", """
import platform
from unittest.mock import patch
import subprocess
import pathlib
import socket
import sqlite3
with patch("sys.platform", "win32"), patch.object(platform, "machine", return_value="AMD64"):
    from trader import emulator, device
    assert emulator.EMU.name == "emulator.exe"
    assert device.ADB[0].endswith("adb.exe")
    assert device.EMBEDDED and emulator.IMAGE.endswith("/x86_64/")
"""], cwd=Path(__file__).resolve().parents[1], check=True)
