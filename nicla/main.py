# Controllo strato di palletizzazione vuoto - Arduino Nicla Vision (OpenMV)
#
# Principio: si memorizza un'immagine di riferimento dello strato VUOTO
# ("teach"). A ogni fotogramma si calcola la differenza col riferimento
# dentro la zona di interesse (ROI): se compare una macchia (blob) piu'
# grande di "min_blob_pixels", lo strato NON e' vuoto.
#
# Uscita verso PLC (fail-safe):
#   OUT_PIN alto (3.3 V)  -> strato VUOTO confermato
#   OUT_PIN basso          -> strato NON vuoto, oppure sensore spento/in errore/in teach
#
# Ingressi dal PLC (chiusi a GND = attivi):
#   TEACH_PIN per >= TEACH_HOLD_MS -> memorizza un nuovo riferimento
#   ENABLE_PIN (se "enable_input" = 1) -> controllo abilitato; non attivo = uscita sempre bassa.
#     Appena abilitato serve una conferma fresca di "confirm_frames" fotogrammi.
#
# Interfaccia web (WiFi): immagine dal vivo, parametri, teach, stato uscita.
#   Modo "AP": la Nicla crea la rete AP_SSID -> aprire http://192.168.4.1
#   Modo "STA": si collega alla rete STA_SSID (se fallisce torna in modo AP)
#
# File nella memoria della Nicla: main.py, index.html, config.json, ref.pgm

import sensor, image, time, os, pyb, gc
from pyb import Pin
try:
    import ujson as json
except ImportError:
    import json

# ---------------- RETE ----------------
WIFI_MODE = "AP"                  # "AP" oppure "STA"
AP_SSID = "Nicla-Strato"
AP_PASSWORD = "strato1234"        # almeno 8 caratteri
AP_CHANNEL = 6
STA_SSID = ""                     # rete esistente (solo modo "STA")
STA_PASSWORD = ""
HTTP_PORT = 80

# ---------------- HARDWARE ----------------
OUT_PIN = "GPIO0"                 # uscita verso PLC
TEACH_PIN = "GPIO1"               # ingresso richiesta teach dal PLC (attivo basso)
TEACH_HOLD_MS = 1000
ENABLE_PIN = "GPIO2"              # ingresso "abilita controllo" dal PLC (attivo basso)

REF_PATH = "/ref.pgm"
CFG_PATH = "/config.json"
HTML_PATH = "/index.html"
USE_WATCHDOG = True               # reset automatico se lo script si blocca (False solo con OpenMV IDE)
WATCHDOG_MS = 8000
MAX_CONSECUTIVE_ERRORS = 10       # errori di fila nel ciclo prima di riavviare la scheda
DEBUG_PRINT = False               # stampa lo stato sulla USB a ogni fotogramma

# ---------------- PARAMETRI DI VISIONE (modificabili dalla pagina web) ----------------
DEFAULTS = {
    "roi": [0, 0, 320, 240],      # zona dello strato da controllare (x, y, w, h)
    "diff_threshold": 30,         # differenza di grigio (0-255) considerata "cambiamento"
    "min_blob_pixels": 150,       # area minima (pixel) di un oggetto per dire "non vuoto"
    "confirm_frames": 5,          # fotogrammi consecutivi uguali prima di cambiare l'uscita
    "blur": 1,                    # sfocatura anti-rumore (0 = disattiva)
    "erode": 1,                   # erosione: elimina puntini isolati (0 = disattiva)
    "jpeg_quality": 50,           # qualita' immagine inviata alla pagina web
    "light_comp": 1,              # compensazione luminosita' (il GC2145 non blocca l'esposizione)
    "enable_input": 0,            # 1 = l'uscita puo' andare alta solo con ENABLE_PIN attivo
}
LIMITS = {
    "enable_input": (0, 1),
    "light_comp": (0, 1),
    "diff_threshold": (1, 255),
    "min_blob_pixels": (10, 76800),   # valori piu' bassi fanno contare il rumore come oggetti
    "confirm_frames": (1, 100),
    "blur": (0, 4),
    "erode": (0, 4),
    "jpeg_quality": (10, 95),
}
# ------------------------------------------------------------------------------------

led_r, led_g, led_b = pyb.LED(1), pyb.LED(2), pyb.LED(3)
out = Pin(OUT_PIN, Pin.OUT_PP)
out.low()                         # fail-safe: all'avvio "non confermato vuoto"
# Sulla Nicla Vision GPIO1..3 hanno pull-up sulla scheda: il teach e' ATTIVO BASSO
# (contatto pulito / rele' / pulsante che chiude TEACH_PIN verso GND).
teach_in = Pin(TEACH_PIN, Pin.IN, Pin.PULL_UP)
# Abilitazione dal PLC (es. greca ferma in posizione): chiusa a GND = controllo abilitato.
# Scollegata = NON abilitata (fail-safe: l'uscita resta bassa).
enable_in = Pin(ENABLE_PIN, Pin.IN, Pin.PULL_UP)


def log(*a):
    print(*a)


def leds(r, g, b):
    led_r.on() if r else led_r.off()
    led_g.on() if g else led_g.off()
    led_b.on() if b else led_b.off()


def file_exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


# ---------------- CAMERA ----------------
sensor.reset()
sensor.set_pixformat(sensor.GRAYSCALE)
sensor.set_framesize(sensor.QVGA)
sensor.skip_frames(time=2000)
# Per il confronto col riferimento l'immagine deve essere stabile: si bloccano i
# controlli automatici (il GC2145 della Nicla non li supporta tutti: si ignora l'errore).
for _f in (sensor.set_auto_gain, sensor.set_auto_exposure, sensor.set_auto_whitebal):
    try:
        _f(False)
    except (RuntimeError, OSError):
        pass

W, H = sensor.width(), sensor.height()
ref = sensor.alloc_extra_fb(W, H, sensor.GRAYSCALE)    # riferimento strato vuoto
work = sensor.alloc_extra_fb(W, H, sensor.GRAYSCALE)   # immagine di lavoro (differenza)


# ---------------- CONFIGURAZIONE ----------------
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def sanitize(src, base):
    """Unisce src su base, controllando tipi e limiti. Ritorna un nuovo dict."""
    cfg = dict(base)
    for k, (lo, hi) in LIMITS.items():
        if k in src:
            try:
                cfg[k] = clamp(int(src[k]), lo, hi)
            except (TypeError, ValueError):
                pass
    if "roi" in src:
        try:
            x, y, w, h = [int(v) for v in src["roi"]]
            x = clamp(x, 0, W - 8)
            y = clamp(y, 0, H - 8)
            w = clamp(w, 8, W - x)
            h = clamp(h, 8, H - y)
            cfg["roi"] = [x, y, w, h]
        except (TypeError, ValueError):
            pass
    return cfg


def load_cfg():
    try:
        with open(CFG_PATH) as f:
            return sanitize(json.loads(f.read()), DEFAULTS)
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_cfg(c):
    with open(CFG_PATH, "w") as f:
        f.write(json.dumps(c))


cfg = load_cfg()


# ---------------- ACQUISIZIONE / TEACH ----------------
def capture():
    """Scatta un fotogramma, lo copia in 'work' e lo sfoca. Ritorna l'immagine originale."""
    raw = sensor.snapshot()
    work.replace(raw)
    if cfg["blur"]:
        work.gaussian(cfg["blur"])
    return raw


def normalize():
    """Porta la luminosita' di 'work' a quella del riferimento.

    Il sensore della Nicla regola l'esposizione da solo e non si puo' bloccare: senza
    questa correzione tutta l'immagine risulterebbe "diversa" dal riferimento quando la
    camera schiarisce o scurisce. Si usa la mediana della ROI (robusta agli oggetti).
    Ritorna il fattore applicato.
    """
    if not cfg["light_comp"]:
        return 1.0
    roi = cfg["roi"]
    cm = work.get_statistics(roi=roi).median()
    rm = ref.get_statistics(roi=roi).median()
    if cm < 4 or rm < 4:
        return 1.0
    k = clamp(rm / cm, 0.33, 3.0)
    if abs(k - 1.0) > 0.02:
        work.gamma_corr(gamma=1.0, contrast=k, brightness=0.0)
    return k


def teach():
    # Media di alcuni fotogrammi per un riferimento meno rumoroso.
    leds(0, 0, 1)
    out.low()
    capture()
    ref.replace(work)
    for _ in range(7):
        if wdt:
            wdt.feed()
        capture()
        ref.blend(work, alpha=128)
    ref.save(REF_PATH)
    log("TEACH: riferimento salvato in", REF_PATH)
    leds(0, 0, 0)


wdt = None
has_ref = file_exists(REF_PATH)
if has_ref:
    ref.replace(REF_PATH)
    log("Riferimento caricato da", REF_PATH)


# ---------------- WIFI ----------------
def wifi_start():
    import network
    if WIFI_MODE == "STA" and STA_SSID:
        w = network.WLAN(network.STA_IF)
        w.active(True)
        w.connect(STA_SSID, STA_PASSWORD)
        t0 = time.ticks_ms()
        while not w.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < 15000:
            led_b.toggle()
            pyb.delay(200)
        led_b.off()
        if w.isconnected():
            return w.ifconfig()[0], "STA " + STA_SSID
        log("WiFi: connessione a", STA_SSID, "fallita, avvio Access Point")
        w.active(False)
    w = network.WLAN(network.AP_IF)
    w.config(essid=AP_SSID, password=AP_PASSWORD, channel=AP_CHANNEL)
    w.active(True)
    return w.ifconfig()[0], "AP " + AP_SSID


srv = None
ip, net_name = "", "nessuna"
try:
    import socket
    ip, net_name = wifi_start()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("", HTTP_PORT))
    srv.listen(4)
    srv.setblocking(False)
    log("Interfaccia web: http://%s/  (rete %s)" % (ip, net_name))
except Exception as e:
    # Senza WiFi il controllo continua a funzionare (solo senza pagina web).
    log("WiFi/server web non disponibile:", e)
    srv = None


# ---------------- STATO ----------------
state_empty = False               # stato confermato (quello sull'uscita)
frame_empty = False
streak = 0
teach_since = None
teach_pending = False
teach_count = 0
last_blobs = []
fps = 0.0
frame_no = 0
raw = None
checking = True                   # controllo abilitato (sempre, se enable_input = 0)
light_k = 1.0                     # fattore di compensazione luminosita' applicato
diff_p99 = 0                      # differenza tipica nella ROI (99 percentile): guida per la soglia
last_error = ""
last_error_ms = 0
error_count = 0
consecutive_errors = 0


def status():
    return {
        "empty": state_empty,
        "frame_empty": frame_empty,
        "out": out.value(),
        "streak": streak,
        "blobs": [list(b.rect()) + [b.pixels()] for b in last_blobs[:20]],
        "n_blobs": len(last_blobs),
        "fps": round(fps, 1),
        "frame": frame_no,
        "has_ref": has_ref,
        "teaching": teach_pending,
        "teach_count": teach_count,
        "w": W, "h": H,
        "ip": ip, "net": net_name,
        "mem": gc.mem_free(),
        "uptime": time.ticks_ms() // 1000,
        "error": last_error,
        "error_age": (time.ticks_diff(time.ticks_ms(), last_error_ms) // 1000) if last_error else -1,
        "error_count": error_count,
        "enable_mode": cfg["enable_input"],
        "enable_pin": enable_in.value() == 0,
        "checking": checking,
        "light_k": round(light_k, 2),
        "diff_p99": diff_p99,
    }


# ---------------- SERVER HTTP ----------------
def send_head(cl, code, ctype, length, extra=""):
    cl.sendall(("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                "Cache-Control: no-store\r\nConnection: close\r\n%s\r\n")
               % (code, ctype, length, extra))


def send_json(cl, obj, code="200 OK"):
    data = json.dumps(obj)
    send_head(cl, code, "application/json", len(data))
    cl.sendall(data)


def send_file(cl, path, ctype):
    try:
        size = os.stat(path)[6]
    except OSError:
        send_json(cl, {"error": "file mancante: " + path}, "404 Not Found")
        return
    send_head(cl, "200 OK", ctype, size)
    buf = bytearray(1024)
    with open(path, "rb") as f:
        while True:
            n = f.readinto(buf)
            if not n:
                break
            cl.sendall(buf if n == len(buf) else buf[:n])


def send_frame(cl, view, raw):
    src = ref if view == "ref" else work if (view == "diff" or raw is None) else raw
    gc.collect()
    try:
        jpg = src.compressed(quality=cfg["jpeg_quality"])
    except MemoryError:
        # RAM insufficiente per questa qualita': si riprova a qualita' bassa.
        gc.collect()
        try:
            jpg = src.compressed(quality=15)
        except MemoryError:
            send_json(cl, {"error": "memoria insufficiente"}, "503 Service Unavailable")
            return
    send_head(cl, "200 OK", "image/jpeg", jpg.size(),
              "X-Status: %s\r\n" % json.dumps(status()))
    cl.sendall(jpg)
    del jpg


def read_request(cl):
    # Timeout breve: i browser aprono connessioni "di riserva" senza inviare nulla
    # e non devono rallentare il controllo.
    cl.settimeout(0.5)
    req = b""
    while b"\r\n\r\n" not in req:
        chunk = cl.recv(512)
        if not chunk:
            break
        req += chunk
        if len(req) > 8192:
            break
    head, _, body = req.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    parts = lines[0].split(b" ")
    if len(parts) < 2:
        return None, None, None, None
    method, target = parts[0].decode(), parts[1].decode()
    clen = 0
    for ln in lines[1:]:
        if ln.lower().startswith(b"content-length:"):
            clen = int(ln.split(b":", 1)[1].strip())
    while len(body) < clen:
        chunk = cl.recv(clen - len(body))
        if not chunk:
            break
        body += chunk
    cl.settimeout(2)                   # per l'invio della risposta
    path, _, query = target.partition("?")
    q = {}
    for kv in query.split("&"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            q[k] = v
    return method, path, q, body


def handle(cl, raw):
    global cfg, teach_pending
    method, path, q, body = read_request(cl)
    if method is None:
        return
    if path == "/" or path == "/index.html":
        send_file(cl, HTML_PATH, "text/html; charset=utf-8")
    elif path == "/frame.jpg":
        send_frame(cl, q.get("v", "cam"), raw)
    elif path == "/status":
        send_json(cl, status())
    elif path == "/config" and method == "GET":
        send_json(cl, {"cfg": cfg, "defaults": DEFAULTS, "limits": LIMITS})
    elif path == "/config" and method == "POST":
        try:
            new = sanitize(json.loads(body), cfg)
        except ValueError:
            send_json(cl, {"error": "JSON non valido"}, "400 Bad Request")
            return
        reteach = new["blur"] != cfg["blur"]
        cfg = new
        try:
            save_cfg(cfg)
        except OSError as e:
            log("Config non salvata su flash:", e)   # resta comunque applicata
        log("Config salvata:", cfg)
        send_json(cl, {"cfg": cfg, "reteach_suggested": reteach})
    elif path == "/teach" and method == "POST":
        teach_pending = True
        send_json(cl, {"ok": True})
    else:
        send_json(cl, {"error": "non trovato"}, "404 Not Found")


def serve(raw):
    if srv is None:
        return
    t0 = time.ticks_ms()
    for _ in range(4):                 # al massimo 4 richieste per fotogramma
        if time.ticks_diff(time.ticks_ms(), t0) > 1000:
            return                     # il controllo dello strato ha la precedenza
        if wdt:
            wdt.feed()
        try:
            cl, _addr = srv.accept()
        except OSError:
            return
        try:
            handle(cl, raw)
        except Exception as e:
            log("HTTP errore:", e)
        finally:
            cl.close()
        gc.collect()


# ---------------- AVVIO ----------------
if not has_ref:
    # Nessun riferimento: 5 s di lampeggio blu, poi teach automatico.
    log("Nessun riferimento: teach automatico tra 5 s (strato VUOTO davanti!)")
    for _ in range(10):
        led_b.toggle()
        pyb.delay(500)
    teach()
    has_ref = True
    teach_count += 1

if USE_WATCHDOG:
    from machine import WDT
    wdt = WDT(timeout=WATCHDOG_MS)

clock = time.clock()


def step():
    """Un ciclo di controllo: teach se richiesto, acquisizione, rilevamento, uscita."""
    global teach_since, teach_pending, teach_count, has_ref, state_empty, streak
    global raw, last_blobs, frame_empty, frame_no, fps, light_k, diff_p99, checking

    # --- richiesta teach dal PLC (pin) ---
    if teach_in.value() == 0:
        if teach_since is None:
            teach_since = time.ticks_ms()
        elif time.ticks_diff(time.ticks_ms(), teach_since) >= TEACH_HOLD_MS:
            teach_pending = True
            while teach_in.value() == 0:      # attende il rilascio del segnale
                if wdt:
                    wdt.feed()
                pyb.delay(20)
            teach_since = None
    else:
        teach_since = None

    # --- richiesta teach (pin o pagina web) ---
    if teach_pending:
        teach()
        has_ref = True
        teach_count += 1
        teach_pending = False
        state_empty, streak = False, 0

    # --- rilevamento ---
    raw = capture()
    light_k = normalize()                             # compensa l'esposizione automatica
    work.difference(ref)                              # |frame - riferimento|
    diff_p99 = work.get_histogram(roi=cfg["roi"]).get_percentile(0.99).value()
    work.binary([(cfg["diff_threshold"], 255)])       # pixel cambiati -> bianco
    if cfg["erode"]:
        work.erode(cfg["erode"])                      # elimina puntini di rumore
    mp = cfg["min_blob_pixels"]
    last_blobs = work.find_blobs([(128, 255)], roi=cfg["roi"],
                                 pixels_threshold=mp, area_threshold=mp, merge=True)
    frame_empty = len(last_blobs) == 0
    frame_no += 1

    # --- abilitazione dal PLC ---
    active = (not cfg["enable_input"]) or enable_in.value() == 0
    if active and not checking:
        # Appena abilitato si riparte da "non vuoto": serve una conferma
        # fresca di confirm_frames fotogrammi, mai un esito vecchio.
        state_empty, streak = False, 0
    checking = active

    # --- conferma asimmetrica (lato sicuro) ---
    # Un oggetto visto toglie SUBITO il via libera; per tornare "vuoto" servono
    # confirm_frames fotogrammi vuoti consecutivi.
    if not frame_empty:
        state_empty, streak = False, 0
    elif not state_empty:
        streak += 1
        if streak >= cfg["confirm_frames"]:
            state_empty, streak = True, 0
    else:
        streak = 0

    if not checking:
        out.low()                                     # non abilitato: mai via libera
        leds(0, 0, 0)
    elif state_empty:
        out.high()
        leds(0, 1, 0)
    else:
        out.low()
        leds(1, 0, 0)

    fps = clock.fps()
    if DEBUG_PRINT:
        print("VUOTO" if state_empty else "NON VUOTO", "oggetti:", len(last_blobs),
              "fps: %.1f" % fps)


def on_error(e):
    """Un errore nel ciclo non deve fermare il sensore: uscita bassa, si registra e si riprova."""
    global last_error, last_error_ms, error_count, consecutive_errors
    global state_empty, streak, last_blobs, frame_empty
    out.low()                                         # fail-safe
    leds(1, 0, 1)
    state_empty, streak, frame_empty = False, 0, False
    last_blobs = []
    gc.collect()
    if isinstance(e, MemoryError):
        last_error = ("Memoria esaurita: l'immagine differenza e' troppo rumorosa. "
                      "Alza 'Soglia differenza' o 'Area minima', oppure attiva 'Erosione'.")
    else:
        last_error = "%s: %s" % (type(e).__name__, e)
    last_error_ms = time.ticks_ms()
    error_count += 1
    consecutive_errors += 1
    log("ERRORE (%d di fila):" % consecutive_errors, last_error)
    if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
        log("Troppi errori di fila: riavvio della scheda")
        pyb.delay(200)
        import machine
        machine.reset()
    pyb.delay(50)


# ---------------- CICLO PRINCIPALE ----------------
while True:
    clock.tick()
    if wdt:
        wdt.feed()
    try:
        step()
        consecutive_errors = 0
    except Exception as e:
        on_error(e)
    # --- pagina web (anche dopo un errore, cosi' la pagina lo mostra) ---
    serve(raw)
