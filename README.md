# Sensore-Visione – controllo strato di palletizzazione vuoto

Arduino **Nicla Vision** (firmware OpenMV 4.3.3) che verifica che uno strato di
palletizzazione sia vuoto (nessun barattolo né altro oggetto) e lo segnala al PLC
con un'uscita digitale. La scheda lavora da sola: il PC serve solo per caricare
lo script e per il debug.

## Come funziona

1. **Teach**: con lo strato **vuoto** davanti alla camera si salva un'immagine di
   riferimento (`/ref.pgm` nella memoria della Nicla).
2. A ogni fotogramma (~10 fps) si confronta l'immagine con il riferimento dentro la
   zona controllata (ROI). Se compare una zona cambiata più grande dell'area minima,
   lo strato è **non vuoto**.
3. Un oggetto toglie il via libera **subito** (al primo fotogramma); per tornare
   "vuoto" servono "Fotogrammi di conferma" fotogrammi vuoti consecutivi.

## Segnali

| Pin Nicla | Direzione | Significato |
|-----------|-----------|-------------|
| `GPIO0`   | uscita    | **Alto (3,3 V) = strato VUOTO, via libera**. Basso = non vuoto, controllo non abilitato, sensore spento/bloccato/in teach (fail-safe) |
| `GPIO1`   | ingresso  | Chiuso a **GND** per ≥ 1 s = nuovo teach |
| `GPIO2`   | ingresso  | **Abilita controllo** (se attivato nella pagina web): chiuso a GND = abilitato. Aperto/scollegato = uscita sempre bassa |
| `GND`     | –         | massa comune |

Gli ingressi sono attivi bassi perché la scheda ha pull-up su GPIO1–3.

LED: **verde** = vuoto, **rosso** = non vuoto, **spento** = in attesa di abilitazione,
**blu** = teach in corso (blu lampeggiante = nessun riferimento, teach automatico tra 5 s),
**viola** = errore.

### Uso con la greca (abilitazione dal PLC)

Per fermare il ritorno della greca se è rimasto un barattolo:

1. Attiva **"Usa ingresso abilitazione (GPIO2)"** nella pagina web e salva.
2. Acquisisci il riferimento con la greca **ferma nella sua posizione** e il nastro vuoto
   (anche da PLC, chiudendo GPIO1 in quel momento).
3. In ciclo: greca ferma → il PLC chiude GPIO2 → la Nicla controlla. Appena abilitata
   riparte sempre da "non vuoto" e dà via libera solo dopo "Fotogrammi di conferma"
   fotogrammi vuoti (con 3 ≈ 0,3 s).
4. Il PLC fa tornare la greca **solo se GPIO0 è alto**; altrimenti ferma e dà allarme.
   Il PLC apre GPIO2 prima che la greca si muova (con la greca in movimento il confronto
   non è valido).

Impostazioni consigliate per il nastro modulare: Sfocatura **2** (il motivo del nastro
sparisce), Area minima **30–40 px** (un tappo metallico visto in parte vale ~60 px),
ROI solo sul nastro tra le guide. Serve una luce stabile sopra l'area che faccia
brillare i tappi: il vetro trasparente da solo si vede poco.

### Collegamento a un PLC a 24 V

I pin della Nicla sono a **3,3 V**: **non collegarli direttamente** a ingressi/uscite 24 V.

- **Uscita → PLC**: GPIO0 pilota un modulo relè o un optoisolatore a 3,3 V
  (ingresso compatibile 3,3 V, es. modulo optoisolato PC817) il cui contatto/transistor
  porta i 24 V all'ingresso del PLC.
- **PLC → teach / abilitazione**: un'uscita del PLC eccita un relè (o optoisolatore) il
  cui contatto chiude GPIO1 (teach) o GPIO2 (abilitazione) verso GND della Nicla.
  Per il teach va bene anche un pulsante a GND.

## Installazione

1. Collega la Nicla via USB: compare come unità disco (es. `D:`).
2. Copia sull'unità [nicla/main.py](nicla/main.py) (sovrascrive l'esempio) e
   [nicla/index.html](nicla/index.html).
3. Espelli l'unità da Windows e premi reset (o scollega/ricollega).
4. **Al primo avvio** non c'è riferimento: entro 5 s (LED blu lampeggiante) metti lo
   strato vuoto davanti alla camera → il riferimento viene salvato. Puoi comunque
   rifarlo subito dalla pagina web.

## Come fare una prova

1. **Fissa la camera** (staffa, morsetto, nastro): non deve essere tenuta in mano né
   appesa al cavo. Anche uno spostamento di pochi millimetri rende "diversa" tutta
   l'immagine.
2. Mettila ad almeno **30–40 cm** dalla superficie: più vicino è sfocata.
3. Con la superficie vuota premi **Acquisisci riferimento**.
4. Guarda **Differenza tipica**: con la scena vuota deve restare bassa (indicativamente
   sotto 20–25). Imposta la **Soglia differenza** circa 15 sopra quel valore.
5. Metti un oggetto: deve comparire il riquadro rosso e, dopo mezzo secondo,
   "STRATO NON VUOTO". Se l'oggetto non viene visto, abbassa soglia o area minima.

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
| Fotogrammi di conferma | Fotogrammi vuoti consecutivi prima di dare via libera (5 ≈ 0,5 s). Un oggetto toglie il via libera subito. |
| Usa ingresso abilitazione | Se attivo, via libera solo con GPIO2 chiuso a GND (vedi "Uso con la greca"). |
| Sfocatura / Erosione | Riducono il rumore. Dopo aver cambiato la sfocatura rifai il riferimento. |

I valori predefiniti sono in `DEFAULTS` in `main.py`. In testa al file restano anche
le impostazioni di rete e `USE_WATCHDOG` (attivo: se lo script si blocca per più di 8 s
la scheda si riavvia; mettilo a `False` solo se usi OpenMV IDE).

## Errori

Un errore durante il controllo (es. memoria esaurita perché con soglia troppo bassa il
rumore genera migliaia di "oggetti") non ferma il sensore: l'uscita va bassa, il LED
diventa viola, la pagina web mostra l'errore in rosso sotto l'indicatore d'uscita e il
controllo riprende al fotogramma successivo. Dopo 10 errori di fila la scheda si riavvia
da sola (parametri e riferimento restano salvati).

## Limiti da tenere presenti

- Il confronto con il riferimento richiede **camera fissa e luce stabile**. Luce
  naturale da finestre, ombre di operatori o carrelli possono dare falsi "non vuoto"
  (lato sicuro). Conviene un'illuminazione dedicata e rifare il teach se cambia.
- Il fondo (pallet/interfalda) deve presentarsi sempre uguale: se cambia tipo di
  interfalda o di pallet, rifare il teach.
- I file scritti dalla Nicla (`config.json`, `ref.pgm`) compaiono nell'unità di Windows
  solo dopo aver scollegato e ricollegato la scheda. Non copiare file mentre la Nicla sta
  salvando, e dopo ogni copia espelli l'unità e resetta.
- Il sensore GC2145 della Nicla non permette di bloccare tutti i controlli automatici
  di esposizione: per questo serve la luce stabile.
