import re

import xbmc
import xbmcgui
import xbmcvfs


SETTING = "HomeFanartOverlay"
SLIDER_ID = 11
SAVE_ID = 12
RESET_ID = 13


def initial_percent():
    overlay = xbmc.getInfoLabel(f"Skin.String({SETTING})")
    if re.fullmatch(r"[0-9a-fA-F]{2}ffffff", overlay):
        return round(100 * (1 - int(overlay[:2], 16) / 255))

    # Match the existing theme overlay until the user chooses a custom value.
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
            alpha = round((100 - percent) * 255 / 100)
            xbmc.executebuiltin(f"Skin.SetString({SETTING},{alpha:02x}ffffff)", True)
            self.close()
        elif control_id == RESET_ID:
            xbmc.executebuiltin(f"Skin.Reset({SETTING})", True)
            self.close()


if __name__ == "__main__":
    dialog = FanartOpacityDialog(
        "script-empscope-fanart-opacity.xml", xbmcvfs.translatePath("special://skin/xml/"), "default"
    )
    dialog.doModal()
