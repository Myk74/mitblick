# Mitblick

Mitblick nimmt Besprechungen auf, schreibt mit und hilft im Gespräch: Transkript, Video des geteilten Bildschirms, KI-Hinweise, Übersetzung, Fragen, Protokoll und Aufgaben. Es läuft als Docker-Container auf Ihrem PC, bedient wird es im Browser.

## Starten unter Windows

1. Docker Desktop installieren und starten.
2. Diesen Ordner entpacken und `start.bat` doppelklicken. Der erste Start dauert einige Minuten.
3. Chrome oder Edge öffnet http://localhost:8090. Legen Sie dort das erste Konto an. Beim ersten Mal lädt Mitblick außerdem die Spracherkennung (rund 500 MB).

Ohne Windows: `docker compose up -d --build`, dann http://localhost:8090 öffnen. `stop.bat` oder `docker compose down` beendet Mitblick, die Daten bleiben erhalten.

Bricht der Start im Firmennetz mit `CERTIFICATE_VERIFY_FAILED` ab, hilft der Hinweis im Ordner `zertifikate`.

## Konten

- Das erste Konto ist Administrator. Es legt unter „Konto“ (unten links auf den Namen klicken) weitere Konten mit einem vorläufigen Passwort an. Bei der ersten Anmeldung legt jede Person ein eigenes fest.
- Jedes Konto sieht nur die eigenen Meetings, Transkripte, Aufnahmen, Themen, Unterlagen, Aufgaben und Einstellungen. Auch Administratoren sehen in Mitblick nichts von anderen.
- Die KI richtet ein Administrator einmal für alle ein.
- Wer ein Passwort vergisst, bekommt von einem Administrator ein neues vorläufiges. Hat der einzige Administrator seines vergessen, hilft: `docker compose exec mitblick python -m app.reset NAME`
- Wird ein Konto gelöscht, werden auch alle seine Daten gelöscht.
- Die Daten sind nicht verschlüsselt. Wer den Rechner oder den Container verwaltet, kann sie dort lesen.
- Nehmen mehrere Personen gleichzeitig auf, teilen sie sich eine Spracherkennung. Auf langsamen Geräten kommt das Transkript dann später.

## Ein Online-Meeting aufnehmen

1. Allen Bescheid sagen und ihr Einverständnis einholen.
2. „Meeting starten“ klicken und den ganzen Bildschirm oder den Tab mit dem Meeting auswählen.
3. Im selben Fenster den Ton einschalten. Sonst fehlen die anderen in Video und Transkript.

Das Browserfenster muss bis zum „Beenden“ offen bleiben. „Stumm“ in Teams oder Zoom gilt nicht für Mitblick, dafür gibt es einen eigenen Schalter.

## Besser vorbereitet

- **Themen** fassen Meetings eines Projekts oder Kunden zusammen. Beschreibung und Unterlagen eines Themas kennt die KI in jedem Meeting dazu.
- **Unterlagen** können PDF, Word, PowerPoint und Text sein. Eingescannte Seiten ohne Text kann Mitblick nicht lesen.
- **Eigene Begriffe** unter „Einstellungen“ verbessern falsch gehörte Namen und Produkte.
- **Sprecher** unterscheidet Mitblick an der Stimme. Namen geben Sie im Meeting oder danach. Sprechen zwei Personen gleichzeitig oder ohne Pause nacheinander, landet das bei einer Stimme.

## Auf eine neue Version wechseln

Neues Paket entpacken und `start.bat` doppelklicken. Meetings und Einstellungen bleiben erhalten. Stammen sie aus der Zeit vor den Konten, gehören sie danach dem ersten Konto, das angelegt wird.

## KI einrichten

Als Administrator wählen Sie unter „Einstellungen“ OpenAI, einen kompatiblen Dienst oder Anthropic. Für Ollama auf dem eigenen PC lautet die Adresse `http://host.docker.internal:11434/v1`. Ohne KI gibt es Aufnahme und Transkript, aber keine Hinweise, Fragen und Protokolle.

## Wohin die Daten gehen

- Aufnahmen, Transkripte und Einstellungen liegen im Docker-Volume `mitblick_daten`. `docker compose down -v` löscht sie.
- Die Spracherkennung (NVIDIA Parakeet v3, 25 europäische Sprachen) läuft auf Ihrem PC.
- Merkmale der Stimmen bleiben nur während des Meetings im Arbeitsspeicher und werden nicht gespeichert.
- An die KI gehen Transkript, Vorbereitung und passende Teile der Unterlagen nur, wenn Sie eine eingerichtet haben und es für das Meeting eingeschaltet ist oder Sie selbst danach fragen. Bilder gehen nur mit, wenn Sie das bei der Frage ankreuzen.
- Der API-Schlüssel liegt unverschlüsselt im Volume. Wer Ihren PC mit Docker bedienen kann, kann ihn lesen.

## Von anderen Geräten öffnen

Voreingestellt erreicht nur Ihr PC die App. Browser erlauben Aufnahmen außerdem nur über `localhost` oder `https`. Für andere Geräte brauchen Sie einen Reverse-Proxy mit HTTPS, der auch WebSockets weiterleitet, und diese Werte in einer Datei `.env`:

```
MITBLICK_PASSWORD=ein-langes-passwort
MITBLICK_HOSTS=mitblick.example.com
```

`MITBLICK_PASSWORD` wird nur einmal abgefragt, wenn das erste Konto angelegt wird. So kann das niemand sonst tun. `MITBLICK_PORT` ändert den Port.

Am Handy passt sich die Oberfläche an. Aufnehmen lassen sich dort Gespräche vor Ort, den Bildschirm teilen Handy-Browser nicht. Öffnen Sie Mitblick ohne https über eine Netzwerkadresse wie `http://192.168.1.20:8090`, geht alles außer dem Aufnehmen.

## Grenzen

- Die Oberfläche gibt es nur auf Deutsch.
- Es gibt keine Handy-App, keinen Geräteabgleich, kein Teilen von Meetings zwischen Konten und keinen Kalender.
- Fremde Teile: sherpa-onnx (Apache 2.0), Silero VAD (MIT), Parakeet-Modell von NVIDIA (CC BY 4.0), Stimmmodell CAM++ aus 3D-Speaker (Apache 2.0), pypdf (BSD), PyAV und FFmpeg (BSD/LGPL), FastAPI (MIT), Schrift Inter (SIL OFL 1.1).
