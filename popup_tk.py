# -*- coding: utf-8 -*-
"""Claude Limit açılır penceresi (Tkinter). Kendi iş parçacığında çalışır; dışarıdan
yalnızca show/hide/toggle/update çağrılır, bunlar kuyruk üzerinden Tk iş parçacığına iletilir."""
import ctypes
import datetime as dt
import os
import queue
import threading
import time
import tkinter as tk
import tkinter.font as tkfont

BG, CARD, TEXT, MUTED, TRACK = "#1f1f1f", "#2a2a2a", "#f3f3f3", "#a8a8a8", "#3d3d3d"
GUN = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]  # datetime.weekday() sırası
W = 360


def color_for(p):
    if p >= 95:
        return "#d63c3c"
    if p >= 80:
        return "#e8671c"
    if p >= 50:
        return "#e0a100"
    return "#2e9d5b"


def fmt_left(reset):
    sec = (reset - dt.datetime.now(dt.timezone.utc)).total_seconds()
    if sec <= 0:
        return "şimdi"
    m = int(round(sec / 60))
    d, h, mm = m // 1440, (m % 1440) // 60, m % 60
    if d:
        return f"{d} g {h} sa"
    if h:
        return f"{h} sa {mm} dk"
    return f"{mm} dk"


def fmt_at(reset):
    local = reset.astimezone()
    today = dt.datetime.now().astimezone().date()
    day = "bugün" if local.date() == today else GUN[local.weekday()]
    return f"{day} {local:%H:%M}"


def parse_time(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except Exception:
        return None


def work_area():
    """Görev çubuğu hariç ekran alanı (sol, üst, sağ, alt)."""
    if os.name == "nt":
        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
        r = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            return r.l, r.t, r.r, r.b
    return None


class Popup:
    def __init__(self, on_refresh, on_open_usage, on_login, log):
        self._q = queue.Queue()
        self._on_refresh, self._on_open_usage, self._on_login = on_refresh, on_open_usage, on_login
        self._log = log
        self._state = {}
        self._visible = False
        self._last_hide = 0.0
        threading.Thread(target=self._run, name="popup", daemon=True).start()

    # ---- dışarıdan çağrılanlar (her iş parçacığından güvenli)
    def toggle(self):
        self._q.put(("toggle", None))

    def hide(self):
        self._q.put(("hide", None))

    def update(self, state):
        self._q.put(("update", dict(state)))

    # ---- Tk iş parçacığı
    def _run(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
            self.root.overrideredirect(True)
            self.root.attributes("-topmost", True)
            self.root.configure(bg="#444444")
            self.f_title = tkfont.Font(family="Segoe UI", size=11, weight="bold")
            self.f_bold = tkfont.Font(family="Segoe UI", size=10, weight="bold")
            self.f_pct = tkfont.Font(family="Segoe UI", size=14, weight="bold")
            self.f_small = tkfont.Font(family="Segoe UI", size=9)
            self.f_norm = tkfont.Font(family="Segoe UI", size=10)
            self.frame = tk.Frame(self.root, bg=BG)
            self.frame.pack(fill="both", expand=True, padx=1, pady=1)
            self.root.bind("<Escape>", lambda e: self._hide())
            self.root.bind("<FocusOut>", self._on_focus_out)
            self.root.after(100, self._pump)
            self.root.after(30000, self._tick)
            self.root.mainloop()
        except Exception:
            self._log.exception("açılır pencere başlatılamadı")

    def _pump(self):
        try:
            while True:
                cmd, arg = self._q.get_nowait()
                if cmd == "toggle":
                    if self._visible:
                        self._hide()
                    elif time.monotonic() - self._last_hide > 0.4:  # simgeye tıklama odak kaybıyla kapattıysa yeniden açma
                        self._show()
                elif cmd == "hide":
                    self._hide()
                elif cmd == "update":
                    self._state = arg
                    if self._visible:
                        self._render()
        except queue.Empty:
            pass
        except Exception:
            self._log.exception("açılır pencere komutu işlenemedi")
        self.root.after(100, self._pump)

    def _tick(self):
        if self._visible:
            self._render()
        self.root.after(30000, self._tick)

    def _on_focus_out(self, _e):
        # Pencerenin içindeki bir öğeye geçişte de FocusOut gelir; gerçekten dışarı çıkıldı mı bak.
        self.root.after(150, self._check_focus)

    def _check_focus(self):
        if self._visible and self.root.focus_get() is None:
            self._hide()

    def _show(self):
        self._render()
        self._visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        self._log.info("açılır pencere gösterildi")

    def _hide(self):
        if self._visible:
            self._last_hide = time.monotonic()
        self._visible = False
        self._moved = False
        self.root.withdraw()

    # ---- çizim
    def _render(self):
        for w in self.frame.winfo_children():
            w.destroy()
        s = self._state or {}

        head = tk.Frame(self.frame, bg=BG)
        head.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(head, text="Claude limitleri", font=self.f_title, bg=BG, fg=TEXT).pack(side="left")
        close = tk.Label(head, text="✕", font=self.f_norm, bg=BG, fg=MUTED, cursor="hand2", padx=4)
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self._hide())
        if s.get("plan"):
            tk.Label(head, text=f" {s['plan']} ", font=self.f_small, bg="#3b3355", fg="#d6c8ff").pack(side="right", padx=8)
        self._make_draggable(head)

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=14)
        status, limits = s.get("status"), s.get("limits") or []

        if status == "auth":
            self._message(body, "Claude hesabına giriş yapman gerekiyor. Açılan pencereden giriş yap; "
                                "giriş yapınca burası kendiliğinden dolacak.")
            self._button(body, "Giriş penceresini aç", self._on_login).pack(anchor="w", pady=(0, 10))
        elif not limits:
            self._message(body, ("Veri alınamadı: " + s["error"]) if s.get("error") else "Veriler alınıyor…")
        else:
            for l in limits:
                self._limit_row(body, l)
            if s.get("extra"):
                row = tk.Frame(body, bg=CARD)
                row.pack(fill="x", pady=(0, 8))
                tk.Label(row, text="Ek kullanım", font=self.f_bold, bg=CARD, fg=TEXT).pack(side="left", padx=12, pady=10)
                tk.Label(row, text=s["extra"], font=self.f_norm, bg=CARD, fg=TEXT).pack(side="right", padx=12)
            tk.Label(body, text="Beyaz çizgi: dönemin ne kadarının geçtiği. Çubuk çizgiyi geçmişse hızlı tüketiyorsun.",
                     font=self.f_small, bg=BG, fg=MUTED, wraplength=W - 30, justify="left").pack(anchor="w", pady=(0, 4))

        foot = tk.Frame(self.frame, bg=BG)
        foot.pack(fill="x", padx=14, pady=(6, 12))
        tk.Label(foot, text=("Güncellendi " + s["updated"]) if s.get("updated") else "",
                 font=self.f_small, bg=BG, fg=MUTED).pack(side="left")
        self._button(foot, "↻ Yenile", self._on_refresh).pack(side="right")
        self._button(foot, "Kullanım sayfası", self._on_open_usage).pack(side="right", padx=6)

        self._place()

    def _limit_row(self, parent, l):
        p = max(0.0, min(100.0, float(l.get("util", 0))))
        col = color_for(p)
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 8))
        top = tk.Frame(row, bg=CARD)
        top.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(top, text=l.get("label", ""), font=self.f_bold, bg=CARD, fg=TEXT).pack(side="left")
        tk.Label(top, text=f"%{round(p)}", font=self.f_pct, bg=CARD, fg=col).pack(side="right")

        bw, bh = W - 2 - 28 - 24, 8
        c = tk.Canvas(row, width=bw, height=bh + 4, bg=CARD, highlightthickness=0)
        c.pack(padx=12)
        c.create_rectangle(0, 2, bw, 2 + bh, fill=TRACK, outline="")
        if p > 0:
            c.create_rectangle(0, 2, max(2, bw * p / 100), 2 + bh, fill=col, outline="")
        reset = parse_time(l.get("resets_at"))
        if reset and l.get("window_h"):
            passed = 1 - (reset - dt.datetime.now(dt.timezone.utc)).total_seconds() / (l["window_h"] * 3600)
            if 0 < passed < 1:
                x = bw * passed
                c.create_rectangle(x - 1, 0, x + 1, bh + 4, fill="#ffffff", outline="")

        sub = tk.Frame(row, bg=CARD)
        sub.pack(fill="x", padx=12, pady=(4, 8))
        if reset:
            tk.Label(sub, text=f"{fmt_left(reset)} sonra sıfırlanır", font=self.f_small, bg=CARD, fg=MUTED).pack(side="left")
            tk.Label(sub, text=fmt_at(reset), font=self.f_small, bg=CARD, fg=MUTED).pack(side="right")

    def _message(self, parent, text):
        tk.Label(parent, text=text, font=self.f_norm, bg=BG, fg=MUTED, wraplength=W - 30,
                 justify="left").pack(anchor="w", pady=14)

    def _button(self, parent, text, cmd):
        b = tk.Label(parent, text=text, font=self.f_small, bg="#333333", fg=TEXT, padx=10, pady=4, cursor="hand2")
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.configure(bg="#3d3d3d"))
        b.bind("<Leave>", lambda e: b.configure(bg="#333333"))
        return b

    def _make_draggable(self, widget):
        def start(e):
            self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

        def move(e):
            dx, dy = self._drag
            self._moved = True
            self.root.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")
        for w in [widget] + list(widget.winfo_children()):
            w.bind("<ButtonPress-1>", start, add="+")
            w.bind("<B1-Motion>", move, add="+")

    def _place(self):
        self.root.update_idletasks()
        h = self.frame.winfo_reqheight() + 2
        if getattr(self, "_moved", False) and self._visible:
            self.root.geometry(f"{W}x{h}")
            return
        wa = work_area()
        if wa:
            x, y = wa[2] - W - 12, wa[3] - h - 12
        else:
            x, y = self.root.winfo_screenwidth() - W - 12, self.root.winfo_screenheight() - h - 60
        self.root.geometry(f"{W}x{h}+{x}+{y}")
