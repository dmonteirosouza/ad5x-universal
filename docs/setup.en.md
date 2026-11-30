# Set up AD5X Universal

[Português](configuracao.md)

## Add your printers

Brasa printers with discovery enabled appear automatically on the local network. To add a printer manually, open `printers.json` as plain text and keep the quotes and commas from the example. Enter the name and IP address shown on its screen.

- **Stock Flashforge firmware.** Enter `flashforge` in the `firmware` field, then enter your serial number and LAN access code.
- **Brasa OS or Kiln OS.** Enter `moonraker` in the `firmware` field. The example for this printer has only a name, type, and address.

Keep `printers.json` on your computer because it may contain LAN access codes.

## Set up the profile

Do this once for the profile you want to use with the plugin.

1. Duplicate the stock **Flashforge AD5X 0.4 nozzle** profile in OrcaSlicer.
2. Open the duplicate profile's settings and choose **AD5X Universal** as the printer agent.
3. In **Machine G-code**, paste the lines below into the matching fields.

| Field | Paste this |
| --- | --- |
| Machine start | `AD5X_START BED=[bed_temperature_initial_layer_single] EXTRUDER=[nozzle_temperature_initial_layer] TOOL=[initial_tool]` |
| Machine end | `AD5X_END` |
| Filament change | `T[next_extruder]` |
| Pause | `AD5X_PAUSE` |

Save the profile and slice the plate again. The plugin translates these commands as it sends the job. Files containing these lines must go through the plugin before printing.

Send one plate at a time to stock Flashforge firmware. The plugin keeps the
sliced 3MF package, including its thumbnail and print information. For
Brasa OS, it sends the selected plate's G-code.

If OrcaSlicer asks for permission, check that the request refers to your printer addresses or the OrcaSlicer temporary models folder.

## When two colors share a slot

Orca's selector assigns each project filament to a slot. The plugin stops
the upload when two filaments are assigned to the same slot. A spool change
needs an explicit pause.

When the first color ends before the second starts, use the same filament
in the slicer for both parts. Slice, then add a pause in the preview at the
layer where the second color begins. Select the spool's slot once when you
send the job. Check that the pause comes before the second-colored part.
The physical spool change on Brasa OS is still being tested.
