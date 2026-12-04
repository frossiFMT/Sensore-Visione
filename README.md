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
2. Copia sull'unità [nicla/main.py](nicla/main.py) (sovrascrive l'esempio) e
   [nicla/index.html](nicla/index.html).
3. Espelli l'unità da Windows e premi reset (o scollega/ricollega).
4. **Al primo avvio** non c'è riferimento: entro 5 s (LED blu lampeggiante) metti lo
   strato vuoto davanti alla camera → il riferimento viene salvato. Puoi comunque
   rifarlo subito dalla pagina web.

## Interfaccia web

La Nicla crea una sua rete WiFi (nessun collegamento alla rete di stabilimento):

- Rete: **`Nicla-Strato`**, password **`strato1234`** (cambiale in testa a `main.py`:
  `AP_SSID`, `AP_PASSWORD`)
- Indirizzo: **http://192.168.4.1**

In alternativa, con `WIFI_MODE = "STA"` e `STA_SSID`/`STA_PASSWORD`, la Nicla si collega
a una rete esistente (l'IP viene stampato sulla USB all'avvio); se non riesce entro 15 s
torna a creare la sua rete.

La pagina mostra:

- **Uscita verso PLC**: lampada verde "STRATO VUOTO" / rossa "STRATO NON VUOTO" e stato
  del pin GPIO0 (ALTO/BASSO), con il conteggio dei fotogrammi di conferma quando sta
  cambiando stato.
- **Immagine dal vivo** con zona controllata (giallo) e oggetti rilevati (rosso, con area
  in pixel). Viste: *Camera*, *Differenza* (bianco = diverso dal riferimento),
  *Riferimento* (l'immagine dello strato vuoto memorizzata).
- **Disegna zona**: trascina sull'immagine per impostare la ROI, poi *Salva*.
- **Parametri di visione**: modificabili con cursori, salvati in `config.json` sulla
  Nicla e applicati subito (restano dopo un riavvio).
- **Acquisisci riferimento**: avvia il teach (chiede conferma che lo strato sia vuoto).

Chiunque sia collegato alla rete WiFi della Nicla può cambiare i parametri: usa una
password robusta.

Per rifare il teach senza pagina web: chiudi GPIO1 a GND per 1 s, oppure cancella
`ref.pgm` dall'unità e resetta.

## Parametri di visione

| Parametro | Uso |
|-----------|-----|
| Zona controllata (ROI) | Rettangolo dell'immagine 320×240 che contiene solo lo strato. Escludere bordi macchina, persone che passano, zone con riflessi. |
| Soglia differenza | Più alta = meno sensibile a ombre/variazioni di luce, ma rischia di non vedere barattoli di colore simile al fondo. |
| Area minima oggetto | Va sotto l'area di **un barattolo** nel punto più lontano dalla camera (con la vista inclinata i barattoli lontani appaiono più piccoli). La pagina mostra l'area di ogni oggetto rilevato: usala per tarare. |
| Fotogrammi di conferma | Fotogrammi concordi prima di cambiare uscita (5 ≈ 0,5 s). |
| Sfocatura / Erosione | Riducono il rumore. Dopo aver cambiato la sfocatura rifai il riferimento. |

I valori predefiniti sono in `DEFAULTS` in `main.py`. In testa al file restano anche
`USE_WATCHDOG` (`True` in produzione: se lo script si blocca la scheda si resetta e
l'uscita torna bassa) e le impostazioni di rete.

## Limiti da tenere presenti

- Il confronto con il riferimento richiede **camera fissa e luce stabile**. Luce
  naturale da finestre, ombre di operatori o carrelli possono dare falsi "non vuoto"
  (lato sicuro). Conviene un'illuminazione dedicata e rifare il teach se cambia.
- Il fondo (pallet/interfalda) deve presentarsi sempre uguale: se cambia tipo di
  interfalda o di pallet, rifare il teach.
- Il sensore GC2145 della Nicla non permette di bloccare tutti i controlli automatici
  di esposizione: per questo serve la luce stabile.
