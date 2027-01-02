"""Build a local RTL-FM variant with an optional, nonblocking IQ sample tap.

Upstream source and GPL license are preserved beside the build. Existing system
RTL-SDR drivers and binaries are never changed.
"""
from pathlib import Path
from urllib.request import urlopen
import json
import subprocess
from receiver_squelch_patch import patch_squelch

root=Path(__file__).resolve().parent
source=root/'vendor'/'rtl-sdr'
source.mkdir(parents=True,exist_ok=True)
commit='797f8143266d983c56d8f35d2d442527529dd8a5'
base=f'https://raw.githubusercontent.com/osmocom/rtl-sdr/{commit}/'
for name in ('src/rtl_fm.c','src/convenience/convenience.c','src/convenience/convenience.h','COPYING'):
    target=source/name;target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(urlopen(base+name,timeout=20).read())
(source/'UPSTREAM.txt').write_text('https://github.com/osmocom/rtl-sdr\nCommit: '+commit+'\nModification: optional nonblocking Survival Kit IQ tap, after frequency rotation.\n')
path=source/'src'/'rtl_fm.c'
code=path.read_text()
tap=r'''
#ifndef _WIN32
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
static void survival_iq_tap(unsigned char *buf, uint32_t len, uint32_t rate, uint32_t center)
{
    static int fd = -2;
    static struct sockaddr_un destination;
    static double previous = 0;
    struct timespec now;
    unsigned char packet[8200];
    uint32_t count;
    const char *path;
    double seconds;
    if (fd == -2) {
        path = getenv("SURVIVAL_IQ_SOCKET");
        fd = -1;
        if (!path || strlen(path) >= sizeof(destination.sun_path)) return;
        memset(&destination, 0, sizeof(destination));
        destination.sun_family = AF_UNIX;
        strcpy(destination.sun_path, path);
        fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK, 0);
    }
    if (fd < 0 || len < 8192 || rate == 0) return;
    clock_gettime(CLOCK_MONOTONIC, &now);
    seconds = now.tv_sec + now.tv_nsec * 1e-9;
    if (seconds - previous < 0.1) return;
    previous = seconds;
    count = 8192;
    memcpy(packet, &rate, 4);
    memcpy(packet + 4, &center, 4);
    memcpy(packet + 8, buf, count);
    /* A slow or missing waterfall reader never blocks radio audio. */
    sendto(fd, packet, count + 8, MSG_DONTWAIT, (struct sockaddr *)&destination, sizeof(destination));
}
#endif
'''
anchor='static void rtlsdr_callback(unsigned char *buf, uint32_t len, void *ctx)'
assert anchor in code
code=code.replace(anchor,tap+'\n'+anchor,1)
anchor='\tfor (i=0; i<(int)len; i++) {\n\t\ts->buf16[i] = (int16_t)buf[i] - 127;}'
assert anchor in code
code=code.replace(anchor,'#ifndef _WIN32\n\tsurvival_iq_tap(buf, len, s->rate, s->freq - (s->offset_tuning ? 0 : s->rate/4));\n#endif\n'+anchor,1)
path.write_text(patch_squelch(code))
(root/'bin').mkdir(exist_ok=True)
flags=subprocess.check_output(['pkg-config','--cflags','--libs','librtlsdr','libusb-1.0'],text=True).split()
subprocess.run(['gcc','-O2','-pthread','-o',str(root/'bin'/'rtl_fm_waterfall'),str(path),str(source/'src'/'convenience'/'convenience.c')]+flags+['-lm'],check=True)
print('Waterfall receiver built against the existing driver library; upstream commit '+commit)
