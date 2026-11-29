import tkinter as tk
import unittest
from unittest.mock import Mock

from device_settings import DeviceSettings
from settings_window import SettingsWindow


class AxesTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tcl()
        self.window = SettingsWindow.__new__(SettingsWindow)
        self.window.tk, self.window.win = tk, self.root
        self.window.separate_axes = tk.BooleanVar(master=self.root, value=False)
        self.window.draw_stages = Mock()

    def test_default_links_both_axes_on_edit(self):
        x, y = self.window.stage_variables(1200, 1200)
        self.assertFalse(self.window.separate_axes.get())
        x.set("1230")
        self.assertEqual((x.get(), y.get()), ("1230", "1230"))

    def test_entry_keystroke_inside_tcl_proc_links_both_axes(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = SettingsWindow.__new__(SettingsWindow)
        window.tk, window.win = tk, root
        window.separate_axes = tk.BooleanVar(master=root, value=False)
        x, y = window.stage_variables(800, 800)
        entry = tk.Entry(root, textvariable=x)
        entry.selection_range(0, "end")
        root.tk.call("tk::EntryInsert", str(entry), "1")
        root.tk.call("tk::EntryInsert", str(entry), "3")
        root.tk.call("tk::EntryInsert", str(entry), "0")
        root.tk.call("tk::EntryInsert", str(entry), "0")
        self.assertEqual((x.get(), y.get()), ("1300", "1300"))
        window.current = DeviceSettings("24AE:14A2", "雷柏 VT3S Air Max", "mouse", 500, [(800, 800)], 0)
        window.rate = tk.StringVar(master=root, value="500 Hz")
        window.stage = tk.IntVar(master=root, value=0)
        window.stage_vars = [(x, y)]
        self.assertEqual(window.values()["dpi_stages"], [(1300, 1300)])

    def test_render_enables_separate_axes_when_device_has_asymmetric_stage(self):
        self.window.close_popup = Mock()
        self.window.draw = Mock()
        self.window.body = Mock()
        asymmetric = DeviceSettings("24AE:14A2", "雷柏 VT3S Air Max", "mouse", 500, [(1300, 800)], 0)
        self.window.current = asymmetric
        self.window.render(asymmetric)
        self.assertTrue(self.window.separate_axes.get())
        self.assertEqual(self.window.values()["dpi_stages"], [(1300, 800)])
        self.window.separate_axes.set(False)
        self.window.toggle_axes()
        self.assertEqual(self.window.values()["dpi_stages"], [(1300, 1300)])

    def test_separate_axes_are_independent_and_link_switch_synchronizes(self):
        x, y = self.window.stage_variables(1200, 1200)
        self.window.stage_vars = [(x, y)]
        self.window.separate_axes.set(True)
        x.set("1230")
        y.set("1240")
        self.assertEqual((x.get(), y.get()), ("1230", "1240"))
        self.window.separate_axes.set(False)
        self.window.toggle_axes()
        self.assertEqual((x.get(), y.get()), ("1230", "1230"))
        self.window.draw_stages.assert_called_once()

    def test_existing_asymmetric_stage_is_preserved_until_edited(self):
        x, y = self.window.stage_variables(1230, 1240)
        self.assertEqual((x.get(), y.get()), ("1230", "1240"))
        x.set("1250")
        self.assertEqual((x.get(), y.get()), ("1250", "1250"))


if __name__ == "__main__":
    unittest.main()
