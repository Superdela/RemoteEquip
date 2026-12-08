# RemoteEquip

A gear viewer for multiboxing Final Fantasy XI with [Windower 4](https://www.windower.net/), by Psyn.

One window shows a card for every character you have logged in:

- Equipped gear, with item icons
- Job and sub job
- SP1 and SP2 ability timers
- Inventory count and gil
- Hover a gear slot to see its item card, like the in-game item window, with augments
- Click a gear slot to see what that character can wear from their inventory and wardrobes, then click an item to equip it
- Right-click a gear slot to unequip it, copy its name (or its GearSwap line with augments), or lock/unlock it in GearSwap (`gs disable` / `gs enable`). Locked slots are greyed out with a padlock.
- Right-click a character's name to copy their whole outfit as a GearSwap set
- Drag a card by its name to change the order (remembered)
- Characters that log out drop off after a few seconds

## Download

Everything needed is in this repo. Click **Code → Download ZIP** and unzip it. You need:

- `addon/RemoteEquip/`: the Windower addon
- `RemoteEquip.exe`: the viewer app (no Python needed)

The same files are also on the [Releases page](../../releases/latest) as `RemoteEquip.zip`.

The rest (`RemoteEquip.py`, `remoteequip_server.py`, `remoteequip.html`, `RemoteEquip.spec`, icons and fonts) is source code, only needed to build the exe yourself.

## Install

1. Copy the `addon/RemoteEquip` folder into `Windower/addons/`.
2. On each character, run `//lua load RemoteEquip`.
3. Run `RemoteEquip.exe` from anywhere. The first time, it asks for your Windower folder so it can find item icons and item data. Windows may warn that the app is unrecognised: click **More info → Run anyway**.

The viewer opens in its own window using Microsoft Edge, which comes with Windows. Without Edge it opens in your default browser.

Icons are pulled from your game files automatically as gear is seen, and saved in `addons/RemoteEquip/icons/`.

The addon and viewer talk over local UDP ports 19890 and 19891, and the viewer page uses port 8640, so everything must run on the same PC.

## Build the exe yourself

Needs Python 3 with PyInstaller:

```
pip install pyinstaller
pyinstaller RemoteEquip.spec
```

The exe is written to `dist/`. You can also run `python RemoteEquip.py` directly.

Nothing else is required: the addon only uses libraries that ship with Windower (`packets`, `resources`, `extdata`, `socket`, `luau`).

## Credits

`icon_extractor.lua` is by Rubenator (from EquipViewer), under its original BSD license.

The Cinzel font is by The Cinzel Project Authors, under the SIL Open Font License (`fonts/OFL.txt`).
