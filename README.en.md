# AD5X Universal

[Português](README.md)

Choose which **Flashforge Adventurer 5X** will print in OrcaSlicer, then pick the slots holding your filaments. Use one profile for printers running stock Flashforge firmware or Brasa OS.

## Install on Windows, macOS, or Linux

Use official OrcaSlicer **2.5.5 or later**. Pick the installer for your processor on Windows, the universal DMG on macOS, or the AppImage or Flatpak on Linux. [OrcaSlicer 2.5.5 downloads](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5)

1. Download **`ad5x_universal.py`** from the release assets. The same package includes the Brasa tab and works with the installer on all three platforms. [AD5X Universal releases](https://github.com/dmonteirosouza/ad5x-universal/releases/latest)
2. In OrcaSlicer, open **File → Plugins**, click the arrow beside the install button, and choose **Install local plugin**. Select the downloaded `.py` file and enable the plugin. Orca installs the plugin dependencies. [OrcaSlicer local plugin guide](https://github.com/OrcaSlicer/OrcaSlicer/wiki/plugins_local)
3. In **Preferences → Developer → Experimental Features**, turn on **Use printer agents instead of print hosts**. [Set up your AD5X profile](docs/setup.en.md#set-up-the-profile)
4. Open the **Brasa** tab with your printer on the same local network. Use manual setup for stock Flashforge firmware or when discovery is disabled. [Add your printers](docs/setup.en.md#add-your-printers)

Installation and activation of version 0.2.6 were verified in OrcaSlicer 2.5.5 on macOS. Sending a print from Windows and Linux still needs hardware validation.

## Update in OrcaSlicer

In the **Brasa** tab, open **AD5X Universal updates** and click **Check for updates**. After the first check, the tab checks again when opened in a new Orca session.

1. When a new version is available, click **Download package** and copy the path shown.
2. Go to **File → Plugins → Install local plugin**, select `ad5x_universal.py`, and confirm the replacement when Orca asks. On a Mac, use **⌘⇧G** in the file picker to paste the path.
3. Enable the new version. Orca may ask for the plugin's permissions again.

For a manual folder installation, the Brasa tab will guide you to remove the old entry before installing the package. Printer settings and history are stored outside the folder Orca replaces.

## View printers and send a print

The **Brasa** tab lists printers by name and brings together temperatures, progress, and all four IFS slots. For printers running Brasa OS, it also shows the layer, part fan, and print times when available. To watch a printer with a configured camera, select it and turn on **Live** in the **Chamber camera** card. With discovery enabled, a printer on the same local network appears by name in the tab and print dialog.

![Brasa tab in OrcaSlicer showing print progress, stages, and filament slots](docs/images/brasa-orca-en.png)

*Screenshot with example data.*

Open **Overview** to follow print stages alongside the camera and IFS. Use **Timelapses** to pick recordings by thumbnail and play, download, or remove MP4 videos on the selected printer.

The first time you enable the plugin, OrcaSlicer may ask for network access for discovery and for the printer address.

With the Universal profile selected, slice the plate and choose **Print plate**. Pick the printer by name, check slots A1 through A4, then send the job.

To record, turn on **Timelapse** in the print dialog. On Brasa OS, layer recording uses the printer camera and purge box when the `brasa-timelapse` plugin is enabled. Turn the option off to send a Brasa print with recording disabled.

Use the Brasa OS touchscreen to move axes or adjust the printer manually.

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [OrcaSlicer printer agent API](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [GPL-3.0 license](LICENSE)
