<img src="custom_components/sodra_hallands_kraft/brand/icon.png" width="88" alt="" align="right">

# Södra Hallands Kraft for Home Assistant

Track your electricity use in kWh with seven sensors powered by [Mina Sidor](https://portalshk.sodrahallandskraft.se). Compare today with yesterday, follow your monthly total, and chart consumption in intervals as short as 15 minutes.

**Version 0.1.8** · Home Assistant 2024.12 or later · Hourly updates

[Installation](#installation) · [Setup](#setup) · [Sensors](#sensors) · [Troubleshooting](#troubleshooting)

## Installation

### HACS

1. Open **HACS → ⋮ → Custom repositories**.
2. Paste the repository URL below, select **Integration**, and choose **Add**.

   ```text
   https://github.com/cabbeh01/SHKExtenstionHA
   ```

3. In HACS, search for **Södra Hallands Kraft** and select **Download**.
4. Restart Home Assistant.

<details>
<summary>Manual installation</summary>

Download the [repository ZIP](https://github.com/cabbeh01/SHKExtenstionHA/archive/refs/heads/main.zip) and extract it. Copy the entire `custom_components/sodra_hallands_kraft` folder into the `custom_components` directory beside `configuration.yaml`.

Check that `/config/custom_components/sodra_hallands_kraft/manifest.json` exists, then restart Home Assistant. To update, replace the same folder and restart. Keep your existing configuration entry.

</details>

## Setup

Have your Mina Sidor customer number and password ready. The integration supports one electricity site per customer number.

1. Go to **Settings → Devices & services → Add integration** and search for **Södra Hallands Kraft**.
2. Enter your customer number and password. Leave **GetConsumption JSON body** blank to use your default site.
3. Choose **Day**, **Hour**, or **15 minutes** for **History resolution**. Start with **Day** if you're unsure.
4. Check the site name and compare **Yesterday** with the reading in Mina Sidor before using the sensors in automations.

To change the history resolution later, select **Configure** on the integration. Leave the JSON field blank to keep your current site.

## Sensors

| Sensor | What it shows |
| --- | --- |
| **Energy consumption** | Consumption since January 1, with the `total_increasing` state class and a `history` attribute |
| **Energy total** | The same year-to-date reading with the `total` state class |
| **Today** | Consumption reported for today |
| **Yesterday** | Consumption reported for the previous calendar day |
| **This month** | Consumption since the first day of the month |
| **Last month** | Consumption reported for the previous calendar month, including December when viewed in January |
| **Last hour** | The latest available interval, which covers 15 minutes when using quarter-hour history |

Use only one of the two year-to-date sensors in a calculation to avoid counting the same electricity twice. Calendar days follow Stockholm time.

### History and updates

Home Assistant checks Mina Sidor once an hour, even when you select 15-minute history. The resolution controls the length of each interval in your chart. The `history` attribute on **Energy consumption** holds up to 280 timestamp and value pairs.

Hourly and 15-minute readings depend on your meter. If detailed readings are unavailable, the integration can fall back to daily history.

## Choose another site

Use these steps if you have multiple sites or setup can't find your default site.

1. Sign in to [Mina Sidor](https://portalshk.sodrahallandskraft.se) and open **Developer Tools → Network** in your browser.
2. Select the site you want and open its electricity consumption page. Change the date range if you don't see a new request.
3. Select a successful **GetConsumption** POST request. In **Chrome**, open **Payload → View source**. In **Firefox**, open **Request** and switch to the raw view.
4. Copy the entire JSON body, including `data` and `selectedMeterServiceIds`.
5. Paste it into the optional JSON field during setup. For an existing integration, open **Configure** and paste it into **New GetConsumption JSON body**.

**Keep the request body private.** Copy only the JSON. Never paste cookies, headers, a HAR file, or your password into this field.

## Troubleshooting

### Why is a reading zero or out of date?

Mina Sidor can publish readings late. A missing day may appear as zero. Compare the same date in the portal and check the `last_updated` attribute on **Last hour** to see which interval it covers.

### Why was my login rejected?

Check that you can sign in to Mina Sidor with your customer number and password. The integration can't complete BankID or CAPTCHA prompts.

### What should I do about an HTTP 500 error?

Check that electricity consumption loads in Mina Sidor. If you installed manually, confirm the version in `manifest.json` and restart Home Assistant. If the error persists, [refresh the saved site request](#choose-another-site).

## Privacy and support

Home Assistant stores your credentials and site configuration locally. Protect your backups. Device names and sensor attributes may include your address or account identifiers. The integration communicates with the SHK portal and has no separate telemetry service.

[Report an issue](https://github.com/cabbeh01/SHKExtenstionHA/issues) with your Home Assistant version, integration version, history resolution, and the error message. Remove personal details, meter identifiers, readings, cookies, and credentials from logs and screenshots before sharing them.

This community integration is independent of Södra Hallands Kraft.

[MIT license](LICENSE) · [Optional command-line client](docs/cli.md)
