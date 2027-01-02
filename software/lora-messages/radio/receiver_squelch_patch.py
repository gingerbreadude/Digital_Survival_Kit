"""Changes to the GPL RTL-FM source: telemetry and continuous single-station silence."""
def patch_squelch(code):
    if 'SURVIVAL_SQUELCH %d' in code:return code
    code=code.replace('#include <stdio.h>','#include <stdio.h>\n#include <time.h>',1)
    anchor='\t/* power squelch */\n\tif (d->squelch_level) {\n\t\tsr = rms(d->lowpassed, d->lp_len, 1);'
    replacement='''\t/* Raw, post-filter power: its scale depends on gain and bandwidth. */
\tsr = rms(d->lowpassed, d->lp_len, 1);
\tif (getenv("SURVIVAL_IQ_SOCKET")) {
\t\tstatic double last_report = 0;
\t\tstruct timespec now;
\t\tdouble seconds;
\t\tclock_gettime(CLOCK_MONOTONIC, &now);
\t\tseconds = now.tv_sec + now.tv_nsec * 1e-9;
\t\tif (seconds - last_report >= 0.5) {
\t\t\tlast_report = seconds;
\t\t\tfprintf(stderr, "SURVIVAL_SQUELCH %d %d %d\\n", sr, d->squelch_level,
\t\t\t        d->squelch_level != 0 && sr < d->squelch_level);
\t\t}
\t}
\t/* power squelch */
\tif (d->squelch_level) {'''
    assert anchor in code
    code=code.replace(anchor,replacement,1)
    anchor='\n}\n\n\n#ifndef _WIN32\n#include <sys/socket.h>'
    assert anchor in code
    code=code.replace(anchor,'\n\t/* Silence after demodulation/filtering, including AM DC and filter tails. */\n\tif (d->squelch_level && d->squelch_hits) {\n\t\tmemset(d->result, 0, d->result_len * sizeof(int16_t));\n\t}\n}\n\n\n#ifndef _WIN32\n#include <sys/socket.h>',1)
    anchor='if (d->squelch_level && d->squelch_hits > d->conseq_squelch) {'
    assert anchor in code
    code=code.replace(anchor,'if (d->squelch_level && d->squelch_hits > d->conseq_squelch\n\t\t    && (controller.freq_len > 1 || d->terminate_on_squelch)) {',1)
    return code
