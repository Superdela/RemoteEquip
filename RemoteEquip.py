"""
RemoteEquip viewer: one window with a card for every character running the RemoteEquip addon.

Starts remoteequip_server (UDP 19890 for the addon, web page on http://localhost:8640) and opens the
page in its own app window (Microsoft Edge app mode; falls back to the default browser).
Closing the window stops the viewer.

The Windower folder is saved in config.txt next to this exe (asked for the first time).
"""
import os
import socket
import subprocess
import sys
import time

import remoteequip_server as server

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__))
CONFIG_FILE = os.path.join(BASE, 'config.txt')
PROFILE_DIR = os.path.join(os.environ.get('LOCALAPPDATA', BASE), 'RemoteEquipApp')
EDGE_PATHS = [
    os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'), r'Microsoft\Edge\Application\msedge.exe'),
    os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), r'Microsoft\Edge\Application\msedge.exe'),
    os.path.join(os.environ.get('LOCALAPPDATA', ''), r'Microsoft\Edge\Application\msedge.exe'),
]


def message(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, 'RemoteEquip', 0x40)
    except Exception:
        print(text)


def is_windower(path):
    return bool(path) and os.path.isdir(os.path.join(path, 'addons')) and os.path.isdir(os.path.join(path, 'res'))


def windower_from(path):
    """The Windower folder at or above path (older versions saved the icons folder instead)."""
    path = os.path.abspath(path)
    for _ in range(6):
        if is_windower(path):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return None


def find_windower():
    try:
        with open(CONFIG_FILE, encoding='utf-8') as f:
            found = windower_from(f.read().strip())
        if found:
            return found
    except OSError:
        pass
    for guess in (r'C:\Program Files (x86)\Windower4', r'C:\Program Files\Windower4', r'C:\Windower4', r'C:\Windower'):
        if is_windower(guess):
            return guess
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        root.iconbitmap(default=os.path.join(server.HERE, 'app_icon.ico'))
    except Exception:
        pass
    while True:
        message('Please pick your Windower folder\n(the one with "addons" and "res" in it).')
        picked = filedialog.askdirectory(title='Select your Windower folder')
        if not picked:
            root.destroy()
            return None
        found = windower_from(picked)
        if found:
            root.destroy()
            return found


def port_in_use(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        return s.connect_ex(('127.0.0.1', port)) == 0
    finally:
        s.close()


def main():
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Psyn.RemoteEquip')
    except Exception:
        pass

    windower = find_windower()
    if not windower:
        message('No Windower folder picked, so RemoteEquip will close.')
        return
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            f.write(windower)
    except OSError:
        pass
    server.set_windower(windower)

    if port_in_use(server.PORT):
        message('RemoteEquip (or Gambit, which includes it) is already open.\nClose it first, then start this again.')
        return
    srv = server.start(server.PORT)

    url = 'http://localhost:%d/' % server.PORT
    edge = next((p for p in EDGE_PATHS if os.path.exists(p)), None)
    if not edge:
        import webbrowser
        webbrowser.open(url)
        message('Microsoft Edge was not found, so RemoteEquip opened in your browser.\n'
                'Keep this message open while you use it; closing it stops RemoteEquip.')
    else:
        os.makedirs(PROFILE_DIR, exist_ok=True)
        proc = subprocess.Popen([edge, '--app=' + url, '--user-data-dir=' + PROFILE_DIR,
                                 '--window-size=760,600', '--no-first-run', '--no-default-browser-check',
                                 '--disable-features=Translate'])
        proc.wait()
        # Edge may hand the window to a child process: wait while the profile is in use
        lock = os.path.join(PROFILE_DIR, 'lockfile')
        while os.path.exists(lock):
            try:
                os.remove(lock)
                break
            except OSError:
                time.sleep(1)
    srv.shutdown()


if __name__ == '__main__':
    main()
