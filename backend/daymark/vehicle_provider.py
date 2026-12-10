"""Vehicle identification and ephemeral market estimates."""

import json
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from http.client import HTTPException as TransportError, HTTPSConnection
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException

from .db import InstanceSecret, now
from .integration_usage import EMPTY_USAGE, usage_by_id, record_usage
from .market_credentials import read_instance_secret

CARAPI_KEY = "carapi_api_key"
VEHICLE_SETTINGS = "vehicle_settings"
CARAPI_USAGE_ID = "instance"
FLAGS = {"vinLookup": "vehicle_vin_lookup", "plateLookup": "vehicle_plate_lookup", "estimates": "vehicle_estimates"}


def vehicle_settings(db, settings):
    stored = read_instance_secret(db, settings, VEHICLE_SETTINGS)
    return json.loads(stored) if stored is not None else {key: getattr(settings, name) for key, name in FLAGS.items()}


def carapi_key(db, settings):
    stored = read_instance_secret(db, settings, CARAPI_KEY)
    return stored if stored is not None else settings.carapi_api_key.get_secret_value() if settings.carapi_api_key else None


def vehicle_availability(db, settings):
    flags = vehicle_settings(db, settings)
    keyed = bool(carapi_key(db, settings))
    return {"vinLookup": flags["vinLookup"], "plateLookup": flags["plateLookup"] and flags["vinLookup"] and keyed,
            "estimates": flags["estimates"] and keyed}


def vehicle_admin_status(db, settings):
    key = db.get(InstanceSecret, CARAPI_KEY)
    return {**vehicle_settings(db, settings),
            "settingsSource": "daymark" if db.get(InstanceSecret, VEHICLE_SETTINGS) else "server",
            "keySource": "daymark" if key else "server" if settings.carapi_api_key else None,
            **usage_by_id(db, "carapi", [CARAPI_USAGE_ID]).get(CARAPI_USAGE_ID, EMPTY_USAGE)}


def provider_json(url, params):
    endpoint = urlsplit(url)
    client = HTTPSConnection(endpoint.hostname, timeout=7)
    try:
        # The providers are fixed hosts. Never include their URL, credentials, or raw reply in an error.
        client.request("GET", endpoint.path + "?" + urlencode(params), headers={"Accept": "application/json"})
        response = client.getresponse()
        if response.status == 429:
            raise HTTPException(429, "The vehicle lookup limit was reached. Try again later.")
        if response.status == 404:
            return None
        if response.status != 200:
            raise ValueError
        result = json.loads(response.read(262_145))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, TransportError, ValueError):
        raise HTTPException(502, "The vehicle provider could not complete this lookup.") from None
    finally:
        client.close()


def decode_vin(vin):
    data = provider_json(f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}", {"format": "json"})
    rows = data.get("Results") if data else None
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
    make, model, year = (row.get(key) for key in ("Make", "Model", "ModelYear"))
    if not isinstance(make, str) or not make or not isinstance(model, str) or not model or not str(year).isdigit():
        raise HTTPException(404, "This VIN could not be identified. You can enter the details yourself.")
    if int(year) < 1900 or int(year) > now().year + 1:
        raise HTTPException(404, "This VIN could not be identified. You can enter the details yourself.")
    return {"make": make[:60], "model": model[:80], "year": int(year), "trim": str(row.get("Trim") or "")[:80]}


def lookup_plate(db, key, plate, state):
    result = provider_json(f"https://api.carapi.dev/v1/plate-to-vin/{plate}", {"token": key, "country": "US", "state": state})
    if result is not None:
        record_usage(db, "carapi", CARAPI_USAGE_ID)
    return result.get("vin") if result else None


def market_preview(db, key, vehicle):
    params = {"token": key, "country": vehicle.country, "year": vehicle.year,
              "make": vehicle.make.lower(), "model": vehicle.model.lower()}
    if vehicle.fuel:
        params["fuel"] = vehicle.fuel
    if vehicle.odometer is not None:
        distance = Decimal(vehicle.odometer) * (Decimal("1.609344") if vehicle.odometer_unit == "mi" else 1)
        mileage = int(distance.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if mileage > 1_000_000:
            raise HTTPException(422, "This odometer reading is outside CarAPI.dev coverage.")
        params["mileage"] = mileage
    row = provider_json("https://api.carapi.dev/v1/vehicle-valuation", params)
    if row is None:
        raise HTTPException(404, "CarAPI.dev has no estimate for these vehicle details.")
    record_usage(db, "carapi", CARAPI_USAGE_ID)
    currency = "USD" if vehicle.country == "US" else "EUR"
    try:
        amount = Decimal(str(row.get("valuationPrice")))
        if not amount.is_finite() or not 0 < amount <= 9_999_999 or row.get("currency") != currency:
            raise ValueError
        amount = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (ValueError, DecimalException):
        raise HTTPException(502, "CarAPI.dev did not return a usable estimate.") from None
    return {"source": "CarAPI.dev", "date": now().date(), "amount": amount,
            "currency": currency, "country": vehicle.country}
