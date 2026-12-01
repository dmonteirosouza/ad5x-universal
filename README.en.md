# AD5X Universal

[Português](README.md)

Choose which **Flashforge Adventurer 5X** will print in OrcaSlicer, then pick the slots holding your filaments. Use one profile for printers running stock Flashforge firmware or Brasa OS.

## Install on a Mac

1. [Download the plugin ZIP](https://github.com/dmonteirosouza/ad5x-universal/archive/refs/heads/main.zip) and open it.
2. Close OrcaSlicer. In Finder, choose **Go → Go to Folder** and enter `~/Library/Application Support/OrcaSlicer/orca_plugins`. If the folder does not exist, create `orca_plugins` inside the OrcaSlicer folder.
3. Inside `orca_plugins`, create a folder named `ad5x_universal`. Copy `ad5x_universal.py` and `brasa.html` into it.
4. For stock firmware or manual setup, also copy `printers.example.json`, rename it to `printers.json`, and enter your printer details. [See what to enter](docs/setup.en.md#add-your-printers)
5. Open OrcaSlicer, enable **Use printer agents instead of print hosts** in Preferences, and check that **AD5X Universal** is enabled in the plugins list. [Set up your profile once](docs/setup.en.md#set-up-the-profile)

## View printers and send a print

The **Brasa** tab lists printers by name and shows temperatures, progress, and all four IFS slots. For printers running Brasa OS, it also shows elapsed time, layer and part fan speed when available. With discovery enabled, a printer on the same local network appears by name in the tab and print dialog. **Open Fluidd** opens the full web dashboard.

The first time you enable the plugin, OrcaSlicer may ask for network access for discovery and for the printer address.

With the Universal profile selected, slice the plate and choose **Print plate**. Pick the printer by name, check slots A1 through A4, then send the job.

The plugin was tested on **OrcaSlicer 2.5.3 for macOS**. Use the printer touchscreen or Fluidd for camera, motion, and manual printer controls.

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [OrcaSlicer printer agent API](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [GPL-3.0 license](LICENSE)
