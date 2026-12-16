from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import requests


class SHKError(RuntimeError):
    """Base error for the SHK client."""


class SHKAuthenticationError(SHKError):
    """Raised when authentication appears to have failed."""


class SHKClient:
    BASE_URL = "https://portalshk.sodrahallandskraft.se"
    LOGIN_PAGE_URL = f"{BASE_URL}/default.aspx"
    AUTH_URL = f"{BASE_URL}/default.aspx/Authenticate"
    CONSUMPTION_URL = f"{BASE_URL}/Consumption/Consumption.aspx/GetConsumption"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Content-Type": "application/json; charset=utf-8",
                "X-Requested-With": "XMLHttpRequest",
                "User-Agent": "SHKConsumptionClient/1.0",
            }
        )

    def authenticate(self, user: str, password: str, captcha: str = "") -> Any:
        """
        Authenticate against SHK Mina Sidor.

        requests.Session automatically stores Set-Cookie headers returned by
        the portal, so subsequent requests use the authenticated session.
        """
        # This initial GET is not always required, but makes the request flow
        # closer to a normal browser session and lets the server seed cookies.
        self.session.get(self.LOGIN_PAGE_URL, timeout=self.timeout)

        response = self.session.post(
            self.AUTH_URL,
            json={
                "user": user,
                "password": password,
                "captcha": captcha,
            },
            headers={
                "Origin": self.BASE_URL,
                "Referer": self.LOGIN_PAGE_URL,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()

        result = unwrap_aspnet_response(response)

        # The user observed that a successful login returns a cookie.
        if not self.session.cookies:
            raise SHKAuthenticationError(
                f"Login returned HTTP {response.status_code}, but no session cookie "
                "was stored."
            )

        # Catch a few common API response shapes without depending on an
        # undocumented exact response schema.
        if result is False:
            raise SHKAuthenticationError("The portal reported that login failed.")

        if isinstance(result, dict):
            lowered = {str(k).lower(): v for k, v in result.items()}
            if lowered.get("success") is False or lowered.get("authenticated") is False:
                raise SHKAuthenticationError("Login failed.")

        return result

    def get_consumption(self, request_body: dict[str, Any]) -> Any:
        """
        Fetch consumption data using an already authenticated session.

        request_body can be either:
          1) the exact outer browser request body:
             {"data": "{\"StartDate\": ... }"}
          2) the inner consumption object itself.

        In case (2), it will automatically be wrapped as {"data": "..."}.
        """
        if not self.session.cookies:
            raise SHKAuthenticationError("authenticate() must be called first.")

        body = normalize_consumption_body(request_body)

        response = self.session.post(
            self.CONSUMPTION_URL,
            json=body,
            headers={
                "Origin": self.BASE_URL,
                "Referer": f"{self.BASE_URL}/consumption/consumption.aspx",
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return unwrap_aspnet_response(response)

    def get_consumption_from_file(
        self,
        payload_file: str | Path,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> Any:
        """
        Load the exact GetConsumption request body from a JSON file.
        Optionally replace StartDate, EndDate and DateInterval before sending.
        """
        path = Path(payload_file)

        with path.open("r", encoding="utf-8") as f:
            body = json.load(f)

        if start_date is not None or end_date is not None:
            body = patch_dates(body, start_date=start_date, end_date=end_date)

        return self.get_consumption(body)


def normalize_consumption_body(body: dict[str, Any]) -> dict[str, Any]:
    fields = dict(body)
    meters = fields.pop("selectedMeterServiceIds", "[]")
    data = fields.get("data", fields)
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if not isinstance(meters, str):
        meters = json.dumps(meters, separators=(",", ":"))
    return {"data": data, "selectedMeterServiceIds": meters}


def patch_dates(
    body: dict[str, Any],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """
    Update dates in either the outer or inner GetConsumption body.

    The portal body normally contains:
      StartDate
      EndDate
      DateInterval

    DateInterval is set to end_date because that is how the captured browser
    request behaved.
    """
    result = dict(body)

    if "data" in result:
        inner = result["data"]

        if isinstance(inner, str):
            inner = json.loads(inner)
        elif isinstance(inner, dict):
            inner = dict(inner)
        else:
            raise SHKError("The 'data' field must be a JSON string or object.")

        if start_date is not None:
            inner["StartDate"] = start_date

        if end_date is not None:
            inner["EndDate"] = end_date
            inner["DateInterval"] = end_date

        result["data"] = json.dumps(
            inner,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return result

    if start_date is not None:
        result["StartDate"] = start_date

    if end_date is not None:
        result["EndDate"] = end_date
        result["DateInterval"] = end_date

    return result


def unwrap_aspnet_response(response: requests.Response) -> Any:
    """
    ASP.NET PageMethods commonly return data inside a top-level "d" value,
    and that value can itself be JSON encoded as a string.
    """
    try:
        value: Any = response.json()
    except ValueError:
        return response.text

    if isinstance(value, dict) and "d" in value:
        value = value["d"]

    # Some ASP.NET endpoints JSON-encode the payload one extra time.
    for _ in range(3):
        if not isinstance(value, str):
            break

        stripped = value.strip()
        if not stripped:
            break

        try:
            value = json.loads(stripped)
        except (json.JSONDecodeError, TypeError):
            break

    return value
