// The review page: one row per item, each with what every source says, a link
// to look at the spot in Google Earth, and the owner's answer. The functions
// exported here build the page's text and are tested in tests/review/.

import { drawSide, drawTop, open3D, rowRules } from "./scan-view.js";

const EXTRA_CHOICES = ["Too close to call", "Neither is right"];
const STATUS_WORDS = { illegal: "illegal", close: "too close to call", ok: "no problem found",
                       not_checked: "not checked" };
const FEET_TO_METERS = 0.3048;

export function escape(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function earthLink(item) {
  const ground = (item.ground * FEET_TO_METERS).toFixed(1);
  return `https://earth.google.com/web/@${item.lat.toFixed(6)},${item.lon.toFixed(6)},` +
         `${ground}a,120d,35y,0h,60t,0r`;
}

export function choices(review) {
  return [...review.sources, ...EXTRA_CHOICES];
}

export function changedSinceAnswered(item, answer) {
  const shown = answer?.values ?? {};
  const keys = new Set([...Object.keys(item.values), ...Object.keys(shown)]);
  return [...keys].some((key) => item.values[key] !== shown[key]);
}

export function progress(review, answers) {
  const answered = review.items.filter((item) => answers[item.id]).length;
  return { answered, total: review.items.length };
}

// Each row's saves wait for the one before, so the file always ends with the
// last pick, even when a note's save and a new pick leave at the same moment.
const queues = new Map();
export function inOrder(key, task) {
  const run = (queues.get(key) ?? Promise.resolve()).then(task, task);
  queues.set(key, run.catch(() => {}));
  return run;
}

export function orphans(review, answers) {
  const listed = new Set(review.items.map((item) => item.id));
  return Object.entries(answers).filter(([id]) => !listed.has(id));
}

function checkedHtml(rows) {
  if (!rows?.length) return "";
  const parts = rows.map((row) => `${row.name} ${row.measured} ft` +
    (row.required != null ? `, limit ${row.required} ft` : ""));
  return `<br><span class="checked">The rules measure: ${escape(parts.join("; "))}</span>`;
}

function reasonsHtml(reasons) {
  return reasons.length
    ? `<ul>${reasons.map((reason) => `<li>${escape(reason)}</li>`).join("")}</ul>`
    : "<p>No problems found.</p>";
}

/** Rows whose suggestion can be taken as it stands: suggested, and not yet answered. */
export function acceptable(review, answers) {
  return review.items.filter((item) => item.suggestion?.answer && !answers[item.id]);
}

function suggestionHtml(item) {
  const made = item.suggestion;
  if (made?.answer) {
    return `<p class="suggestion">Suggested: ${escape(made.answer)}. ${escape(made.reason)}</p>`;
  }
  return `<p class="suggestion look">Needs your look${made ? `: ${escape(made.reason)}` : "."}</p>`;
}

export function rowHtml(item, answer, offered) {
  const id = escape(item.id);
  const sources = Object.keys(item.values);
  const says = sources.map((source) => `
      <li><span class="source">${escape(source)}:</span> ${escape(item.values[source])}
        <span class="outcome ${escape(item.status[source])}">→ ${escape(STATUS_WORDS[item.status[source]] ?? item.status[source])}</span>${checkedHtml(rowRules(item, item.checked?.[source]))}</li>`).join("");
  const radios = offered.map((choice) => `
      <label><input type="radio" name="answer:${id}" value="${escape(choice)}"${answer?.answer === choice ? " checked" : ""}> ${escape(choice)}</label>`).join("");
  const changed = answer && changedSinceAnswered(item, answer)
    ? `<p class="warn">The data changed since you answered. You were shown: ${
        escape(Object.entries(answer.values ?? {}).map(([s, v]) => `${s} ${v}`).join("; "))}.</p>`
    : "";
  const why = sources.map((source) =>
    `<h4>With ${escape(source)}: ${escape(STATUS_WORDS[item.status[source]] ?? item.status[source])}</h4>${reasonsHtml(item.reasons[source] ?? [])}`).join("");
  return `
  <tbody class="item" data-id="${id}" data-answered="${answer ? "yes" : "no"}" data-look="${item.suggestion?.answer ? "no" : "yes"}">
    <tr>
      <td class="lot"><strong>${escape(item.address)}</strong><br><span class="question">${escape(item.question)}</span>${suggestionHtml(item)}</td>
      <td><ul class="says">${says}</ul></td>
      <td class="scan">${item.points ? `
        <canvas class="side" title="From the side, along the building's long side"></canvas>
        <canvas class="top" title="From above: darker is higher. Red is the city's outline, black this lot's lines, dashed gray its neighbors', gray the city's other buildings"></canvas>
        <button type="button" class="three-d">3D</button>` : "No scan view for this lot."}</td>
      <td><a href="${escape(earthLink(item))}" target="_blank" rel="noopener">Earth</a></td>
      <td class="choices">${radios}<button type="button" class="clear">Clear</button>${changed}</td>
      <td><input type="text" class="note" placeholder="Note" value="${escape(answer?.note ?? "")}"></td>
      <td class="saved" aria-live="polite">${answer ? "Saved" : ""}</td>
    </tr>
    <tr class="details"><td colspan="7"><details><summary>Why each answer</summary>${why}</details></td></tr>
  </tbody>`;
}

function orphansHtml(list) {
  if (!list.length) return "";
  const rows = list.map(([id, answer]) =>
    `<li><code>${escape(id)}</code>: ${escape(answer.answer)}${answer.note ? ` (“${escape(answer.note)}”)` : ""}</li>`).join("");
  return `<h2>No longer in the list</h2><p>These answers are kept in the file, but the rebuilt list no longer has their items.</p><ul>${rows}</ul>`;
}

async function start() {
  const [review, answers] = await Promise.all(
    ["/api/list", "/api/answers"].map((url) => fetch(url).then((r) => r.json())));
  const offered = choices(review);
  document.title = review.title;
  document.querySelector("h1").textContent = review.title;
  document.querySelector("#built").textContent = `List built ${review.built}.`;
  const table = document.querySelector("table");
  table.insertAdjacentHTML("beforeend",
    review.items.map((item) => rowHtml(item, answers[item.id], offered)).join(""));
  document.querySelector("#orphans").innerHTML = orphansHtml(orphans(review, answers));

  const showProgress = () => {
    const { answered, total } = progress(review, answers);
    document.querySelector("#progress").textContent = `${answered} of ${total} answered`;
  };
  showProgress();

  // Each row's scan points load only once it scrolls into view.
  const scanFiles = new Map();
  const itemsById = new Map(review.items.map((item) => [item.id, item]));
  async function scanFile(item) {
    if (!scanFiles.has(item.id)) {
      scanFiles.set(item.id, fetch(`/api/points/${encodeURIComponent(item.points)}`)
        .then((response) => { if (!response.ok) throw new Error(response.statusText); return response.json(); }));
    }
    return scanFiles.get(item.id);
  }
  const watcher = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      watcher.unobserve(entry.target);
      const item = itemsById.get(entry.target.dataset.id);
      const cell = entry.target.querySelector("td.scan");
      if (!item.points) continue;
      scanFile(item).then((file) => {
        drawSide(cell.querySelector("canvas.side"), file, item);
        drawTop(cell.querySelector("canvas.top"), file);
      }).catch(() => { cell.textContent = "No scan view for this lot."; });
    }
  }, { rootMargin: "400px" });
  for (const body of table.querySelectorAll("tbody.item")) watcher.observe(body);

  const dialog = document.querySelector("#scan3d");
  let close3D = null;
  dialog.addEventListener("close", () => { close3D?.(); close3D = null; });
  dialog.querySelector(".close").addEventListener("click", () => dialog.close());

  const filter = () => {
    const onlyUnanswered = document.querySelector("#unanswered").checked;
    const onlyLook = document.querySelector("#look").checked;
    for (const body of table.querySelectorAll("tbody.item")) {
      body.hidden = (onlyUnanswered && body.dataset.answered === "yes")
        || (onlyLook && body.dataset.look === "no");
    }
  };
  document.querySelector("#unanswered").addEventListener("change", filter);
  document.querySelector("#look").addEventListener("change", filter);

  const acceptButton = document.querySelector("#accept");
  const showAccept = () => {
    const count = acceptable(review, answers).length;
    acceptButton.hidden = count === 0;
    acceptButton.textContent = `Accept the ${count} suggestions in rows not yet answered`;
  };
  acceptButton.addEventListener("click", async () => {
    acceptButton.disabled = true;
    const saves = acceptable(review, answers).map((item) => {
      const body = table.querySelector(`tbody.item[data-id="${CSS.escape(item.id)}"]`);
      body.querySelector(`input[type=radio][value="${CSS.escape(item.suggestion.answer)}"]`).checked = true;
      const note = body.querySelector(".note");
      if (!note.value) note.value = `Accepted the suggestion: ${item.suggestion.reason}`;
      return save(body, item.suggestion.answer);
    });
    await Promise.all(saves);
    acceptButton.disabled = false;
    showAccept();
  });
  showAccept();

  // Notes save shortly after typing stops, so closing the tab right after
  // typing doesn't lose one.
  const NOTE_PAUSE_MS = 800;
  const noteTimers = new Map();
  let unsaved = 0;

  function save(body, answer) {
    const id = body.dataset.id;
    clearTimeout(noteTimers.get(id));
    noteTimers.delete(id);
    const note = body.querySelector(".note").value;
    const status = body.querySelector(".saved");
    status.textContent = "Saving…";
    unsaved += 1;
    return inOrder(id, async () => {
      const response = await fetch("/api/answers", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, answer, note, values: itemsById.get(id).values }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error ?? response.statusText);
      if (result.saved) answers[id] = result.saved; else delete answers[id];
      body.dataset.answered = result.saved ? "yes" : "no";
      status.textContent = result.saved ? "Saved" : "Cleared";
      body.querySelector(".warn")?.remove();
    }).catch((error) => {
      status.textContent = `Not saved: ${error.message}`;
    }).finally(() => {
      unsaved -= 1;
      showProgress();
      showAccept();
    });
  }

  function saveNote(body) {
    const picked = body.querySelector("input[type=radio]:checked");
    if (picked) save(body, picked.value);
    else body.querySelector(".saved").textContent = "Pick an answer to save the note";
  }

  table.addEventListener("input", (event) => {
    if (!event.target.classList.contains("note")) return;
    const body = event.target.closest("tbody.item");
    clearTimeout(noteTimers.get(body.dataset.id));
    noteTimers.set(body.dataset.id, setTimeout(() => saveNote(body), NOTE_PAUSE_MS));
  });
  window.addEventListener("beforeunload", (event) => {
    if (unsaved || noteTimers.size) event.preventDefault();
  });

  table.addEventListener("change", (event) => {
    const body = event.target.closest("tbody.item");
    if (!body) return;
    if (event.target.type === "radio") save(body, event.target.value);
    if (event.target.classList.contains("note") && noteTimers.has(body.dataset.id)) {
      saveNote(body);
    }
  });
  table.addEventListener("click", async (event) => {
    if (event.target.classList.contains("three-d")) {
      const item = itemsById.get(event.target.closest("tbody.item").dataset.id);
      dialog.querySelector("h2").textContent = `${item.address}: ${item.question}`;
      dialog.showModal();
      // Each opening draws into its own holder, so a view that finishes loading
      // after the dialog was closed can be stopped without touching a newer one.
      const holder = document.createElement("div");
      holder.className = "holder";
      dialog.querySelector(".view").replaceChildren(holder);
      try {
        const stop = await open3D(holder, await scanFile(item));
        if (holder.isConnected && dialog.open) close3D = stop; else stop();
      } catch (error) {
        holder.textContent = `The 3D view didn't load: ${error.message}`;
      }
      return;
    }
    if (!event.target.classList.contains("clear")) return;
    const body = event.target.closest("tbody.item");
    for (const radio of body.querySelectorAll("input[type=radio]")) radio.checked = false;
    body.querySelector(".note").value = "";
    save(body, null);
  });
}

if (typeof document !== "undefined") start();
