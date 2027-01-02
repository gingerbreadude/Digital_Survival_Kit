// The look of the kit: the theme chosen on this device, or the kit's default. Runs before a page is drawn, so nothing flashes.
// A theme is only colors and pictures, never code.
(() => {
  const BUILT = {
    kit: {name: "Kit look"},
    contrast: {name: "High contrast", bg: "#000000", panel: "#000000", text: "#ffffff", accent: "#ffe100", second: "#00e5ff"},
    night: {name: "Night red", bg: "#080000", panel: "#160303", text: "#ff6a5c", accent: "#ff4433", second: "#b32a1e"},
    day: {name: "Daylight", bg: "#f3f5f7", panel: "#ffffff", text: "#14202a", accent: "#0b5c8f", second: "#a34a00"},
    forest: {name: "Forest", bg: "#0d1610", panel: "#16241a", text: "#edf5ec", accent: "#8fd694", second: "#e0b15a"},
    desert: {name: "Desert", bg: "#1d1712", panel: "#2b221a", text: "#f8efe4", accent: "#f0b469", second: "#7fc4c0"},
    violet: {name: "Violet", bg: "#120f1f", panel: "#1e1931", text: "#f2effb", accent: "#b9a2ff", second: "#ff9ecb"}
  };
  const KEYS = ["bg", "panel", "text", "accent", "second"], PICTURE = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/]+=*$/, LIMIT = {logo: 200000, background: 600000};
  const read = key => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };
  const keep = (key, value) => { value === null ? localStorage.removeItem(key) : localStorage.setItem(key, JSON.stringify(value)); };
  const parts = color => [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
  const mix = (a, b, share) => { const x = parts(a), y = parts(b); return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * share).toString(16).padStart(2, "0")).join(""); };
  const light = color => { const [r, g, b] = parts(color).map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
  // A clean copy with nothing in it but what a theme may have, or an Error that can be shown
  function check(theme) {
    if (!theme || typeof theme !== "object" || Array.isArray(theme)) throw new Error("This is not a kit theme.");
    const clean = {name: String(theme.name ?? "").replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069<>]/g, "").trim().slice(0, 30) || "My theme"};
    for (const key of KEYS) { if (!/^#[0-9a-f]{6}$/i.test(theme[key])) throw new Error("This is not a kit theme: a color is missing or wrong."); clean[key] = theme[key].toLowerCase(); }
    for (const key of ["logo", "background"]) if (theme[key]) { if (typeof theme[key] !== "string" || theme[key].length > LIMIT[key] || !PICTURE.test(theme[key])) throw new Error("A picture in this theme is too large or not a PNG, JPEG, or WebP."); clean[key] = theme[key]; }
    return clean;
  }
  const hard = theme => contrast(theme.text, theme.bg) < 4.5 || contrast(theme.text, theme.panel) < 4.5 ? "The text is hard to read on these colors." : contrast(theme.accent, theme.panel) < 3 || contrast(theme.accent, theme.bg) < 3 ? "Links and buttons are hard to see on these colors." : "";
  const skip = /^\/library\//.test(location.pathname);      // Wikipedia and other archives keep their own look
  let sheet = null;
  function show(theme) {
    const root = document.documentElement;
    if (skip || !("adoptedStyleSheets" in document)) return;
    if (!theme?.bg) { root.classList.remove("kit-look"); if (sheet) sheet.replaceSync(""); return; }
    const {bg, panel, text, accent, second, logo, background} = theme, day = light(bg) > .4, ink = contrast("#000000", accent) > contrast("#ffffff", accent) ? "#000000" : "#ffffff";
    const line = mix(panel, text, .24), muted = mix(text, panel, .25), field = mix(bg, day ? "#ffffff" : "#000000", .3), button = mix(panel, accent, .14), over = mix(panel, accent, .24), warn = day ? "#8a4300" : contrast("#ffd08a", panel) < 4.5 ? text : theme === BUILT.night ? text : "#ffd08a";
    const glass = "rgba(" + parts(bg).join(",") + ",.86)", B = "html.kit-look body ";
    if (!sheet) { sheet = new CSSStyleSheet(); document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet]; }
    sheet.replaceSync(`@media screen{
html.kit-look:root{color-scheme:${day ? "light" : "dark"};--bg:${bg};--panel:${panel};--line:${line};--text:${text};--muted:${muted};--accent:${accent};--ember:${second};--ink:${ink};--field:${field};--ribbon:linear-gradient(90deg,${accent},${second})}
html.kit-look body:not(#kit-none){color:${text};background:${background ? `linear-gradient(${glass},${glass}),url("${background}") center/cover fixed` : bg}}
html.kit-look body::before{background:linear-gradient(90deg,${accent},${second})!important}
${B}a{color:${accent}}${B}:is(.kit-plain,.kit-low) a{color:#ffe0b8}${B}:is(.brand,.connection,.resource,.compact-card,.utilities a,footer a){color:inherit}
${B}:is(input:not([type=checkbox],[type=radio],[type=color],[type=range]),textarea,select){background:${field};color:${text};border-color:${line}}
${B}:is(button,.button,select,.mesh-button,.toolbar a):not(.maplibregl-ctrl *,.primary,.kit-home-button){background:${button};color:${text}!important;border-color:${line}}
${B}:is(button,.button,.mesh-button,.toolbar a):not(.maplibregl-ctrl *,.primary,.kit-home-button):hover:not(:disabled){background:${over};border-color:${accent}}
${B}:is(.primary,.kit-home-button,.welcome-link,.toolbar a[aria-current=page],.kit-bar .kit-bar-chip.on,.kit-bar .kit-bar-chip.ask){background:${accent}!important;color:${ink}!important;border-color:${accent}!important}
${B}:is(.panel,.card,.resource,.compact-card,article,.mesh-toast){background-color:${panel};border-color:${line}}
${B}.featured{background:linear-gradient(150deg,${over},${panel} 75%);border-color:${line}}${B}.tile-icon{background:${field};border-color:${line};color:${accent}}
${B}:is(.mesh-message,pre,code,blockquote,.copy-command,.kit-bar-message,.kit-bar-links a){background:${field};color:${text}}${B}:is(.mesh-message.out,.kit-bar-message.out){background:${over}}
${B}:is(.hero .eyebrow,.arrow){color:${second}}${B}.badge{border-color:${line};color:${accent}}${B}#field-layers label:hover{background:${over}}
${B}:is(.warn,.badge.off,.over,.mesh-warn,.bad,.sign-in-error,.add-failed span,.kit-bar-quiet,.kit-net-note,.kit-ask-why strong){color:${warn}!important}${B}:is(.good,.seen-on){color:${day ? "#0f6b43" : theme === BUILT.night ? text : "#7fe0b0"}}
${B}:is(dialog.kit-ask,.kit-net){background:${panel};color:${text};border-color:${line}}${B}.kit-bar{--kb-bg:${panel}}${B}.join-sheet :is(code,strong){background:none;color:#111}
${logo ? `${B}.mark{width:56px;height:48px;border:0;border-radius:0;font-size:0;background:url("${logo}") center/contain no-repeat}${B}.wrap .hero::after{background-image:url("${logo}")}` : ""}
${theme === BUILT.night ? `${B}:is(img,video,canvas){filter:brightness(.7)}${B}:is(.mark,.hero::after,.kit-bar-badge){filter:grayscale(1) sepia(1) saturate(6) hue-rotate(-38deg) brightness(.6)}${B}:is(.kit-plain,.kit-low){background:#3a0a06;color:${text}}${B}:is(.kit-plain,.kit-low) a{color:${text}}` : ""}}`);
    root.classList.add("kit-look");
  }
  function current() {
    const mine = read("kit-look"), kit = read("kit-look-default");
    try {
      if (mine?.own) return check(mine.own);
      if (mine?.id) return BUILT[mine.id] || BUILT.kit;
      if (kit?.theme) return check(kit.theme);
    } catch {}
    return BUILT[kit?.id] || BUILT.kit;
  }
  show(current());
  addEventListener("storage", event => { if (event.key?.startsWith("kit-look") || event.key === null) show(current()); });
  window.kitLook = {BUILT, KEYS, LIMIT, check, hard, show, current, mine: () => read("kit-look"),
    choose(choice) { keep("kit-look", choice); show(current()); },
    async fresh() { const answer = await fetch("/mesh/look.json", {cache: "no-store"}); if (!answer.ok) throw new Error(); const state = await answer.json(); keep("kit-look-default", state.default); if (!read("kit-look")) show(current()); return state; }};
  if (window === top && !skip) setTimeout(() => window.kitLook.fresh().catch(() => {}), 400);
})();
