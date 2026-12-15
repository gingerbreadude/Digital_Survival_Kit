#!/bin/bash
source "$(dirname -- "$0")/common.sh"
desktop_user=${KIT_DESKTOP_USER:-${SUDO_USER:-}}
[[ $desktop_user =~ ^[a-z][a-z0-9_-]{0,31}$ && $desktop_user != root ]] || die 'Set KIT_DESKTOP_USER to the desktop login account.'
desktop_home=$(getent passwd "$desktop_user" | cut -d: -f6)
[[ -n $desktop_home && -d $desktop_home ]] || die 'Desktop account home is unavailable.'
command -v chromium >/dev/null || die 'Chromium is required for homepage autostart.'
desktop_group=$(id -gn "$desktop_user")
install -d -o "$desktop_user" -g "$desktop_group" -m 755 "$desktop_home/.config/labwc" "$desktop_home/Desktop"
autostart="$desktop_home/.config/labwc/autostart"
[[ ! -L $autostart ]] || die 'Refusing a symlinked desktop autostart file.'
if [[ ! -e $autostart ]]; then
    install -o "$desktop_user" -g "$desktop_group" -m 644 /dev/null "$autostart"
fi
grep -qxF '/usr/local/bin/kit-home &' "$autostart" || printf '\n/usr/local/bin/kit-home &\n' >> "$autostart"
cat > "$desktop_home/Desktop/survival-kit.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Survival Kit
Comment=Open the local kit homepage
Exec=/usr/local/bin/kit-home
Icon=web-browser
Terminal=false
EOF
chown "$desktop_user:$desktop_group" "$desktop_home/Desktop/survival-kit.desktop"
chmod 755 "$desktop_home/Desktop/survival-kit.desktop"
printf '%s\n' 'Homepage launcher configured for the desktop account; opens on its next desktop login.'
