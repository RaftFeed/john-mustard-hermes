# Native dashboard at john.raftfeed.dev

The Cloudflare tunnel forwards `/dashboard` to `http://127.0.0.1:4600` on the VPS,
with its existing Cloudflare Access gate. Root `/` redirects into that path.
After retiring the legacy bot, nothing listened on 4600 and Cloudflare returned
502 with `connect: connection refused`. WhatsApp continued through john-native.

`native/host/john-native-dashboard.service` runs the pinned native dashboard on
loopback port 4610. A zero-dependency Node path proxy on loopback 4600 strips
`/dashboard` and supplies the trusted forwarded-prefix headers for native routes,
assets and WebSockets. It uses the same Hermes home as the gateway. The native web
server defers its cron ticker when the gateway owns scheduling; no legacy bot,
scheduler or WhatsApp consumer is restarted.

The explicit public URL engages native authentication even on a loopback bind.
The bundled basic provider uses username `john` and a hash of the existing John
dashboard password. Its credentials/session secret live only in the private
0600 file `~/.local/share/john-native/private/dashboard.env`. Never commit them.
Login page is public; unauthenticated configuration APIs must return 401.

The installed frontend assets were copied from the existing upstream install's
`hermes_cli/web_dist` into the private native installation's `dashboard-web`.
No npm dependencies were added to John and the pinned backend source is unchanged.
This is the Hermes administration UI, not the retired custom John business UI.

Operational checks: user service active, public `/` redirects to `/dashboard/`, which invokes Cloudflare Access. Locally,
`/dashboard/login` returns 200 and `/dashboard/api/config` returns 401 without
credentials. Check WhatsApp
health separately on loopback 3010 after starting or restarting the dashboard.

Install the tracked user unit into `~/.config/systemd/user/`, provision the private
credential file and web assets. Install `dashboard_proxy.mjs` from the same Git
commit to the private `dashboard-fix` directory and replace the proxy unit script
path with that installed absolute path. Install/enable `john-dashboard-proxy` as
well, then run `systemctl --user daemon-reload` and
`systemctl --user enable --now john-native-dashboard`. The service starts after
reboot through the already provisioned user manager. Stop it with
`systemctl --user disable --now john-native-dashboard` for operational rollback;
the domain will then fail closed while the WhatsApp gateway remains independent.
