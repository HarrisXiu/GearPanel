# GearPanel

[简体中文](README.md) · [Download](https://github.com/HarrisXiu/GearPanel/releases/latest) · [Changelog](CHANGELOG.md)

GearPanel is a portable Windows tool for monitoring keyboard and mouse batteries and adjusting supported devices. It communicates directly over HID and runs offline without vendor software.

Download the Windows x64 ZIP, extract it to a writable folder and open `GearPanel.exe`. Windows 10 and 11 are supported. The ZIP includes device and plugin templates. A standalone EXE is also available. You can find the SHA256 checksums on the release page.

Click **English** in the top bar to switch from Chinese, or **中文** to switch back. The panel, settings window, polling test and tray update immediately. The app remembers your language in `config.json`. Command-line help and text output follow that setting.

## What you can do

- Check battery level, charging status and time since charging last ended in the panel, tray or terminal. The charge clock starts when GearPanel observes the change from charging to unplugged.
- Read the active DPI and configured polling rate on supported mice. Select **Test rate** on a mouse card to measure the movement reports Windows receives. The test shows live, peak and average rates and can be paused or reset.
- Open **Settings** on a supported device card to change its configuration. GearPanel saves a backup before writing, reads back the result and attempts to restore the original settings if a write fails.
- Change Windows pointer speed from the main panel. This setting applies to all mice.

| Device | Settings |
| --- | --- |
| ATK F1 V2 Ultimate | 1–8 DPI stages, active stage, separate X/Y DPI and polling rate |
| Rapoo VT3S Air Max | 1–7 DPI stages, active stage, separate X/Y DPI and polling rate |
| VGN Y2 Master | 1–8 DPI stages, active stage, separate X/Y DPI and polling rate for the active onboard profile |
| Logitech PRO X 2 (LIGHTSPEED) | Five fixed onboard DPI stages, active stage, separate X/Y DPI and wireless polling rate |
| Cherry MX 8.3 TKL Wireless | Wired and 2.4 GHz polling rates, lighting effect, brightness, speed and color |
| VGN Wired Magnetic Keyboards | Wired polling rate, sleep timer, lighting switch, effect, brightness, speed, direction and color |

**CHERRY MX 8.3 TKL Wireless** (`046A:01DB`): Earlier versions of GearPanel swapped 125 and 1000 Hz, and 250 and 500 Hz, when reading or writing both wired and 2.4 GHz settings. Updating leaves the keyboard’s stored settings unchanged. If you used an earlier version to set the polling rate, select **Reload** and check both modes. Apply changes only if needed. The panel shows the configured rate for each mode.

Logitech PRO X 2 settings require On-Board Memory Mode and a LIGHTSPEED receiver (`046D:C54D`). If the mouse is in host mode, enable On-Board Memory Mode in G HUB, then select **Reload** in GearPanel. Hardware testing confirmed an active DPI stage of 1200 × 1250 and a wireless polling rate of 500 Hz, followed by restoring the original profile. Other compatible Logitech HID++ mice can show their active DPI and polling rate on their device cards.

ATK F1 V2 Ultimate, Rapoo VT3S Air Max and VGN Y2 Master were tested over 2.4 GHz. VGN Flash Extreme (`1CA6:0103`) was tested over USB. Wired configuration for Rapoo VT3S Air Max, VGN Y2 Master and the other listed VGN magnetic keyboards (`1CA6:0104`, `1CA6:0105`, `391D:2002`) awaits hardware testing. See the [compatibility details](README.md#已支持的设备) and [validation results](VALIDATION.md).

## Command line

| Command | Action |
| --- | --- |
| `GearPanel.exe --tray` | Run in the notification area |
| `GearPanel.exe --once [--json]` | Read devices once |
| `GearPanel.exe --list` | List HID interfaces and report IDs |
| `GearPanel.exe --sniff VID:PID --seconds 30` | Listen for device input reports |
| `GearPanel.exe --autostart on\|off\|status` | Manage startup at login |
| `GearPanel.exe --quit` | Stop the tray process |

The JSON field names and raw driver data are independent of the display language. User preferences, charge history and device-setting backups are stored beside the executable.

To upgrade, close the panel and exit the tray, then replace `GearPanel.exe` in your existing folder. Keep your settings, charge history, device backups and plugins in place. If you are upgrading from BatteryMonitor, re-enable **Start at login** in GearPanel to update the shortcut.

## Run or build from source

Run `python main.py` with Python 3.10 or later on Windows. The app uses the standard library, including Tkinter and ctypes. Install PyInstaller for packaging and run `python build.py` to create `release/GearPanel.exe`.

Add devices with `devices.json` or a Python plugin. See the [plugin guide](plugins/README.md).

[MIT License](LICENSE)
