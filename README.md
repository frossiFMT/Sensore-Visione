# Sensore-Visione – controllo strato di palletizzazione vuoto

Arduino **Nicla Vision** (firmware OpenMV 4.3.3) che verifica che uno strato di
palletizzazione sia vuoto (nessun barattolo né altro oggetto) e lo segnala al PLC
con un'uscita digitale. La scheda lavora da sola: il PC serve solo per caricare
lo script e per il debug.

## Come funziona

1. **Teach**: con lo strato **vuoto** davanti alla camera si salva un'immagine di
   riferimento (`/ref.pgm` nella memoria della Nicla).
2. A ogni fotogramma (~11 fps) si confronta l'immagine con il riferimento dentro la
   zona `ROI`. Se compare una zona cambiata più grande di `MIN_BLOB_PIXELS`, lo
   strato è **non vuoto**.
3. L'esito cambia solo dopo `CONFIRM_FRAMES` fotogrammi concordi (anti-sfarfallio).

## Segnali

| Pin Nicla | Direzione | Significato |
|-----------|-----------|-------------|
| `GPIO0`   | uscita    | **Alto (3,3 V) = strato VUOTO**. Basso = non vuoto, oppure sensore spento/bloccato/in teach (fail-safe) |
| `GPIO1`   | ingresso  | Chiuso a **GND** per ≥ 1 s = nuovo teach (attivo basso: la scheda ha un pull-up su GPIO1–3) |
| `GND`     | –         | massa comune |

LED: **verde** = vuoto, **rosso** = non vuoto, **blu** = teach in corso
(blu lampeggiante = nessun riferimento, teach automatico tra 5 s).

### Collegamento a un PLC a 24 V

I pin della Nicla sono a **3,3 V**: **non collegarli direttamente** a ingressi/uscite 24 V.

- **Uscita → PLC**: GPIO0 pilota un modulo relè o un optoisolatore a 3,3 V
  (ingresso compatibile 3,3 V, es. modulo optoisolato PC817) il cui contatto/transistor
  porta i 24 V all'ingresso del PLC.
- **PLC → teach**: un'uscita del PLC eccita un relè (o optoisolatore) il cui contatto
  chiude GPIO1 verso GND della Nicla. In alternativa un pulsante a GND.

## Installazione

1. Collega la Nicla via USB: compare come unità disco (es. `D:`).
2. Copia [nicla/main.py](nicla/main.py) sull'unità come `main.py` (sovrascrive l'esempio).
3. Espelli l'unità da Windows e premi reset (o scollega/ricollega).
4. **Al primo avvio** non c'è riferimento: entro 5 s (LED blu lampeggiante) metti lo
   strato vuoto davanti alla camera → il riferimento viene salvato.

Per rifare il teach: chiudi GPIO1 a GND per 1 s, oppure cancella `ref.pgm`
dall'unità e resetta.

## Taratura (in testa a `main.py`)

| Parametro | Uso |
|-----------|-----|
| `ROI` | Rettangolo `(x, y, w, h)` dell'immagine 320×240 che contiene solo lo strato. Escludere bordi macchina, persone che passano, zone con riflessi. |
| `DIFF_THRESHOLD` | Più alto = meno sensibile a ombre/variazioni di luce, ma rischia di non vedere barattoli di colore simile al fondo. |
| `MIN_BLOB_PIXELS` | Area minima di un oggetto. Va sotto l'area di **un barattolo** nel punto più lontano dalla camera (con la vista inclinata i barattoli lontani appaiono più piccoli). |
| `CONFIRM_FRAMES` | Fotogrammi concordi prima di cambiare uscita (5 ≈ 0,5 s). |
| `USE_WATCHDOG` | `True` in produzione: se lo script si blocca la scheda si resetta (l'uscita torna bassa). Lasciare `False` mentre si usa OpenMV IDE. |

Per vedere l'immagine e i riquadri degli oggetti rilevati usa **OpenMV IDE**
(il frame mostrato è l'immagine differenza: bianco = cambiato rispetto al riferimento).

## Limiti da tenere presenti

- Il confronto con il riferimento richiede **camera fissa e luce stabile**. Luce
  naturale da finestre, ombre di operatori o carrelli possono dare falsi "non vuoto"
  (lato sicuro). Conviene un'illuminazione dedicata e rifare il teach se cambia.
- Il fondo (pallet/interfalda) deve presentarsi sempre uguale: se cambia tipo di
  interfalda o di pallet, rifare il teach.
- Il sensore GC2145 della Nicla non permette di bloccare tutti i controlli automatici
  di esposizione: per questo serve la luce stabile.
