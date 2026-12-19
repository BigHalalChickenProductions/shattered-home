import asyncio
import datetime
import os

import decky

from shatteredhome.bluetooth import read_controllers
from shatteredhome.heroic import HeroicLibrary, heroic_cache_dirs
from shatteredhome.home_errors import FILE_NAME, append_log, start_entry
from shatteredhome.kv import KvStore
from shatteredhome.lutris import LutrisLibrary, lutris_db_paths
from shatteredhome.migrate import OLD_PLUGIN_DIRS, carry_over, old_data_path
from shatteredhome import media, weather, webapps
from shatteredhome.touch import TouchKeeper
from shatteredhome.glance_backend import GlanceMethods
from shatteredhome.store_lookup import RegistryCache, key_for_appid, store_for_appid

DATA_PATH = os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "data.json")
for _old in OLD_PLUGIN_DIRS:
    if carry_over(old_data_path(decky.DECKY_PLUGIN_SETTINGS_DIR, _old), DATA_PATH):
        decky.logger.info(f"[shattered-home] carried over data from {_old}")
        break
KV = KvStore(DATA_PATH)
REGISTRY = RegistryCache(
    os.path.join(decky.DECKY_USER_HOME, ".local", "share", "unifideck", "shortcuts_registry.json")
)

HEROIC = HeroicLibrary(heroic_cache_dirs(decky.DECKY_USER_HOME))
LUTRIS = LutrisLibrary(lambda flatpak: lutris_db_paths(decky.DECKY_USER_HOME, flatpak))


class Plugin(GlanceMethods):
    async def kv_get(self, key: str):
        return KV.get(key)

    async def kv_set(self, key: str, value) -> None:
        KV.set(key, value)

    async def kv_delete(self, key: str) -> None:
        KV.delete(key)

    async def kv_delete_prefix(self, prefix: str) -> int:
        return KV.delete_prefix(prefix)

    async def get_store(self, appid: int):
        try:
            return store_for_appid(REGISTRY.get(), int(appid))
        except Exception:
            decky.logger.exception("[shattered-home] get_store failed")
            return None

    async def get_unifideck_key(self, appid: int):
        # {"store": "gog", "id": "1450711444"}: the key Unifideck's own backend takes (e.g. its get_playtime), or None.
        try:
            return key_for_appid(REGISTRY.get(), int(appid))
        except Exception:
            decky.logger.exception("[shattered-home] get_unifideck_key failed")
            return None

    async def get_heroic_description(self, runner: str, app_name: str):
        try:
            return HEROIC.description(str(runner), str(app_name))
        except Exception:
            decky.logger.exception("[shattered-home] get_heroic_description failed")
            return None

    async def get_lutris_playtime(self, game_id: int, flatpak: bool):
        # {"hours": 12.5, "lastplayed": 1792588711} from Lutris's pga.db (the shortcut's install), or None.
        try:
            return LUTRIS.playtime(int(game_id), bool(flatpak))
        except Exception:
            decky.logger.exception("[shattered-home] get_lutris_playtime failed")
            return None

    async def get_controller_batteries(self):
        # [{"name", "percent"}] for connected Bluetooth controllers, from BlueZ; busctl runs off the event loop.
        try:
            return await asyncio.to_thread(read_controllers, log=lambda reason: decky.logger.warning(f"[shattered-home] controller batteries: {reason}"))
        except Exception:
            decky.logger.exception("[shattered-home] get_controller_batteries failed")
            return []

    async def log_home_error(self, entry: str) -> None:
        # Home recovered from an error (src/home/RouteGuard): kept in the plugin's own log for a bug report.
        try:
            append_log(decky.DECKY_PLUGIN_LOG_DIR, f"v{decky.DECKY_PLUGIN_VERSION} {entry}"[:8000])
        except Exception:
            decky.logger.exception("[shattered-home] log_home_error failed")

    async def webapps_status(self):
        # Web apps open in Google Chrome (Flatpak): installed or not, for the Add web app screen.
        installed = await asyncio.to_thread(webapps.chrome_installed)
        return {"chrome": installed}

    async def webapp_shortcut(self, url: str, tv: bool, kiosk: bool = True):
        # The Steam shortcut for one web app: Chrome made able to see controllers, then the launch line.
        url = webapps.normalize_url(url)
        if not webapps.is_web_url(url):
            return {"error": "That doesn't look like a web address."}
        if not await asyncio.to_thread(webapps.chrome_installed):
            return {"error": "Google Chrome isn't installed. Install it from the Discover store in Desktop Mode."}
        await asyncio.to_thread(webapps.prepare_chrome)
        return {"url": url, **webapps.launch(url, bool(tv), decky.DECKY_USER_HOME, kiosk=bool(kiosk))}

    async def webapps_to_update(self):
        # Web apps whose launch line is missing a newer Chrome flag; the frontend gives them the new line.
        return await asyncio.to_thread(webapps.web_apps_to_update, decky.DECKY_USER_HOME)

    async def webapp_ids(self):
        return await asyncio.to_thread(webapps.web_app_ids, decky.DECKY_USER_HOME)

    async def media_items(self, recordings: bool = True):
        # The Media page: screenshots from the files (used when Steam's own list is not there) and saved recordings.
        shots = await asyncio.to_thread(media.screenshots, decky.DECKY_USER_HOME)
        clips = await asyncio.to_thread(media.recordings, decky.DECKY_USER_HOME) if recordings else []
        return {"screenshots": shots, "recordings": clips}

    async def media_delete(self, path: str):
        return await asyncio.to_thread(media.delete_screenshot, decky.DECKY_USER_HOME, path)

    async def sgdb_squares(self, account=None):
        # Square capsules kept by the SteamGridDB plugin fork (one per game, beside Steam's vertical capsule).
        return await asyncio.to_thread(media.square_capsules, decky.DECKY_USER_HOME, account)

    async def sgdb_square(self, account=None, appid=0):
        return await asyncio.to_thread(media.square_capsule, decky.DECKY_USER_HOME, account, appid)

    async def media_picture(self, path: str):
        return await asyncio.to_thread(media.full_picture, decky.DECKY_USER_HOME, path)

    async def webapp_icon(self, url: str):
        return await asyncio.to_thread(webapps.site_icon, webapps.normalize_url(url))

    async def home_weather(self):
        # Home's top bar: the weather where the Deck is (Open-Meteo), or None offline before any answer.
        try:
            return await asyncio.to_thread(weather.weather)
        except Exception:
            decky.logger.exception("[shattered-home] weather failed")
            return None

    async def get_version(self):
        # The installed version, from package.json at install time (Decky's environment); the updater compares it.
        return decky.DECKY_PLUGIN_VERSION

    async def _keep_touch(self):
        loop = asyncio.get_event_loop()
        while True:
            try:
                await asyncio.to_thread(self._touch.tick, loop.time())
            except Exception:
                decky.logger.exception("[shattered-home] touch keeper failed")
                return
            await asyncio.sleep(0.5)

    async def _main(self):
        decky.logger.info("[shattered-home] backend started")
        # Web apps: keeps the controller script in every page of the web-app Chrome while one is open.
        # A on a text box in a web app: the frontend opens Steam's on-screen keyboard (event webapp_keyboard).
        self._injector = webapps.Injector(lambda m: decky.logger.info(f"[shattered-home] {m}"),
                                          on_keyboard=lambda: decky.emit("webapp_keyboard"))
        self._injector_task = asyncio.get_event_loop().create_task(self._injector.run())
        # Web apps: the touchscreen as real touches (not a mouse) while one has the focus.
        self._touch = TouchKeeper(lambda: webapps.web_app_ids(decky.DECKY_USER_HOME),
                                  lambda m: decky.logger.info(f"[shattered-home] {m}"))
        self._touch_task = asyncio.get_event_loop().create_task(self._keep_touch())
        # Our own log records each start-up and where it is, so a report can show the location without an error.
        try:
            now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            path = os.path.join(decky.DECKY_PLUGIN_LOG_DIR, FILE_NAME)
            append_log(decky.DECKY_PLUGIN_LOG_DIR, start_entry(decky.DECKY_PLUGIN_VERSION, now, path))
        except Exception:
            decky.logger.exception("[shattered-home] start-up log entry failed")

    async def _unload(self):
        injector = getattr(self, "_injector", None)
        if injector:
            injector.stop()
        task = getattr(self, "_injector_task", None)
        if task:
            task.cancel()
        touch_task = getattr(self, "_touch_task", None)
        if touch_task:
            touch_task.cancel()
        touch = getattr(self, "_touch", None)
        if touch:
            touch.close()
        decky.logger.info("[shattered-home] backend stopped")
