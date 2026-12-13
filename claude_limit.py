# -*- coding: utf-8 -*-
"""
Claude Limit — Claude kullanım limitlerini Windows görev çubuğunda gösterir.

- Saatin yanındaki simge: 5 saatlik oturumun yüzdesi (renk, en kritik limite göre)
- Simgenin üzerine gelince: kısa özet
- Sol tık: tüm limitler, sıfırlanma sayaçları
- %80 ve %95'te Windows bildirimi

Veri, claude.ai/settings/usage sayfasını besleyen kaynaktan, senin kendi
oturumunla alınır. Giriş bilgilerin yalnızca bu bilgisayarda, uygulamanın
kendi tarayıcı profilinde (%LOCALAPPDATA%\\ClaudeLimit) saklanır.
"""
import ctypes
import datetime as dt
import json
import logging
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pystray
import webview
from PIL import Image, ImageDraw, ImageFont

APP = "ClaudeLimit"
HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / "ayarlar.json"

logging.basicConfig(
    filename=str(DATA_DIR / "log.txt"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)
log = logging.getLogger(APP)

DATA_URL = "https://claude.ai/api/organizations"   # hafif sayfa; fetch'ler bu kökenden yapılır
LOGIN_URL = "https://claude.ai/login"
USAGE_PAGE = "https://claude.ai/settings/usage"

DEFAULT_CONFIG = {
    "yenileme_saniye": 60,        # kaç saniyede bir güncellensin
    "uyari_esikleri": [80, 95],   # bu yüzdelerde bildirim gönder
    "bildirimler": True,
}

LABELS = {
    "five_hour": "Oturum (5 saat)",
    "seven_day": "Haftalık · tüm modeller",
    "seven_day_fable": "Haftalık · Fable",
    "seven_day_opus": "Haftalık · Opus",
    "seven_day_sonnet": "Haftalık · Sonnet",
    "seven_day_oauth_apps": "Haftalık · bağlı uygulamalar",
}
SHORT = {"five_hour": "Oturum", "seven_day": "Haftalık"}

FETCH_JS = r"""
(function () {
  const send = async (o) => {
    for (let i = 0; i < 80; i++) {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.report) break;
      await new Promise(r => setTimeout(r, 100));
    }
    try { window.pywebview.api.report(JSON.stringify(o)); } catch (e) {}
  };
  const hasChat = o => ((o.capabilities || []).includes('chat') ? 1 : 0);
  (async () => {
    try {
      const r = await fetch('/api/organizations', {credentials: 'include', headers: {accept: 'application/json'}});
      if (!r.ok) { await send({error: 'auth', status: r.status}); return; }
      const orgs = await r.json();
      if (!Array.isArray(orgs) || !orgs.length) { await send({error: 'auth', status: 0}); return; }
      const sorted = orgs.slice().sort((a, b) => hasChat(b) - hasChat(a));
      for (const org of sorted) {
        const u = await fetch('/api/organizations/' + org.uuid + '/usage',
                              {credentials: 'include', headers: {accept: 'application/json'}});
        if (!u.ok) continue;
        const j = await u.json();
        if (j && typeof j === 'object' &&
            Object.values(j).some(v => v && typeof v === 'object' && 'utilization' in v)) {
          await send({ok: true, org: org.name || '', caps: org.capabilities || [], usage: j});
          return;
        }
      }
      await send({error: 'nousage'});
    } catch (e) {
      await send({error: 'net', message: String(e)});
    }
  })();
  return 0;
})()
"""


# ----------------------------------------------------------------- yardımcılar
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        if CONFIG_PATH.exists():
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        else:
            CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        log.exception("ayarlar okunamadı")
    return cfg


def label_for(key):
    if key in LABELS:
        return LABELS[key]
    if "fable" in key:
        return "Haftalık · Fable"
    pretty = key.replace("seven_day_", "Haftalık · ").replace("five_hour_", "Oturum · ").replace("_", " ")
    return pretty[:1].upper() + pretty[1:]


def window_hours(key):
    if key.startswith("five_hour"):
        return 5
    if key.startswith("seven_day"):
        return 168
    return None


def parse_time(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def fmt_left(reset):
    if not reset:
        return ""
    sec = (reset - dt.datetime.now(dt.timezone.utc)).total_seconds()
    if sec <= 0:
        return "şimdi"
    m = int(round(sec / 60))
    d, h, mm = m // 1440, (m % 1440) // 60, m % 60
    if d:
        return f"{d}g {h}sa"
    if h:
        return f"{h}sa {mm}dk"
    return f"{mm}dk"


def parse_limits(usage):
    """API yanıtından gösterilecek limit listesini çıkarır (bilinmeyen yeni limitler de dahil)."""
    rows = []
    for key, val in usage.items():
        if key == "extra_usage" or not isinstance(val, dict) or val.get("utilization") is None:
            continue
        try:
            util = float(val["utilization"])
        except (TypeError, ValueError):
            continue
        rows.append({
            "key": key,
            "label": label_for(key),
            "util": util,
            "resets_at": val.get("resets_at"),
            "window_h": window_hours(key),
        })
    order = {"five_hour": 0, "seven_day": 1}
    rows.sort(key=lambda r: (order.get(r["key"], 2), r["key"]))
    return rows


def describe_extra(usage):
    ex = usage.get("extra_usage")
    if not isinstance(ex, dict) or not ex.get("is_enabled"):
        return None
    try:
        if ex.get("utilization") is not None:
            return f"açık · %{round(float(ex['utilization']))}"
    except (TypeError, ValueError):
        pass
    return "açık"


def plan_name(caps):
    for c in caps or []:
        if isinstance(c, str) and c.startswith("claude_"):
            return c[len("claude_"):].replace("_", " ").title()
    return ""


def color_for(p):
    if p is None:
        return (110, 110, 110)
    if p >= 95:
        return (214, 60, 60)
    if p >= 80:
        return (232, 103, 28)
    if p >= 50:
        return (224, 161, 0)
    return (46, 157, 91)


def _font(size):
    for name in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_icon(number, worst):
    """64x64 simge: renkli zemin + yüzde. number=None ise '?' gösterir."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=14, fill=color_for(worst) + (255,))
    text = "?" if number is None else str(int(round(number)))
    fsize = 44 if len(text) <= 2 else 32
    font = _font(fsize)
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), text, font=font, fill=(255, 255, 255, 255))
    return img


# ---------------------------------------------------- görev çubuğu görünürlüğü
CLAUDE_TITLE = "Claude Limit · Claude hesabına giriş"
POPUP_TITLE = "Claude limitleri"


def set_taskbar_button(title, visible, hide_now=False):
    """Pencerenin görev çubuğunda düğme göstermesini aç/kapat (yalnızca Windows)."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x00000080, 0x00040000
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if visible:
            style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        else:
            style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        if hide_now:
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        log.exception("görev çubuğu ayarı yapılamadı")


def place_bottom_right(title, margin=12):
    """Pencereyi, görev çubuğu hariç çalışma alanının sağ altına taşır ve öne getirir.
    Konum Windows API ile hesaplandığı için ekran ölçeklendirmesinde (%125, %150) de doğru çalışır."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        work, r = RECT(), RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        x, y = work.right - w - margin, work.bottom - h - margin
        HWND_TOPMOST, SWP_NOSIZE, SWP_SHOWWINDOW = -1, 0x0001, 0x0040
        user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.SetForegroundWindow(hwnd)
        log.info("popup konumu: %s,%s (%sx%s), çalışma alanı %s,%s", x, y, w, h, work.right, work.bottom)
        return True
    except Exception:
        log.exception("popup konumlandırılamadı")
        return False


# ------------------------------------------------------------ Windows ile başlat
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _startup_command():
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{Path(__file__).resolve()}"'


def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP)
            return True
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(k, APP)
            except OSError:
                pass


# ------------------------------------------------------------------- JS köprüsü
class Api:
    """Pencerelerdeki JavaScript'in çağırabildiği fonksiyonlar."""

    def __init__(self, app):
        self._app = app

    def report(self, payload):
        self._app.on_report(payload)

    def get_state(self):
        return json.dumps(self._app.state, ensure_ascii=False)

    def refresh(self):
        self._app.wake.set()

    def hide_popup(self):
        self._app.hide_popup()

    def open_usage_page(self):
        webbrowser.open(USAGE_PAGE)

    def login(self):
        self._app.enter_login()


# -------------------------------------------------------------------- uygulama
class App:
    POPUP_W = 360

    def __init__(self):
        self.cfg = load_config()
        self.api = Api(self)
        self.state = {"status": "loading", "limits": [], "extra": None, "plan": "", "updated": "", "error": ""}
        self.wake = threading.Event()
        self.first_load = threading.Event()
        self.running = True
        self.login_mode = False
        self.popup = None
        self.popup_visible = False
        self.notified = set()
        self.lock = threading.Lock()

        self.claude_win = webview.create_window(
            CLAUDE_TITLE, DATA_URL, js_api=self.api,
            width=480, height=720, minimized=True,
        )
        self.claude_win.events.loaded += self._on_claude_loaded
        self.claude_win.events.closing += self._on_claude_closing

        self.icon = pystray.Icon(
            APP, make_icon(None, None), "Claude Limit · yükleniyor…",
            menu=pystray.Menu(
                pystray.MenuItem("Ayrıntıları göster", self._menu_toggle_popup, default=True),
                pystray.MenuItem("Şimdi yenile", lambda *_: self.wake.set()),
                pystray.MenuItem("Kullanım sayfasını aç", lambda *_: webbrowser.open(USAGE_PAGE)),
                pystray.MenuItem("Claude hesabına giriş yap / hesap değiştir", lambda *_: self.enter_login()),
                pystray.MenuItem("Windows ile başlat", self._menu_autostart,
                                 checked=lambda item: autostart_enabled()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Çıkış", self._menu_quit),
            ),
        )

    # --- pencere olayları
    def _on_claude_loaded(self):
        if not self.login_mode:
            try:
                self.claude_win.hide()
            except Exception:
                pass
            set_taskbar_button(CLAUDE_TITLE, False, hide_now=True)
        self.first_load.set()

    def _on_claude_closing(self):
        if not self.running:
            return True
        # Kapatma yerine gizle; uygulama arka planda çalışmaya devam etsin.
        threading.Thread(target=self.claude_win.hide, daemon=True).start()
        if self.login_mode:
            self.login_mode = False
            threading.Thread(target=lambda: self.claude_win.load_url(DATA_URL), daemon=True).start()
        return False

    def _on_popup_closing(self):
        if not self.running:
            return True
        threading.Thread(target=self.hide_popup, daemon=True).start()
        return False

    # --- veri döngüsü
    def poll_loop(self):
        self.first_load.wait(timeout=45)
        while self.running:
            try:
                self.claude_win.evaluate_js(FETCH_JS)
            except Exception as e:
                log.warning("evaluate_js hatası: %s", e)
            interval = 5 if self.login_mode else max(15, int(self.cfg.get("yenileme_saniye", 60)))
            self.wake.wait(timeout=interval)
            self.wake.clear()

    def on_report(self, payload):
        try:
            data = json.loads(payload)
        except Exception:
            log.warning("çözümlenemeyen yanıt")
            return
        with self.lock:
            if data.get("ok"):
                self._handle_ok(data)
            elif data.get("error") == "auth":
                log.info("oturum yok (HTTP %s)", data.get("status"))
                self.state.update(status="auth", error="")
                if not self.login_mode:
                    self.enter_login(notify=True)
            else:
                msg = {"nousage": "Bu hesapta abonelik limiti bulunamadı (ücretsiz plan olabilir).",
                       "net": "Bağlantı hatası: " + str(data.get("message", ""))}.get(data.get("error"), str(data))
                log.warning(msg)
                self.state.update(status="error", error=msg)
            self._refresh_ui()

    def _handle_ok(self, data):
        usage = data.get("usage") or {}
        limits = parse_limits(usage)
        self.state.update(
            status="ok", limits=limits, extra=describe_extra(usage), plan=plan_name(data.get("caps")),
            updated=dt.datetime.now().strftime("%H:%M"), error="",
        )
        if self.login_mode:
            self.login_mode = False
            log.info("giriş başarılı")
            try:
                self.claude_win.hide()
                set_taskbar_button(CLAUDE_TITLE, False, hide_now=True)
                self.claude_win.load_url(DATA_URL)
            except Exception:
                pass
        self._check_alerts(limits)

    def _check_alerts(self, limits):
        if not self.cfg.get("bildirimler", True):
            return
        for l in limits:
            for thr in self.cfg.get("uyari_esikleri", [80, 95]):
                tag = (l["key"], thr)
                if l["util"] >= thr and tag not in self.notified:
                    self.notified.add(tag)
                    left = fmt_left(parse_time(l["resets_at"]))
                    self._notify(f"{l['label']}: %{round(l['util'])} kullanıldı"
                                 + (f" · {left} sonra sıfırlanır" if left else ""))
                elif l["util"] < thr - 10:
                    self.notified.discard(tag)  # sıfırlandıktan sonra yeniden uyarabilsin

    def _notify(self, text):
        try:
            self.icon.notify(text, "Claude limiti")
        except Exception:
            log.exception("bildirim gönderilemedi")

    # --- arayüz
    def _refresh_ui(self):
        limits = self.state["limits"]
        by_key = {l["key"]: l for l in limits}
        main = by_key.get("five_hour") or by_key.get("seven_day") or (limits[0] if limits else None)
        worst = max((l["util"] for l in limits), default=None)
        if self.state["status"] == "auth":
            self.icon.icon = make_icon(None, None)
            self.icon.title = "Claude Limit · giriş yapman gerekiyor"
        elif main is None:
            self.icon.icon = make_icon(None, None)
            self.icon.title = "Claude Limit · " + (self.state["error"] or "yükleniyor…")[:100]
        else:
            self.icon.icon = make_icon(main["util"], worst)
            parts = []
            for l in limits:
                if l["key"] in SHORT or "fable" in l["key"]:
                    name = SHORT.get(l["key"], "Fable")
                    left = fmt_left(parse_time(l["resets_at"]))
                    parts.append(f"{name} %{round(l['util'])}" + (f" ({left})" if left else ""))
            self.icon.title = (" · ".join(parts) or "Claude Limit")[:127]
        if self.popup is not None and self.popup_visible:
            self._push_state()

    def _push_state(self):
        try:
            self.popup.evaluate_js("render(%s)" % json.dumps(self.state, ensure_ascii=False))
        except Exception as e:
            log.warning("popup güncellenemedi: %s", e)

    def _popup_geometry(self):
        rows = max(1, len(self.state["limits"])) + (1 if self.state.get("extra") else 0)
        h = min(640, 130 + rows * 78)
        try:
            s = webview.screens[0]
            x, y = s.width - self.POPUP_W - 12, s.height - h - 60
        except Exception:
            x, y = 100, 100
        return self.POPUP_W, h, x, y

    def show_popup(self):
        w, h, x, y = self._popup_geometry()
        if self.popup is None:
            html = (HERE / "popup.html").read_text(encoding="utf-8")
            self.popup = webview.create_window(
                POPUP_TITLE, html=html, js_api=self.api, width=w, height=h, x=x, y=y,
                frameless=True, easy_drag=False, on_top=True, resizable=False, background_color="#1f1f1f",
            )
            self.popup.events.closing += self._on_popup_closing
            self.popup.events.loaded += self._on_popup_loaded
        else:
            try:
                self.popup.resize(w, h)
                self.popup.show()
            except Exception:
                log.exception("popup gösterilemedi")
            place_bottom_right(POPUP_TITLE)
            self._push_state()
        self.popup_visible = True

    def _on_popup_loaded(self):
        set_taskbar_button(POPUP_TITLE, False)
        if os.name == "nt":  # stil değişikliğinin görev çubuğuna yansıması için gizle-göster
            try:
                hwnd = ctypes.windll.user32.FindWindowW(None, POPUP_TITLE)
                if hwnd and self.popup_visible:
                    ctypes.windll.user32.ShowWindow(hwnd, 0)
                    ctypes.windll.user32.ShowWindow(hwnd, 5)
            except Exception:
                pass
        place_bottom_right(POPUP_TITLE)
        self._push_state()

    def hide_popup(self):
        if self.popup is not None:
            try:
                self.popup.hide()
            except Exception:
                pass
        self.popup_visible = False

    def enter_login(self, notify=False):
        self.login_mode = True
        set_taskbar_button(CLAUDE_TITLE, True)
        try:
            self.claude_win.load_url(LOGIN_URL)
            self.claude_win.show()
            self.claude_win.restore()
        except Exception:
            log.exception("giriş penceresi açılamadı")
        if notify:
            self._notify("Limitleri görmek için açılan pencereden Claude hesabına giriş yap.")
        self.wake.set()

    # --- menü
    def _menu_toggle_popup(self, *_):
        try:
            log.info("simgeye tıklandı (popup %s)", "açık" if self.popup_visible else "kapalı")
            if self.popup_visible:
                self.hide_popup()
            else:
                self.show_popup()
        except Exception:
            log.exception("popup açılamadı")

    def _menu_autostart(self, *_):
        try:
            set_autostart(not autostart_enabled())
        except Exception:
            log.exception("başlangıç ayarı değiştirilemedi")

    def _menu_quit(self, *_):
        self.running = False
        self.wake.set()
        try:
            self.icon.stop()
        except Exception:
            pass
        for w in list(webview.windows):
            try:
                w.destroy()
            except Exception:
                pass
        threading.Timer(2.0, lambda: os._exit(0)).start()

    # --- başlat
    def run(self):
        self.icon.run_detached()
        webview.start(
            lambda: threading.Thread(target=self.poll_loop, daemon=True).start(),
            gui="edgechromium", private_mode=False, storage_path=str(DATA_DIR / "webview"),
        )
        self.running = False
        os._exit(0)


def already_running():
    if os.name != "nt":
        return False
    ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\" + APP + "_tek_ornek")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


if __name__ == "__main__":
    if already_running():
        sys.exit(0)
    log.info("başlatıldı")
    if os.name == "nt":
        try:  # Windows bu uygulamayı Python/IDLE ile gruplamasın
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ClaudeLimit.Tray")
        except Exception:
            pass
    try:
        App().run()
    except Exception:
        log.exception("beklenmeyen hata")
        raise
