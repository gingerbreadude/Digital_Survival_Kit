"""Makes the printable validation plans from plans.py: python build.py"""
import csv
from html import escape as e
from pathlib import Path
import plans as P

here = Path(__file__).resolve().parent
CSS = """body{font:11pt/1.45 system-ui,sans-serif;max-width:48rem;margin:0 auto;padding:1.2rem;color:#16201c;background:#fff}h1{font-size:1.7rem;margin:0 0 .3rem}h2{margin:2rem 0 .5rem;font-size:1.25rem}
h3{margin:0;font-size:1.05rem}table{border-collapse:collapse;width:100%;margin:.6rem 0}th,td{border:1px solid #9aa8a1;padding:.3rem .45rem;text-align:left;vertical-align:top}th{background:#e8efeb}
.test{border:1px solid #9aa8a1;border-radius:6px;padding:.7rem .9rem;margin:.9rem 0;break-inside:avoid}.test p{margin:.45rem 0}.test ol,.test ul{margin:.25rem 0;padding-left:1.4rem}ul.box{list-style:none;padding-left:0}ul.box li::before{content:"\\2610\\00a0"}
.erase{border:2px solid #a11b1b}.warn{border-left:5px solid #a11b1b;background:#fcefee;padding:.5rem .9rem;margin:1rem 0}.meta{color:#47544e}.line{border-bottom:1px solid #444;display:inline-block;min-width:9rem}
code,pre{font-family:ui-monospace,Consolas,monospace;font-size:.92em;overflow-wrap:anywhere}pre{white-space:pre-wrap;background:#f0f4f2;padding:.7rem}nav a{margin-right:1rem}td.wide{min-width:9rem}.sheet td{height:2.1rem}
@media print{nav{display:none}body{max-width:none;padding:0;font-size:10pt}h2{break-after:avoid}tr{break-inside:avoid}@page{margin:15mm}}"""
PAGES = [("index.html", "Validation plans"), ("equipment.html", "Equipment and preparation"), ("recovery.html", "Recovery test plan"), ("field.html", "Radio and multi-kit field plan"),
         ("endurance.html", "Endurance and power plan"), ("worksheet.html", "Results worksheet"), ("readiness.html", "Risks and release readiness")]
NOT_DONE = '<p class="warn"><strong>Planned. None of these tests has been done yet.</strong> A test counts only when its line in the <a href="worksheet.html">worksheet</a> has a date, a name and a result.</p>'


def page(name, title, body):
    links = "".join(f'<a href="{n}">{e(t)}</a>' for n, t in PAGES if n != name)
    (here / name).write_text(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{e(title)}</title><style>{CSS}</style></head><body><nav>{links}</nav><h1>{e(title)}</h1>{body}</body></html>\n', encoding="utf-8", newline="\n")


def items(rows, kind="ul", box=False):
    return f'<{kind}{" class=box" if box else ""}>' + "".join(f"<li>{e(r)}</li>" for r in rows) + f"</{kind}>"


def table(head, rows, css=""):
    return f'<table class="{css}"><tr>' + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr>" + "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


def span(minutes):
    return f"{minutes} min" if minutes < 120 else f"{minutes / 60:.3g} hours" if minutes < 2880 else f"{minutes // 1440} days"


def test(t):
    number, title, minutes, steps, good, bad, after = t
    return (f'<section class="test{" erase" if "ERASES" in title else ""}"><h3>{number}. {e(title)}</h3><p class="meta">About {span(minutes)}</p>{items(steps, "ol")}<p><strong>Passed if all are true:</strong></p>{items(good, box=True)}'
            f'<p><strong>Failed if:</strong> {e(bad)}</p><p><strong>Afterwards, or to go back:</strong> {e(after)}</p><p>Date <span class="line"></span> Who <span class="line"></span> &#9744; passed &#9744; failed</p></section>')


def total(tests):
    return span(sum(t[2] for t in tests))


page("index.html", PAGES[0][1], NOT_DONE + "<p>These pages are made to be printed. Start with the equipment, then do the tests in the order of their numbers.</p>" + table(("Page", "Tests", "Time"), [
    ("Equipment and preparation", "", "An evening"), ("Recovery test plan", f"{len(P.RECOVERY)} tests, {len(P.VERIFY)} checks", total(P.RECOVERY)), ("Radio and multi-kit field plan", f"{len(P.FIELD)} tests", total(P.FIELD) + ", two of them mostly waiting"),
    ("Endurance and power plan", f"{len(P.ENDURANCE)} stages", "11 days, or 41 with the last one")]) + "<h2>What the words mean</h2>" + table(("Kind of evidence", "Meaning"), P.LEVELS)
    + '<p>What was tested so far, and how, is in <a href="../validation-status.md">validation status</a>.</p>')
page("equipment.html", PAGES[1][1], "".join(f"<h2>{e(n)}</h2>" + table(("Have it", "How many", "What", "Need"), [("☐", *r) for r in rows]) for n, rows in P.EQUIPMENT) + "<h2>Before the first test</h2>" + items(P.PREPARE, box=True)
    + "<h2>Drives that may be erased</h2>" + '<table class="sheet"><tr><th>Label</th><th>Model</th><th>Serial number</th><th>Size</th><th>Checked by</th></tr>' + "<tr><td></td><td></td><td></td><td></td><td></td></tr>" * 6 + "</table>")
page("recovery.html", PAGES[2][1], NOT_DONE + f'<p class="warn"><strong>Never use your real kit’s drive for these tests.</strong> Take it out, or leave the real kit off in another room. Every test in a red frame erases a drive. Compare its model and serial number with your list first.</p>'
    "<h2>Safety</h2>" + items(["Cut the power only at the switched strip, never by pulling wires inside the case.", "Do not work on the battery wiring for these tests. Use the 27 W supply.", "Let the Pi and the drive cool down before you touch them.", "Stop if something smells, smokes or gets too hot to touch."])
    + f"<h2>Tests, about {total(P.RECOVERY)} in all</h2>" + "".join(map(test, P.RECOVERY)) + "<h2>Check after recovery</h2><p>Copy this table for each test that asks for it.</p>" + table(("", "Part", "Right if", "OK", "Note"), [(*v, "☐", "") for v in P.VERIFY]))
page("field.html", PAGES[3][1], NOT_DONE + "<h2>Rules on the air</h2>" + items(P.RULES, box=True) + f"<h2>Where everything stands</h2><pre>{e(P.TOPOLOGY)}</pre><p>With the smallest set, leave out Kit C and persons 2 and 4, and do F5 with the radios of person 1 and kit B.</p>"
    "<h2>What counts as good enough</h2>" + table(("What", "Limit", "Measured in"), P.LIMITS) + f"<h2>Tests, about {total(P.FIELD)} in all</h2>" + "".join(map(test, P.FIELD)))
page("endurance.html", PAGES[4][1], NOT_DONE + "<h2>How to measure</h2>" + table(("What", "How"), P.MEASURE) + "<p>Copy <code>kit-log.sh</code> to the kit and start it with the file for its numbers. It writes one line a minute, about 150 KB a day, and stops with Ctrl+C.</p><pre>nohup bash kit-log.sh ~/endurance.csv &amp;</pre>"
    "<h2>Stages</h2><p>Start a stage only when the one before has passed. The limits are on the field plan.</p>" + "".join(map(test, P.ENDURANCE)) + "<h2>Power</h2>" + '<table class="sheet"><tr><th>State</th><th>Volts</th><th>Watts</th><th>Board watts in Kit Health</th><th>Room °C</th></tr>'
    + "".join(f"<tr><td>{s}</td><td></td><td></td><td></td><td></td></tr>" for s in ("Idle, screen on", "Idle, screen off", "Two videos", "SDR listening", "Everything at once", "Low power mode")) + "</table><p>Battery: size in Wh <span class=line></span> counted until empty <span class=line></span> hours <span class=line></span></p>")
everything = [("Recovery", P.RECOVERY), ("Field", P.FIELD), ("Endurance", P.ENDURANCE)]
page("worksheet.html", PAGES[5][1], "<p>One line for each time a test is done. Write what really happened, also if it is not what was expected. The same table for a spreadsheet: <code>worksheet.csv</code>.</p><p>Kit version <span class=line></span> Second kit <span class=line></span> Place <span class=line></span></p>"
    + "".join(f"<h2>{n}</h2>" + '<table class="sheet"><tr><th>Test</th><th>Expected</th><th class="wide">What happened</th><th>Date, who</th><th>Result</th></tr>' + "".join(f"<tr><td>{t[0]}. {e(t[1])}</td><td>{e(' '.join(t[4]))}</td><td class=wide></td><td></td><td>not done</td></tr>" for t in tests) + "</table>" for n, tests in everything)
    + "<h2>Check after recovery</h2>" + '<table class="sheet"><tr><th>Check</th><th>Expected</th><th class="wide">What happened</th><th>Result</th></tr>' + "".join(f"<tr><td>{v[0]}. {e(v[1])}</td><td>{e(v[2])}</td><td class=wide></td><td>not done</td></tr>" for v in P.VERIFY) + "</table>")
with open(here / "worksheet.csv", "w", encoding="utf-8-sig", newline="") as out:
    w = csv.writer(out, lineterminator="\n")
    w.writerow(("Plan", "Test", "Title", "Expected", "What happened", "Kit version", "Date", "Who", "Result"))
    for name, tests in everything:
        w.writerows((name, t[0], t[1], " ".join(t[4]), "", "", "", "", "not done") for t in tests)
    w.writerows(("After recovery", v[0], v[1], v[2], "", "", "", "", "not done") for v in P.VERIFY)
page("readiness.html", PAGES[6][1], "<h2>Risks that remain, most important first</h2>" + table(("", "Risk", "How bad", "What to do"), P.RISKS) + "<h2>Ready for release?</h2><p>Call a version field-ready only when every box is ticked. Until then, call it a preview.</p>"
    + "".join(f"<h3>{e(n)}</h3>" + items(rows, box=True) for n, rows in P.READY) + "<p>Version <span class=line></span> Date <span class=line></span> Name <span class=line></span></p>")
