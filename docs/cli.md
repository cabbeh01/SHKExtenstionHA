# SHK Consumption Client

A small Python client for Södra Hallands Kraft's Mina Sidor.

It:

1. opens the login page,
2. sends `POST /default.aspx/Authenticate`,
3. lets `requests.Session` store the response cookies,
4. sends the authenticated `GetConsumption` request,
5. unwraps common ASP.NET `{"d": ...}` responses.

## 1. Install

Python 3.10+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 2. Save your GetConsumption body

Follow the [browser instructions for Chrome and Firefox](../README.md#choose-another-site) to copy the full JSON request body from Mina Sidor. Keep it private.

Save the full JSON body as:

```text
consumption_body.json
```

The file should have the same outer shape as the browser request:

```json
{
  "data": "{\"SiteId\":\"EXAMPLE-SITE\"}",
  "selectedMeterServiceIds": "[]"
}
```

Use your real captured body. `consumption_body.example.json` is only an example and does not contain all portal-specific fields.

## 3. Credentials

The safest simple option is to let the CLI prompt you:

```bash
python cli.py --payload consumption_body.json
```

The password is entered using `getpass`, so it is not shown in the terminal.

Alternatively use environment variables:

```bash
export SHK_USER='YOUR_CUSTOMER_NUMBER'
export SHK_PASSWORD='YOUR_PASSWORD'
python cli.py --payload consumption_body.json
```

Do not commit credentials or your captured payload to a public Git repository.

## 4. Fetch a specific period

The program can patch the dates in the captured payload before sending it:

```bash
python cli.py \
  --payload consumption_body.json \
  --start 2026-08-01 \
  --end 2026-08-03
```

It updates:

- `StartDate`
- `EndDate`
- `DateInterval` (set to the end date)

## 5. Save the returned data

```bash
python cli.py \
  --payload consumption_body.json \
  --start 2026-08-01 \
  --end 2026-08-03 \
  --output consumption.json
```

## Using it from your own Python code

```python
import os

from shk_client import SHKClient

client = SHKClient()

client.authenticate(
    os.environ["SHK_USER"],
    os.environ["SHK_PASSWORD"],
)

data = client.get_consumption_from_file(
    "consumption_body.json",
    start_date="2026-08-01",
    end_date="2026-08-03",
)

print(data)
```

The important part is `requests.Session()`: cookies returned by the authentication endpoint are automatically reused by the subsequent `GetConsumption` request.

## If login fails

Run the browser login once with DevTools open and compare the login request with `SHKClient.authenticate()`.

The current implementation sends:

```json
{
  "user": "...",
  "password": "...",
  "captcha": ""
}
```

to:

```text
https://portalshk.sodrahallandskraft.se/default.aspx/Authenticate
```

If the portal later adds CSRF tokens, a mandatory CAPTCHA, BankID-only authentication, or changes its internal API, the client will need to be adjusted.
