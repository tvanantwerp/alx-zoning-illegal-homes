// The review page: one row per item, each with what every source says, a link
// to look at the spot in Google Earth, and the owner's answer. The functions
// exported here build the page's text and are tested in tests/review/.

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

function reasonsHtml(reasons) {
  return reasons.length
    ? `<ul>${reasons.map((reason) => `<li>${escape(reason)}</li>`).join("")}</ul>`
    : "<p>No problems found.</p>";
}

export function rowHtml(item, answer, offered) {
  const id = escape(item.id);
  const sources = Object.keys(item.values);
  const says = sources.map((source) => `
      <li><span class="source">${escape(source)}:</span> ${escape(item.values[source])}
        <span class="outcome ${escape(item.status[source])}">→ ${escape(STATUS_WORDS[item.status[source]] ?? item.status[source])}</span></li>`).join("");
  const radios = offered.map((choice) => `
      <label><input type="radio" name="answer:${id}" value="${escape(choice)}"${answer?.answer === choice ? " checked" : ""}> ${escape(choice)}</label>`).join("");
  const changed = answer && changedSinceAnswered(item, answer)
    ? `<p class="warn">The data changed since you answered. You were shown: ${
        escape(Object.entries(answer.values ?? {}).map(([s, v]) => `${s} ${v}`).join("; "))}.</p>`
    : "";
  const why = sources.map((source) =>
    `<h4>With ${escape(source)}: ${escape(STATUS_WORDS[item.status[source]] ?? item.status[source])}</h4>${reasonsHtml(item.reasons[source] ?? [])}`).join("");
  return `
  <tbody class="item" data-id="${id}" data-answered="${answer ? "yes" : "no"}">
    <tr>
      <td class="lot"><strong>${escape(item.address)}</strong><br><span class="question">${escape(item.question)}</span></td>
      <td><ul class="says">${says}</ul></td>
      <td><a href="${escape(earthLink(item))}" target="_blank" rel="noopener">Earth</a></td>
      <td class="choices">${radios}<button type="button" class="clear">Clear</button>${changed}</td>
      <td><input type="text" class="note" placeholder="Note" value="${escape(answer?.note ?? "")}"></td>
      <td class="saved" aria-live="polite">${answer ? "Saved" : ""}</td>
    </tr>
    <tr class="details"><td colspan="6"><details><summary>Why each answer</summary>${why}</details></td></tr>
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

  document.querySelector("#unanswered").addEventListener("change", (event) => {
    for (const body of table.querySelectorAll("tbody.item")) {
      body.hidden = event.target.checked && body.dataset.answered === "yes";
    }
  });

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
        body: JSON.stringify({ id, answer, note }),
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
  table.addEventListener("click", (event) => {
    if (!event.target.classList.contains("clear")) return;
    const body = event.target.closest("tbody.item");
    for (const radio of body.querySelectorAll("input[type=radio]")) radio.checked = false;
    body.querySelector(".note").value = "";
    save(body, null);
  });
}

if (typeof document !== "undefined") start();
