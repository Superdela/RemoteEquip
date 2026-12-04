# RemoteEquip

A gear viewer for multiboxing Final Fantasy XI with [Windower 4](https://www.windower.net/), by Psyn.

One window shows a card for every character you have logged in:

- Equipped gear, with item icons
- Job and sub job
- SP1 and SP2 ability timers
- Inventory count and gil
- Click a gear slot to see what that character can wear from their inventory and wardrobes, then click an item to equip it

## Download

Get `RemoteEquip.zip` from the [Releases page](../../releases/latest). It contains:

- `RemoteEquip/`: the Windower addon
- `RemoteEquip.exe`: the viewer app

## Install

1. Copy the `RemoteEquip` folder into `Windower/addons/`.
2. On each character, run `//lua load RemoteEquip`.
3. Run `RemoteEquip.exe`. The first time, it asks for your Windower folder so it can find the item icons.

Icons are pulled from your game files automatically as gear is seen, and saved in `addons/RemoteEquip/icons/`.

The addon and viewer talk over local UDP ports 19890 and 19891, so both must run on the same PC.

## Build the exe yourself

Needs Python 3 with Pillow and PyInstaller:

```
pip install pillow pyinstaller
pyinstaller RemoteEquip.spec
```

The exe is written to `dist/`.

## Credits

`icon_extractor.lua` is by Rubenator (from EquipViewer), under its original BSD license.
