# Buildschmiede Runbook für PoE 2

Das **Buildschmiede Runbook** ist ein Overlay für Path of Exile 2. Es erkennt dein aktuelles Gebiet und bringt Kampagnen- und Boss-Guides, Build-Phasen, Lexikon und Atlas direkt ins Spiel. Crafting-Helfer, Affix-Suche und weitere Werkzeuge sind ebenfalls griffbereit.

Du entscheidest, was du sehen willst. Reiter, Schnellzugriffe und viele Guide-Elemente lassen sich einzeln ein- und ausblenden. Dazu kommen Themes, einstellbare Größe und Transparenz sowie kompakte und ausführliche Ansichten. Die Guides gibt es auf Deutsch, auf Englisch und im Hybridmodus mit deutschen Erklärungen und englischen Spielbegriffen.

Die aktuelle Version **v.1.3** nutzt die Spieldaten aus dem Spielclient von **PoE 2 1.0**, mit Akt 5 und 6, dem Passivbaum 1.0 und allen Aufstiegsklassen. Mit **Alt+E** prüfst du im Spiel den Preis eines Items, mit Summen für Widerstände, Leben und Attribute und dem Waffen-DPS wie in Exiled Exchange 2, in einer von elf Ansichten, und öffnest es auf Wunsch im Crafter. Auch Tafeln, Wegsteine, Relikte und Barya lassen sich prüfen. Unter Windows lassen sich die Hotkeys auch auf Controller-Knöpfe legen. Der **PoB2-Konverter** macht aus Builds von Mobalytics, poe.ninja und der Buildschmiede einen Path-of-Building-2-Code. Die Build-Guides der Buildschmiede aktualisieren sich von der Website. Der Markt zeigt zu jedem Preis den Verlauf der letzten 48 Stunden. HUD und Speedrun-Timer lassen sich in OBS als **Browserquelle** `http://127.0.0.1:8765/hud-overlay.html` mit echter Transparenz einbinden (Windows).

[Online-Guides auf buildschmiede.de](https://buildschmiede.de/)

## Download & Start

Die fertigen Pakete und ihre SHA-256-Prüfsummen findest du unter [**Releases**](https://github.com/wo0t-sys22/PoE2-Buildschmiede-Runbook/releases).

| Paket | So startest du |
| --- | --- |
| **Windows 10/11 · Setup** | Die EXE installiert das Runbook für dein Benutzerkonto und bringt Python und Tcl/Tk mit. Das Setup ist unsigniert. Falls Windows beim Start warnt oder das Setup blockiert, kannst du das portable ZIP verwenden. |
| **Windows 10/11 · Portabel** | ZIP vollständig entpacken, einmal `Voraussetzungen installieren.cmd` ausführen und danach `Buildschmiede Runbook starten.cmd` öffnen. Das erste Skript prüft Python und Tcl/Tk und richtet sie bei Bedarf ein. |
| **Linux · AppImage** | Die Datei ausführbar machen (`chmod +x`) und starten. Python und Tcl/Tk sind enthalten. Beim ersten Start fragt sie, ob sie ins Anwendungsmenü soll. Updates installiert sie nach Rückfrage selbst. |
| **Linux · X11 oder XWayland** | Archiv entpacken, Python 3.10+ mit Tkinter bereitstellen und `sh Buildschmiede-Runbook-starten.sh` ausführen. `sh Desktop-Eintrag-anlegen.sh` legt optional einen Menüeintrag an. |

Der Windows-Client lief auf unserem Testsystem bisher stabil. Eine frühere R18-Version lief unter CachyOS. Für die aktuelle Linux-Beta stehen breitere Tests zu Stabilität und Funktionsumfang noch aus.

[Windows-Kurzanleitung](Windows/LIES%20MICH.txt) · [Linux-Kurzanleitung](Linux/LIES%20MICH.txt) · [macOS-Kurzanleitung](Mac/LIES%20MICH.txt)

## Bedienung

| Taste | Funktion |
| --- | --- |
| `F8` | Overlay ein- oder ausblenden |
| `F9` | Zwischen Spielmodus und Bearbeiten wechseln |
| `F10` | Runbook beenden |
| `F6` | Übungstimer starten, pausieren oder fortsetzen |
| `F7` | Übungstimer zurücksetzen |

Fehlt dir eine Einstellung oder läuft unter Linux etwas anders als erwartet? Beschreib uns gern, was dir aufgefallen ist. [Feedback auf GitHub](https://github.com/wo0t-sys22/PoE2-Buildschmiede-Runbook/issues)

## Aus dem Repository starten

`app/` enthält das Programm und die gemeinsamen Daten. Die Starter in `Windows/`, `Linux/` und `Mac/` finden diesen Ordner automatisch.

- **Windows** – `Windows\Buildschmiede Runbook starten.cmd`
- **Linux** – `sh Linux/Buildschmiede-Runbook-starten.sh`
- **macOS (Vorschau)** – `sh Mac/Buildschmiede-Runbook-starten.command`, mit Python 3.10+ und Tkinter

Einstellungen und Fortschritt liegen lokal in `app/userdata/`. Dieser Ordner wird nicht versioniert.

## Rechtliches

© Buildschmiede. Alle Rechte am eigenen Code und an den eigenen Texten vorbehalten. Der Quellcode ist zur Ansicht veröffentlicht. Für Nutzung, Änderung oder Weitergabe außerhalb des normalen Gebrauchs des Tools bitte vorher anfragen.

Spieldaten, Grafiken und weitere Inhalte stammen von Dritten. Quellen und Lizenzen stehen in [DRITTANBIETER.md](DRITTANBIETER.md).

Dies ist ein unabhängiges Fanprojekt. Path of Exile ist eine Marke von Grinding Gear Games.
```
