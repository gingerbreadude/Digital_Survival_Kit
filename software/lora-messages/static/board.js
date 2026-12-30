// The message board, inside Messages. It stays a service of its own under /board/ (and /manager/board/ for the operator):
// this reads its page and sends its forms, so its codes, limits and checks all still apply.
(() => {
  const root = admin ? "/manager/board/" : "/board/", list = $("board-posts"), state = $("board-state"), said = $("board-said");
  let token = "", now = null, drawn = "", busy = false;
  const text = (box, what) => box.querySelector(what)?.textContent.trim() || "";
  function read(html) {
    const page = new DOMParser().parseFromString(html, "text/html");
    if (!page.querySelector(".board-feed")) throw new Error("The message board did not answer.");
    const buttons = [...page.querySelectorAll('form[action="/manager/board/lock"] button')].map(b => b.textContent);
    token = page.querySelector('input[name="csrf"]')?.value || token;
    return {
      said: [...page.querySelectorAll('main > p.panel[role="status"]')].map(p => p.textContent.trim()).join(" "),
      code: text(page, ".board-code"), locked: buttons.some(b => b.includes("Reopen")),
      open: admin ? text(page, "main > section.panel > p").includes("open with a code") : !!page.querySelector('form[action="/board/post"]'),
      tags: [...page.querySelectorAll('select[name="tag"] option')].map(o => o.textContent),
      posts: [...page.querySelectorAll(".board-post")].map(p => {
        const tags = [...p.querySelectorAll(".board-tag")].map(t => t.textContent.trim());
        return {author: text(p, "strong"), tag: tags[0] || "", pinned: tags.includes("Pinned"), official: tags[0] === "Admin notice", posted: text(p, "time"), pins: !!p.querySelector('form[action*="/pin/"]'), body: p.querySelector(":scope > p")?.textContent || "",
          id: p.querySelector('form[action*="/delete/"]')?.getAttribute("action").split("/").pop() || ""};
      }),
    };
  }
  async function call(path = "", fields) {
    const response = await fetch(root + path, {cache:"no-store", signal:AbortSignal.timeout(10000), ...(fields ? {method:"POST", body:new URLSearchParams({csrf:token, ...fields})} : {})});
    if (!response.ok) throw new Error(response.status === 429 ? "Too many attempts. Try again in a minute." : response.status === 403 ? "Reload the page and try again." : "The message board is not available.");
    now = read(await response.text());
    draw();
    return now;
  }
  const when = posted => { const at = new Date(posted.replace(" UTC", "Z").replace(" ", "T")); return isNaN(at) ? posted : at.toLocaleString([], {dateStyle:"medium", timeStyle:"short"}); };
  function say(message, warn) { said.textContent = message; said.hidden = !message; said.classList.toggle("mesh-warn", Boolean(warn)); }
  async function change(path, fields = {}) {
    if (busy) return null;
    busy = true; say("");
    try {
      if (!token) await call();
      const result = await call(path, fields);
      say(result.said, result.said && !/posted|cleared/i.test(result.said));
      return result;
    } catch (error) { say(error.message, true); return null; } finally { busy = false; }
  }
  function draw() {
    $("board").hidden = false;
    state.textContent = !now.open ? (admin ? (now.locked ? "Guests cannot post. They can still read." : "Create a posting code to let guests post.") : "Only the kit operator can post right now.")
      : admin ? "Guests can post with the posting code." : "";
    state.hidden = !state.textContent;
    if (admin) $("board-lock").textContent = now.locked ? "Let guests post" : "Stop guest posts"; else {
      $("board-form").hidden = !now.open;
      if (!$("board-tag").options.length) $("board-tag").replaceChildren(...now.tags.map(t => new Option(t)));
    }
    const pinned = now.posts.find(p => p.pinned), strip = $("pinned");
    strip.hidden = !pinned;
    const mark = pinned && (pinned.official ? "Notice" : pinned.author);
    if (pinned && strip.dataset.drawn !== mark + pinned.body) {
      strip.dataset.drawn = mark + pinned.body;
      const more = element("a", "Message board"); more.href = "#board";
      strip.replaceChildren(element("strong", "📌 " + mark + ": "), pinned.body.length > 220 ? pinned.body.slice(0, 220) + "… " : pinned.body + " ", more);
    }
    const signature = JSON.stringify(now.posts);
    if (signature === drawn) return;
    drawn = signature;
    if (admin) $("board-clear").hidden = !now.posts.length;
    list.replaceChildren(...(now.posts.length ? now.posts.map(p => {
      const item = element("li"), about = element("div");
      about.append(element("strong", (p.pinned ? "📌 " : "") + p.author), " ", element("span", [p.official ? "Notice" : p.tag, when(p.posted)].filter(Boolean).join(" · "), "muted"), element("p", p.body));
      item.append(about);
      if (admin && p.id) {
        const row = element("div", undefined, "mesh-row"), drop = element("button", "Delete");
        if (p.official || p.pins) { const pin = element("button", p.pinned ? "Unpin" : "Pin"); pin.setAttribute("aria-label", pin.textContent + " the post by " + p.author + ": " + p.body.slice(0, 40)); pin.onclick = () => change("pin/" + p.id); row.append(pin); }
        drop.setAttribute("aria-label", "Delete the post by " + p.author + ": " + p.body.slice(0, 40));
        drop.onclick = () => confirm("Delete this post by " + p.author + "?") && change("delete/" + p.id);
        row.append(drop); item.append(row);
      }
      return item;
    }) : [element("li", "Nothing on the board yet.", "muted")]));
  }
  if (admin) {
    $("board-code").onclick = async () => {
      if (!await ask({title:"Create a new posting code?", yes:"Create code", why:"The old code stops working at once. Anyone you give the new one to can post to everybody on the kit’s Wi-Fi."})) return;
      const result = await change("code");
      if (result?.code) { $("board-new").hidden = false; $("board-new-code").textContent = result.code; }
    };
    $("board-lock").onclick = async () => { const locked = now?.locked; if (locked && !await ask({title:"Let guests post again?", yes:"Let guests post", why:"Everyone who still has the posting code can write to everybody on the kit’s Wi-Fi again."})) return; if (locked === now?.locked) change("lock"); };
    $("board-notice").onsubmit = async event => {
      event.preventDefault();
      const result = await change("notice", {body:$("board-text").value, ...($("board-pin").checked ? {pin:"on"} : {})});
      if (result && !result.said) { $("board-text").value = ""; say("Notice published."); }
    };
    $("board-clear-all").onclick = () => prompt("This removes every post, including pinned notices. Type CLEAR to confirm.") === "CLEAR" && change("clear", {confirm:"CLEAR"});
  } else {
    try { $("board-author").value = localStorage.getItem("kit-mesh-name") || ""; $("board-pass").value = sessionStorage.getItem("kit-board-code") || ""; } catch {}
    $("board-form").onsubmit = async event => {
      event.preventDefault();
      const author = $("board-author").value.trim(), code = $("board-pass").value.trim();
      const result = await change("post", {author, tag:$("board-tag").value, code, body:$("board-text").value});
      if (!result?.said.includes("posted")) return;
      $("board-text").value = "";
      try { sessionStorage.setItem("kit-board-code", code); if (author.length <= 20) localStorage.setItem("kit-mesh-name", author); } catch {}
    };
  }
  window.kitBoard = () => now && [now.open ? "Guests can post with a code" : now.locked ? "Read-only for guests" : "Guests cannot post yet. No posting code", now.open ? "good" : "off"];
  (async function tick() {
    if (!busy && !document.hidden) try { await call(); } catch { if (!now) $("board").hidden = true; }
    setTimeout(tick, $("board").offsetParent ? 8000 : 30000);
  })();
})();
