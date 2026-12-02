import re
import sys

import xbmc
import xbmcgui
import xbmcvfs


SETTING = "FanartOpacityTint"
OLD_SETTING = "HomeFanartOverlay"
SLIDER_ID = 11
SAVE_ID = 12
RESET_ID = 13


def get_alpha(setting):
    tint = xbmc.getInfoLabel(f"Skin.String({setting})")
    if re.fullmatch(r"[0-9a-fA-F]{2}ffffff", tint):
        return int(tint[:2], 16)
    return None


def set_alpha(alpha):
    xbmc.executebuiltin(f"Skin.SetString({SETTING},{alpha:02x}ffffff)", True)


def migrate():
    old_alpha = get_alpha(OLD_SETTING)
    if old_alpha is not None and get_alpha(SETTING) is None:
        set_alpha(255 - old_alpha)


def initial_percent():
    alpha = get_alpha(SETTING)
    if alpha is not None:
        return round(100 * alpha / 255)

    # Match the existing home appearance until the user chooses a custom value.
    preset = xbmc.getInfoLabel("Skin.String(BackgroundOpacity)")
    legacy_opacity = {"darkest": 90, "darker": 80, "dark": 70, "bright": 60,
                      "brighter": 50, "brightest": 40}
    return round(100 - legacy_opacity.get(preset, 80) * 230 / 255)


class FanartOpacityDialog(xbmcgui.WindowXMLDialog):
    def onInit(self):
        self.getControl(SLIDER_ID).setPercent(initial_percent())

    def onClick(self, control_id):
        if control_id == SAVE_ID:
            percent = self.getControl(SLIDER_ID).getPercent()
            set_alpha(round(percent * 255 / 100))
            self.close()
        elif control_id == RESET_ID:
            xbmc.executebuiltin(f"Skin.Reset({OLD_SETTING})", True)
            xbmc.executebuiltin(f"Skin.Reset({SETTING})", True)
            self.close()


if __name__ == "__main__":
    migrate()
    if "migrate" not in sys.argv[1:]:
        dialog = FanartOpacityDialog(
            "script-empscope-fanart-opacity.xml", xbmcvfs.translatePath("special://skin/xml/"), "default"
        )
        dialog.doModal()
