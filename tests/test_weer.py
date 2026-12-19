"""Weer per uur: Met.no erbij als er geen weerdienst met uurverwachting is."""
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntriesFlowManager
from homeassistant.data_entry_flow import FlowResultType

from custom_components.mijnslimhuis.weer import OPT_WEATHER_ADDED, async_ensure_hourly_weather


def _flow(result_type=FlowResultType.CREATE_ENTRY):
    return patch.object(ConfigEntriesFlowManager, "async_init", AsyncMock(return_value={"type": result_type}))


async def test_adds_met_once_when_only_daily_weather(hass, entry):
    entry.add_to_hass(hass)
    hass.states.async_set("weather.buienradar", "cloudy", {"supported_features": 1})
    with _flow() as init:
        await async_ensure_hourly_weather(hass, entry)
        assert init.call_args.args[0] == "met" and init.call_args.kwargs["context"]["source"] == "onboarding"
        assert entry.options[OPT_WEATHER_ADDED] is True
        init.reset_mock()
        await async_ensure_hourly_weather(hass, entry)     # al eens gedaan: verwijderd blijft verwijderd
        init.assert_not_called()


async def test_leaves_hourly_weather_alone(hass, entry):
    entry.add_to_hass(hass)
    hass.states.async_set("weather.thuis", "sunny", {"supported_features": 3})
    with _flow() as init:
        await async_ensure_hourly_weather(hass, entry)
        init.assert_not_called()
    assert OPT_WEATHER_ADDED not in entry.options


async def test_no_flag_when_met_could_not_be_added(hass, entry):
    entry.add_to_hass(hass)
    with _flow(FlowResultType.ABORT):
        await async_ensure_hourly_weather(hass, entry)
    assert OPT_WEATHER_ADDED not in entry.options
