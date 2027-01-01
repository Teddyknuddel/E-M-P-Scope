"""Resolve Emby season backdrops without blocking the playback service."""
import re
from threading import Thread
from urllib.parse import urlencode
from urllib.request import build_opener

import xbmc
from collection import emby_session, fetch_item, NoRedirect

ERRORS = (OSError, ValueError, TypeError, RuntimeError, AttributeError, IndexError)


def valid(key):
    return bool(re.fullmatch(r'[A-Za-z0-9_-]+', str(key or '')))


def resolve(session, key, cache):
    server, user, token = session
    opener = build_opener(NoRedirect())

    def read(item_id):
        item_id = str(item_id)
        if not valid(item_id):
            return {}
        index = (server, user, item_id)
        if index not in cache:
            item = fetch_item(server, user, token, item_id, opener, 'ParentId')
            if not item:
                return {}
            if len(cache) >= 128:
                cache.pop(next(iter(cache)))
            cache[index] = item
        return cache[index]

    def image(item_id, tags):
        if valid(item_id) and tags:
            query = urlencode({'Tag': tags[0], 'MaxWidth': 1920})
            return f'{server}/emby/Items/{item_id}/Images/Backdrop/0?{query}'
        return ''

    item = read(key)
    if item.get('Type') not in ('Season', 'Episode'):
        return ''
    season = item if item['Type'] == 'Season' else read(item.get('SeasonId') or item.get('ParentId') or '')
    if season.get('Type') != 'Season':
        season = {}
    art = image(season.get('Id'), season.get('BackdropImageTags'))
    if art:
        return art
    for parent in (season, item):
        art = image(parent.get('ParentBackdropItemId'), parent.get('ParentBackdropImageTags'))
        if art:
            return art
    series = read(season.get('SeriesId') or item.get('SeriesId') or season.get('ParentId') or '')
    return image(series.get('Id'), series.get('BackdropImageTags')) if series.get('Type') == 'Series' else ''


class SeasonArt:
    def __init__(self, home):
        self.home = home
        self.cache = {}
        self.worker = None
        self.key = None
        self.clear()

    def clear(self):
        self.home.clearProperty('ScopeArtId')
        self.home.clearProperty('ScopeArtUrl')
        self.key = None

    def load(self, session, key):
        try:
            self.result = resolve(session, key, self.cache)
        except ERRORS:
            self.result = ''

    def tick(self, active):
        try:
            label = xbmc.getInfoLabel
            key = ''
            if (active and xbmc.getCondVisibility('Window.IsActive(videos) + !Container.IsUpdating + !ListItem.IsParentFolder + !Skin.HasSetting(HideBackground)')
                    and xbmc.getCondVisibility('Container.Content(seasons) | Container.Content(episodes) | String.Contains(Container.FolderPath,media_type=season)')
                    and not label('ListItem.Art(season.fanart)')
                    and any(label(name).startswith('plugin://plugin.video.embycon/')
                            for name in ('Container.FolderPath', 'ListItem.FolderPath', 'ListItem.FileNameAndPath'))):
                key = label('ListItem.Property(id)')
            if not valid(key):
                if self.key:
                    self.clear()
                return
            current = (self.home.getProperty('plugin.video.embycon-userid'), key)
            if self.key != current:
                self.clear()
                if self.worker and self.worker.is_alive():
                    return
                session = emby_session()
                if not session:
                    return
                self.key = current
                self.worker = Thread(target=self.load, args=(session, key), daemon=True)
                self.worker.start()
            if self.worker and not self.worker.is_alive():
                self.worker = None
                if self.result and key == label('ListItem.Property(id)'):
                    self.home.setProperty('ScopeArtUrl', self.result)
                    self.home.setProperty('ScopeArtId', key)
        except ERRORS:
            self.clear()
