#!/bin/bash
# Messages and radio on every page: shared files, and the web server rules that add them. Run by install.sh.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
W=/var/www/survival-kit
install -d -m 755 "$W/wiki" "$W/reference"; install -m 644 guide/style.css guide/wiki.js "$W/wiki/"; install -m 644 reference/* "$W/reference/"      # The Downloads page of the bootstrap needs the last two
for d in bar library; do install -d -m 755 "$W/$d"; install -m 644 "$d"/* "$W/$d/"; done
install -m 644 site/nav.css "$W/bar/"; install -m 644 site/admin.js site/archives.html site/archives.js site/network.html site/network.js site/https.html site/https.js site/connect.html site/connect.js site/care.html site/care.js site/low.js site/pins.html site/pins.js site/add.html site/add.js site/tvset.html site/tvset.js site/linkset.html site/linkset.js "$W/kit-admin/"; install -d -m 755 "$W/clock"; install -m 644 site/clock/clock.css "$W/clock/"; install -d -m 755 "$W/kits"; install -m 644 site/kits/* "$W/kits/"; install -d -m 755 "$W/tv"; install -m 644 site/tv/* "$W/tv/"; install -d -m 755 "$W/files"; install -m 644 site/files.html "$W/files/index.html"; install -m 644 site/files.js "$W/files/"; install -d -m 755 "$W/secure"; install -m 644 site/secure/* "$W/secure/"; install -d -m 755 "$W/power"; install -m 644 site/power/* "$W/power/"; install -d -m 755 "$W/themes"; install -m 644 site/themes/* "$W/themes/"; install -d -m 755 "$W/wiki/hardware"; install -m 644 site/hardware/* "$W/wiki/hardware/"; install -d -m 755 "$W/trust"; install -m 644 site/trust/* "$W/trust/"      # patch_site.py places the pages that use them
# The radio program treats requests from the kit itself as local. Teach it to look past the web server first,
# so that visitors never count as local. Without this, the radio is not offered under /radio/ at all.
R=$(systemctl show -p WorkingDirectory --value survival-kit-radio 2>/dev/null || true); F=$R/serve.py; READY=0
if [[ -n $R && -f $F ]]; then
  if ! grep -q trusted_proxy "$F" && [[ $(grep -cF "serve(app, host='0.0.0.0', port=8092," "$F") == 1 ]]; then
    cp -a "$F" "$F.before-bar"
    sed -i "s/serve(app, host='0.0.0.0', port=8092,/serve(app, host='0.0.0.0', port=8092, trusted_proxy='127.0.0.1', trusted_proxy_headers={'x-forwarded-for'},/" "$F"
    systemctl restart survival-kit-radio
    for i in $(seq 20); do curl -sf -m 2 -o /dev/null http://127.0.0.1:8092/api/status && break; sleep .5; done
  fi
  curl -s -m 5 -H 'X-Forwarded-For: 192.0.2.1' http://127.0.0.1:8092/api/status | grep -Eq '"(can_reset|local)": *false' && READY=1
fi
install -d -m 755 /etc/nginx/kit-site
install -m 644 kit-bar-http.conf /etc/nginx/conf.d/kit-bar.conf
if [[ $READY == 1 ]]; then install -m 644 kit-bar-site.conf /etc/nginx/kit-site/bar.conf
else sed '/^# RADIO/,$d' kit-bar-site.conf > /etc/nginx/kit-site/bar.conf; echo "Radio: not added to the other pages, because its program could not be checked"; fi
echo "Messages and radio on every page: added"
