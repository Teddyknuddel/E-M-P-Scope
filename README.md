# E.M.P. Scope

**Ein Embuary-Fork von Teddyknuddel für Kodi und EmbyCon.**

Ursprüngliches Embuary von Sualfred. E.M.P. Scope wird von Teddyknuddel entwickelt und gepflegt.

[Originalprojekt Embuary](https://github.com/sualfred/skin.embuary) · [Lizenz CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/)

## Installation in Kodi

[Kodi-Dateiquelle](https://teddyknuddel.github.io/E-M-P-Scope/kodi/)

## Build und Veröffentlichung

Skin und E.M.P.-Hilfs-Add-ons liegen in `src/`. GitHub Actions prüft den Paketbau bei Pull Requests und Änderungen in `master`. Die Drittanbieter-Pakete stammen aus der per SHA-256 geprüften Ausgangsversion `v0.1.22`.

Zum Veröffentlichen in [Actions](https://github.com/Teddyknuddel/E-M-P-Scope/actions/workflows/kodi-pages.yml) **Run workflow** für `master` wählen und die Veröffentlichungsoption aktivieren. Der Workflow aktualisiert die Kodi-Dateiquelle und den Download `repository.empscope.zip` im Release `kodi`. Geänderte Add-on-Pakete brauchen eine höhere Version in der jeweiligen `addon.xml`, damit Kodi das Update erkennt.
