import socket
import threading
import queue
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageTk

UDP_IP = "0.0.0.0"
UDP_PORT = 19890        # Inbound from Lua
LUA_PORT = 19891        # Outbound to Lua
ICON_SIZE = 32

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(BASE_DIR, "config.txt")

# Slot names in the card's 4x4 order (matches visual_slots in the Lua addon)
SLOT_LABELS = ["Main", "Sub", "Range", "Ammo",
               "Head", "Neck", "L.Ear", "R.Ear",
               "Body", "Hands", "L.Ring", "R.Ring",
               "Back", "Waist", "Legs", "Feet"]


class CharacterCard(tk.LabelFrame):
    def __init__(self, master, name, placeholder_img, on_slot_click=None):
        super().__init__(master, text=name, bg="#1a1a1a", fg="#00ffcc", font=("Segoe UI", 10, "bold"), padx=3, pady=3)
        self.name = name
        self.slots = []
        self.placeholder_img = placeholder_img

        for i in range(16):
            r = i // 4
            c = i % 4
            lbl = tk.Label(self, bg="#111111", width=ICON_SIZE, height=ICON_SIZE, relief="sunken", bd=1,
                           cursor="hand2")
            lbl.grid(row=r, column=c, padx=1, pady=1)
            lbl.config(image=self.placeholder_img)
            lbl.image = self.placeholder_img
            if on_slot_click:
                lbl.bind("<Button-1>", lambda e, i=i: on_slot_click(self.name, i))
            self.slots.append(lbl)

        # Status block under the gear grid, two stacked columns:
        #   SP1 Ready    Inv 68/80
        #   SP2 59:12    1,234,567g
        self.sp_end = [None, None]   # time.time() when each SP is ready (None = unknown)
        status = tk.Frame(self, bg="#1a1a1a")
        status.grid(row=4, column=0, columnspan=4, sticky="we", pady=(3, 0))
        status.columnconfigure(1, weight=1)
        font = ("Consolas", 9, "bold")
        self.sp_labels = []
        for i in range(2):
            lbl = tk.Label(status, text=f"SP{i + 1} --", bg="#1a1a1a", fg="#888888", font=font, bd=0, pady=0)
            lbl.grid(row=i, column=0, sticky="w")
            self.sp_labels.append(lbl)
        self.inv_label = tk.Label(status, text="Inv --", bg="#1a1a1a", fg="#888888", font=font, bd=0, pady=0)
        self.inv_label.grid(row=0, column=1, sticky="e")
        self.gil_label = tk.Label(status, text="", bg="#1a1a1a", fg="#ffd24d", font=font, bd=0, pady=0)
        self.gil_label.grid(row=1, column=1, sticky="e")

    def set_job(self, job):
        job = job.strip()
        self.config(text=f"{self.name}  {job}" if job else self.name)

    def set_gil(self, gil):
        # Exact below 10 million ("1,234,567g"), shortened above ("12.3M")
        if gil >= 10_000_000:
            text = f"{gil / 1_000_000:.1f}M"
        else:
            text = f"{gil:,}g"
        self.gil_label.config(text=text)

    def update_status(self, sp_secs, inv):
        now = time.time()
        if sp_secs is not None:
            for i in range(2):
                self.sp_end[i] = now + sp_secs[i]
        if inv is not None:
            count, maxi = inv
            if maxi <= 0:
                color = "#888888"
            elif count >= maxi:
                color = "#ff4444"
            elif count >= maxi - 5:
                color = "#ffcc00"
            else:
                color = "#dddddd"
            self.inv_label.config(text=f"Inv {count}/{maxi}", fg=color)
        self.tick()

    def tick(self):
        now = time.time()
        for i in range(2):
            end = self.sp_end[i]
            if end is None:
                continue
            left = int(end - now + 0.5)
            if left <= 0:
                self.sp_labels[i].config(text=f"SP{i + 1} Ready", fg="#00ff66")
            else:
                m, s = divmod(left, 60)
                self.sp_labels[i].config(text=f"SP{i + 1} {m:02d}:{s:02d}", fg="#ff9966")

    def update_gear(self, item_pairs, app_ref):
        for idx, (item_id, count) in enumerate(item_pairs):
            if idx >= 16:
                break
            
            lbl = self.slots[idx]
            if item_id == 0 or item_id == 65535:
                lbl.config(image=self.placeholder_img)
                lbl.image = self.placeholder_img
            else:
                img = app_ref.get_icon(item_id)
                if img:
                    lbl.config(image=img)
                    lbl.image = img
                else:
                    lbl.config(image=self.placeholder_img)
                    lbl.image = self.placeholder_img

class MultiEquipViewer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FFXI Multi-Character EquipViewer")
        self.configure(bg="#0e0e0e")

        # Title-bar icon (same hat as the exe/taskbar icon). "default=" makes every
        # window this app opens, including the equip picker, use it too.
        icon_root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(icon_root, "app_icon.ico")
        if os.path.isfile(icon_path):
            try:
                self.iconbitmap(default=icon_path)
            except Exception:
                pass

        self.empty_img = ImageTk.PhotoImage(Image.new("RGB", (ICON_SIZE, ICON_SIZE), (25, 25, 25)), master=self)
        self.cards = {}
        self.addrs = {}          # character name -> (ip, port) of its game window
        self.image_cache = {}
        self.picker = None       # open click-to-equip list window, if any
        self.packet_queue = queue.Queue()

        self.grid_frame = tk.Frame(self, bg="#0e0e0e")
        self.grid_frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        self.icon_dir = self.resolve_windower_icons()

        # Inbound socket for incoming gear packets
        self.running = True
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind((UDP_IP, UDP_PORT))
            self.sock.settimeout(0.5)
            self.thread = threading.Thread(target=self.listen_udp, daemon=True)
            self.thread.start()
        except Exception as e:
            print(f"[!] Bind error: {e}")

        # Outbound socket to ping Lua
        self.out_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.out_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        # Hotkey and initial request
        self.bind("<F5>", lambda e: self.request_refresh())
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        
        self.after(50, self.process_queue)
        self.after(1000, self.tick_timers)

        # Poll Lua immediately on load, and again at 500ms to catch all active instances
        self.after(100, self.request_refresh)
        self.after(600, self.request_refresh)

    def request_refresh(self):
        """Sends a probe out to all running Lua addons to reply with full gear data."""
        try:
            # Broadcast to localhost and LAN broadcast
            self.out_sock.sendto(b"REFRESH", ("127.0.0.1", LUA_PORT))
            self.out_sock.sendto(b"REFRESH", ("255.255.255.255", LUA_PORT))
        except Exception:
            pass
        # Reply straight to every window we've heard from (reaches all of them,
        # not just the one that owns the shared port)
        for addr in list(self.addrs.values()):
            try:
                self.sock.sendto(b"REFRESH", addr)
            except Exception:
                pass

    def tick_timers(self):
        for card in self.cards.values():
            card.tick()
        if self.running:
            self.after(1000, self.tick_timers)

    def resolve_windower_icons(self):
        if os.path.isfile(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    saved_path = f.read().strip()
                if os.path.isdir(saved_path):
                    return saved_path
            except Exception:
                pass

        default_candidates = [
            r"C:\Program Files (x86)\Windower4\addons\RemoteEquip\icons",
            r"C:\Windower4\addons\RemoteEquip\icons",
        ]
        for c in default_candidates:
            if os.path.isdir(c):
                self.save_config(c)
                return c

        messagebox.showinfo(
            "Select Windower Folder",
            "Please select your Windower4 root installation folder\n(e.g., C:\\Program Files (x86)\\Windower4)."
        )
        selected_dir = filedialog.askdirectory(title="Select Windower4 Folder")
        
        if not selected_dir:
            fallback = os.path.join(BASE_DIR, "icons")
            os.makedirs(fallback, exist_ok=True)
            return fallback

        if os.path.basename(selected_dir.rstrip("\\/")).lower() == "icons":
            resolved = selected_dir
        elif "remoteequip" in selected_dir.lower():
            resolved = os.path.join(selected_dir, "icons")
        else:
            resolved = os.path.join(selected_dir, "addons", "RemoteEquip", "icons")

        os.makedirs(resolved, exist_ok=True)
        self.save_config(resolved)
        return resolved

    def save_config(self, path):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                f.write(path)
        except Exception:
            pass

    def get_icon(self, item_id):
        if item_id in self.image_cache:
            return self.image_cache[item_id]

        bmp_path = os.path.join(self.icon_dir, f"{item_id}.bmp")
        if not os.path.isfile(bmp_path):
            equipviewer_alt = self.icon_dir.replace("RemoteEquip", "Equipviewer")
            alt_path = os.path.join(equipviewer_alt, f"{item_id}.bmp")
            if os.path.isfile(alt_path):
                bmp_path = alt_path
            else:
                return None

        try:
            with open(bmp_path, "rb") as f:
                data = f.read()

            if len(data) >= 122 + 4096:
                pixel_bytes = bytearray(data[122:122 + 4096])
                rgb_bytes = bytearray(32 * 32 * 3)
                for i in range(32 * 32):
                    src = i * 4
                    dst = i * 3
                    rgb_bytes[dst]     = pixel_bytes[src + 2]
                    rgb_bytes[dst + 1] = pixel_bytes[src + 1]
                    rgb_bytes[dst + 2] = pixel_bytes[src]

                im = Image.frombytes("RGB", (32, 32), bytes(rgb_bytes))
                im = im.transpose(Image.FLIP_TOP_BOTTOM)
            else:
                im = Image.open(bmp_path).convert("RGB")

            if im.size != (ICON_SIZE, ICON_SIZE):
                im = im.resize((ICON_SIZE, ICON_SIZE), Image.Resampling.NEAREST)

            tk_img = ImageTk.PhotoImage(im, master=self)
            self.image_cache[item_id] = tk_img
            return tk_img
        except Exception:
            return None

    def listen_udp(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(65535)
                msg = data.decode("utf-8", errors="ignore").strip()
                if msg and "|" in msg:
                    self.packet_queue.put((msg, addr))
            except socket.timeout:
                continue
            except ConnectionResetError:
                # Windows reports a closed game window this way; keep listening
                continue
            except Exception:
                if not self.running:
                    break

    @staticmethod
    def parse_pair(field):
        a, b = field.split(",")
        return int(a), int(b)

    # ── Click-to-equip picker ────────────────────────────────────────────────

    def send_to(self, name, text):
        addr = self.addrs.get(name)
        if addr:
            try:
                self.sock.sendto(text.encode(), addr)
            except Exception:
                pass

    def on_slot_click(self, name, idx):
        """Ask that character's addon for everything it could wear in this slot."""
        self.close_picker()
        self.send_to(name, f"LIST {idx}")

    def close_picker(self):
        if self.picker is not None:
            try:
                self.picker.destroy()
            except Exception:
                pass
            self.picker = None

    def show_picker(self, name, idx, rows_text):
        """rows_text: one item per line: id, bag, bag index, equipped, bag label, name (tab separated)."""
        card = self.cards.get(name)
        if card is None:
            return
        self.close_picker()

        rows = []
        for line in rows_text.split("\n"):
            parts = line.split("\t")
            if len(parts) >= 6:
                rows.append((int(parts[0]), int(parts[1]), int(parts[2]), parts[3] == "1", parts[4], parts[5]))

        win = tk.Toplevel(self)
        win.title(f"{name} - {SLOT_LABELS[idx]}")
        win.configure(bg="#1a1a1a")
        win.transient(self)
        win.resizable(False, True)
        win.bind("<Escape>", lambda e: self.close_picker())
        self.picker = win

        if not rows:
            tk.Label(win, text="Nothing for this job in\ninventory or wardrobes.", bg="#1a1a1a", fg="#888888",
                     font=("Segoe UI", 9), padx=12, pady=10).pack()
        else:
            # Scrollable list
            canvas = tk.Canvas(win, bg="#1a1a1a", highlightthickness=0, width=260)
            bar = tk.Scrollbar(win, orient="vertical", command=canvas.yview)
            inner = tk.Frame(canvas, bg="#1a1a1a")
            inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=bar.set)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            bar.pack(side=tk.RIGHT, fill=tk.Y)
            win.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

            for item_id, bag, index, equipped, bag_label, item_name in rows:
                fg = "#666666" if equipped else "#ffffff"
                row = tk.Frame(inner, bg="#1a1a1a", cursor="arrow" if equipped else "hand2")
                row.pack(fill=tk.X, padx=2, pady=1)
                icon = self.get_icon(item_id) or self.empty_img
                widgets = [
                    tk.Label(row, image=icon, bg="#111111", bd=1, relief="sunken"),
                    tk.Label(row, text=item_name + ("  (worn)" if equipped else ""), bg="#1a1a1a", fg=fg,
                             font=("Segoe UI", 9), anchor="w"),
                    tk.Label(row, text=bag_label, bg="#1a1a1a", fg="#00ffcc" if not equipped else "#666666",
                             font=("Consolas", 9, "bold")),
                ]
                widgets[0].image = icon
                widgets[0].pack(side=tk.LEFT)
                widgets[1].pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
                widgets[2].pack(side=tk.RIGHT, padx=(0, 4))
                if not equipped:
                    for w in [row] + widgets:
                        w.bind("<Button-1>", lambda e, b=bag, i=index: self.pick(name, idx, b, i))
                        w.bind("<Enter>", lambda e, r=row, ws=widgets: self.hilite(r, ws, "#2a3a3a"))
                        w.bind("<Leave>", lambda e, r=row, ws=widgets: self.hilite(r, ws, "#1a1a1a"))

            win.update_idletasks()
            height = min(inner.winfo_reqheight(), 420)
            canvas.configure(height=height, width=max(260, inner.winfo_reqwidth()))

        # Open next to the clicked slot
        slot = card.slots[idx]
        win.update_idletasks()
        x = slot.winfo_rootx() + slot.winfo_width() + 6
        y = slot.winfo_rooty()
        if x + win.winfo_width() > self.winfo_screenwidth():
            x = slot.winfo_rootx() - win.winfo_width() - 6
        if y + win.winfo_height() > self.winfo_screenheight() - 40:
            y = max(0, self.winfo_screenheight() - 40 - win.winfo_height())
        win.geometry(f"+{x}+{y}")
        win.focus_force()

    @staticmethod
    def hilite(row, widgets, color):
        row.config(bg=color)
        for w in widgets[1:]:
            w.config(bg=color)

    def pick(self, name, idx, bag, index):
        self.send_to(name, f"EQUIP {idx} {bag} {index}")
        self.close_picker()

    def handle_message(self, msg, addr):
        # Picker reply: #LIST|name|slot index|rows
        if msg.startswith("#LIST|"):
            _, name, idx, rows_text = (msg.split("|", 3) + [""])[:4]
            self.show_picker(name, int(idx), rows_text)
            return

        # name|gear|sp1,sp2|count,max|job|gil  (older addon versions send fewer fields)
        fields = msg.split("|")
        name, gear_data = fields[0], fields[1]
        pairs = []
        for entry in gear_data.split(","):
            if ":" in entry:
                parts = entry.split(":")
                pairs.append((int(parts[0]), int(parts[1])))

        sp = self.parse_pair(fields[2]) if len(fields) > 2 else None
        inv = self.parse_pair(fields[3]) if len(fields) > 3 else None
        job = fields[4] if len(fields) > 4 else None
        gil = int(fields[5]) if len(fields) > 5 else None

        self.addrs[name] = addr
        if name not in self.cards:
            index = len(self.cards)
            card = CharacterCard(self.grid_frame, name, self.empty_img, self.on_slot_click)
            col = index % 3
            row = index // 3
            card.grid(row=row, column=col, padx=4, pady=4)
            self.cards[name] = card

        self.cards[name].update_gear(pairs, self)
        self.cards[name].update_status(sp, inv)
        if job is not None:
            self.cards[name].set_job(job)
        if gil is not None:
            self.cards[name].set_gil(gil)

    def process_queue(self):
        try:
            while not self.packet_queue.empty():
                msg, addr = self.packet_queue.get_nowait()
                try:
                    self.handle_message(msg, addr)
                except Exception:
                    pass  # skip one bad message, keep the rest
        finally:
            if self.running:
                self.after(50, self.process_queue)

    def on_close(self):
        self.running = False
        try:
            self.sock.close()
            self.out_sock.close()
        except Exception:
            pass
        self.destroy()
        sys.exit(0)

if __name__ == "__main__":
    app = MultiEquipViewer()
    app.mainloop()