import sys
import unittest

from launcher import window


class WindowIconTest(unittest.TestCase):
    def test_icon_file_exists(self):
        self.assertTrue(window.WINDOW_ICON.is_file(), window.WINDOW_ICON)

    def test_windows_uses_ico(self):
        # pywebview winforms создаёт System.Drawing.Icon, который не умеет PNG.
        if sys.platform == "win32":
            self.assertEqual(window.WINDOW_ICON.suffix.lower(), ".ico")
        else:
            self.assertEqual(window.WINDOW_ICON.suffix.lower(), ".png")


if __name__ == "__main__":
    unittest.main()
