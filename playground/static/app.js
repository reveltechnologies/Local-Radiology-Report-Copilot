// Playground page. The server does the work; this file draws text, flags and ghost text.
// Offsets are UTF-16 units, as JavaScript strings count them.
"use strict";

const $ = (id) => document.getElementById(id);
const editor = $("editor");
const view = $("view");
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

// --- language ----------------------------------------------------------------------

// Texts that change while the page runs. Fixed texts are in index.html: Turkish as the
// content, English in data-en. Reports are always Turkish.
const TEXTS = {
  tr: {
    title: "Rapor deneme sayfası",
    other: "English",
    template: "Öneri şablondan geldi. Esc ile kapatın.",
    history: "Öneri önceki raporlardan geldi. Esc ile kapatın.",
    model: "Öneri yapay zekâdan geldi. Esc ile kapatın.",
    waiting: "Yapay zekâ öneri hazırlıyor…",
    loading: "Model yükleniyor ve örnek raporları okuyor. Yaklaşık 10 saniye sürer…",
    ready: "Model hazır. Yalnızca emin olduğunda öneri verir.",
    noIssues: "Kurallar bir sorun bulmadı.",
    noText: "Rapor yazdıkça uyarılar burada görünür.",
    rule: "Kural",
    ai: "Yapay zekâ",
    check: "Çelişki ara",
    stop: "Durdur",
    checking: "Kontrol ediliyor. İlk seferde yarım dakika sürebilir.",
    stopped: "Kontrol durduruldu.",
    stoppedByEdit: "Metin değiştiği için kontrol durduruldu.",
    stale: "Metin değişti. Yeniden kontrol edebilirsiniz.",
    cancelled: "Kontrol yarıda kaldı. Yeniden deneyin.",
    needSections: "Kontrol için dolu bir Bulgular ve bir Sonuç bölümü gerekir.",
    checked: (done, found, failed) => `${done} Sonuç cümlesi kontrol edildi. ` +
      (found ? `${found} olası çelişki bulundu.` : "Çelişki bulunmadı.") +
      (failed ? ` ${failed} cümle kontrol edilemedi.` : ""),
    replace: "Yazdığınız metin silinecek. Devam edilsin mi?",
    notInstalled: "Model bu bilgisayarda kurulu değil. Kurulum adımları: src/README.md",
    failed: "Bir hata oluştu. Ayrıntı için terminale bakın.",
  },
  en: {
    title: "Report test page",
    other: "Türkçe",
    template: "Suggestion from a template. Press Esc to dismiss.",
    history: "Suggestion from past reports. Press Esc to dismiss.",
    model: "Suggestion from the AI. Press Esc to dismiss.",
    waiting: "The AI is preparing a suggestion…",
    loading: "Loading the model and reading the example reports. This takes about 10 seconds…",
    ready: "Model ready. It only suggests when it is confident.",
    noIssues: "The rules found no problems.",
    noText: "Warnings appear here as you write.",
    rule: "Rule",
    ai: "AI",
    check: "Find contradictions",
    stop: "Stop",
    checking: "Checking. The first time can take half a minute.",
    stopped: "Check stopped.",
    stoppedByEdit: "Check stopped because the text changed.",
    stale: "The text changed. You can check again.",
    cancelled: "The check was interrupted. Try again.",
    needSections: "The check needs a Bulgular (findings) and a Sonuç (conclusion) section with text.",
    checked: (done, found, failed) => `Sentences checked in Sonuç (conclusion): ${done}. ` +
      (found ? `Possible contradictions: ${found}.` : "No contradictions found.") +
      (failed ? ` Could not be checked: ${failed}.` : ""),
    replace: "The text you wrote will be deleted. Continue?",
    notInstalled: "The model is not installed on this computer. Setup steps: src/README.md",
    failed: "Something went wrong. See the terminal for details.",
  },
};
const SAMPLES_EN = {
  rules: "Mistakes the rules find",
  reworded: "A contradiction only the AI can find",
  clean: "Report without mistakes",
};
// The linter's own messages are Turkish; these describe the same rules in English.
const RULES_EN = {
  laterality: "Side mismatch: Bulgular (findings) and Sonuç (conclusion) put this finding on different sides.",
  sex_anatomy: "Sex mismatch: this organ does not fit the patient's sex.",
  measurement_unit: "Possible unit mistake: the value would be plausible with mm and cm swapped.",
  measurement_range: "The measurement is outside the expected range.",
  negation: "Contradiction: Bulgular (findings) says this was not seen, but Sonuç (conclusion) says it is present.",
  semantic_contradiction: "This may contradict Bulgular (findings). AI check, please verify.",
};

const language = () => document.documentElement.lang;
const said = new Map(); // element -> last message, to translate it when the language changes

function say(id, key, ...values) {
  said.set(id, [key, ...values]);
  const text = key ? TEXTS[language()][key] : "";
  $(id).textContent = typeof text === "function" ? text(...values) : text;
}

function issueMessage(issue) {
  if (language() === "tr") return issue.message;
  if (issue.rule_id === "spelling") {
    const spelling = issue.message.match(/yerine “(.+)” mi\?$/);
    return "Possible spelling mistake." + (spelling ? ` Did you mean “${spelling[1]}”?` : "");
  }
  if (!RULES_EN[issue.rule_id]) return issue.message;
  return RULES_EN[issue.rule_id] + (issue.message.includes("doğrulanmamış") ? " (This limit is not verified yet.)" : "");
}

function setLanguage(next) {
  document.documentElement.lang = next;
  document.title = TEXTS[next].title;
  for (const element of document.querySelectorAll("[data-en]")) {
    element.dataset.tr ??= element.textContent;
    element.textContent = element.dataset[next];
  }
  $("language").textContent = TEXTS[next].other;
  $("language").lang = next === "tr" ? "en" : "tr";
  for (const [id, message] of said) say(id, ...message);
  drawIssues();
}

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
  if (!response.ok) throw Object.assign(new Error("server"), { shown: response.status === 503 ? "notInstalled" : "failed" });
  return response.json();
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
  $("empty").textContent = TEXTS[language()][editor.value.trim() ? "noIssues" : "noText"];
  $("issues").replaceChildren(...all.map((issue) => {
    const button = document.createElement("button");
    button.type = "button";
    const quote = document.createElement("strong");
    quote.className = issue.kind;
    quote.lang = "tr";
    quote.textContent = editor.value.slice(issue.start, issue.end);
    const message = document.createElement("span");
    message.textContent = issueMessage(issue);
    const source = document.createElement("small");
    source.textContent = TEXTS[language()][issue.kind];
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
  say("hint", ghost?.source);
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
    if (error.shown) say("hint", error.shown);
  } finally {
    linting = false;
  }
}

function setChecking(controller) {
  checking = controller;
  say("check", controller ? "stop" : "check");
}

function stopCheck(message) {
  if (!checking) return;
  checking.abort();
  setChecking(null);
  say("check-status", message);
  call("/api/semantic/cancel", {}).catch(() => {});
}

async function check() {
  if (checking) return stopCheck("stopped");
  const mine = new AbortController();
  setChecking(mine);
  ai = [];
  draw();
  drawIssues();
  say("check-status", "checking");
  try {
    const result = await call("/api/semantic", { text: editor.value, context: context() }, mine.signal);
    if (checking !== mine) return;
    ai = result.issues;
    draw();
    drawIssues();
    if (result.cancelled) say("check-status", "cancelled");
    else if (!result.checked) say("check-status", "needSections");
    else say("check-status", "checked", result.checked - result.failed, ai.length, result.failed);
  } catch (error) {
    if (checking === mine) say("check-status", error.shown ?? "cancelled");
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
    if (mine === suggestId && $("model").checked) say("hint", "waiting");
  }, 350);
  try {
    const { suggestion } = await call("/api/suggest", { text, cursor: at, context: context() });
    if (mine !== suggestId) return;
    setGhost(suggestion && editor.value === text && editor.selectionStart === at ? { ...suggestion, at } : null);
  } catch (error) {
    if (mine === suggestId) say("hint", error.shown);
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
  const { text, at, source } = ghost;
  call("/api/usage/accepted", { source }).catch(() => {});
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
    if (checking) stopCheck("stoppedByEdit");
    else if ($("check-status").textContent && !$("check").disabled) say("check-status", "stale");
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

$("mode").addEventListener("change", async () => {
  dismiss();
  try {
    await call("/api/mode", { mode: $("mode").value });
  } catch (error) {
    say("hint", error.shown);
  }
});

$("model").addEventListener("change", async () => {
  const box = $("model");
  const wanted = box.checked;
  box.disabled = true;
  say("hint", wanted && "loading");
  try {
    await call("/api/model", { enabled: wanted });
    say("hint", wanted && "ready");
  } catch (error) {
    box.checked = !wanted;
    say("hint", error.shown);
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
$("sample").addEventListener("change", async () => {
  const edited = editor.value.trim() && editor.value !== loaded;
  if (edited && !confirm(TEXTS[language()].replace)) {
    $("sample").value = samples.find((s) => s.text === loaded)?.id ?? "";
    return;
  }
  await finishReport();
  loadSample($("sample").value);
});

// Usage counts (numbers only, kept on this computer): the report on screen is done, so
// the server can count what happened to its warnings. keepalive lets it finish while
// the page closes.
function finishReport(keepalive = false) {
  if (!editor.value.trim()) return Promise.resolve();
  return fetch("/api/usage/finish", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: editor.value, context: context() }),
    keepalive,
  }).catch(() => {});
}
window.addEventListener("pagehide", () => finishReport(true));

$("language").addEventListener("click", () => {
  setLanguage(language() === "tr" ? "en" : "tr");
  // The address remembers the choice (#en), so a reload or bookmark keeps it.
  history.replaceState(null, "", language() === "en" ? "#en" : location.pathname);
});
say("check", "check");
setLanguage(location.hash === "#en" ? "en" : "tr");

call("/api/setup").then((setup) => {
  samples = setup.samples;
  $("sample").append(...samples.map((s) => {
    const option = new Option(s.name, s.id);
    option.dataset.en = SAMPLES_EN[s.id] ?? s.name;
    return option;
  }));
  setLanguage(language());
  $("model").checked = setup.model.enabled;
  $("mode").value = setup.mode;
  if (setup.rules_only) {
    // Testing the rules: hide everything that needs the AI.
    $("model").closest("label").hidden = true;
    $("check").closest("section").hidden = true;
  }
  if (!setup.model.installed) {
    $("model").disabled = true;
    $("model-missing").hidden = false;
  }
  if (!setup.semantic.installed) {
    $("check").disabled = true;
    say("check-status", "notInstalled");
  }
  $("sample").value = samples[0].id;
  loadSample(samples[0].id);
}).catch(() => {});
