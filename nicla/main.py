# Controllo strato di palletizzazione vuoto - Arduino Nicla Vision (OpenMV)
#
# Principio: si memorizza un'immagine di riferimento dello strato VUOTO
# ("teach"). A ogni fotogramma si calcola la differenza col riferimento
# dentro la zona di interesse (ROI): se compare una macchia (blob) piu'
# grande di MIN_BLOB_PIXELS, lo strato NON e' vuoto.
#
# Uscita verso PLC (fail-safe):
#   OUT_PIN alto (3.3 V)  -> strato VUOTO confermato
#   OUT_PIN basso          -> strato NON vuoto, oppure sensore spento/in errore
#
# Ingresso dal PLC:
#   TEACH_PIN chiuso a GND per >= TEACH_HOLD_MS -> memorizza un nuovo riferimento
#   (da dare SOLO con lo strato vuoto davanti alla camera).

import sensor, image, time, os, pyb
from pyb import Pin

# ---------------- CONFIGURAZIONE ----------------
FRAME_SIZE = sensor.QVGA          # 320x240
ROI = (0, 0, 320, 240)            # (x, y, w, h) zona dello strato da controllare
DIFF_THRESHOLD = 30               # differenza di grigio (0-255) considerata "cambiamento"
MIN_BLOB_PIXELS = 150             # area minima (pixel) di un oggetto per dire "non vuoto"
CONFIRM_FRAMES = 5                # fotogrammi consecutivi uguali prima di cambiare l'uscita
BLUR = 1                          # sfocatura anti-rumore (0 = disattiva)

OUT_PIN = "GPIO0"                 # uscita verso PLC
TEACH_PIN = "GPIO1"               # ingresso richiesta teach dal PLC
TEACH_HOLD_MS = 1000

REF_PATH = "/ref.pgm"             # riferimento salvato nella memoria della Nicla
USE_WATCHDOG = False              # True in produzione: reset automatico se lo script si blocca
DEBUG_PRINT = True                # stampa lo stato sulla USB (OpenMV IDE / terminale seriale)
# ------------------------------------------------

led_r, led_g, led_b = pyb.LED(1), pyb.LED(2), pyb.LED(3)
out = Pin(OUT_PIN, Pin.OUT_PP)
out.low()                         # fail-safe: all'avvio "non confermato vuoto"
# Sulla Nicla Vision GPIO1..3 hanno pull-up sulla scheda: il teach e' ATTIVO BASSO
# (contatto pulito / relè / pulsante che chiude TEACH_PIN verso GND).
teach_in = Pin(TEACH_PIN, Pin.IN, Pin.PULL_UP)


def teach_requested():
    return teach_in.value() == 0


def leds(r, g, b):
    led_r.on() if r else led_r.off()
    led_g.on() if g else led_g.off()
    led_b.on() if b else led_b.off()


sensor.reset()
sensor.set_pixformat(sensor.GRAYSCALE)
sensor.set_framesize(FRAME_SIZE)
sensor.skip_frames(time=2000)
# Per il confronto col riferimento l'immagine deve essere stabile:
# si bloccano guadagno ed esposizione dopo l'assestamento.
# (Il sensore GC2145 della Nicla non supporta tutti i controlli: si ignora l'errore.)
for _f in (sensor.set_auto_gain, sensor.set_auto_exposure, sensor.set_auto_whitebal):
    try:
        _f(False)
    except (RuntimeError, OSError):
        pass

W, H = sensor.width(), sensor.height()
ref = sensor.alloc_extra_fb(W, H, sensor.GRAYSCALE)


def file_exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def grab():
    img = sensor.snapshot()
    if BLUR:
        img.gaussian(BLUR)
    return img


def teach():
    # Media di alcuni fotogrammi per un riferimento meno rumoroso.
    leds(0, 0, 1)
    out.low()
    ref.replace(grab())
    for _ in range(7):
        ref.blend(grab(), alpha=128)
    ref.save(REF_PATH)
    os.sync() if hasattr(os, "sync") else None
    if DEBUG_PRINT:
        print("TEACH: riferimento salvato in", REF_PATH)
    leds(0, 0, 0)


if file_exists(REF_PATH):
    ref.replace(REF_PATH)
    if DEBUG_PRINT:
        print("Riferimento caricato da", REF_PATH)
else:
    # Nessun riferimento: 5 s di lampeggio blu, poi teach automatico.
    if DEBUG_PRINT:
        print("Nessun riferimento: teach automatico tra 5 s (strato VUOTO davanti!)")
    for _ in range(10):
        led_b.toggle()
        pyb.delay(500)
    teach()

wdt = None
if USE_WATCHDOG:
    from machine import WDT
    wdt = WDT(timeout=5000)

state_empty = False               # stato confermato (quello sull'uscita)
streak = 0
teach_since = None
clock = time.clock()

while True:
    clock.tick()
    if wdt:
        wdt.feed()

    # --- richiesta teach dal PLC ---
    if teach_requested():
        if teach_since is None:
            teach_since = time.ticks_ms()
        elif time.ticks_diff(time.ticks_ms(), teach_since) >= TEACH_HOLD_MS:
            teach()
            state_empty, streak = False, 0
            while teach_requested():      # attende il rilascio del segnale
                if wdt:
                    wdt.feed()
                pyb.delay(20)
            teach_since = None
            continue
    else:
        teach_since = None

    # --- rilevamento ---
    img = grab()
    img.difference(ref)                               # |frame - riferimento|
    img.binary([(DIFF_THRESHOLD, 255)])               # pixel cambiati -> bianco
    img.erode(1)                                      # elimina puntini di rumore
    blobs = img.find_blobs([(128, 255)], roi=ROI,
                           pixels_threshold=MIN_BLOB_PIXELS,
                           area_threshold=MIN_BLOB_PIXELS, merge=True)

    frame_empty = len(blobs) == 0

    # --- conferma su piu' fotogrammi (anti-sfarfallio) ---
    if frame_empty != state_empty:
        streak += 1
        if streak >= CONFIRM_FRAMES:
            state_empty, streak = frame_empty, 0
    else:
        streak = 0

    if state_empty:
        out.high()
        leds(0, 1, 0)
    else:
        out.low()
        leds(1, 0, 0)

    # --- debug visivo (OpenMV IDE) ---
    img.draw_rectangle(ROI, color=128)
    for b in blobs:
        img.draw_rectangle(b.rect(), color=255)
    if DEBUG_PRINT:
        print("VUOTO" if state_empty else "NON VUOTO",
              "oggetti:", len(blobs),
              "max_px:", max([b.pixels() for b in blobs]) if blobs else 0,
              "fps: %.1f" % clock.fps())
