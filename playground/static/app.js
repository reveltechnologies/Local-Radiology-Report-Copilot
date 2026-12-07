// Playground page. The server does the work; this file draws text, flags and ghost text.
// Offsets are UTF-16 units, as JavaScript strings count them.
"use strict";

const $ = (id) => document.getElementById(id);
const editor = $("editor");
const view = $("view");
const SOURCES = { template: "şablondan", history: "önceki raporlardan", model: "yapay zekâdan" };
const BLANK = "___";

let samples = [];
let lastText = "";
let loaded = ""; // the sample as loaded, to notice edits
let rules = []; // Layer 1 flags
let ai = []; // Layer 2 flags
let ghost = null; // { text, source, at }
let suggestId = 0;
let inserting = false;
let linting = false;
let lintAgain = false;
let checking = null; // AbortController of the running Layer 2 check

// --- server ------------------------------------------------------------------------

async function call(path, data, signal) {
  let response;
  try {
    response = await fetch(path, data === undefined ? { signal } : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      signal,
    });
  } catch (error) {
    if (error.name !== "AbortError") $("offline").hidden = false;
    throw error;
  }
  $("offline").hidden = true;
  const answer = await response.json();
  if (!response.ok) throw Object.assign(new Error("server"), { shown: answer.error });
  return answer;
}

function context() {
  return Object.fromEntries(["patient_sex", "modality", "body_part"].map((id) => [id, $(id).value || null]));
}

// --- drawing -----------------------------------------------------------------------

function draw() {
  const text = editor.value;
  const blanks = [...text.matchAll(/_{3,}/g)].map((m) => ({ start: m.index, end: m.index + m[0].length }));
  const layers = [["rule", rules], ["ai", ai], ["blank", blanks]];
  const cuts = new Set([0, text.length]);
  if (ghost) cuts.add(ghost.at);
  for (const [, spans] of layers) for (const s of spans) cuts.add(s.start).add(s.end);
  const points = [...cuts].sort((a, b) => a - b);

  const parts = [];
  points.forEach((start, i) => {
    if (ghost && ghost.at === start) {
      const span = document.createElement("span");
      span.className = "ghost";
      span.textContent = ghost.text;
      // Allow a break here, so a half-typed word stays on the line where its caret is.
      parts.push(document.createElement("wbr"), span);
    }
    const end = points[i + 1];
    if (end === undefined) return;
    const names = layers.filter(([, spans]) => spans.some((s) => s.start <= start && end <= s.end)).map(([n]) => n);
    const piece = text.slice(start, end);
    if (!names.length) return parts.push(piece);
    const span = document.createElement("span");
    span.className = names.join(" ");
    span.textContent = piece;
    parts.push(span);
  });
  view.replaceChildren(...parts, "\u200b"); // gives a last empty line its height
}

function drawIssues() {
  const all = [...rules.map((i) => ({ ...i, kind: "rule" })), ...ai.map((i) => ({ ...i, kind: "ai" }))];
  all.sort((a, b) => a.start - b.start);
  $("count").textContent = all.length ? `(${all.length})` : "";
  $("empty").hidden = all.length > 0;
  $("empty").textContent = editor.value.trim() ? "Kurallar bir sorun bulmadı." : "Rapor yazdıkça uyarılar burada görünür.";
  $("issues").replaceChildren(...all.map((issue) => {
    const button = document.createElement("button");
    button.type = "button";
    const quote = document.createElement("strong");
    quote.className = issue.kind;
    quote.textContent = editor.value.slice(issue.start, issue.end);
    const message = document.createElement("span");
    message.textContent = issue.message;
    const source = document.createElement("small");
    source.textContent = issue.kind === "ai" ? "Yapay zekâ" : "Kural";
    button.append(quote, message, source);
    button.dataset.start = issue.start;
    button.dataset.end = issue.end;
    button.addEventListener("click", () => {
      editor.focus();
      editor.setSelectionRange(issue.start, issue.end);
      view.querySelectorAll(".rule, .ai").forEach((span) => {
        const range = document.createRange();
        range.setStart(view, 0);
        range.setEndBefore(span);
        if (range.toString().length === issue.start) span.scrollIntoView({ block: "nearest" });
      });
    });
    const item = document.createElement("li");
    item.append(button);
    return item;
  }));
  markCurrent();
}

function markCurrent() {
  const at = editor.selectionStart;
  for (const button of $("issues").querySelectorAll("button")) {
    const here = document.activeElement === editor && +button.dataset.start <= at && at <= +button.dataset.end;
    button.toggleAttribute("aria-current", here);
  }
}

function setGhost(next) {
  ghost = next;
  $("accept").hidden = !ghost;
  $("hint").textContent = ghost ? `Öneri ${SOURCES[ghost.source]} geldi. Esc ile kapatın.` : "";
  draw();
}

// --- linter ------------------------------------------------------------------------

// Move flags along with an edit. A flag that the edit touches is dropped.
function moveFlags(flags, before, after) {
  const most = Math.min(before.length, after.length);
  let head = 0;
  while (head < most && before[head] === after[head]) head++;
  let tail = 0;
  while (tail < most - head && before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail++;
  const shift = after.length - before.length;
  return flags.flatMap((f) => {
    if (f.end <= head) return [f];
    if (f.start >= before.length - tail) return [{ ...f, start: f.start + shift, end: f.end + shift }];
    return [];
  });
}

// One request at a time; the newest text is always checked last.
async function lint() {
  if (linting) {
    lintAgain = true;
    return;
  }
  linting = true;
  try {
    do {
      lintAgain = false;
      const text = editor.value;
      const { issues } = await call("/api/lint", { text, context: context() });
      if (text === editor.value) {
        rules = issues;
        draw();
        drawIssues();
      }
    } while (lintAgain);
  } catch (error) {
    if (error.shown) $("hint").textContent = error.shown;
  } finally {
    linting = false;
  }
}

function setChecking(controller) {
  checking = controller;
  $("check").textContent = controller ? "Durdur" : "Çelişki ara";
}

function stopCheck(message) {
  if (!checking) return;
  checking.abort();
  setChecking(null);
  $("check-status").textContent = message;
  call("/api/semantic/cancel", {}).catch(() => {});
}

async function check() {
  if (checking) return stopCheck("Kontrol durduruldu.");
  const mine = new AbortController();
  setChecking(mine);
  ai = [];
  draw();
  drawIssues();
  const status = $("check-status");
  status.textContent = "Kontrol ediliyor. İlk seferde yarım dakika sürebilir.";
  try {
    const result = await call("/api/semantic", { text: editor.value, context: context() }, mine.signal);
    if (checking !== mine) return;
    ai = result.issues;
    draw();
    drawIssues();
    if (result.cancelled) status.textContent = "Kontrol yarıda kaldı. Yeniden deneyin.";
    else if (!result.checked) status.textContent = "Kontrol için dolu bir Bulgular ve bir Sonuç bölümü gerekir.";
    else {
      const found = ai.length ? `${ai.length} olası çelişki bulundu.` : "Çelişki bulunmadı.";
      const failed = result.failed ? ` ${result.failed} cümle kontrol edilemedi.` : "";
      status.textContent = `${result.checked - result.failed} Sonuç cümlesi kontrol edildi. ${found}${failed}`;
    }
  } catch (error) {
    if (checking === mine) status.textContent = error.shown || "Kontrol tamamlanamadı.";
  } finally {
    if (checking === mine) setChecking(null);
  }
}

// --- autocomplete ------------------------------------------------------------------

// After a redo, Chromium can report a caret beyond the end of the text.
function caret() {
  return Math.min(editor.selectionStart, editor.value.length);
}

async function suggest() {
  const mine = ++suggestId;
  const text = editor.value;
  const at = caret();
  setGhost(null);
  if (at !== editor.selectionEnd) return;
  const waiting = setTimeout(() => {
    if (mine === suggestId && $("model").checked) $("hint").textContent = "Yapay zekâ öneri hazırlıyor…";
  }, 350);
  try {
    const { suggestion } = await call("/api/suggest", { text, cursor: at, context: context() });
    if (mine !== suggestId) return;
    setGhost(suggestion && editor.value === text && editor.selectionStart === at ? { ...suggestion, at } : null);
  } catch (error) {
    if (mine === suggestId) $("hint").textContent = error.shown || "";
  } finally {
    clearTimeout(waiting);
  }
}

function dismiss() {
  suggestId++;
  if (ghost || $("hint").textContent) setGhost(null);
}

// execCommand keeps the browser's undo history (Ctrl+Z); setRangeText does not.
function insert(text) {
  editor.focus();
  inserting = true; // handled once below, not through the input event
  if (!document.execCommand("insertText", false, text)) {
    editor.setRangeText(text, editor.selectionStart, editor.selectionEnd, "end");
  }
  inserting = false;
  changed();
}

function accept() {
  const { text, at } = ghost;
  editor.setSelectionRange(at, at);
  insert(text);
  const blank = text.indexOf(BLANK);
  if (blank >= 0) editor.setSelectionRange(at + blank, at + blank + BLANK.length);
}

function changed(event) {
  if (inserting) return;
  const text = editor.value;
  const at = caret();
  const typed = text.slice(ghost ? ghost.at : at, at);
  // Typing the suggested letters keeps the suggestion instead of asking again.
  const follows = ghost && typed && ghost.text.startsWith(typed) && ghost.text.length > typed.length &&
    text === lastText.slice(0, ghost.at) + typed + lastText.slice(ghost.at);
  rules = moveFlags(rules, lastText, text);
  ai = moveFlags(ai, lastText, text);
  if (text !== lastText) {
    if (checking) stopCheck("Metin değiştiği için kontrol durduruldu.");
    else if ($("check-status").textContent) $("check-status").textContent = "Metin değişti. Yeniden kontrol edebilirsiniz.";
  }
  lastText = text;
  if (follows) setGhost({ ...ghost, text: ghost.text.slice(typed.length), at });
  else if (event?.isComposing) dismiss();
  else suggest();
  draw();
  drawIssues();
  lint();
}

// --- events ------------------------------------------------------------------------

editor.addEventListener("input", changed);
editor.addEventListener("compositionend", () => suggest());
editor.addEventListener("keydown", (event) => {
  if (event.isComposing || event.ctrlKey || event.altKey || event.metaKey) return;
  if (event.key === "Escape") dismiss();
  if (event.key !== "Tab" || event.shiftKey) return;
  if (ghost) {
    event.preventDefault();
    accept();
    return;
  }
  // Jump to the next blank; without one, Tab leaves the text box as usual.
  const next = editor.value.indexOf(BLANK, editor.selectionEnd);
  if (next >= 0) {
    event.preventDefault();
    editor.setSelectionRange(next, next + BLANK.length);
  }
});
document.addEventListener("selectionchange", () => {
  if (ghost && editor.selectionStart !== ghost.at) dismiss();
  markCurrent();
});
$("accept").addEventListener("click", () => ghost && accept());
$("accept").addEventListener("mousedown", (event) => event.preventDefault()); // keep the caret
$("check").addEventListener("click", check);

for (const id of ["patient_sex", "modality", "body_part"]) {
  $(id).addEventListener("change", () => {
    dismiss();
    lint();
  });
}

$("model").addEventListener("change", async () => {
  const box = $("model");
  const wanted = box.checked;
  box.disabled = true;
  $("hint").textContent = wanted ? "Model yükleniyor…" : "";
  try {
    await call("/api/model", { enabled: wanted });
    $("hint").textContent = wanted ? "Model hazır. Öneriler 1–3 saniye sürebilir." : "";
  } catch (error) {
    box.checked = !wanted;
    $("hint").textContent = error.shown || "";
  }
  box.disabled = false;
});

function loadSample(id) {
  const sample = samples.find((s) => s.id === id);
  for (const [name, value] of Object.entries(sample?.context ?? {})) $(name).value = value;
  // Not through insert(): Chromium loses text when it redoes a multi-line insert.
  editor.value = loaded = sample?.text ?? "";
  changed();
  editor.focus();
  editor.setSelectionRange(0, 0);
  dismiss();
  document.querySelector(".sheet").scrollTop = 0;
}
$("sample").addEventListener("change", () => {
  const edited = editor.value.trim() && editor.value !== loaded;
  if (edited && !confirm("Yazdığınız metin silinecek. Devam edilsin mi?")) {
    $("sample").value = samples.find((s) => s.text === loaded)?.id ?? "";
    return;
  }
  loadSample($("sample").value);
});

call("/api/setup").then((setup) => {
  samples = setup.samples;
  $("sample").append(...samples.map((s) => new Option(s.name, s.id)));
  $("model").checked = setup.model.enabled;
  if (!setup.model.installed) {
    $("model").disabled = true;
    $("model").nextElementSibling.textContent += " (model kurulu değil)";
  }
  if (!setup.semantic.installed) {
    $("check").disabled = true;
    $("check-status").textContent = "Model bu bilgisayarda kurulu değil. Kurulum adımları: src/README.md";
  }
  $("sample").value = samples[0].id;
  loadSample(samples[0].id);
}).catch(() => {});
drawIssues();
