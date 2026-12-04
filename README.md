# RemoteEquip

A gear viewer for multiboxing Final Fantasy XI with [Windower 4](https://www.windower.net/), by Psyn.

One window shows a card for every character you have logged in:

- Equipped gear, with item icons
- Job and sub job
- SP1 and SP2 ability timers
- Inventory count and gil
- Click a gear slot to see what that character can wear from their inventory and wardrobes, then click an item to equip it

## Download

Everything needed is in this repo. Click **Code → Download ZIP** and unzip it. You need:

- `addon/RemoteEquip/`: the Windower addon
- `RemoteEquip.exe`: the viewer app (no Python needed)

The same files are also on the [Releases page](../../releases/latest) as `RemoteEquip.zip`.

The rest (`RemoteEquip.py`, `RemoteEquip.spec`, `app_icon.ico`) is source code, only needed to build the exe yourself.

## Install

1. Copy the `addon/RemoteEquip` folder into `Windower/addons/`.
2. On each character, run `//lua load RemoteEquip`.
3. Run `RemoteEquip.exe` from anywhere. The first time, it asks for your Windower folder so it can find the item icons. Windows may warn that the app is unrecognised: click **More info → Run anyway**.

Icons are pulled from your game files automatically as gear is seen, and saved in `addons/RemoteEquip/icons/`.

The addon and viewer talk over local UDP ports 19890 and 19891, so both must run on the same PC.

## Build the exe yourself

Needs Python 3 with Pillow and PyInstaller:

```
pip install pillow pyinstaller
pyinstaller RemoteEquip.spec
```

The exe is written to `dist/`.

Nothing else is required: the addon only uses libraries that ship with Windower (`packets`, `resources`, `socket`, `luau`).

## Credits

`icon_extractor.lua` is by Rubenator (from EquipViewer), under its original BSD license.
