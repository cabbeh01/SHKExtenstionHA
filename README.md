# Södra Hallands Kraft for Home Assistant

<img src="custom_components/sodra_hallands_kraft/brand/icon.png" width="88" alt="Lightning over waves" align="right">

Track electricity consumption in kWh from Södra Hallands Kraft (SHK) Mina Sidor. This unofficial community integration polls the portal once an hour. It has no affiliation with Södra Hallands Kraft.

**Beta · 0.1.8** — Automatic site discovery and recovery from stale portal requests have been tested offline. Live verification is pending. The portal can change without notice.

## Install

### HACS custom repository

1. Open HACS, select the three-dot menu and choose **Custom repositories**.
2. Enter `https://github.com/cabbe/SHKExtenstionHA` and select **Integration**.
3. Add the repository, find **Södra Hallands Kraft** and download it.
4. Restart Home Assistant.

### Manual installation

Copy the entire [sodra_hallands_kraft](custom_components/sodra_hallands_kraft) folder into the `custom_components` directory beside `configuration.yaml`. Check that the resulting path is `/config/custom_components/sodra_hallands_kraft/manifest.json`, then restart Home Assistant. For updates, replace the integration files and keep your existing configuration entry.

## Connect your account

1. Open **Settings → Devices & services → Add integration** and search for **Södra Hallands Kraft**.
2. Enter the customer number and password you use for Mina Sidor. Leave the JSON field blank to try the portal's default electricity site.
3. Choose daily, hourly or 15-minute history. Start with daily if you are unsure.
4. Check the site name and compare yesterday's reading with Mina Sidor.

Each customer number supports one configured site. If you have several sites, select the intended site manually before using its readings in automations.

### Choose another site or recover a failed setup

Sign in to Mina Sidor in Firefox. Open **Developer Tools → Network**, select the correct site and open electricity consumption. Change the date range if necessary. Select the successful **GetConsumption** POST request, open **Request** and copy the full JSON request body, including `data` and `selectedMeterServiceIds`. Paste it into the optional field during setup or use **Configure** on the existing integration. Leave it empty in **Configure** to retain the saved site.

Keep this body private. Never paste cookies, request headers, a HAR file or your password into the JSON field.

## Readings and history

- **Energy consumption** and **Energy total** both report year-to-date consumption. Use only one for a given calculation to avoid double counting. The first uses Home Assistant's increasing-total state class.
- **Today**, **Yesterday** and **This month** use daily readings in Stockholm time. The portal can publish readings late. A missing day can appear as zero.
- **Last hour** reports the latest available interval. With 15-minute history it covers a quarter hour. Check its timestamp before using it.
- The **Energy consumption** sensor's `history` attribute holds up to 280 timestamp/value pairs. Hourly and quarter-hour history depend on the meter. When detail is unavailable the integration can fall back to daily history.

## Troubleshooting

**HTTP 500 during setup** — Confirm consumption loads in Mina Sidor. Check the installed version in `manifest.json` and restart Home Assistant after copying files. The integration tries a fresh login and refreshes matching site data once. If the error persists, replace the saved request body as described above.

**Login rejected** — Verify your customer number and password in the portal. Interactive login methods such as BankID and CAPTCHA are unsupported.

**Reporting a problem** — Include the integration version, Home Assistant version, selected resolution and redacted error message. Remove addresses, account and meter identifiers, readings, cookies and login details. Review screenshots and logs before sharing them.

## Privacy and development

Home Assistant stores credentials and the site configuration locally in its configuration entry. Protect your backups. The device name and some sensor attributes can include an address and account identifiers. The integration communicates with the SHK portal and has no separate telemetry service.

The standalone [command-line client](docs/cli.md) is optional. Its dependencies are separate from Home Assistant.

Run the offline checks from the repository root with Python 3.12 or newer.

```sh
python -m pip install -r requirements.txt aiohttp tzdata
python -m unittest discover -s tests -v
```

GitHub Actions also runs Hassfest and HACS validation. See the [release checklist](docs/release.md) before publishing.

[MIT license](LICENSE)
