#!/bin/bash
source "$(dirname -- "$0")/common.sh"
[[ ${KIT_ENABLE_HOTSPOT:-0} == 1 ]] || exit 0
[[ ${KIT_HOTSPOT_INTERFACE:-} =~ ^[a-zA-Z0-9_-]{1,15}$ ]] || die 'Set the hotspot wireless interface.'
nmcli -g WIFI-PROPERTIES.AP device show "$KIT_HOTSPOT_INTERFACE" | grep -qx yes || die 'Selected interface does not support AP mode.'
# Do not sever the primary management/uplink path during installation.
primary=$(ip -4 route show default | sed -n '1p')
[[ " $primary " != *" dev $KIT_HOTSPOT_INTERFACE "* ]] || die 'Connect Ethernet or another primary uplink before converting this interface.'
export KIT_HOTSPOT_INTERFACE KIT_HOTSPOT_SSID KIT_HOTSPOT_BAND KIT_HOTSPOT_CHANNEL
python3 - <<'PY'
import configparser, getpass, ipaddress, json, os, pathlib, secrets, string, subprocess, uuid
interface=os.environ['KIT_HOTSPOT_INTERFACE']
network=ipaddress.ip_network('192.168.42.0/24')
for route in json.loads(subprocess.check_output(['ip','-j','-4','route','show','scope','link'])):
    destination=route.get('dst')
    if destination and destination!='default' and route.get('dev')!=interface and network.overlaps(ipaddress.ip_network(destination,strict=False)):
        raise SystemExit('Hotspot subnet overlaps an existing network; choose another subnet before setup.')
ssid=os.environ.get('KIT_HOTSPOT_SSID') or 'SurvivalKit'
band=os.environ.get('KIT_HOTSPOT_BAND') or 'bg'
channel=os.environ.get('KIT_HOTSPOT_CHANNEL') or ('36' if band=='a' else '6')
if band not in ('bg','a') or channel not in (('1','6','11') if band=='bg' else ('36','40','44','48')):
    raise SystemExit('Choose 2.4 GHz channels 1/6/11 or non-DFS 5 GHz channels 36/40/44/48; the OS regulatory settings still apply.')
if not 1<=len(ssid.encode())<=32 or '\n' in ssid or '\r' in ssid:
    raise SystemExit('SSID must be 1–32 UTF-8 bytes with no line breaks.')
path=pathlib.Path('/etc/NetworkManager/system-connections/kit-hotspot.nmconnection')
config=configparser.ConfigParser(interpolation=None)
if path.exists():
    config.read(path)
    if config.get('connection','id',fallback='')!='kit-hotspot':
        raise SystemExit('Reserved hotspot profile path is already in use.')
    identifier=config.get('connection','uuid')
    password=config.get('wifi-security','psk')
else:
    identifier=str(uuid.uuid4())
    password=getpass.getpass('Wi-Fi password (8–63 ASCII characters; Enter to generate): ')
    if password:
        if not 8<=len(password)<=63 or not password.isascii() or any(ord(c)<32 or ord(c)==127 for c in password):
            raise SystemExit('Wi-Fi password must contain 8–63 printable ASCII characters.')
        if getpass.getpass('Confirm Wi-Fi password: ')!=password:
            raise SystemExit('Wi-Fi passwords do not match.')
    else:
        password=''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(20))
config.read_dict({
 'connection':{'id':'kit-hotspot','uuid':identifier,'type':'wifi','interface-name':interface,'autoconnect':'true','autoconnect-priority':'100'},
 'wifi':{'mode':'ap','ssid':ssid,'band':band,'channel':channel,'ap-isolation':'1','powersave':'2'},
 'wifi-security':{'key-mgmt':'wpa-psk','proto':'rsn;','psk':password},
 'ipv4':{'method':'manual','address1':'192.168.42.1/24','never-default':'true'},
 'ipv6':{'method':'disabled'}})
path.parent.mkdir(parents=True,exist_ok=True)
fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
with os.fdopen(fd,'w') as f: config.write(f,space_around_delimiters=False)
path.chmod(0o600)
dns=pathlib.Path('/etc/survival-kit/hotspot-dns.conf')
dns.parent.mkdir(parents=True,exist_ok=True)
dns.write_text(f'''interface={interface}
except-interface=lo
bind-dynamic
no-resolv
no-hosts
domain-needed
bogus-priv
local=/home.arpa/
host-record=survival-kit.home.arpa,192.168.42.1
dhcp-range=192.168.42.20,192.168.42.200,255.255.255.0,12h
dhcp-option=option:dns-server,192.168.42.1
dhcp-option=option:router
dhcp-authoritative
dhcp-leasefile=/var/lib/kit-hotspot/leases
''')
hosts=pathlib.Path('/etc/hosts')
if not any('survival-kit.home.arpa' in line.split('#',1)[0].split()[1:] for line in hosts.read_text().splitlines()):
    with hosts.open('a') as f:f.write('\n127.0.0.1 survival-kit.home.arpa\n')
PY
install -d -m 755 /var/lib/kit-hotspot
/usr/sbin/dnsmasq --test --conf-file=/etc/survival-kit/hotspot-dns.conf
cat > /etc/systemd/system/kit-hotspot.service <<'EOF'
[Unit]
Description=Survival Kit offline wireless access point
Wants=NetworkManager.service
After=NetworkManager.service
Before=kit-hotspot-dns.service

[Service]
Type=oneshot
ExecStart=/usr/bin/nmcli --wait 30 connection up kit-hotspot
ExecStartPost=/usr/bin/systemctl --no-block start kit-hotspot-dns.service
RemainAfterExit=yes
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/kit-hotspot-dns.service <<'EOF'
[Unit]
Description=Survival Kit hotspot-only DHCP and local DNS
Requires=kit-hotspot.service
After=kit-hotspot.service

[Service]
Type=simple
ExecStart=/usr/sbin/dnsmasq --keep-in-foreground --conf-file=/etc/survival-kit/hotspot-dns.conf
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
nmcli connection load /etc/NetworkManager/system-connections/kit-hotspot.nmconnection
systemctl daemon-reload
systemctl enable kit-hotspot.service kit-hotspot-dns.service
systemctl restart kit-hotspot.service kit-hotspot-dns.service
echo 'Offline hotspot configured. Its password is stored only in the root-owned NetworkManager profile.'
