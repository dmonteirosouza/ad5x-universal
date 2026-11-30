# AD5X Universal

[Leia em português](README.md)

A connection plugin for **official OrcaSlicer**. Slice with one Flashforge Adventurer 5X profile, pick a named printer from the send dialog, then map filaments to that printer's four IFS slots.

The plugin works with stock Flashforge firmware and with Brasa OS or Kiln OS installations that expose Moonraker and the IFS on the local network. Version 0.1.1 was validated with OrcaSlicer 2.5.3 on macOS.

## Install

1. Enable printer agents in OrcaSlicer and locate its application data folder. On macOS, it is `~/Library/Application Support/OrcaSlicer`.
2. Close OrcaSlicer and place [ad5x_universal.py](ad5x_universal.py) in `orca_plugins/ad5x_universal/` inside that folder.
3. Copy [printers.example.json](printers.example.json) to `printers.json` beside the script. Enter the name and IPv4 address for each printer. For `flashforge`, also enter the serial number and LAN access code. For `moonraker`, the plugin uses local HTTP access.
4. Open OrcaSlicer and verify that **AD5X Universal** is enabled in the plugin list. Allow network access to the configured printers. To send plates, allow read access to the temporary models folder identified by OrcaSlicer.

Keep `printers.json` on your computer because it may contain LAN access codes.

## OrcaSlicer profile

Duplicate the stock **Flashforge AD5X 0.4 nozzle** profile, select **AD5X Universal** as the printer agent, and set the following fields in the machine G-code.

| Field | Value |
| --- | --- |
| Start | `AD5X_START BED=[bed_temperature_initial_layer_single] EXTRUDER=[nozzle_temperature_initial_layer] TOOL=[initial_tool]` |
| End | `AD5X_END` |
| Filament change | `T[next_extruder]` |

Slice the project again. Open **Print plate**, choose the printer, check slots A1–A4, and set bed leveling as needed. During upload, the agent translates the markers for the selected firmware. Files with these markers must go through this plugin before use on a printer.

OrcaSlicer controls the layout of the send dialog. For camera, motion, heater controls, and manual printer operations, use the printer touchscreen or Fluidd.

## Development

Run the conversion and protocol tests with Python 3.12 or later.

```sh
python3 -m unittest -v test_agent
```

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [OrcaSlicer printer agent API](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [GPL-3.0 license](LICENSE)
