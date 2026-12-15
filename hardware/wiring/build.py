#!/usr/bin/env python3
"""Render real harness sheets with WireViz; empty sheets as unconnected inventories."""
from pathlib import Path
import subprocess,sys,yaml,html,textwrap,shutil,xml.etree.ElementTree as ET
root=Path(__file__).resolve().parent
output=root/'generated';output.mkdir(exist_ok=True)
def escaped_lines(text,width=46):
    return '<BR/>'.join(html.escape(line) for line in textwrap.wrap(str(text),width))
for name in ['wiring','fans','touch-controls','power-template','interfaces-template']:
    source=root/(name+'.yml');data=yaml.safe_load(source.read_text())
    if data.get('connections'):
        subprocess.run([(shutil.which('wireviz') or str(Path(sys.executable).parent/'wireviz')),'-f','hps','-o',str(output),str(source)],check=True)
    else:
        raise ValueError('Wiring sheet has no connections: '+name)
    for extension in ['svg','png','html']:
        f=output/(name+'.'+extension);assert f.is_file() and f.stat().st_size>0,f
    svg=ET.parse(output/(name+'.svg')).getroot();assert svg.tag.endswith('svg')
    assert len(svg.findall('.//{http://www.w3.org/2000/svg}text'))>0,'Blank diagram: '+name
subprocess.run(['dot','-Tsvg',str(root/'power-architecture.dot'),'-o',str(output/'power-architecture.svg')],check=True)
subprocess.run(['dot','-Tpng',str(root/'power-architecture.dot'),'-o',str(output/'power-architecture.png')],check=True)
(output/'power-architecture.html').write_text('<!doctype html><meta charset="utf-8"><title>Survival Kit power architecture</title><p>Charging connects before the main rocker; the 12V load bus is switched. Sense-lead protection and physical connector orientation are not specified.</p>'+ (output/'power-architecture.svg').read_text())

# Compact component-and-pin overview, derived from the same editable WireViz YAML.
# Preserve the verbose WireViz harness rendering as an additional reference.
for name in ['touch-controls','fans']:
    for ext in ['svg','png','html']:
        shutil.copy2(output/(name+'.'+ext),output/(name+'-harness.'+ext))
    data=yaml.safe_load((root/(name+'.yml')).read_text())
    lines=['digraph schematic {','graph [rankdir=LR,ranksep=1.0,nodesep=0.7,pad=0.25,splines=polyline,label="'+data['metadata']['title']+'\\nRed: positive | Black: return | Blue: control | Green: UART | Violet: PPS | Orange: interfaces\\nColors indicate function, not necessarily installed insulation colors.",labelloc=t,fontname="DejaVu Sans"];','node [shape=plain,fontname="DejaVu Sans"];','edge [fontname="DejaVu Sans",fontsize=10,dir=none];']
    for n,c in data['connectors'].items():
        rows=['<TR><TD COLSPAN="2" BGCOLOR="#eeeeee"><B>'+html.escape(n)+'</B><BR/>'+escaped_lines(c['type'],32)+'</TD></TR>']
        for pin in c['pins']:
            port='p'+str(c['pins'].index(pin))
            rows.append('<TR><TD PORT="'+port+'" COLSPAN="2">'+html.escape(str(pin))+'</TD></TR>')
        lines.append(n+' [label=<<TABLE BORDER="1" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6">'+''.join(rows)+'</TABLE>>];')
    for connection in data['connections']:
        (a,ap),=connection[0].items();(id,_),=connection[1].items();(z,zp),=connection[2].items()
        c=data['cables'][id]
        style='solid'
        color={'BK':'#222222','RD':'#c62828','BU':'#1565c0','GN':'#218739','VT':'#7b36b0','OG':'#c56500'}[c['colors'][0]]
        # Return and drain links must not push the display to the right of the MOSFET.
        extra=',constraint=false' if (name=='touch-controls' and z=='SCREEN') or id=='LOGIC_REFERENCE' else ''
        label=id
        lines.append(a+':p'+str(data['connectors'][a]['pins'].index(ap))+' -> '+z+':p'+str(data['connectors'][z]['pins'].index(zp))+' [label="'+label.replace('\n','\\n')+'",color="'+color+'",fontcolor="'+color+'",style='+style+extra+'];')
    lines.append('}')
    dot=output/(name+'-overview.dot');dot.write_text('\n'.join(lines))
    for ext in ['svg','png']:subprocess.run(['dot','-T'+ext,str(dot),'-o',str(output/(name+'.'+ext))],check=True)
    (output/(name+'.html')).write_text('<!doctype html><meta charset="utf-8"><title>'+html.escape(data['metadata']['title'])+'</title><h1>'+html.escape(data['metadata']['title'])+'</h1><p>Colors identify electrical function, not necessarily installed wire colors. Logical terminal labels are shown. Check component notes in the detailed harness. <a href="'+name+'-harness.html">Detailed WireViz harness</a></p>'+(output/(name+'.svg')).read_text())

names=['wiring','fans','touch-controls','power-template','interfaces-template','power-architecture']
(output/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Survival Kit wiring</title><h1>Survival Kit wiring diagrams</h1><p>Red: positive power; black: ground/return; blue: control; green: UART; violet: PPS; orange: interface cables. Colors indicate electrical function, not necessarily installed wire colors. Pi numbers are physical header positions; other terminals use logical names.</p><ul>'+''.join('<li><a href="'+n+'.html">'+n+'</a> | <a href="'+n+'.svg">SVG</a> | <a href="'+n+'.png">PNG</a></li>' for n in names)+'</ul>')
print('Built 6 wiring diagrams and index.')


# WireViz adds a materials heading even when every logical component is excluded.
# Suppress this unused section in publication previews; keep the wiring unchanged.
import re
for page in output.glob('*.html'):
    content=page.read_text()
    content=re.sub(r'<h2>\s*Bill of Materials\s*</h2>\s*<div\s+id="bom">.*?</div>', '', content, flags=re.I|re.S)
    content=re.sub(r'<style>\s*#bom.*?</style>', '', content, flags=re.I|re.S)
    page.write_text(content)
    assert 'bill of materials' not in content.lower(),page
