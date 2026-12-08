# -*- coding: utf-8 -*-
"""Zolla.ai - Scheda del terreno.

Tocca un punto sulla mappa: il pannello mostra la prima lettura del terreno
(frane, alluvioni, pendenza, corrente, sole, terremoti) presa da Zolla.ai,
con il collegamento alla scheda completa. Licenza: GNU GPL v2 o successiva.
"""
import json
import os

from qgis.PyQt.QtCore import Qt, QUrl, QSettings
from qgis.PyQt.QtGui import QIcon, QDesktopServices
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.PyQt.QtWidgets import (QAction, QDockWidget, QLabel, QPushButton,
                                 QTextBrowser, QVBoxLayout, QWidget)
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsNetworkAccessManager, QgsProject)
from qgis.gui import QgsMapToolEmitPoint

BASE = "https://terreno.zolla.ai"
SITO = "https://zolla.ai"
VERSIONE = "0.1.0"

try:  # Qt6 / Qt5
    DOCK_DESTRA = Qt.DockWidgetArea.RightDockWidgetArea
except AttributeError:  # pragma: no cover
    DOCK_DESTRA = Qt.RightDockWidgetArea
try:
    ATTR_STATO = QNetworkRequest.Attribute.HttpStatusCodeAttribute
except AttributeError:  # pragma: no cover
    ATTR_STATO = QNetworkRequest.HttpStatusCodeAttribute


def inglese():
    loc = str(QSettings().value("locale/userLocale", "") or "")
    return bool(loc) and not loc.lower().startswith("it")


T_IT = {
    "azione": "Zolla.ai: leggi un terreno",
    "titolo": "Zolla.ai · scheda del terreno",
    "inizio": "Attiva lo strumento e tocca un punto della mappa in Italia.",
    "fuori": "Il punto è fuori dall'Italia: Zolla.ai legge solo terreni italiani.",
    "attesa": "Leggo i dati ufficiali… (circa 5-20 secondi)",
    "errore": "Le fonti non hanno risposto. Riprova tra poco, oppure apri la scheda su Zolla.ai.",
    "limite": "Per oggi hai usato le letture senza iscrizione. Apri la scheda su Zolla.ai: lì continui con la prova.",
    "apri": "Apri la scheda completa su Zolla.ai",
    "prova": "Prova Zolla.ai: schede in regalo",
    "completa": "Nella scheda completa: particella e superficie, confinanti e prelazione agraria, vincoli paesaggistici, geologia e sismica, PDF e relazione in Word con il nome del tuo studio.",
}
T_EN = {
    "azione": "Zolla.ai: read a plot of land",
    "titolo": "Zolla.ai · land report",
    "inizio": "Turn on the tool and tap a point on the map in Italy.",
    "fuori": "The point is outside Italy: Zolla.ai only reads Italian land.",
    "attesa": "Reading the official data… (about 5-20 seconds)",
    "errore": "The sources did not respond. Try again shortly, or open the report on Zolla.ai.",
    "limite": "You have used today's readings without signing up. Open the report on Zolla.ai to continue with the trial.",
    "apri": "Open the full report on Zolla.ai",
    "prova": "Try Zolla.ai: reports as a gift",
    "completa": "In the full report: parcel and area, neighbours and right of first refusal, landscape constraints, geology and earthquakes, PDF and Word report with your firm's name.",
}


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def num_it(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    s = ("%d" % round(v)) if abs(v - round(v)) < 1e-9 else ("%.1f" % v)
    intero, _, dec = s.partition(".")
    gruppi = []
    while len(intero) > 3:
        gruppi.insert(0, intero[-3:])
        intero = intero[:-3]
    gruppi.insert(0, intero)
    return ".".join(gruppi) + ("," + dec if dec else "")


class ZollaPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.T = T_EN if inglese() else T_IT
        self.azione = None
        self.dock = None
        self.strumento = None
        self.punto = None
        self.risposte = {}
        self.richieste = []

    # ---------- interfaccia ----------
    def initGui(self):
        icona = QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
        self.azione = QAction(icona, self.T["azione"], self.iface.mainWindow())
        self.azione.setCheckable(True)
        self.azione.triggered.connect(self.attiva)
        self.iface.addToolBarIcon(self.azione)
        self.iface.addPluginToWebMenu("Zolla.ai", self.azione)
        self.strumento = QgsMapToolEmitPoint(self.canvas)
        self.strumento.setAction(self.azione)
        self.strumento.canvasClicked.connect(self.clic)

    def unload(self):
        if self.azione:
            self.iface.removeToolBarIcon(self.azione)
            self.iface.removePluginWebMenu("Zolla.ai", self.azione)
        if self.dock:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.canvas.mapTool() is self.strumento:
            self.canvas.unsetMapTool(self.strumento)

    def pannello(self):
        if self.dock:
            self.dock.show()
            return
        self.dock = QDockWidget(self.T["titolo"], self.iface.mainWindow())
        w = QWidget()
        lay = QVBoxLayout(w)
        self.testo = QTextBrowser()
        self.testo.setOpenExternalLinks(True)
        self.testo.setMinimumHeight(300)
        self.testo.setHtml("<p>%s</p>" % esc(self.T["inizio"]))
        lay.addWidget(self.testo)
        self.bott_apri = QPushButton(self.T["apri"])
        self.bott_apri.setEnabled(False)
        self.bott_apri.clicked.connect(self.apri_scheda)
        lay.addWidget(self.bott_apri)
        nota = QLabel(self.T["completa"])
        nota.setWordWrap(True)
        nota.setStyleSheet("color:#5b6359")
        lay.addWidget(nota)
        bott_prova = QPushButton(self.T["prova"])
        bott_prova.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SITO + "/lista?rif=qgis-plugin&per=professionisti")))
        lay.addWidget(bott_prova)
        self.dock.setWidget(w)
        self.iface.addDockWidget(DOCK_DESTRA, self.dock)

    def attiva(self, acceso=True):
        self.pannello()
        if acceso:
            self.canvas.setMapTool(self.strumento)
        else:
            self.canvas.unsetMapTool(self.strumento)

    # ---------- lettura ----------
    def clic(self, punto, _bottone=None):
        sorg = self.canvas.mapSettings().destinationCrs()
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        tr = QgsCoordinateTransform(sorg, wgs, QgsProject.instance())
        p = tr.transform(punto)
        lat, lon = round(p.y(), 6), round(p.x(), 6)
        self.pannello()
        if not (35.0 < lat < 47.2 and 6.5 < lon < 18.6):
            self.punto = None
            self.bott_apri.setEnabled(False)
            self.testo.setHtml("<p>%s</p>" % esc(self.T["fuori"]))
            return
        self.punto = (lat, lon)
        self.bott_apri.setEnabled(True)
        self.risposte = {}
        self.testo.setHtml("<p>%s</p><p style='color:#5b6359'>%.5f, %.5f</p>" % (esc(self.T["attesa"]), lat, lon))
        q = "lat=%.6f&lon=%.6f" % (lat, lon)
        self.chiedi("rapida", BASE + "/api/rapida?" + q, self.punto)
        self.chiedi("extra", BASE + "/api/extra?" + q, self.punto)

    def chiedi(self, chiave, url, punto):
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"User-Agent", ("Zolla.ai QGIS plugin " + VERSIONE).encode())
        req.setRawHeader(b"Accept", b"application/json")
        risp = QgsNetworkAccessManager.instance().get(req)
        self.richieste.append(risp)
        risp.finished.connect(lambda r=risp, k=chiave, pt=punto: self.arrivata(r, k, pt))

    def arrivata(self, risp, chiave, punto):
        try:
            if punto != self.punto:
                return
            stato = risp.attribute(ATTR_STATO)
            dati = bytes(risp.readAll()).decode("utf-8", "replace")
            try:
                j = json.loads(dati) if dati else None
            except ValueError:
                j = None
            self.risposte[chiave] = {"stato": stato, "json": j}
            if "rapida" in self.risposte and "extra" in self.risposte:
                self.mostra()
        finally:
            if risp in self.richieste:
                self.richieste.remove(risp)
            risp.deleteLater()

    # ---------- testo ----------
    def mostra(self):
        en = self.T is T_EN
        r = (self.risposte.get("rapida") or {}).get("json") or {}
        x = (self.risposte.get("extra") or {}).get("json") or {}
        st = (self.risposte.get("rapida") or {}).get("stato")
        righe = []

        def riga(et, val):
            righe.append("<tr><td style='color:#5b6359;padding:4px 10px 4px 0;vertical-align:top'>%s</td><td style='padding:4px 0'><b>%s</b></td></tr>" % (esc(et), esc(val)))

        if r.get("comune"):
            riga("Municipality" if en else "Comune", "%s (%s)" % (r.get("comune"), r.get("provincia") or ""))

        def rischio(nome_it, nome_en, d):
            if not isinstance(d, dict):
                return
            dentro, vicino = d.get("dentro") or [], d.get("vicino") or []
            if dentro:
                v = ("on the plot: " if en else "sul terreno: ") + ", ".join(str(c) for c in dentro)
            elif vicino:
                v = ("none on the plot, nearby: " if en else "nessuna sul terreno, vicino: ") + ", ".join(str(c) for c in vicino)
            else:
                v = "none on the plot or nearby" if en else "nessuna sul terreno né vicino"
            riga(nome_en if en else nome_it, v)

        rischio("Frane (PAI, mosaicatura ISPRA)", "Landslides (PAI, ISPRA mosaic)", r.get("frane_pai"))
        rischio("Alluvioni (ISPRA)", "Floods (ISPRA)", r.get("alluvioni"))
        fi = r.get("frane_iffi")
        if isinstance(fi, dict):
            n_d = len(fi.get("dentro") or [])
            n_v = fi.get("vicino") or 0
            riga("Mapped landslides (IFFI)" if en else "Frane censite (IFFI)",
                 ("%d on the plot, %s nearby" if en else "%d sul terreno, %s vicine") % (n_d, n_v))
        if r.get("pendenza_gradi") is not None:
            riga("Slope" if en else "Pendenza", ("%s°" % r.get("pendenza_gradi")) if en else (num_it(r.get("pendenza_gradi")) + "°"))
        sv = r.get("servizi") or {}
        at = sv.get("at") if isinstance(sv, dict) else None
        if isinstance(at, dict) and at.get("dist") is not None:
            km = at.get("dist") / 1000.0
            riga("High-voltage line" if en else "Linea ad alta tensione",
                 ("about %.1f km" % km) if en else ("circa %s km" % num_it(round(km, 1))))
        sol = x.get("solare") if isinstance(x, dict) else None
        if isinstance(sol, dict):
            riga("Sun and solar power (PVGIS)" if en else "Sole e fotovoltaico (PVGIS)",
                 ("about %s kWh a year per kW installed, ideal tilt %s°" % (sol.get("kwh"), sol.get("inclinazione"))) if en
                 else ("circa %s kWh l'anno per kW installato, inclinazione ideale %s°" % (num_it(sol.get("kwh")), sol.get("inclinazione"))))
        te = x.get("terremoti") if isinstance(x, dict) else None
        if isinstance(te, dict):
            mx = te.get("max") or {}
            if te.get("n"):
                v = ("%d of magnitude 3+ within 10 km since 1976, strongest %s (%s)" % (te["n"], mx.get("mag"), mx.get("anno"))) if en \
                    else ("%d di magnitudo 3 o più entro 10 km dal 1976, il più forte %s (%s)" % (te["n"], num_it(mx.get("mag")), mx.get("anno")))
            else:
                v = "none of magnitude 3+ within 10 km since 1976" if en else "nessuno di magnitudo 3 o più entro 10 km dal 1976"
            riga("Nearby earthquakes (INGV)" if en else "Terremoti vicini (INGV)", v)

        if not righe:
            msg = self.T["limite"] if st in (403, 429) else self.T["errore"]
            self.testo.setHtml("<p>%s</p>" % esc(msg))
            return
        fonti = ("Sources: ISPRA IdroGEO (PAI mosaic, IFFI), © OpenStreetMap contributors, PVGIS © European Union, INGV (CC BY 4.0). Indicative data: the official documents prevail."
                 if en else
                 "Fonti: ISPRA IdroGEO (mosaicatura PAI, IFFI), © OpenStreetMap contributors, PVGIS © Unione europea, INGV (CC BY 4.0). Dati indicativi: fanno fede gli atti ufficiali.")
        self.testo.setHtml("<h3 style='margin:0 0 6px'>%s</h3><table>%s</table><p style='color:#5b6359;font-size:11px'>%s</p>"
                           % (esc("First reading" if en else "Prima lettura"), "".join(righe), esc(fonti)))

    def apri_scheda(self):
        if not self.punto:
            return
        lang = "&lang=en" if self.T is T_EN else ""
        QDesktopServices.openUrl(QUrl("%s/?lat=%.6f&lon=%.6f&rif=qgis-plugin%s" % (BASE, self.punto[0], self.punto[1], lang)))
