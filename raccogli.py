"""Osservatorio treni: raccoglie i passaggi Trenord a Legnano da ViaggiaTreno (fonte non ufficiale)."""
import csv, json, os, time, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

BASE = "http://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno/"
STAZIONE = "LEGNANO"
TRENORD = 63
FILE = "dati/legnano.csv"
ROMA = ZoneInfo("Europe/Rome")
CAMPI = ["data", "treno", "origine", "destinazione", "cod_origine", "data_partenza",
         "arrivo_previsto", "arrivo_reale", "ritardo_arrivo",
         "partenza_prevista", "partenza_reale", "ritardo_partenza",
         "stato", "ultimo_controllo"]


def chiedi(percorso):
    richiesta = urllib.request.Request(BASE + percorso, headers={"User-Agent": "osservatorio-treni"})
    with urllib.request.urlopen(richiesta, timeout=30) as risposta:
        testo = risposta.read().decode("utf-8")
    time.sleep(0.5)  # non sovraccaricare il servizio
    return testo


def codice_stazione():
    for riga in chiedi("autocompletaStazione/" + STAZIONE).splitlines():
        nome, _, codice = riga.partition("|")
        if nome.strip() == STAZIONE:
            return codice.strip()
    raise SystemExit("Stazione non trovata")


def ora(ms):
    return datetime.fromtimestamp(ms / 1000, ROMA).strftime("%H:%M:%S") if ms else ""


def minuti(previsto, reale):
    return round((reale - previsto) / 60000, 1) if previsto and reale else ""


def leggi():
    if not os.path.exists(FILE):
        return {}
    with open(FILE, newline="", encoding="utf-8") as f:
        return {(r["data_partenza"], r["cod_origine"], r["treno"]): r for r in csv.DictReader(f)}


def scrivi(righe):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPI)
        w.writeheader()
        w.writerows(righe[k] for k in sorted(righe))


def aggiorna(riga, treno, stazione, adesso):
    fermata = next((f for f in treno.get("fermate") or [] if f.get("id") == stazione), {})
    ap, ar = fermata.get("arrivo_teorico"), fermata.get("arrivoReale")
    pp, pr = fermata.get("partenza_teorica"), fermata.get("partenzaReale")
    riga.update(origine=treno.get("origine") or riga["origine"],
                destinazione=treno.get("destinazione") or riga["destinazione"],
                arrivo_previsto=ora(ap) or riga["arrivo_previsto"], arrivo_reale=ora(ar),
                ritardo_arrivo=minuti(ap, ar),
                partenza_prevista=ora(pp) or riga["partenza_prevista"], partenza_reale=ora(pr),
                ritardo_partenza=minuti(pp, pr),
                ultimo_controllo=adesso.isoformat(timespec="seconds"))
    previsto = pp or ap
    if treno.get("provvedimento") == 1:
        riga["stato"] = "soppresso"
    elif fermata.get("actualFermataType") == 3:
        riga["stato"] = "fermata soppressa"
    elif ar or pr:
        riga["stato"] = "rilevato"
    elif previsto and adesso.timestamp() - previsto / 1000 > 7200:
        riga["stato"] = "non rilevato"
    else:
        riga["stato"] = "in attesa"


def main():
    adesso = datetime.now(ROMA)
    stazione = codice_stazione()
    righe = leggi()
    quando = urllib.parse.quote(adesso.strftime("%a %b %d %Y %H:%M:%S GMT%z"))

    for tabellone in ("partenze", "arrivi"):
        for t in json.loads(chiedi(f"{tabellone}/{stazione}/{quando}")):
            if t.get("codiceCliente") != TRENORD:
                continue
            chiave = (str(t["dataPartenzaTreno"]), t["codOrigine"], str(t["numeroTreno"]))
            if chiave not in righe:
                riga = dict.fromkeys(CAMPI, "")
                giorno = datetime.fromtimestamp(t["dataPartenzaTreno"] / 1000, ROMA).date()
                riga.update(data=str(giorno), data_partenza=chiave[0], cod_origine=chiave[1],
                            treno=chiave[2], stato="in attesa")
                righe[chiave] = riga
            if t.get("provvedimento") == 1:
                righe[chiave]["stato"] = "soppresso"

    # Ricontrolla i treni non ancora chiusi, anche se spariti dal tabellone.
    errori = 0
    for (data_partenza, origine, numero), riga in righe.items():
        aperto = riga["stato"] == "in attesa" or (riga["stato"] == "rilevato" and not riga["partenza_reale"])
        recente = adesso.timestamp() - int(data_partenza) / 1000 < 2 * 86400
        if not (aperto and recente):
            continue
        try:
            testo = chiedi(f"andamentoTreno/{origine}/{numero}/{data_partenza}")
            if testo.strip():
                aggiorna(riga, json.loads(testo), stazione, adesso)
        except (OSError, ValueError) as e:
            errori += 1
            print("Treno", numero, "non letto:", e)

    scrivi(righe)
    print(f"{len(righe)} treni in archivio, {errori} errori")


if __name__ == "__main__":
    main()
