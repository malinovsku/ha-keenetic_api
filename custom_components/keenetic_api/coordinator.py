"""The Keenetic API coordinator."""

from __future__ import annotations
from datetime import timedelta
import logging
import asyncio

from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator, 
    UpdateFailed,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.const import CONF_HOST

from .keenetic import Router
from .const import (
    DOMAIN, 
    FW_SANDBOX,
    COORD_FIREWARE,
    SCAN_INTERVAL_FIREWARE,
    COUNT_REPEATED_REQUEST_FIREWARE,
    TIMER_REPEATED_REQUEST_FIREWARE,
)

_LOGGER = logging.getLogger(__name__)


class KeeneticRouterCoordinator(DataUpdateCoordinator):
    def __init__(
            self,
            hass: HomeAssistant,
            router: Router,
            update_interval: int,
            entry: ConfigEntry
    ) -> None:
        self.router = router
        self.entry = entry
        self._host = entry.data[CONF_HOST]
        self.unique_id = f"{entry.unique_id}_full"
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}-{self._host}-full",
            update_interval=timedelta(seconds=update_interval),
        )

    async def _async_update_data(self):
        """Asynchronous update of all data."""
        _errr = None
        try:
            full_data = await self.router.custom_request()
            _LOGGER.debug(f"{self.router.mac} _async_update_data full_data {full_data}")
        except Exception as err:
            _LOGGER.debug(f"{self.router.mac} UpdateFailed _async_update_data (err {err})")
            _errr = err
        try:
            coordinator_firmware = self.hass.data[DOMAIN][self.entry.entry_id][COORD_FIREWARE]
            if (not coordinator_firmware.last_update_success) or _errr != None:
                await coordinator_firmware.async_refresh()
        except Exception:
                pass
        if _errr != None:
            raise UpdateFailed(f"{self.router.mac} UpdateFailed (err {_errr})")
        return full_data

    @property
    def device_info(self) -> DeviceInfo:
        """Set device info."""
        return DeviceInfo(
            configuration_url=self.router.url_router,
            connections={(CONNECTION_NETWORK_MAC, self.router.mac)},
            identifiers={(DOMAIN, self.router.mac)},
            manufacturer="Keenetic",
            name=self.entry.unique_id,
            model=self.router.model,
            hw_version=self.router.hw_type,
        )


class KeeneticRouterFirmwareCoordinator(DataUpdateCoordinator):
    def __init__(
            self,
            hass: HomeAssistant,
            router: Router,
            update_interval: int,
            entry: ConfigEntry
    ) -> None:
        self.router = router
        self.entry = entry
        self.unique_id = f"{entry.unique_id}_fw"
        self._host = entry.data[CONF_HOST]
        self._version_firmware = {}
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}-{self._host}-fw",
            update_interval=timedelta(seconds=update_interval),
        )

    async def _async_update_data(self):
        repeat=0
        while repeat < COUNT_REPEATED_REQUEST_FIREWARE:
            repeat += 1
            data_components_list = await self.router.components_list()
            if not isinstance(data_components_list, dict):
                raise UpdateFailed(
                    f"{self.router.mac} components/list returned "
                    f"{type(data_components_list).__name__}"
                )
            if not data_components_list.get('continued', False):
                break
            _LOGGER.debug(f"{self.router.mac} data_components_list not data {data_components_list}")
            await asyncio.sleep(TIMER_REPEATED_REQUEST_FIREWARE)
        firmware = {
            'new': data_components_list.get('firmware'),
            'current': data_components_list.get('local'),
            'sandbox': data_components_list.get('sandbox'),
        }
        if not isinstance(firmware['current'], dict):
            # components/list is admin-only. Read-only/manager router accounts
            # can be denied it, so keep the installed version from show/version
            # and expose the unavailable update information as unknown.
            version = await self.router.show_version()
            if not isinstance(version, dict) or not version.get('title'):
                raise UpdateFailed(
                    f"{self.router.mac} components/list has no firmware data "
                    "and show/version returned no installed version"
                )
            firmware['current'] = {
                'version': version.get('release'),
                'title': version.get('title'),
            }
            firmware['sandbox'] = firmware.get('sandbox') or version.get('sandbox')
        if not isinstance(firmware['new'], dict):
            _LOGGER.debug(
                f"{self.router.mac} firmware update information is unavailable; "
                "leaving latest version unknown"
            )
            firmware['new'] = None
            firmware['release_notes'] = None
            firmware['channel'] = None
            self._version_firmware = firmware
            return firmware
        previous_new = (self._version_firmware.get('new') or {}).get('version')
        previous_current = (self._version_firmware.get('current') or {}).get('version')
        new_version = firmware['new'].get('version')
        current_version = firmware['current'].get('version')
        if (
            not self._version_firmware
            or previous_new != new_version
            or previous_current != current_version
        ):
            repeat=0
            while repeat < COUNT_REPEATED_REQUEST_FIREWARE:
                repeat += 1
                channel = FW_SANDBOX.get(firmware.get('sandbox'), 'main')
                data_release_notes = await self.router.release_notes(new_version, channel)
                if not isinstance(data_release_notes, dict):
                    raise UpdateFailed(
                        f"{self.router.mac} release-notes returned "
                        f"{type(data_release_notes).__name__}"
                    )
                if not data_release_notes.get('continued', False):
                    break
                _LOGGER.debug(f"{self.router.mac} data_release_notes not data {data_release_notes}")
                await asyncio.sleep(TIMER_REPEATED_REQUEST_FIREWARE)
            webhelp = data_release_notes.get('webhelp')
            localized_notes = []
            if isinstance(webhelp, dict):
                localized_notes = webhelp.get('ru') or webhelp.get('en') or []
            release_note = localized_notes[0] if localized_notes and isinstance(localized_notes[0], dict) else {}
            firmware['release_notes'] = release_note.get('href')
            firmware['channel'] = release_note.get('title')
            self._version_firmware = firmware
        return self._version_firmware

    @property
    def device_info(self) -> DeviceInfo:
        """Set device info."""
        vfw = self._version_firmware.get("current")
        if vfw != None:
            sw_version = vfw.get("title")
        else:
            sw_version = None
        return DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, self.router.mac)},
            sw_version=sw_version,
        )


class KeeneticRouterRcInterfaceCoordinator(DataUpdateCoordinator):
    def __init__(
            self,
            hass: HomeAssistant,
            router: Router,
            update_interval: int,
            entry: ConfigEntry
    ) -> None:
        self.router = router
        self.entry = entry
        self._host = entry.data[CONF_HOST]
        self.unique_id = f"{entry.unique_id}_rc_interface"
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}-{self._host}-rc-interface",
            update_interval=timedelta(seconds=update_interval),
        )

    async def _async_update_data(self):
        """Asynchronous update of all data."""
        try:
            return await self.router.show_rc_interface()
        except Exception as err:
            _LOGGER.debug(f"{self.router.mac} UpdateFailed _async_update_data (err {err})")
            raise UpdateFailed(f"{self.router.mac} UpdateFailed {err}")

    @property
    def device_info(self) -> DeviceInfo:
        """Set device info."""
        return DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, self.router.mac)}
        )
