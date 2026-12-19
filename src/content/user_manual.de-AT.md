# Phedron Order Manager — Benutzerhandbuch

Willkommen beim **Phedron Order Manager**. Diese Kurzanleitung beschreibt die Anmeldung, persönliche Einstellungen, das Starten von Bestellsimulationen sowie die Auswertung laufender und vergangener Läufe.

---

## 1. Anmeldung & Benutzermenü

Melden Sie sich bei Aufforderung mit Ihrem Organisationskonto an. Für den Zugriff ist eine Operator-Berechtigung erforderlich; bei einem Zugriffshinweis wenden Sie sich bitte an Ihre Administration.

Öffnen Sie jederzeit das **Benutzermenü** in der oberen Navigationsleiste, um Ihre persönlichen Einstellungen anzupassen:

- **Sprache:** Wechseln Sie zwischen Englisch (`en-US`), Spanisch (`es-ES`), Österreichischem Deutsch (`de-AT`), Japanisch (`ja-JP`) und Hebräisch (`he-IL`, inklusive vollständiger Rechts-nach-Links-Darstellung). Zahlen, Preise und Zeitstempel werden automatisch lokalisiert formatiert.
- **Erscheinungsbild (Theme):** Wählen Sie **Hell**, **Dunkel** oder **System**, um das Design an Ihr Betriebssystem anzupassen.
- **Schriftgröße:** Skalieren Sie die Textgröße stufenlos zwischen **85%** und **130%** oder setzen Sie sie auf **100%** zurück.
- **Abmelden & Zeitüberschreitung:** Klicken Sie auf **Abmelden**, um Ihre Sitzung sicher zu beenden. Inaktive Sitzungen werden nach Ablauf des konfigurierten Zeitlimits automatisch getrennt.

---

## 2. Navigation im Arbeitsbereich

Wechseln Sie über die obere Navigationsleiste (oder die Karten im **App-Hub**) zwischen den Bereichen:

- **App-Hub:** Startübersicht mit verfügbaren Modulen sowie aktuellen Kennzahlen zu Regionsprofilen, Geschäftsprofilen, Katalogartikeln und aufgezeichneten Läufen. Klicken Sie auf **Auftragsmanager öffnen**, um eine neue Simulation zu starten.
- **Auftragsmanager:** Simulationsparameter konfigurieren, virtuelle Käufer starten und den Fortschritt live verfolgen.
- **Katalog & Kunden:** Aktive Artikel, gespeicherte oder generierte regionale Kunden sowie Profildetails durchsuchen.
- **Verlauf:** Laufende und abgeschlossene Simulationen prüfen und zugehörige Transaktionsprotokolle erneut öffnen.
- **Handbuch:** Öffnen Sie dieses Benutzerhandbuch jederzeit direkt in der Anwendung.

---

## 3. Eine Simulation im Auftragsmanager starten

Konfigurieren Sie den Lauf im linken Steuerungsbereich, bevor Sie auf **Simulation starten** klicken:

| Einstellung | Beschreibung |
| :--- | :--- |
| **Land & Regionsprofil** | Nach Land filtern oder eine Region wählen (z. B. Wien, Madrid, London oder Ciudad de México). Über **Städte durchsuchen** unterhalb der Auswahl lassen sich abgedeckte Gemeinden und Postleitzahlen suchen. |
| **ISIC-Abteilung & Geschäftsprofil** | Nach Einzelhandel oder Großhandel filtern und ein Geschäftsprofil wählen (z. B. Lebensmittel, Mode, Pharma oder Cash'n'Carry), um zulässige Artikelkategorien, Warenkorbgrößen und Temperaturanteile festzulegen. |
| **Anzahl der Bestellungen** | Gesamtanzahl der zu simulierenden Kundenbestellungen (begrenzt durch das jeweilige Regionslimit, sofern gesetzt). |
| **Parallele Käufer** | Schieberegler für die gleichzeitige Anzahl virtueller Käufer innerhalb der regionalen Min-/Max-Grenzen. |
| **Bestandskunden-Anteil** | Prozentsatz der Bestellungen über vorhandene regionale Kunden statt neu erzeugter Kunden (`0%` = nur neue Kunden, `100%` = Bestandskunden bevorzugen). Sind weniger passende Kunden in der Datenbank vorhanden (auch `0` bei einer Erstinstallation), verwendet die Simulation alle verfügbaren einmalig und erstellt den Rest ohne Unterbrechung automatisch neu. |
| **Liefermodus** | **Schnell** läuft ohne Verzögerung, **Normal** simuliert typisches Einkaufstempo (`2–12s`) und **Langsam** streckt die Anfragen (`12–30s`) für ruhige Dauerläufe. |

Öffnen Sie **Erweiterte Optionen** unter dem Geschäftsprofil für temporäre Anpassungen pro Lauf: Aktivieren oder deaktivieren Sie einzelne **Artikelkategorien** oder Zonen im **Temperaturanteil** über das Augensymbol, ändern Sie **Ø Bestellzeilen** (`>= 1`) oder den **Ausreißer-Zuschlag (%)** und passen Sie aktive Temperaturgewichte an (Summe aktiver Faktoren bis maximal `100%`). Geänderte Werte werden nicht gespeichert und direkt nach Auslösen der Bestellerstellung auf die Standardwerte zurückgesetzt.

Klicken Sie auf **Simulation starten**, um den Lauf zu beginnen, oder jederzeit auf **Stopp**, um verbleibende virtuelle Käufer sauber anzuhalten.

---

## 4. Live-Fortschritt & Käuferaktivität verfolgen

Während ein Lauf aktiv ist, aktualisiert sich die rechte Übersicht alle paar Sekunden automatisch:

- **Fortschrittsbalken:** Zeigt abgeschlossene Ergebnisse (`Bestätigt + Abgebrochen + Fehlgeschlagen`) im Verhältnis zur **Anzahl der Bestellungen**.
- **Ergebniszähler:** Zeigt **Bestätigte Bestellungen**, **Abgebrochen** und **Fehlgeschlagen** in Echtzeit.
- **Kunden- & Zeitfensterzähler:** Vergleicht **Neue Kunden** mit **Wiederverwendeten Kunden** und zählt **Zeitfenster-Anpassungen** bei belegten Lieferfenstern.
- **Transaktionsprotokoll:** Listet Ereignisse virtueller Käufer chronologisch auf:
  - Reservierung eines freien Zeitfensters (`RESERVATION_ACQUIRED`)
  - Wechsel auf ein alternatives Zeitfenster (`TIMESLOT_SWITCHED`) oder Rücknahme der letzten Position (`TIMESLOT_UNDO_LINE`) bei Konflikten
  - Stornierung der Reservierung (`RESERVATION_ABORT`) oder Wiederholung nach vorübergehenden Fehlern
  - Abschluss des Bestellvorgangs (`ORDER_CONFIRMED`)

---

## 5. Katalog, Kunden & Verlauf prüfen

- **Artikel:** Produkte nach Name, Artikelnummer oder Kategorie suchen und nach **Temperaturzone** (`Umgebungstemperatur`, `Gekühlt`, `Tiefgekühlt`, `Kontrollierte Raumtemp.`, `Tiefstgekühlt`) filtern.
- **Kunden:** Gespeicherte Kunden, Kundentypen/-klassifikationen, Kontaktdaten und regionale Lieferadressen prüfen.
- **Profile:** Regionsprofile (Städte, Postleitzahlen, Käufergrenzen) und Geschäftsprofile (Branchenklassifikation, durchschnittliche Positionen, Ausreißerlimit, Temperaturmix) vergleichen.
- **Verlauf:** Klicken Sie in einer beliebigen Zeile auf **Protokoll öffnen**, um Zähler und das vollständige Käuferprotokoll wieder im **Auftragsmanager** anzuzeigen.
- **Suchtipp:** Suchfelder in Katalog, Profilen und diesem Handbuch sind tolerant gegenüber Akzenten und Sonderzeichen – z. B. findet die Eingabe von `i`, `u` oder `ss` auch `Í`, `ï`, `ü` oder `ß`.
