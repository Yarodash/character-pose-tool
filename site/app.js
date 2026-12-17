// Two flowcharts are drawn from these lists: a pose to a picture, and a folder of arts to a LoRA.
// What may start is decided by the server (engine.py), never here.
const T = "текст", I = "картинка", F = "файл", D = "числа";
const C = [150, 750], R = [970, 270], GAP = 36, AT = 27;  // columns: x, width; AT: where side arrows touch a card
const POSE = {
  in: { col: C, kind: "io", title: "Вхід", own: `
    <div class="order"><div class="two"><label>Датасет<select id="who"></select></label><label>LoRA<select id="lora"></select></label></div>
    <label>Поза<textarea id="pose" maxlength="8000" placeholder="Речення будь-якою мовою. Кілька поз: кожна з нового рядка, підуть по черзі"></textarea></label></div>
    <div class="go"><button id="all"></button><span id="price"></span></div><div id="costs"></div>` },
  kit: { col: R, kind: "io", title: "Набір персонажа", body: "Готується один раз, під час навчання.", inside: true, ins: [
    [F, "LoRA", "навчена на артах; дає персонажа і стиль"], [T, "Картка персонажа", "зовнішність, стиль і вбрання словами"],
    [D, "Кольори артів", "світло й насиченість шкіри; для tone mapping"]], own: `<div class="out" id="kitOut"></div>` },
  plan: { col: C, kind: "fal", title: "1. Підготовка промптів", model: "текстова LLM", cost: "≈ $0,02", body: "Обирає красиву постановку, вбрання й місце. Домислює те, чого не сказано: під парасолькою йде дощ. Одразу пише обидва промпти.", ins: [
    [T, "Поза", "речення від людини"], [T, "Картка персонажа", "зовнішність, стиль і вбрання"]] },
  comp: { col: C, kind: "ext", title: "2. Композиція", model: "Nano Banana 3", cost: "≈ $0,05", body: "Малює всю сцену за словами: персонажа за описом, позу, міміку, вбрання й місце. Артів не бачить. Щонайбільше три спроби.", ins: [
    [T, "Промпт", "з кроку 1"], [T, "Додатковий промпт", "лише для повторної спроби; каже, як має бути. Про попередню не згадує"]] },
  check: { col: C, kind: "claude", title: "3. Перевірка композиції", model: "vision LLM", cost: "≈ $0,01", body: "Рахує руки й ноги, шукає аномалії та звіряє позу. Відхиляє лише явний брак. Далі йде краща зі спроб.", ins: [
    [I, "Композиція", "з кроку 2"], [T, "Поза", "саме те речення, яке ввела людина"]] },
  klein: { col: C, kind: "gpu", title: "4. Картинка в 4K", model: "FLUX.3 Klein + LoRA", cost: "$0,14", body: "Змінює лише обличчя, волосся й манеру малюнка (їх дає LoRA), решту лишає як у композиції.", ins: [
    [I, "Композиція", "краща з кроку 2"], [T, "Промпт", "з кроку 1: обличчя, міміка й руки, зі словом-тригером персонажа"], [F, "LoRA", "з набору персонажа"],
    [D, "Розмір", "2560×3840, 3840×2560 або 3840×3840"]] },
  tone: { col: C, kind: "rule", title: "5. Tone mapping", model: "код, не модель", body: "Спершу швидка перевірка: чи бліда шкіра порівняно з артами? Якщо ні, картинка йде далі без змін. Якщо так, світло й колір м’яко підтягуються до артів.", ins: [
    [I, "Картинка 4K", "з кроку 4"], [D, "Кольори артів", "з набору персонажа"]] },
  done: { col: C, kind: "good", title: "Готово: картинка 4K", body: "Якщо всі три композиції мали явний брак, картинка йде окремо, в папку not_accepted.", ins: [
    [I, "Картинка 4K", "з кроку 5"]] },
};
const TRAIN = {
  din: { col: C, kind: "io", title: "Вхід", own: `<div id="dataset"></div>
    <div id="order"><label class="short">Кроків навчання<input id="steps" type="number" min="100" max="3000" step="100" value="800"></label>
    <div class="go"><button id="teachAll"></button><span id="teachPrice"></span></div></div>` },
  dkit: { col: R, kind: "io", title: "LoRA цього датасету", own: `<div class="out" id="loras"></div>` },
  arts: { col: C, kind: "rule", title: "1. Картинки", model: "код, не модель", body: "Приводить арти до розміру для навчання. З дуже високих панелей додає ще й кадр по пояс. Міряє світло й колір для tone mapping.", ins: [
    [I, "Арти", "з картки «Вхід»"]] },
  look: { col: C, kind: "claude", title: "2. Картка персонажа", model: "vision LLM", cost: "≈ $0,05", body: "Один раз описує словами зовнішність, стиль і вбрання. За цією карткою потім пишуться промпти.", ins: [
    [I, "Аркуші з артами", "по 10 на аркуші"]] },
  captions: { col: C, kind: "claude", title: "3. Підписи", model: "vision LLM", cost: "≈ $0,01 за 4 картинки", body: "Підписує кожну картинку: ракурс, поза, вбрання, місце. Зовнішність і стиль навмисно не згадує: їх LoRA має зв’язати зі словом-тригером.", ins: [
    [I, "Датасет", "з кроку 1"], [T, "Слово-тригер", "з кроку 2"]] },
  teach: { col: C, kind: "gpu", title: "4. Навчання LoRA", model: "FLUX.3 Klein trainer", cost: () => "≈ " + usd(0.0043 * (cur()?.steps ?? 800)), body: "Йде на серверах fal. Якщо закрити сайт, замовлене навчання не пропаде: повторний запуск підхопить його й не заплатить удруге.", ins: [
    [I, "Датасет", "з кроку 1"], [T, "Підписи", "з кроку 3"], [D, "Кроки", "з картки «Вхід»"]] },
  lora: { col: C, kind: "good", title: "Готово: LoRA", body: "З’являється у виборі LoRA на вкладці «Генерація».", ins: [[F, "LoRA", "з кроку 4"]] },
};
const VIEW = {
  pose: { cards: POSE, steps: ["plan", "comp", "check", "klein", "tone", "done"], first: "in", side: "kit" },
  train: { cards: TRAIN, steps: ["arts", "look", "captions", "teach", "lora"], first: "din", side: "dkit" },
};

// Dollars of one picture by step, from the 13 ready runs: one composition at the lowest prices, or all three at the highest.
const COSTS = [["Найкраще", "best", 99, "композиція вдалася з 1-ї спроби", { plan: 0.013, comp: 0.05, check: 0.005, klein: 0.14 }],
  ["Найгірше", "worst", 300, "знадобилися всі 3 спроби", { plan: 0.03, comp: 0.2, check: 0.08, klein: 0.14 }]];
const PART = { plan: "Промпти", comp: "Композиція", check: "Перевірка", klein: "Картинка 4K" };

const $ = s => document.querySelector(s), canvas = $("#canvas"), svg = $("#canvas svg");
const H = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const usd = n => "$" + (n || 0).toFixed(n && n < 0.1 ? 3 : 2).replace(".", ","), sec = t => { const s = Math.round(t); return s < 60 ? `${s} с` : `${Math.floor(s / 60)} хв ${s % 60} с`; };
const when = t => new Date(t * 1000).toLocaleString("uk", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const keyOf = s => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();  // as key() in engine.py

// ---- state -----------------------------------------------------------------------------------
let view = "pose", people = [], who = "", lora = "", poses = [], person = null, timer = 0, sending = "";
const run = { pose: null, train: null }, cur = () => run[view], steps = () => VIEW[view].steps;
const one = () => people.find(p => p.id === who);
const typed = () => { const lines = $("#pose").value.split("\n").map(keyOf).filter(Boolean); return lines.length === 1 ? lines[0] : ""; };
const item = () => poses.find(p => keyOf(p.pose) === typed());

async function api(path, body, method = "POST") {
  const how = body === undefined ? {} : { method };
  if (body instanceof Blob) how.body = body;
  else if (body) Object.assign(how, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const r = await fetch("/api" + path, how), j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(typeof j.detail === "string" ? j.detail : "Сервер не прийняв запит");
  return j;
}
const fail = e => { if (e instanceof TypeError) console.error(e); $("#error").textContent = e instanceof TypeError ? "Сайт не відповідає. Перевірте, чи запущено app.py" : e.message; $("#error").hidden = false; };
const guard = f => async (...a) => { try { $("#error").hidden = true; await f(...a); } catch (e) { fail(e); } };

// ---- what has happened -------------------------------------------------------------------------
const tries = c => cur()?.tries[c] ?? [], done = c => tries(c).filter(t => t.state === "done");
const checked = at => done("check").findLast(t => t.at.comp === at.comp);
const busy = c => tries(c).filter(t => t.state === "work");
const stopped = c => { const r = cur(); return !!r?.ready.includes(c) && !r.queued && (!r.auto || tries(c).at(-1)?.state === "error"); };  // an error, or the site was restarted
const dropped = t => done("comp").length > 1 && done("klein").length > 0 && t.at.comp !== done("klein").at(-1).of;  // the other attempt went on

// ---- the result part of a card -------------------------------------------------------------------
const spentOn = t => [t.seconds == null ? "" : sec(t.seconds), t.usd ? usd(t.usd) : "", t.reused ? "вже було готове" : ""].filter(Boolean).join(" · ");
const head = (t, i, n, tag = "") => `<header>${n > 1 ? `<b>Спроба ${i + 1}</b>` : ""}${tag}<span>${spentOn(t)}</span></header>`;
const tag = (yes, y, n) => `<span class="tag ${yes ? "y" : "n"}">${yes ? y : n}</span>`;
const pic = (src, name, size, save = "") => `<button class="shot" data-img="${H(src)}" data-name="${H(name)}" data-save="${H(save)}"><img loading="lazy" src="${H(src)}${save ? ".jpg" : ""}" alt="${H(name)}"${size ? ` style="aspect-ratio:${size[0]}/${size[1]}"` : ""}></button>`.replace('class="shot"', size ? `class="shot" style="--r:${size[0] / size[1]}"` : 'class="shot"');
const shot = (t, name) => { const src = `/img/${cur().id}/${t.image}`; return pic(src, name, t.size, src + "?download=1"); };
const fold = (key, title, html) => `<details data-k="${key}"><summary>${title}</summary>${html}</details>`;
const more = (t, i) => t.extra ? fold("x" + i, "Додатковий промпт", `<p>${H(t.extra)}</p>`) : "";
const about = c => `<p><b>Зовнішність.</b> ${H(c.summary)}</p><p><b>Стиль.</b> ${H(c.style)}</p><p><b>Вбрання.</b></p><ul>${c.outfits.map(o => `<li>${H(o.description)}</li>`).join("")}</ul>`;
const SHOW = {
  plan: (t, i, n) => { const p = t.plan; return head(t, i, n) + `<p class="said"><b>Постановка:</b> ${H(p.staging_uk)}</p>${p.implied_uk ? `<p class="said"><b>Оточення:</b> ${H(p.implied_uk)}</p>` : ""}<p class="said"><b>Вбрання:</b> ${H(p.outfit_uk)}. <b>Місце:</b> ${H(p.place_uk)}.</p>`
    + fold("c", "Промпт для Nano Banana", `<p>${H(p.composition_prompt)}</p>`) + fold("k", "Промпт для Klein", `<p>${H(p.klein_prompt)}</p>`); },
  comp: (t, i, n) => { const v = checked(t.at); return head(t, i, n, v ? tag(v.good, "добра", "відхилена") : "") + shot(t, `Композиція ${i + 1}`) + more(t, i); },
  check: (t, i, n) => head(t, i, n, tag(t.good, "добра", "відхилена")) + `<p class="said">${H(t.text)} Оцінка ${t.score} з 10.</p>` + more(t, i),
  klein: (t, i, n) => head(t, i, n) + shot(t, "Klein") + (t.blanks ? `<p class="said">Порожніх картинок від фільтра fal: ${t.blanks}</p>` : ""),
  tone: (t, i, n) => head(t, i, n) + (t.changed === false ? "" : shot(t, "Після tone mapping")) + `<p class="said">${H(t.text)}</p>`,
  done: t => `<header>${tag(t.accepted, "прийнята", "композиція з браком")}<span>${total()}</span></header>` + shot({ ...t, size: done("tone").at(-1).size }, "Готова картинка")
    + `<div class="go"><a class="button" href="/img/${cur().id}/${H(t.image)}?download=1" download>Завантажити 4K</a></div>`,
  arts: (t, i, n) => head(t, i, n) + shot(t, "Арти") + `<p class="said">${H(t.text)}</p>`,
  look: (t, i, n) => head(t, i, n) + `<p class="said"><b>Слово-тригер:</b> ${H(t.card.trigger)}. <b>Вбрань:</b> ${t.card.outfits.length}.</p>` + fold("look", "Картка персонажа", about(t.card)),
  captions: (t, i, n) => head(t, i, n) + `<p class="said">Підписано картинок: ${t.captions.length}.</p>`
    + fold("caps", "Датасет із підписами", `<div class="caps">${t.captions.map(c => `<figure>${pic(`/img/character/${cur().character}/dataset/${c.file}`, c.file)}<figcaption>${H(c.text)}</figcaption></figure>`).join("")}</div>`),
  teach: (t, i, n) => head(t, i, n) + `<dl class="params">${Object.entries(t.params).map(([k, v]) => `<dt>${H(k)}</dt><dd>${H(String(v).replace(".", ","))}</dd>`).join("")}</dl><p class="said">${H(t.text)}</p>`,
  lora: t => `<header>${tag(true, "готова")}<span>${total()}</span></header><p class="said">${H(t.title)}</p><div class="go"><button data-use="${H(t.lora)}">Генерувати з нею</button></div>`,
};
const SIDE = new Set(["comp", "check"]);  // the attempts stand next to each other
const cost = () => steps().flatMap(tries).reduce((s, t) => s + (t.usd || 0), 0);
const total = () => {
  const all = steps().flatMap(tries), known = all.every(t => t.seconds != null);
  return [known ? sec(Math.max(...all.map(t => t.started + t.seconds)) - Math.min(...all.map(t => t.started))) : "", cost() ? usd(cost()) : ""].filter(Boolean).join(" · ");
};

function result(c) {
  const ok = done(c), err = tries(c).at(-1)?.state === "error" ? tries(c).at(-1) : null;
  if (!ok.length && !err) return "";
  const order = SIDE.has(c) ? ok : [...ok].reverse();  // elsewhere the newest answer first
  const body = order.map(t => { const i = ok.indexOf(t); return `<section class="try${SIDE.has(c) && dropped(t) ? " old" : ""}">${SHOW[c](t, i, ok.length)}</section>`; }).join("");
  return (ok.length ? `<div class="out${SIDE.has(c) ? " shots" : ""}">${body}</div>` : "") + (err ? `<div class="out"><p class="wrong">Помилка: ${H(err.error)}</p></div>` : "");
}

function costs(n) {
  const all = p => Object.values(p).reduce((a, b) => a + b, 0), top = all(COSTS[1][4]);
  return COSTS.map(([name, id, t, why, p]) => `<div class="cost ${id}"><b>${name}</b><div class="bar2" style="width:${100 * all(p) / top}%" role="img" aria-label="${Object.entries(p).map(([k, v]) => `${PART[k]} ${usd(v * n)}`).join(", ")}">${Object.entries(p).map(([k, v]) => `<i class="${k}" style="flex:${v * 1000}" title="${PART[k]}: ≈ ${usd(v * n)}"></i>`).join("")}</div><span><strong>≈ ${usd(all(p) * n)}</strong> · ${t * n < 100 ? sec(t * n) : `${Math.round(t * n / 60)} хв`}<small>${why}</small></span></div>`).join("")
    + `<p class="legend">${Object.entries(PART).map(([k, v]) => `<span><i class="${k}"></i>${v}</span>`).join("")}</p>`;
}

function control(c) {
  const r = cur(), now = busy(c), can = r?.ready.includes(c), failed = tries(c).at(-1)?.state === "error", price = VIEW[view].cards[c].cost;
  if (now.length) return `<i class="spin"></i><span>працює ${sec(Math.max(0, Date.now() / 1000 - now[0].started))}</span>`;
  if (done(c).length && !can) return "";
  const worth = (typeof price === "function" ? price() : price) || "безкоштовно";
  if (stopped(c)) return `<button data-start="${c}">${failed ? "Спробувати ще раз" : "Продовжити"}</button><span>${H(worth)}</span>`;
  return `<span>${H(!r ? worth : r.queued ? "у черзі" : can ? "починається…" : r.waits[c] || "не знадобилося")}</span>`;
}

// ---- drawing ------------------------------------------------------------------------------------------
const boxes = {};
for (const [name, v] of Object.entries(VIEW)) for (const [k, s] of Object.entries(v.cards)) {
  const el = document.createElement("article");
  el.className = `card ${s.kind}${s.own ? "" : " halves"}`; el.id = k; el.dataset.view = name; el.style.left = s.col[0] + "px"; el.style.width = s.col[1] + "px";
  el.innerHTML = `<div><div class="name"><h2>${s.title}</h2>${s.model ? `<span class="model">${s.model}</span>` : ""}</div>${s.body ? `<p>${s.body}</p>` : ""}`
    + (s.ins ? `<div class="ins"><span>${s.inside ? "Що всередині" : "На вході"}</span><dl>${s.ins.map(([t, n, d]) => `<dt>${t}</dt><dd><b>${n}</b> — ${d}</dd>`).join("")}</dl></div>` : "")
    + "</div>" + (s.own ?? `<div class="made"><div class="go" data-part="go"></div><div data-part="out"></div></div>`);
  canvas.append(el); boxes[k] = el;
}
const last = new Map();
function put(el, html) {  // redraw only what has changed, and keep opened lists open
  if (last.get(el) === html) return;
  last.set(el, html);
  const open = [...el.querySelectorAll("details[open]")].map(d => d.dataset.k);
  el.innerHTML = html;
  for (const d of el.querySelectorAll("details")) d.open = open.includes(d.dataset.k);
}
const options = (el, list, value) => { put(el, list.map(([v, t]) => `<option value="${H(v)}">${H(t)}</option>`).join("")); el.value = value; };
const WORD = { accepted: "готово", best: "брак", work: "працює", queued: "у черзі", open: "зупинено", none: "ще не було" };
const chip = (on, data, state, title, text, src) => `<button class="pose ${state}${on ? " here" : ""}" ${data} title="${H(text)}"${on ? ' aria-current="true"' : ""}>${state === "work" ? `<i class="spin"></i>` : src ? `<img src="${H(src)}" alt="">` : ""}<span><b>${H(title)}</b>${H(text)}</span></button>`;

function draw() {
  const r = cur();
  for (const b of document.querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", b.dataset.tab === view);
  for (const el of Object.values(boxes)) el.hidden = el.dataset.view !== view;
  for (const c of steps()) {
    const el = boxes[c], go = el.querySelector("[data-part=go]"), html = control(c);
    put(go, html); go.hidden = !html; put(el.querySelector("[data-part=out]"), result(c));
    el.classList.toggle("busy", busy(c).length > 0); el.classList.toggle("can", stopped(c));
  }
  const end = done(steps().at(-1))[0], now = steps().filter(c => busy(c).length);
  $("#now").hidden = !r;
  $("#now").textContent = !r ? "" : end ? (view === "train" ? "Готово, LoRA навчено" : end.accepted ? "Готово, картинку прийнято" : "Готово, але композиція має брак")
    : now.length ? "Зараз: " + VIEW[view].cards[now[0]].title.replace(/^\d\. /, "") : r.queued ? "У черзі" : steps().some(stopped) ? "Зупинилося: продовжити" : "Працює";
  $("#money").textContent = r ? `${cost() ? `Цей запуск ${usd(cost())}, у` : "У"}сього ${usd(r.spent)} з ${usd(r.limit)}` : "";
  const runs = (view === "pose" ? item()?.runs : person?.training.runs) ?? [];
  $("#history").hidden = runs.length < 2 || !r;
  options($("#history"), runs.map((x, i) => [x.id, `Запуск ${i + 1} · ${when(x.created)} · ${WORD[x.state]}`]).reverse(), r?.id ?? "");
  (view === "pose" ? drawPose : drawTrain)(r, one());
  layout(); follow();
}

function drawPose(r, p) {
  options($("#who"), people.map(x => [x.id, x.title]), who);
  options($("#lora"), p?.loras.length ? p.loras.map(l => [l.id, l.title]) : [["", "ще не навчена"]], lora);
  put($("#list"), chip(!item(), 'data-pose=""', "new", "+ Своя поза", "Написати самостійно")
    + poses.map((x, i) => chip(x === item(), `data-pose="${H(x.pose)}"`, x.state, `${i + 1}. ${WORD[x.state]}`, x.pose, x.image && `/img/${x.run}/${x.image}.jpg`)).join(""));
  const n = Math.max(1, $("#pose").value.split("\n").filter(s => s.trim()).length);
  $("#all").textContent = !lora ? "Навчити LoRA" : r ? "Згенерувати ще раз" : n > 1 ? `Запустити всі ${n}` : "Запустити все";
  $("#all").disabled = !!lora && ["work", "queued"].includes(item()?.state);
  $("#price").textContent = !lora ? "у цього датасету її ще немає" : n > 1 ? `Скільки коштуватимуть ${n} картинок:` : "Скільки коштуватиме картинка:";
  put($("#costs"), lora ? costs(n) : "");
  put($("#kitOut"), !p ? "" : `<section class="try"><header><b>${H(p.title)}</b>${tag(!!lora, "LoRA є", "LoRA немає")}</header>${p.collage ? pic(`/img/character/${p.id}/collage/arts.jpg`, "Арти") : ""}${person?.card ? fold("card", "Картка персонажа", about(person.card)) : ""}<div class="go"><button class="line" data-dataset="${H(p.id)}">Відкрити датасет</button></div></section>`);
}

function drawTrain(r) {
  put($("#list"), chip(!who, 'data-who=""', "new", "+ Новий датасет", "Свій персонаж") + people.map(x => {
    const n = x.loras.length, src = x.collage ? `/img/character/${x.id}/collage/arts.jpg` : x.first ? `/img/character/${x.id}/arts/${x.first}` : "";
    return chip(x.id === who, `data-who="${x.id}"`, x.training.runs.some(t => t.state === "work") ? "work" : n ? "accepted" : "none", n ? `LoRA: ${n}` : "без LoRA", x.title, src);
  }).join(""));
  const files = person?.files ?? [];
  put($("#dataset"), !who ? `<form id="create"><label>Ім’я персонажа<input id="title" maxlength="60" autocomplete="off"></label><div class="go"><button>Створити датасет</button></div></form>`
    : !person ? "" : `<p><b>${H(person.title)}</b>. Артів: ${person.arts}.${person.own ? "" : " Готовий датасет, його арти не змінюються."}</p>`
    + (person.own ? `<label class="drop"><input type="file" id="files" multiple accept="image/png,image/jpeg,image/webp"><span>${sending || "Перетягніть арти сюди або натисніть, щоб вибрати. Від 5, краще 20–40"}</span></label>` : "")
    + (files.length ? `<div class="thumbs">${files.map(f => `<span><img loading="lazy" src="/img/character/${who}/arts/${H(f)}" alt=""><button data-drop="${H(f)}" aria-label="Прибрати арт" title="Прибрати">×</button></span>`).join("")}</div>` : ""));
  const works = person?.training.runs.some(t => t.state === "work");
  $("#order").hidden = !who;
  $("#teachAll").textContent = r ? "Навчити ще раз" : "Навчити LoRA";
  $("#teachAll").disabled = !person || person.arts < 5 || !!sending || works;
  $("#teachPrice").textContent = `≈ ${usd(0.0043 * Math.max(100, +$("#steps").value || 0) + (person?.card ? 0 : 0.2))}`;
  put($("#loras"), person?.loras.length ? person.loras.map(l => `<section class="try"><header><b>${H(l.title)}</b><span>${l.usd ? usd(l.usd) : ""}</span></header><div class="go"><button class="line" data-use="${H(l.id)}">Генерувати з нею</button></div></section>`).join("")
    : `<p class="said">Ще немає. З’явиться після навчання.</p>`);
}

// The page goes along with the work, until the person scrolls.
let free = false, seen = "";
const current = () => steps().find(c => busy(c).length) ?? (done(steps().at(-1)).length ? steps().at(-1) : steps().find(c => tries(c).at(-1)?.state === "error" || cur()?.ready.includes(c)));
const jump = c => requestAnimationFrame(() => { layout(); boxes[c].scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); });
function follow() {
  const r = cur(), c = r && current(), key = c && `${r.id} ${c}`;
  if (!c || key === seen) return;
  const opened = !seen.startsWith(r.id); seen = key;  // a run that has just been opened is shown from the top
  if (!free && !opened && !r.queued) jump(c);
}
for (const e of ["wheel", "touchmove"]) addEventListener(e, () => { free = true; }, { passive: true });
addEventListener("keydown", e => { if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "].includes(e.key) && !e.target.closest("textarea, input, select, button")) free = true; });
$("#now").onclick = () => { free = false; const c = current(); if (c) jump(c); };

function layout() {
  const { first, side: right } = VIEW[view], list = steps(), y = {}, h = {}, top = k => y[k], bot = k => y[k] + h[k];
  for (const k in boxes) h[k] = boxes[k].offsetHeight;
  y[first] = y[right] = 20;
  let before = first;
  for (const c of list) { y[c] = bot(before) + GAP; before = c; }
  for (const k in y) boxes[k].style.top = y[k] + "px";
  const height = Math.max(bot(list.at(-1)), bot(right)) + 24, cl = C[0], cr = C[0] + C[1], cm = C[0] + C[1] / 2, rl = R[0], rm = R[0] + R[1] / 2, side = cl - 26;
  const lines = [], words = [];
  const arrow = (on, pts, kind = "") => lines.push([on, `<path class="arrow${on ? " on" : ""} ${kind}" d="M${pts.map(p => p.join(" ")).join("L")}" marker-end="url(#${on ? kind || "on" : "off"})"/>`]);
  const word = (on, text, x, yy, anchor = "start", kind = "") => words.push(`<text class="${on ? "on" : ""} ${kind}" x="${x}" y="${yy}" text-anchor="${anchor}">${text}</text>`);
  list.forEach((b, i) => {
    const a = i ? list[i - 1] : first, on = tries(b).length > 0, kind = b === "klein" ? "good" : "";
    arrow(on, [[cm, bot(a)], [cm, top(b)]], kind); if (kind) word(on, "краща композиція", cm + 12, bot(a) + GAP / 2 + 3, "start", kind);
  });
  if (view === "pose") {
    const redo = tries("comp").some(t => t.at.comp > 1), from = top("check") + AT, to = top("comp") + AT;
    arrow(redo, [[cl, from], [side, from], [side, to], [cl, to]]);
    ["явний брак:", "ще одна спроба,", "з додатковим", "промптом"].forEach((t, i) => word(redo, t, side - 10, (from + to) / 2 - 24 + i * 18, "end"));
    const a = top("plan") + AT, b = top("klein") + AT, planned = tries("plan").length > 0, drawn = tries("klein").length > 0;
    arrow(planned, a < bot("kit") - 12 ? [[rl, a], [cr, a]] : [[rm, bot("kit")], [rm, a], [cr, a]]); word(planned, "картка", (cr + rl) / 2, a - 8, "middle");
    arrow(drawn, b < bot("kit") - 12 ? [[rl, b], [cr, b]] : [[rm, bot("kit")], [rm, b], [cr, b]]); word(drawn, "LoRA", (cr + rl) / 2, b - 8, "middle");
  } else {
    const a = top("lora") + AT, on = done("lora").length > 0;
    arrow(on, [[cr, a], [rm, a], [rm, bot(right)]]); word(on, "LoRA", (cr + rl) / 2, a - 8, "middle");
  }
  canvas.style.height = height + "px"; svg.setAttribute("width", 1260); svg.setAttribute("height", height);
  const marker = (id, colour) => `<marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="${colour}"/></marker>`;
  put(svg, `<defs>${marker("off", "#9aa0a6")}${marker("on", "#0b57d0")}${marker("good", "#146c2e")}</defs>` + lines.sort((p, q) => p[0] - q[0]).map(l => l[1]).join("") + words.join(""));
}
new ResizeObserver(layout).observe(canvas); for (const el of Object.values(boxes)) new ResizeObserver(() => requestAnimationFrame(layout)).observe(el);

// ---- talking to the server -------------------------------------------------------------------------------
async function lists() {
  people = await api("/characters");
  if (!people.some(p => p.id === who)) who = view === "train" ? "" : people[0]?.id ?? "";
  const p = one();
  if (!p?.loras.some(l => l.id === lora)) lora = p?.loras[0]?.id ?? "";
  [poses, person] = await Promise.all([who ? api(`/poses?character=${who}&lora=${lora}`) : [], who ? api("/characters/" + who) : null]);
}
const open = async id => { run[view] = id ? await api("/runs/" + id) : null; };
const find = () => open(view === "pose" ? item()?.run : person?.training.run);  // the saved run of what is chosen now; nothing is started
const refresh = async () => { await lists(); await find(); show(); };

function show() {
  clearTimeout(timer); draw();
  const url = cur() ? "?run=" + cur().id : view === "train" ? "?data=" + who : "";
  if (location.search !== url) history.replaceState(null, "", url || location.pathname);
  const all = [...poses, ...people.flatMap(p => p.training.runs)].map(x => x.state);
  if (all.includes("work") || steps().some(c => busy(c).length)) timer = setTimeout(tick, 1000);
  else if (all.includes("queued")) timer = setTimeout(tick, 3000);
}
async function tick() {
  const id = cur()?.id, was = view;
  try {
    await lists();
    const r = id && await api("/runs/" + id);
    if (r && was === view && id === cur()?.id) run[view] = r;
    show();
  } catch (e) { fail(e); timer = setTimeout(tick, 3000); }
}
const go = guard(async (name, id = who) => { view = name; who = id; free = false; scrollTo(0, 0); await refresh(); });

$("#all").onclick = guard(async () => {
  if (!lora) return go("train");
  const pose = $("#pose").value.trim(); if (pose.length < 3) { $("#pose").focus(); throw Error("Оберіть позу вгорі або опишіть свою"); }
  const r = await api("/runs", { pose, character: who, lora });
  free = false; seen = r.id; run.pose = r; $("#pose").value = r.pose;  // of a list the first pose is shown, the others stand in the strip
  await lists(); show();
});
$("#pose").oninput = guard(async () => { if ((item()?.run ?? null) !== (run.pose?.id ?? null)) await find(); show(); });
$("#who").onchange = guard(async e => { who = e.target.value; lora = ""; await refresh(); });
$("#lora").onchange = guard(async e => { lora = e.target.value; await refresh(); });

$("#teachAll").onclick = guard(async () => { const r = await api("/trainings", { character: who, steps: +$("#steps").value }); free = false; seen = r.id; run.train = r; await lists(); show(); });
$("#steps").oninput = () => draw();
const upload = guard(async files => {
  const to = who, bad = [];
  try {
    for (const [i, f] of files.entries()) {
      sending = `Завантажую ${i + 1} з ${files.length}…`; draw();
      try { const p = await api(`/characters/${to}/arts`, f); if (who === to) person = p; } catch (e) { if (e instanceof TypeError) throw e; bad.push(`${f.name}: ${e.message}`); }
    }
  } finally { sending = ""; await lists(); show(); }
  if (bad.length) throw Error(bad.join("; "));
});
boxes.din.addEventListener("submit", guard(async e => {
  e.preventDefault();
  const title = $("#title").value.trim(); if (!title) { $("#title").focus(); throw Error("Назвіть персонажа"); }
  who = (await api("/characters", { title })).id; await refresh();
}));
boxes.din.addEventListener("change", e => { if (e.target.id === "files") upload([...e.target.files]); });
for (const n of ["dragover", "drop"]) boxes.din.addEventListener(n, e => {
  if (!person?.own) return;
  e.preventDefault(); if (n === "drop" && !sending) upload([...e.dataTransfer.files].filter(f => f.type.startsWith("image/")));
});

$("#history").onchange = guard(async e => { free = false; await open(e.target.value); show(); });
for (const b of document.querySelectorAll("[data-tab]")) b.onclick = () => go(b.dataset.tab);
$("#list").onclick = guard(async e => {
  const b = e.target.closest("button"); if (!b) return;
  free = false;
  if (b.dataset.pose !== undefined) { $("#pose").value = b.dataset.pose; await find(); show(); if (!b.dataset.pose) $("#pose").focus(); }
  else { who = b.dataset.who; await refresh(); if (!who) $("#title").focus(); }
});

const viewer = $("#viewer"), big = $("#viewer img");
const enlarge = (src, name, save) => { big.src = src; big.alt = name; $("#what").textContent = name; $("#save").href = save; $(".stage").classList.remove("full"); $("#zoom").textContent = "100 %"; viewer.showModal(); };
canvas.addEventListener("click", guard(async e => {
  const b = e.target.closest("button"), d = b?.dataset; if (!d) return;
  if (d.start) { b.disabled = true; run[view] = await api(`/runs/${cur().id}/start/${d.start}`, {}); await lists(); show(); }
  else if (d.img) enlarge(d.img, d.name, d.save || d.img);
  else if (d.dataset) go("train", d.dataset);
  else if (d.use) { lora = d.use; go("pose"); }
  else if (d.drop) { person = await api(`/characters/${who}/arts/${d.drop}`, null, "DELETE"); await lists(); show(); }
}));
$("#zoom").onclick = () => { const full = $(".stage").classList.toggle("full"); $("#zoom").textContent = full ? "Увесь кадр" : "100 %"; };
$("#close").onclick = () => viewer.close();

// ---- the key of fal.ai: the server keeps it, the page sees only its last characters
const keyBox = $("#keyBox");
const keyState = k => {
  $("#keyOpen").textContent = k.set ? "Ключ fal.ai" : "Додати ключ fal.ai"; $("#keyOpen").classList.toggle("need", !k.set);
  $("#keyNow").textContent = k.set ? `Ключ додано${k.end ? `, закінчується на …${k.end}` : ""}. Щоб замінити, вставте новий.` : "Потрібен, щоб генерувати картинки й навчати LoRA.";
};
$("#keyOpen").onclick = () => { $("#keyError").hidden = true; $("#keyValue").value = ""; keyBox.showModal(); $("#keyValue").focus(); };
$("#keyClose").onclick = () => keyBox.close();
$("#keyForm").onsubmit = async e => {
  e.preventDefault();
  const b = $("#keySave"), wrong = $("#keyError"), value = $("#keyValue").value.trim();
  if (!value) return $("#keyValue").focus();
  b.disabled = true; b.textContent = "Перевіряю…"; wrong.hidden = true;
  try { keyState(await api("/key", { key: value })); $("#keyValue").value = ""; $("#error").hidden = true; keyBox.close(); }
  catch (err) { wrong.textContent = err instanceof TypeError ? "Сайт не відповідає. Перевірте, чи запущено app.py" : err.message; wrong.hidden = false; }
  finally { b.disabled = false; b.textContent = "Зберегти"; }
};
api("/key").then(keyState).catch(() => {});

guard(async () => {
  const q = new URLSearchParams(location.search), id = q.get("run");
  if (q.has("data")) { view = "train"; who = q.get("data"); }
  if (!id) return refresh();
  const r = await api("/runs/" + id);
  view = r.kind; who = r.character; run[view] = r;
  if (view === "pose") { lora = r.lora; $("#pose").value = r.pose; } else $("#steps").value = r.steps;
  await lists(); show();
})();
