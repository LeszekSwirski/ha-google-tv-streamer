"""Data coordinator for Google TV Streamer."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .adb import GoogleTVStreamerADB
from .const import DOMAIN
from .transport import ADB_CONNECTION_EXCEPTIONS

SCAN_INTERVAL = timedelta(seconds=10)
_LOGGER = logging.getLogger(__name__)


class GoogleTVStreamerDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll Google TV Streamer state over ADB."""

    def __init__(
        self,
        hass: HomeAssistant,
        adb: GoogleTVStreamerADB,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            logger=_LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=SCAN_INTERVAL,
        )
        self.adb = adb
        self.entry = entry

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest streamer state."""
        try:
            current_app = await self.hass.async_add_executor_job(self.adb.current_app)
            now_playing = await self.hass.async_add_executor_job(self.adb.now_playing)
        except ADB_CONNECTION_EXCEPTIONS as err:
            raise UpdateFailed(f"Error communicating with Google TV Streamer: {err}") from err
        return {
            "current_app": current_app,
            "now_playing": now_playing,
            "position_updated_at": dt_util.utcnow(),
        }
