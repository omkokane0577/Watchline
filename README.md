# Watchline

A small, local HTTP monitor for Windows, macOS and Linux. Watchline checks endpoints about once a minute, keeps 30 days of samples in SQLite and shows when a service is using up its downtime allowance. It uses the Python standard library and plain browser JavaScript.

## Run locally

Install Python 3.10 or newer. On Windows, double-click **Start-Watchline.cmd**. On macOS or Linux, run `python3 app.py`. Keep the terminal open. The dashboard opens at http://127.0.0.1:3187/ and Ctrl+C stops the server. Use `python app.py --no-browser` to skip opening a browser.

The first monitor checks Watchline itself. Choose **Add monitor**, enter a name, a trusted HTTP or HTTPS endpoint and a target, then select **Check now**. Use only endpoints you are authorized to monitor. Do not put secrets in URLs. Requests use GET and follow redirects. This is a single-user loopback application without login. Do not expose it to a network.

## Reading the dashboard

- Choose 24 hours or 30 days. Each bar represents one of the last 48 checks in that window. No samples means unknown availability.
- A response with a final HTTP status of 200–399 counts as up. Network errors and 4xx or 5xx responses count as down. P95 is the nearest-rank 95th percentile of successful response times to headers.
- Budget used = failed check percentage divided by allowed failure percentage, expressed as a percentage. At a 99% target, one failure in 100 checks uses the full budget. The dashboard flags monitors from 80%. Frequent manual checks change the sample mix.
- Consecutive failures become one incident. The next success marks recovery. Incidents are reconstructed within the selected window. Outages during sleep, pauses or shutdown cannot be measured.
- Export CSV downloads all retained checks with Unix timestamps. Removing a monitor deletes its history. The database stays in the project folder and is excluded from Git.

## Development

Run `python -m unittest -v`. Tests use temporary databases and local HTTP servers. No third-party packages, cloud account or API key are required.

This is an independent implementation. It does not include Uptime Kuma source code.
