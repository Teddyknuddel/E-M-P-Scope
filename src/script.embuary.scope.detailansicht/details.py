import os
import re
import tempfile
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

SKIN_ID = "skin.emp.embuary"
MOVIE_VIEW = "Embuary_Movie_View_60.xml"
SKIN_INCLUDES = "Embuary_Includes.xml"
SETTINGS_DIALOG = "DialogSettings.xml"
FILES = ("Embuary_InfoDialog.xml", "DialogVideoInfo.xml", "MyVideoNav.xml", MOVIE_VIEW, SKIN_INCLUDES,
         SETTINGS_DIALOG)
POSTER_DESCRIPTION = "Poster mit Beschreibung"
SET_VIEW = "Embuary_Set_View_56.xml"
COLLECTION_VIEW = "61"
COLLECTION_MARKER = "empscope_collection=1"
COLLECTION_VIEW_READY = "EmpScopeCollectionViewReady"
COLLECTION_VIEW_ACTIVE = "EmpScopeCollectionFolder"
LAYOUTS = ("MovieInfoLayout", "EpisodeInfoLayout")
EMBYCON = " | ".join(
    f"String.StartsWith(ListItem.{field},plugin://plugin.video.embycon)"
    for field in ("Path", "FolderPath", "FileNameAndPath")
)
IN_PROGRESS = "Integer.IsGreater(ListItem.PercentPlayed,0) + !Integer.IsGreater(ListItem.PercentPlayed,99)"
WATCHED = "Integer.IsGreater(ListItem.PlayCount,0)"
RESUMABLE = f"[ListItem.IsResumable | [{IN_PROGRESS}]]"
EMBY_ITEM = f"[[{EMBYCON}] + !String.IsEmpty(ListItem.Property(id))]"
CHAPTER_LIST = 620
HAS_CHAPTERS = f"Integer.IsGreater(Container({CHAPTER_LIST}).NumItems,0)"
CHAPTER_ITEM = "Window(movieinformation).Property(EmbuaryChapterItem)"
CHAPTER_DATA_READY = f"String.IsEqual({CHAPTER_ITEM},ListItem.Property(id))"
HAS_COLLECTIONS = "Integer.IsGreater(Container(622).NumItems,0)"
SEASON_POSTER = "Window(movieinformation).Property(EmbuaryDetailsSeasonPoster)"
EPISODE_READY = "String.IsEqual(Window(movieinformation).Property(EmbuaryDetailsEpisodeId),ListItem.Property(id))"
SEASON_POSTER_READY = f"{EPISODE_READY} + !String.IsEmpty({SEASON_POSTER})"
SEASON_ROW = 621
HAS_SEASON_EPISODES = f"Integer.IsGreater(Container({SEASON_ROW}).NumItems,0)"


def parse(data):
    return ET.fromstring(data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))


def serialize(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def need(node, description):
    if node is None:
        raise ValueError(f"Diese Embuary-Version hat eine andere XML-Struktur ({description}).")
    return node


def set_text(parent, name, value, **attributes):
    node = parent.find(name)
    if node is None:
        node = ET.SubElement(parent, name)
    node.attrib.update(attributes)
    node.text = str(value)
    return node


def control(parent, kind, **elements):
    result = ET.SubElement(parent, "control", type=kind)
    for key, value in elements.items():
        set_text(result, key, value)
    return result


def image(parent, texture, width, height, *, left=0, top=0, aspect="scale",
          visible=None, diffuse=None):
    item = control(parent, "image", left=left, top=top, width=width, height=height)
    set_text(item, "texture", texture, **({"colordiffuse": diffuse} if diffuse else {"background": "true"}))
    set_text(item, "aspectratio", aspect)
    if visible:
        set_text(item, "visible", visible)
    return item


def row(parent, top, height, label, font, color="FFF6F6F8", kind="label"):
    return control(parent, kind, top=top, width="100%", height=height, label=label,
                   font=font, textcolor=color, aligny="top")


def change_routing(root):
    routes = {inc.text.strip(): inc for inc in root.findall(".//include[@condition]") if inc.text}
    movie, episode, tiny = [need(routes.get(name), name) for name in (*LAYOUTS, "TinyInfoLayout")]
    emby_routes = []
    for route, dbtype in ((movie, "movie"), (episode, "episode")):
        current = route.attrib["condition"]
        emby_route = (f"[[{EMBYCON}] + [String.IsEqual(ListItem.DBType,{dbtype}) | "
                      f"[[String.IsEmpty(ListItem.DBType) | String.IsEqual(ListItem.DBType,video)] + "
                      f"String.IsEqual(ListItem.Property(ItemType),{dbtype})]]]")
        route.set("condition", f"[{current}] | {emby_route}")
        emby_routes.append(emby_route)
    tiny.set("condition", f"[{tiny.attrib['condition']}] + ![{movie.get('condition')}] + ![{episode.get('condition')}]")
    auto_close = "[$EXP[AutoCloseInfoDialog] + ![" + " | ".join(emby_routes) + "]]"
    for node in root.iter():
        condition = node.get("condition", "")
        if "$EXP[AutoCloseInfoDialog]" in condition:
            node.set("condition", condition.replace("$EXP[AutoCloseInfoDialog]", auto_close))
        if node.tag == "visible" and node.text == "!$EXP[AutoCloseInfoDialog]":
            node.text = "!" + auto_close
    load = ET.Element("onload", condition=f"{EMBY_ITEM} + [{movie.get('condition')}]")
    load.text = "RunScript(script.embuary.scope.detailansicht,collection,$INFO[ListItem.Property(id)])"
    root.insert(1, load)
    season_load = ET.Element("onload", condition=f"{EMBY_ITEM} + [{episode.get('condition')}]")
    season_load.text = "RunScript(script.embuary.scope.detailansicht,season,$INFO[ListItem.Property(id)])"
    root.insert(2, season_load)
    chapter_load = ET.Element("onload", condition=f"{EMBY_ITEM} + [[{movie.get('condition')}] | [{episode.get('condition')}]]")
    chapter_load.text = "RunScript(script.embuary.scope.detailansicht,chapter-row,$INFO[ListItem.Property(id)])"
    root.insert(3, chapter_load)
    for key in ("EmbuaryDetailsMovieId", "EmbuaryDetailsCollectionData", "EmbuaryDetailsSeasonData",
                "EmbuaryDetailsSeasonHeadline", "EmbuaryDetailsSeasonPoster", "EmbuaryDetailsEpisodeId",
                "EmbuaryChapterItem", "EmbuaryChapterData"):
        unload = ET.Element("onunload")
        unload.text = f"ClearProperty({key},movieinformation)"
        root.insert(4, unload)


def format_actions(actions):
    for tag in ("itemlayout", "focusedlayout"):
        layout = need(actions.find(tag), tag)
        layout.set("width", "368")
        layout.set("height", "100")
        for child in list(layout):
            layout.remove(child)
        focused = tag == "focusedlayout"
        image(layout, "common/white.jpg", 352, 92, aspect="stretch",
              diffuse="FF1B6770" if focused else "FF222C36")
        control(layout, "label", left=14, width=324, height=92, align="center",
                aligny="center", label="$INFO[ListItem.Label]", font="Reg23", textcolor="FFFFFFFF")
    for key, value in {"height": 100, "width": "100%", "onleft": "noop"}.items():
        set_text(actions, key, value)
    content = need(actions.find("content"), "Menüaktionen")
    for item in content.findall("item"):
        if item.findtext("label", "").strip().casefold() in {"tmdb", "$localize[207]"}:
            content.remove(item)
    restart = ET.Element("item")
    set_text(restart, "label", "Von vorne")
    set_text(restart, "visible", f"{RESUMABLE} + !String.IsEmpty(ListItem.FileNameAndPath)")
    emby = ET.SubElement(restart, "onclick", condition=f"[{EMBYCON}] + !String.IsEmpty(ListItem.Property(id))")
    emby.text = "RunScript(script.embuary.scope.detailansicht,play-chapter,$INFO[ListItem.Property(id)],0)"
    native = ET.SubElement(restart, "onclick", condition=f"![[{EMBYCON}] + !String.IsEmpty(ListItem.Property(id))]")
    native.text = 'PlayMedia("$ESCINFO[ListItem.FileNameAndPath]",noresume)'
    content.insert(1, restart)
    chapters = ET.Element("item")
    set_text(chapters, "label", "Kapitel")
    set_text(chapters, "visible", f"{EMBY_ITEM} + !{HAS_CHAPTERS}")
    set_text(chapters, "onclick", "RunScript(script.embuary.scope.detailansicht,chapters,$INFO[ListItem.Property(id)])")
    content.insert(2, chapters)
    close = ET.SubElement(content, "item")
    set_text(close, "label", "$LOCALIZE[222]")
    set_text(close, "onclick", "close")


def set_parameter(include, name, value):
    parameter = include.find(f"param[@name='{name}']")
    if parameter is None:
        parameter = ET.SubElement(include, "param", name=name)
    parameter.set("value", value)
    parameter.text = None


def related_row(items, after, *, episode):
    kind, list_id, cast_id, item_key = (
        ("episodes", SEASON_ROW, 202, "EmbuaryDetailsEpisodeId") if episode
        else ("collections", 622, 200, "EmbuaryDetailsMovieId")
    )
    width, artwork_height = (570, 306) if episode else (325, 447)
    height = artwork_height + 84
    data_key = "EmbuaryDetailsSeasonData" if episode else "EmbuaryDetailsCollectionData"
    ready = f"!String.IsEmpty(Window(movieinformation).Property({data_key}))"
    group = control(items, "group", width="100%", height=height + 137, visible=f"{EMBY_ITEM} + {ready}")
    items.remove(group)
    items.insert(list(items).index(after) + 1, group)
    headline = "$INFO[Window(movieinformation).Property(EmbuaryDetailsSeasonHeadline)]" if episode else "Enthalten in"
    set_text(row(group, 34, 69, headline, "Reg37"), "left", 105)
    strip = control(group, "list", left=105, top=115, width=3630, height=height,
                    orientation="horizontal", preloaditems=1, ondown="noop", onback=100)
    strip.set("id", str(list_id))
    cast_present = f"Integer.IsGreater(Container({cast_id}).NumItems,0)"
    ET.SubElement(strip, "onup", condition=cast_present).text = str(cast_id)
    ET.SubElement(strip, "onup", condition=f"!{cast_present}").text = "100"
    set_text(strip, "content", f"plugin://script.embuary.scope.detailansicht/?row={kind}"
             f"&item_id=$INFO[Window(movieinformation).Property({item_key})]")
    set_text(strip, "onclick", f"RunScript(script.embuary.scope.detailansicht,related-select,{kind},"
             f"$INFO[Container({list_id}).ListItem.Property(EmbuaryRelatedId)])")
    for tag in ("itemlayout", "focusedlayout"):
        card = ET.SubElement(strip, tag, width=str(width), height=str(height))
        image(card, "common/white.jpg", width - 18, height - 8, aspect="stretch",
              diffuse="FF1B6770" if tag == "focusedlayout" else "E8222C36")
        image(card, "$INFO[ListItem.Art(thumb)]", width - 42, artwork_height, left=12, top=12,
              visible="!String.IsEmpty(ListItem.Art(thumb))")
        if episode:
            is_watched = "String.IsEqual(ListItem.Label2,Gesehen)"
            has_progress = f"!String.IsEmpty(ListItem.Label2) + !{is_watched}"
            image(card, "common/white.jpg", 178, 52, left=width - 228, top=22,
                  aspect="stretch", diffuse="F11B272C", visible=has_progress)
            control(card, "label", left=width - 228, top=22, width=178, height=52,
                    align="center", aligny="center", label="$INFO[ListItem.Label2]", font="Reg27",
                    textcolor="FF9BE5A3", visible=has_progress)
            check = control(card, "group", left=width - 68, top=22, width=44, height=44, visible=is_watched)
            image(check, "items/bubble_small.png", 44, 44, aspect="keep", diffuse="$VAR[AccentColor]")
            control(check, "label", left=1, top=6, width=44, height=44, align="center", aligny="top",
                    label="\ufe6e", font="Material24", textcolor="white", shadowcolor="text_shadow")
        control(card, "label", left=16, top=artwork_height + 14, width=width - 51, height=57,
                label="$INFO[ListItem.Label]", font="Reg27", textcolor="FFFFFFFF")


def change_widgets(items, actions, episode):
    media = items.find("./include[@content='InfoDialogMediaInfo']")
    if media is not None:
        items.remove(media)
    cast = need(items.find("./include[@content='CastWidget']"), "Besetzung")
    original_index = list(items).index(cast)
    native = deepcopy(cast)
    native.set("condition", f"!{EMBY_ITEM}")
    cast.set("condition", EMBY_ITEM)
    set_parameter(cast, "visible", "true")
    set_parameter(cast, "content", "plugin://plugin.video.embycon/?mode=WIDGET_CONTENT_CAST&id=$INFO[ListItem.Property(id)]")
    set_parameter(cast, "headline", "Besetzung und Mitwirkende")
    set_parameter(cast, "sublabel", "$INFO[ListItem.Label2]")
    set_parameter(cast, "force_search", "true")
    set_parameter(cast, "id", "200" if not episode else "202")
    set_parameter(cast, "onup", "100")
    items.remove(cast)
    first_widget = next(widget for widget in items.findall("include") if widget.get("content"))
    items.insert(list(items).index(first_widget), cast)
    items.insert(original_index + 1, native)
    if episode:
        has_cast = "Integer.IsGreater(Container(202).NumItems,0)"
        set_text(actions, "ondown", "202", condition=f"{EMBY_ITEM} + {has_cast}")
        ET.SubElement(actions, "ondown", condition=f"{EMBY_ITEM} + !{has_cast} + {HAS_SEASON_EPISODES}").text = str(SEASON_ROW)
        ET.SubElement(actions, "ondown", condition=f"{EMBY_ITEM} + !{has_cast} + !{HAS_SEASON_EPISODES}").text = "noop"
        ET.SubElement(actions, "ondown", condition=f"!{EMBY_ITEM}").text = "200"
        set_parameter(cast, "ondown", str(SEASON_ROW))
        set_parameter(native, "ondown", "noop")
        related_row(items, cast, episode=True)
        return

    rows = {inc.find("param[@name='id']").get("value"): inc for inc in items.findall("./include[@content]")
            if inc.find("param[@name='id']") is not None and inc.get("condition") != EMBY_ITEM}
    set_row = need(rows.get("201"), "Filmreihe")
    for row_id in ("202", "203", "204"):
        if row_id in rows:
            items.remove(rows[row_id])
    set_parameter(native, "ondown", "201")
    set_parameter(native, "onback", "100")
    set_parameter(set_row, "ondown", "noop")
    set_row.set("condition", f"!{EMBY_ITEM}")
    set_parameter(cast, "ondown", "622")
    related_row(items, cast, episode=False)
    set_text(actions, "ondown", "200", condition=f"!{EMBY_ITEM} | Integer.IsGreater(Container(200).NumItems,0)")
    ET.SubElement(actions, "ondown", condition=f"{EMBY_ITEM} + !Integer.IsGreater(Container(200).NumItems,0) + {HAS_COLLECTIONS}").text = "622"
    ET.SubElement(actions, "ondown", condition=f"{EMBY_ITEM} + !Integer.IsGreater(Container(200).NumItems,0) + !{HAS_COLLECTIONS}").text = "noop"


def detail_background(layout, episode):
    for include in list(layout):
        if include.tag == "include" and (
            include.text == "MultiFanart" or include.get("content") == "MultiFanart"
        ):
            layout.remove(include)
        elif include.tag == "include" and include.text == "Background":
            layout.remove(include)
    background = ET.Element("control", type="group")
    image(background, "common/white.jpg", 3840, 2160, aspect="stretch", diffuse="FF101922")
    if episode:
        image(background, "$INFO[ListItem.Art(tvshow.fanart)]", 3840, 2160,
              visible="!String.IsEmpty(ListItem.Art(tvshow.fanart))")
    image(background, "$INFO[ListItem.Art(fanart)]", 3840, 2160,
          visible="String.IsEmpty(ListItem.Art(tvshow.fanart))" if episode else None)
    image(background, "common/white.jpg", 3840, 2160, aspect="stretch", diffuse="55101922")
    layout.insert(0, background)


def add_chapter_row(items, hero, actions):
    group = control(items, "group", width="100%", height=525, visible=f"{EMBY_ITEM} + {CHAPTER_DATA_READY}")
    items.remove(group)
    items.insert(list(items).index(hero) + 1, group)
    set_text(row(group, 34, 69, "Kapitel", "Reg37"), "left", 105)
    strip = control(group, "list", left=105, top=115, width=3630, height=373,
                    orientation="horizontal", preloaditems=1, onup=100, onback=100)
    strip.set("id", str(CHAPTER_LIST))
    for down in actions.findall("ondown"):
        strip.append(deepcopy(down))
        existing = down.get("condition")
        down.set("condition", f"[{existing}] + ![{EMBY_ITEM} + {HAS_CHAPTERS}]"
                 if existing else f"![{EMBY_ITEM} + {HAS_CHAPTERS}]")
    ET.SubElement(actions, "ondown", condition=f"{EMBY_ITEM} + {HAS_CHAPTERS}").text = str(CHAPTER_LIST)
    set_text(strip, "onclick", f"RunScript(script.embuary.scope.detailansicht,play-chapter,"
             f"$INFO[Container({CHAPTER_LIST}).ListItem.Property(ChapterItemId)],"
             f"$INFO[Container({CHAPTER_LIST}).ListItem.Property(ChapterTicks)])")
    set_text(strip, "content", f"plugin://script.embuary.scope.detailansicht/?item_id=$INFO[{CHAPTER_ITEM}]")
    for tag in ("itemlayout", "focusedlayout"):
        card = ET.SubElement(strip, tag, width="610", height="373")
        image(card, "common/white.jpg", 588, 361, aspect="stretch",
              diffuse="FF1B6770" if tag == "focusedlayout" else "E8222C36")
        image(card, "common/white.jpg", 564, 268, left=12, top=12,
              aspect="stretch", diffuse="FF182029")
        image(card, "$INFO[ListItem.Art(thumb)]", 564, 268, left=12, top=12,
              visible="!String.IsEmpty(ListItem.Art(thumb))")
        control(card, "label", left=25, top=100, width=538, height=92, align="center",
                label="$INFO[ListItem.Label2]", font="Reg37", textcolor="FFFFFFFF",
                visible="String.IsEmpty(ListItem.Art(thumb))")
        control(card, "label", left=25, top=284, width=416, height=68,
                label="$INFO[ListItem.Label]", font="Reg27", textcolor="FFFFFFFF")
        control(card, "label", left=447, top=284, width=120, height=68, align="right",
                label="$INFO[ListItem.Label2]", font="Reg23", textcolor="FFD0D9DE")


def episode_art(hero):
    no_season_art = "String.IsEmpty(ListItem.Art(season.poster))"
    poster = {"left": 105, "top": 95, "aspect": "keep"}
    image(hero, "$INFO[ListItem.Art(season.poster)]", 590, 885,
          visible=f"!{no_season_art}", **poster)
    image(hero, f"$INFO[{SEASON_POSTER}]", 590, 885,
          visible=f"{no_season_art} + [{SEASON_POSTER_READY}]", **poster)
    image(hero, "$INFO[ListItem.Art(tvshow.poster)]", 590, 885,
          visible=f"{no_season_art} + ![{SEASON_POSTER_READY}]", **poster)
    for source, focus in (("ListItem", "!Control.HasFocus(200)"),
                          ("Container(200).ListItem", "Control.HasFocus(200)")):
        thumb = f"{source}.Art(thumb)"
        image(hero, f"$INFO[{thumb}]", 1216, 684, left=2500, top=120, aspect="keep",
              visible=f"{focus} + !String.IsEmpty({thumb})"
                      f" + !String.IsEqual({thumb},{source}.Art(tvshow.poster))"
                      f" + !String.IsEqual({thumb},{source}.Art(season.poster))")


def change_header(layout, episode):
    detail_background(layout, episode)
    items = need(layout.find("./control[@id='500']"), "Infobereich")
    original = need(items.find("./control[@type='group']"), "Kopfbereich")
    actions = need(original.find(".//control[@id='100']"), "Wiedergabeaktionen")
    format_actions(actions)
    hero = ET.Element("control", type="group")
    set_text(hero, "top", 76)
    set_text(hero, "width", "100%")
    set_text(hero, "height", 1250)
    items.insert(list(items).index(original), hero)
    items.remove(original)

    image(hero, "common/white.jpg", 2990 if episode else 2690, 955, left=752, top=74,
          aspect="stretch", diffuse="89101922")
    if episode:
        episode_art(hero)
    else:
        image(hero, "$INFO[ListItem.Art(poster)]", 590, 885, left=105, top=95, aspect="keep")

    copy = control(hero, "group", left=803, top=109, width=2570, height=915)
    text_block = control(copy, "group", width=1600, height=715) if episode else copy
    if episode:
        row(text_block, 0, 70,
            "$INFO[ListItem.TVShowTitle]$INFO[ListItem.Season,   ·   Staffel ]$INFO[ListItem.Episode,   ·   Folge ]",
            "Reg37", "FF90D5D5")
    title = row(text_block, 79, 106, "$INFO[ListItem.Title]", "Bold70")
    if episode:
        set_text(title, "scroll", "true")
    row(text_block, 198, 66, "$INFO[ListItem.Year]$INFO[ListItem.Duration,   ·   ]"
        "$INFO[ListItem.MPAA,   ·   ]$INFO[ListItem.Genre,   ·   ]", "Reg32", "FFD0D9DE")
    fields = [("ListItem", "!Control.HasFocus(200)" if episode else None)]
    if episode:
        fields.append(("Container(200).ListItem", "Control.HasFocus(200)"))
    for source, visible in fields:
        tagline = row(text_block, 289, 63, f"$INFO[{source}.Tagline]", "Reg32", "FF90D5D5")
        if episode:
            set_text(tagline, "scroll", "true")
        plot = row(text_block, 370, 282, f"$INFO[{source}.Plot]", "Light40", kind="textbox")
        set_text(plot, "autoscroll", "true", delay="7000", time="5500", repeat="10000")
        if visible:
            set_text(tagline, "visible", visible)
            set_text(plot, "visible", visible)
    if episode:
        empty_plot = row(text_block, 370, 282, "$LOCALIZE[19055]", "Light40", kind="textbox")
        set_text(empty_plot, "visible", "Control.HasFocus(200) + String.IsEmpty(Container(200).ListItem.Plot)")
    copy.append(actions)
    row(text_block, 656, 44, "$INFO[ListItem.Director,Regie · ]$INFO[ListItem.Writer,   /   Drehbuch · ]",
        "Reg27", "FFD0D9DE")
    set_text(actions, "top", 726)
    progress = row(copy, 850, 55, "$INFO[ListItem.PercentPlayed,, % angesehen]", "Reg27", "FFD0D9DE")
    if episode:
        set_text(progress, "visible", f"!{WATCHED} + [{IN_PROGRESS}]")
        watched = row(copy, 850, 55, "Gesehen", "Reg27", "FF81DB8A")
        set_text(watched, "visible", WATCHED)
        unwatched = row(copy, 850, 55, "Noch nicht gesehen", "Reg27", "FFD0D9DE")
        set_text(unwatched, "visible", f"!{WATCHED} + ![{IN_PROGRESS}]")
    else:
        set_text(progress, "visible", IN_PROGRESS)
    change_widgets(items, actions, episode)
    add_chapter_row(items, hero, actions)


def add_collection_view(video, set_view):
    views = need(video.find("views"), "Videoansichten")
    group = need(video.find("./controls/control[@id='70']"), "Videoansichten")
    if COLLECTION_VIEW in views.text.split(",") or video.find(f".//control[@id='{COLLECTION_VIEW}']") is not None:
        raise ValueError("Die Ansichtsnummer für das Kollektionsraster ist bereits belegt.")
    views.text += "," + COLLECTION_VIEW
    clear_active = ET.Element("onunload")
    clear_active.text = f"ClearProperty({COLLECTION_VIEW_ACTIVE},videos)"
    video.insert(0, clear_active)
    clear_ready = ET.Element("onunload")
    clear_ready.text = f"ClearProperty({COLLECTION_VIEW_READY},videos)"
    video.insert(0, clear_ready)
    enable = ET.Element("onload")
    enable.text = f"SetProperty({COLLECTION_VIEW_READY},1,videos)"
    video.insert(0, enable)

    original = need(set_view.find(".//control[@id='560']/control/control"), "Kopfbereich der Kollektion")
    header = deepcopy(original)
    buttons = need(header.find(".//control[@id='100']"), "Schaltflächen der Kollektion")
    buttons.set("id", "6100")
    for icon_menu in buttons.findall(".//include[@content='IconMenu']"):
        set_parameter(icon_menu, "id", "6100")
    for direction in ("ondown", "onback"):
        set_text(buttons, direction, COLLECTION_VIEW)
    view = control(group, "group", visible=f"Control.IsVisible({COLLECTION_VIEW})")
    view.append(header)
    heading = row(view, 532, 42, "Filme", "Reg27")
    set_text(heading, "left", 70)
    panel = control(view, "panel", top=580, width="auto", height=1580,
                    visible=f"[!String.IsEmpty(Container.FolderPath) + "
                            f"String.IsEqual(Window(videos).Property({COLLECTION_VIEW_ACTIVE}),Container.FolderPath)] | "
                            f"String.Contains(Container.FolderPath,{COLLECTION_MARKER})",
                    orientation="vertical", preloaditems=4, onup=6100, onleft=900, pagecontrol=17)
    panel.set("id", COLLECTION_VIEW)
    set_text(panel, "viewtype", "panel", label="Kollektionsraster")
    ET.SubElement(panel, "include").text = "FocusBounce"
    ET.SubElement(panel, "include").text = "ScrollTime"
    for tag in ("itemlayout", "focusedlayout"):
        card = ET.SubElement(panel, tag, width="257", height="445")
        focused = tag == "focusedlayout"
        if focused:
            focus = ET.SubElement(card, "include", content="SetPropertyOnFocus")
            set_parameter(focus, "id", COLLECTION_VIEW)
        tile = control(card, "group", left="70.5", top=10)
        poster = ET.SubElement(tile, "include", content="PosterLayout")
        for name, value in {"mainlabel": "$INFO[ListItem.Title]", "sublabel": "", "thumblabel": "",
                            "id": COLLECTION_VIEW, "focused": str(focused).lower()}.items():
            set_parameter(poster, name, value)
        if focused:
            set_parameter(poster, "visible_forced", "true")


def rename_poster_description_view(movie_view, includes):
    movie_panel = need(movie_view.find(".//control[@id='60']/viewtype"), "Posteransicht mit Beschreibung")
    movie_panel.set("label", POSTER_DESCRIPTION)
    available = need(includes.find("./include[@name='AvailableViews']/definition"), "Verfügbare Ansichten")
    choice = next((entry for entry in available.findall("./control[@type='radiobutton']")
                   if entry.findtext("onclick") == "Container.SetViewMode(60)"), None)
    set_text(need(choice, "Menüeintrag für Poster mit Beschreibung"), "label", POSTER_DESCRIPTION)
    selector = need(includes.find(".//include[@name='ViewSelector']//control[@id='4100']/.."),
                    "Fenster der Ansichtsauswahl")
    set_text(selector, "width", 680)


def resize_settings_dialog(settings):
    controls = need(settings.find("controls"), "Einstellungsdialog")
    popup = need(controls.find("./control[@type='grouplist'][centerleft]"), "Rahmen des Einstellungsdialogs")
    set_text(popup, "width", 2640)
    set_text(popup, "height", "auto", max="1600")
    set_text(popup, "itemgap", 32)
    for animation in ("Visible_PopupOpenClose", "Dialog_PopupOpenClose"):
        include = need(popup.find(f"./include[.='{animation}']"), animation)
        include.text = None
        include.set("content", animation)
        set_parameter(include, "center", "1920,1080")

    heading = need(popup.find("./control/control[@id='2']/.."), "Überschrift der Einstellungen")
    set_text(heading, "height", 90)
    label = heading.find("./control[@id='2']")
    set_text(label, "height", 82)
    set_text(label, "font", "Reg37")
    set_text(label, "textoffsetx", 28)
    underline = need(heading.find("./include[.='GreenBar']"), "Trennlinie")
    heading.remove(underline)
    image(heading, "common/white.jpg", "100%", 3, top=87, aspect="stretch", diffuse="$VAR[AccentColor]")

    settings_group = need(popup.find("./control/control[@id='5']/.."), "Liste der Einstellungen")
    set_text(settings_group, "height", 1230)
    background = need(settings_group.find("./control[@type='image']"), "Hintergrund der Einstellungen")
    set_text(background, "width", "100%")
    set_text(background, "height", 1230)
    settings_list = settings_group.find("./control[@id='5']")
    settings_list.remove(need(settings_list.find("centerleft"), "Position der Einstellungen"))
    set_text(settings_list, "left", 32)
    set_text(settings_list, "width", 2552)
    set_text(settings_list, "top", 18)
    set_text(settings_list, "height", 1194)
    scrollbar = need(settings_group.find("./control[@id='60']"), "Bildlaufleiste")
    set_text(scrollbar, "width", 10)
    set_text(scrollbar, "right", 18)

    buttons = need(popup.find("./control[@id='100']"), "Schaltflächen der Einstellungen")
    set_text(buttons, "height", 90)
    set_text(buttons, "itemgap", 16)
    for button in buttons.findall("./control[@type='button']"):
        button.insert(0, ET.Element("height"))
        set_text(button, "height", 90)
        button.insert(0, ET.Element("font"))
        set_text(button, "font", "Reg37")
        set_text(button, "width", 440 if button.get("id") == "30" else 330)

    for template_id in ("7", "8", "9", "13"):
        template = need(controls.find(f"./control[@id='{template_id}']"), f"Einstellungszeile {template_id}")
        include = need(template.find("./include[.='DialogSettingsButton']"), "Vorlage der Einstellungszeile")
        include.text = None
        include.set("content", "DialogSettingsButton")
        set_parameter(include, "height", "90")
        font = ET.Element("font")
        font.text = "Reg37"
        template.insert(0, font)
        if template_id in ("8", "9"):
            set_text(template, "textwidth", 2150 if template_id == "8" else 1680)
        if template_id == "8":
            for name in ("radiowidth", "radioheight"):
                size = ET.Element(name)
                size.text = "54"
                template.insert(0, size)
    section = need(controls.find("./control[@id='14']"), "Abschnittstitel")
    set_text(section, "height", 90)
    set_text(section, "font", "Reg37")


def build(originals, set_view):
    info, window, video, movie_view, includes, settings = (parse(originals[name]) for name in FILES)
    for name in LAYOUTS:
        layout = need(info.find(f"./include[@name='{name}']"), name)
        change_header(layout, name == "EpisodeInfoLayout")
    change_routing(window)
    add_collection_view(video, set_view)
    rename_poster_description_view(movie_view, includes)
    resize_settings_dialog(settings)
    return dict(zip(FILES, map(serialize, (info, window, video, movie_view, includes, settings))))


def replace_atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temp = Path(pending.name)
        try:
            pending.write(data)
            pending.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def replace_skin(xml, current, target):
    changed = []
    try:
        for name in FILES:
            if current[name] != target[name]:
                replace_atomic(xml / name, target[name])
                changed.append(name)
    except OSError:
        for name in reversed(changed):
            replace_atomic(xml / name, current[name])
        raise
    return bool(changed)


def is_embuary_4k(skin_id):
    return skin_id == SKIN_ID


def change_skin(skin, backup_dir, *, restore=False):
    root = ET.parse(skin / "addon.xml").getroot()
    skin_id = root.get("id", "")
    resolution = root.find("./extension[@point='xbmc.gui.skin']/res[@folder='xml']")
    if not is_embuary_4k(skin_id) or resolution is None or (
        resolution.get("width"), resolution.get("height")
    ) != ("3840", "2160"):
        raise ValueError("Die Detailansicht benötigt das Embuary-4K-Layout mit 3840 × 2160 Koordinaten.")
    xml = skin / "xml"
    if any(not (xml / name).is_file() for name in FILES) or (not restore and not (xml / SET_VIEW).is_file()):
        raise ValueError("Dieser Embuary-Build enthält nicht die erwarteten Layout-Dateien.")
    current = {name: (xml / name).read_bytes() for name in FILES}
    if skin_id != SKIN_ID:
        backup_dir = backup_dir / skin_id
    backup = backup_dir / f"skin-{root.get('version')}.zip"
    if backup.exists():
        with ZipFile(backup) as archived:
            entries = set(archived.namelist())
            original = {name: archived.read("original/" + name) if "original/" + name in entries else current[name]
                        for name in FILES}
            previous = {name: archived.read("gepatcht/" + name) if "gepatcht/" + name in entries else original[name]
                        for name in FILES}
            older = {name: archived.read("vorher/" + name) for name in FILES
                     if "vorher/" + name in archived.namelist()}
        if any(current[name] not in (original[name], previous[name], older.get(name)) for name in FILES):
            raise ValueError("Die Skin-Dateien wurden seit der Sicherung verändert. Die Dateien wurden nicht überschrieben.")
    else:
        if restore:
            raise ValueError("Für diese Skin-Version gibt es noch keine Sicherung.")
        original = current
        previous = None
    target = original if restore else build(original, ET.parse(xml / SET_VIEW).getroot())
    if not restore and target != previous:
        backup_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=backup_dir, delete=False) as pending:
            temp = Path(pending.name)
        try:
            with ZipFile(temp, "w", ZIP_DEFLATED) as archived:
                for name in FILES:
                    archived.writestr("original/" + name, original[name])
                    archived.writestr("gepatcht/" + name, target[name])
                    if previous:
                        archived.writestr("vorher/" + name, previous[name])
            os.replace(temp, backup)
        finally:
            temp.unlink(missing_ok=True)
    return replace_skin(xml, current, target)
