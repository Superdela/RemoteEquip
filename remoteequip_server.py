"""
RemoteEquip viewer server: talks to the addon over UDP and serves the viewer page.
(Same page and server as the RemoteEquip tab in Gambit; this copy runs on its own.)

    addon -> us   UDP 19890   name|id:count,...(16)|sp1,sp2|count,max|job|gil|augments|locked   and   #LIST|name|idx|rows
    us -> addon   REFRESH (port 19891 + every window we heard from), LIST <idx>, EQUIP <idx> <bag> <index>, LOCK/UNLOCK <idx>

Web: http://localhost:8640  (/api/state, /api/list, /api/equip, /api/lock, /api/refresh, /api/item, /icon/<id>.png)
Only one program can listen on 19890: close Gambit (or another RemoteEquip) first.

The Windower folder is set by RemoteEquip.py (from config.txt) through set_windower().
"""
import json
import os
import re
import socket
import struct
import sys
import threading
import time
import urllib.parse
import zlib
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# Page, icon and font: bundled inside the exe (PyInstaller unpacks them to _MEIPASS), else next to this file
HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
WINDOWER = ''                       # Windower folder; set_windower() fills the paths below
ADDONS = ''
ICON_DIRS = []
PAGE = os.path.join(HERE, 'remoteequip.html')


def set_windower(path):
    """Point the icon and item-data lookups at a Windower folder."""
    global WINDOWER, ADDONS, ICON_DIRS
    WINDOWER = path
    ADDONS = os.path.join(path, 'addons')
    ICON_DIRS = [os.path.join(ADDONS, 'RemoteEquip', 'icons'),
                 os.path.join(ADDONS, 'Gambit', 'RemoteEquip', 'icons'),
                 os.path.join(ADDONS, 'equipviewer', 'icons'), os.path.join(ADDONS, 'EquipViewer', 'icons')]
PORT = 8640
UDP_PORT = 19890
LUA_PORT = 19891
STALE = 16
SLOTS = ["Main", "Sub", "Range", "Ammo", "Head", "Neck", "L.Ear", "R.Ear",
         "Body", "Hands", "L.Ring", "R.Ring", "Back", "Waist", "Legs", "Feet"]


class Link:
    def __init__(self):
        self.lock = threading.Lock()
        self.cards = {}            # name -> {gear, sp_end, inv, job, gil, seen}
        self.order = []
        self.addrs = {}
        self.lists = {}            # (name, idx) -> (time, rows)
        self.error = ''
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if hasattr(socket, 'SIO_UDP_CONNRESET'):
            self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            self.sock.bind(('0.0.0.0', UDP_PORT))
            threading.Thread(target=self.listen, daemon=True).start()
        except OSError as e:
            self.error = 'Port %d is busy - close the old RemoteEquip window, then reopen this app. (%s)' % (UDP_PORT, e)
        self.refresh()

    def refresh(self):
        for addr in [('127.0.0.1', LUA_PORT), ('255.255.255.255', LUA_PORT)] + list(self.addrs.values()):
            try:
                self.sock.sendto(b'REFRESH', addr)
            except OSError:
                pass

    def send_to(self, name, text):
        addr = self.addrs.get(name)
        if not addr:
            return False
        try:
            self.sock.sendto(text.encode(), addr)
            return True
        except OSError:
            return False

    def listen(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(65535)
            except ConnectionResetError:
                continue
            except OSError:
                return
            msg = data.decode('utf-8', 'ignore').strip()
            if '|' not in msg:
                continue
            try:
                self.handle(msg, addr)
            except Exception:
                pass

    def handle(self, msg, addr):
        if msg.startswith('#LIST|'):
            _, name, idx, rows_text = (msg.split('|', 3) + [''])[:4]
            rows = []
            for line in rows_text.split('\n'):
                p = line.split('\t')
                if len(p) >= 6:
                    rows.append({'id': int(p[0]), 'bag': int(p[1]), 'index': int(p[2]), 'worn': p[3] == '1',
                                 'where': p[4], 'name': p[5],
                                 'augs': [a for a in p[6].split('\x01') if a] if len(p) > 6 else []})
            with self.lock:
                self.lists[(name, int(idx))] = (time.time(), rows)
            return
        f = msg.split('|')
        name = f[0]
        gear = []
        for e in f[1].split(','):
            if ':' in e:
                a, b = e.split(':')[:2]
                gear.append(int(a))
        now = time.time()
        with self.lock:
            self.addrs[name] = addr
            c = self.cards.get(name)
            if c is None:
                c = self.cards[name] = {'name': name, 'gear': [], 'sp_end': None, 'inv': None, 'job': '', 'gil': None}
                self.order.append(name)
            c['gear'] = gear[:16]
            c['seen'] = now
            if len(f) > 2 and ',' in f[2]:
                a, b = f[2].split(',')
                c['sp_end'] = [now + int(a), now + int(b)]
            if len(f) > 3 and ',' in f[3]:
                a, b = f[3].split(',')
                c['inv'] = [int(a), int(b)]
            if len(f) > 4:
                c['job'] = f[4].strip()
            if len(f) > 5 and f[5].strip().lstrip('-').isdigit():
                c['gil'] = int(f[5])
            if len(f) > 6:                      # augments per slot (RemoteEquip 1.6+)
                c['augs'] = [[a for a in x.split('\x01') if a] for x in f[6].split('\x02')][:16]
            if len(f) > 7:                      # slots locked in GearSwap (visual indexes)
                c['locked'] = [int(x) for x in f[7].split(',') if x.strip().isdigit()]

    def state(self):
        now = time.time()
        with self.lock:
            # the addon reports every 5 s (and we ask every 10 s): silent for 16 s = unloaded or logged out
            for n in [n for n, c in self.cards.items() if now - c.get('seen', 0) > STALE]:
                del self.cards[n]
                self.order.remove(n)
                self.addrs.pop(n, None)
            return {'now': time.time(), 'error': self.error, 'slots': SLOTS,
                    'cards': [self.cards[n] for n in self.order]}

    def get_list(self, name, idx, wait=2.5):
        with self.lock:
            self.lists.pop((name, idx), None)
        if not self.send_to(name, 'LIST %d' % idx):
            return None
        end = time.time() + wait
        while time.time() < end:
            with self.lock:
                got = self.lists.get((name, idx))
            if got:
                return got[1]
            time.sleep(0.05)
        return None


LINK = None

# ------------------------------------------------------------------ item cards (Windower res files)
_items, _descs, _res_lock = None, None, threading.Lock()
_FIELD = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|-?[\d.]+)')


def _unq(v):
    if v.startswith('"'):
        return v[1:-1].replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')
    try:
        return int(v)
    except ValueError:
        return float(v)


def _load_res():
    """id -> raw line, read once (only gear: Armor / Weapon)."""
    global _items, _descs
    with _res_lock:
        if _items is not None:
            return
        items, descs = {}, {}
        line_id = re.compile(r'^\s*\[(\d+)\] = ')
        with open(os.path.join(WINDOWER, 'res', 'items.lua'), encoding='utf-8', errors='replace') as f:
            for line in f:
                if 'category="Armor"' in line or 'category="Weapon"' in line:
                    m = line_id.match(line)
                    if m:
                        items[int(m.group(1))] = line
        try:
            with open(os.path.join(WINDOWER, 'res', 'item_descriptions.lua'), encoding='utf-8', errors='replace') as f:
                for line in f:
                    m = line_id.match(line)
                    if m and int(m.group(1)) in items:
                        descs[int(m.group(1))] = line
        except OSError:
            pass
        _items, _descs = items, descs


def item_info(item_id):
    _load_res()
    line = _items.get(item_id)
    if not line:
        return None
    body = line.split('{', 1)[1]
    it = {k: _unq(v) for k, v in _FIELD.findall(body) if k in (
        'id', 'en', 'category', 'level', 'item_level', 'superior_level', 'jobs', 'races', 'slots', 'skill', 'damage', 'delay')}
    d = _descs.get(item_id)
    if d:
        m = re.search(r'\ben=("(?:[^"\\]|\\.)*")', d)
        if m:
            it['desc'] = _unq(m.group(1))
    return it

# ------------------------------------------------------------------ icons: FFXI .bmp -> png
_icons = {}


def _png(w, h, rgb_rows):
    raw = b''.join(b'\x00' + r for r in rgb_rows)

    def chunk(t, d):
        c = t + d
        return struct.pack('>I', len(d)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def icon_png(item_id):
    if item_id in _icons:
        return _icons[item_id]
    data = None
    for d in ICON_DIRS:
        p = os.path.join(d, '%d.bmp' % item_id)
        if os.path.isfile(p):
            with open(p, 'rb') as fh:
                data = fh.read()
            break
    png = None
    if data and len(data) >= 122 + 4096:
        px = data[122:122 + 4096]          # 32x32 BGRA, bottom row first (like the Tk viewer reads it)
        rows = []
        for y in range(31, -1, -1):
            r = bytearray(96)
            for x in range(32):
                s = (y * 32 + x) * 4
                r[x * 3], r[x * 3 + 1], r[x * 3 + 2] = px[s + 2], px[s + 1], px[s]
            rows.append(bytes(r))
        png = _png(32, 32, rows)
    _icons[item_id] = png
    return png


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json; charset=utf-8', cache=False):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'max-age=86400' if cache else 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        if p in ('/', '/index.html'):
            with open(PAGE, 'rb') as fh:
                return self.send(200, fh.read(), 'text/html; charset=utf-8')
        if p in ('/favicon.ico', '/icon.png'):
            f = os.path.join(HERE, 'app_icon.ico' if p.endswith('.ico') else 'remoteequip_icon.png')
            with open(f, 'rb') as fh:
                return self.send(200, fh.read(), 'image/x-icon' if p.endswith('.ico') else 'image/png', True)
        if p == '/fonts/Cinzel.ttf':
            with open(os.path.join(HERE, 'fonts', 'Cinzel.ttf'), 'rb') as fh:
                return self.send(200, fh.read(), 'font/ttf', True)
        if p.startswith('/icon/') and p.endswith('.png'):
            try:
                png = icon_png(int(p[6:-4]))
            except ValueError:
                png = None
            if not png:
                return self.send(404, {'error': 'no icon'})
            return self.send(200, png, 'image/png', True)
        if p == '/api/item':
            try:
                it = item_info(int(q.get('id', '0') or 0))
            except (ValueError, OSError) as e:
                return self.send(200, {'error': str(e)})
            return self.send(200, it or {'error': 'unknown item'}, cache=bool(it))
        if p == '/api/state':
            return self.send(200, LINK.state())
        if p == '/api/list':
            rows = LINK.get_list(q.get('name', ''), int(q.get('idx', '0') or 0))
            if rows is None:
                return self.send(200, {'error': 'No answer from ' + q.get('name', '?')})
            return self.send(200, {'rows': rows})
        self.send(404, {'error': 'not found'})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get('Content-Length', 0) or 0)
        try:
            b = json.loads(self.rfile.read(n).decode('utf-8') or '{}') if n else {}
        except ValueError:
            return self.send(400, {'error': 'bad json'})
        if u.path == '/api/refresh':
            LINK.refresh()
            return self.send(200, {'ok': True})
        if u.path == '/api/lock':
            try:
                ok = LINK.send_to(str(b['name']), '%s %d' % ('LOCK' if b.get('lock') else 'UNLOCK', int(b['idx'])))
            except (KeyError, ValueError):
                return self.send(400, {'error': 'bad request'})
            return self.send(200, {'ok': ok})
        if u.path == '/api/equip':
            try:
                ok = LINK.send_to(str(b['name']), 'EQUIP %d %d %d' % (int(b['idx']), int(b['bag']), int(b['index'])))
            except (KeyError, ValueError):
                return self.send(400, {'error': 'bad request'})
            return self.send(200, {'ok': ok})
        self.send(404, {'error': 'not found'})


def start(port=PORT):
    global LINK
    LINK = Link()

    def heartbeat():                       # windows that loaded later still show up
        while True:
            time.sleep(10)
            LINK.refresh()
    threading.Thread(target=heartbeat, daemon=True).start()
    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == '__main__':
    start()
    print('RemoteEquip: http://localhost:%d' % PORT)
    while True:
        time.sleep(3600)
