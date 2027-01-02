#!/bin/bash
# The sign-in for Kit Administration. Run by install.sh. If the service does not work, admin pages keep the browser's own password prompt.
#   kit-login.sh prepare   the web server rules, still with the browser's prompt
#   kit-login.sh use       starts the service, checks it, then switches to it
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
I=/etc/nginx/kit-admin.inc; H=/etc/nginx/kit-admin-here.inc
prompt() {
  printf 'auth_basic "Survival Kit Administration";\nauth_basic_user_file /etc/nginx/.kiwix-users;\n' > $I
  printf 'auth_basic $kit_own_screen;\nauth_basic_user_file /etc/nginx/.kiwix-users;\n' > $H; }
if [[ $1 == prepare ]]; then
  [[ -s $I && -s $H ]] || prompt
  install -d -m 755 /etc/nginx/kit-site /var/www/survival-kit/login; install -m 644 login/* /var/www/survival-kit/login/
  install -m 644 kit-login-who.inc kit-login-ask.inc /etc/nginx/; install -m 644 kit-login-site.conf /etc/nginx/kit-site/login.conf
  exit
fi
trap 'prompt; systemctl reload nginx; echo "Sign-in: could not be started, so admin pages keep the browser password prompt"' ERR
id kit-login >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-login
install -m 644 kit-login.service /etc/systemd/system/; systemctl daemon-reload; systemctl enable -q kit-login; systemctl restart kit-login
S=/run/kit-login/http.sock; ask() { curl -s -m 5 -o /dev/null -w '%{http_code}' --unix-socket $S "$@"; }
for i in $(seq 30); do [[ $(ask http://x/check) == 401 ]] && break; sleep .5; done
works() { [[ $(ask http://x/check) == 401 && $(ask http://x/who) == 200 && $(ask http://x/login/) == 200 && $(ask 'http://x/check?here=1' -H 'X-Kit-Client: 192.0.2.1' -H 'X-Kit-Server: 192.0.2.2') == 401 ]]; }
if works; then
  printf 'auth_request /_kit/signed-in;\nerror_page 401 = @kit_sign_in;\nerror_page 403 = @kit_refused;\n' > $I; printf 'auth_request /_kit/signed-in-here;\nerror_page 401 = @kit_sign_in;\nerror_page 403 = @kit_refused;\n' > $H
  if nginx -t 2>/dev/null && systemctl reload nginx && sleep 1; then
    page() { curl -s -m 5 -o /dev/null -w '%{http_code}' "$@"; }      # Closed without a sign-in, and a wrong password is refused
    if [[ $(page http://127.0.0.1/manager/) == 401 && $(page -H 'Accept: text/html' http://127.0.0.1/manager/) == 302 && $(page http://127.0.0.1/login/) == 200 && $(page -u 'kit-no-one:wrong' http://127.0.0.1/_kit/password) == 401 && $(page -H 'X-Kit-Admin: 1' http://127.0.0.1/manager/sign-in/state.json) == 401 ]]; then
      echo "Sign-in: ready"; exit; fi
  fi
fi
trap - ERR; prompt; nginx -t 2>/dev/null && systemctl reload nginx
echo "Sign-in: the new page did NOT work, so admin pages keep the browser's password prompt"
