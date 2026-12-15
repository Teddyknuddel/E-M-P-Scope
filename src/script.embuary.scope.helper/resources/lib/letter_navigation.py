"""Alphabet navigation for the currently visible library container."""
import unicodedata
import xbmc

# These are the views which expose the side alphabet panel.
VIEWS = (50, 51, 52, 53, 58, 59, 60, 61)
ALPHABET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normal_letter(value):
    value = str(value or "").strip()
    if not value or value == "..":
        return ""
    value = unicodedata.normalize("NFKD", value)[0].upper()
    if value in ALPHABET:
        return value
    return "#" if value.isdigit() or not value.isalpha() else ""


def active_view():
    return next((vid for vid in VIEWS if xbmc.getCondVisibility("Control.IsVisible(%d)" % vid)), None)


def letter_targets():
    view = active_view()
    if view is None:
        return None, {}
    container = "Container(%d)" % view
    count = xbmc.getInfoLabel(container + ".NumItems") or xbmc.getInfoLabel("Container.NumItems")
    try:
        # Kodi's NumItems can exclude the parent folder. Inspect the extra position as well.
        count = max(0, int(count)) + 1
    except (ValueError, TypeError):
        return view, {}
    targets = {}
    for index in range(count):
        prefix = container + ".ListItemAbsolute(%d)." % index
        name = xbmc.getInfoLabel(prefix + "Label")
        if not name or name == "..":
            continue
        letter = normal_letter(xbmc.getInfoLabel(prefix + "SortLetter") or name)
        if letter and letter not in targets:
            targets[letter] = index
    return view, targets


def jump(letter):
    view, targets = letter_targets()
    index = targets.get(letter)
    if view is not None and index is not None:
        xbmc.executebuiltin("Control.SetFocus(%d,%d,absolute)" % (view, index))
