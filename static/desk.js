const main = document.querySelector("#main");
const dialog = document.querySelector("#dialog");
const form = document.querySelector("#edit-form");
const announce = document.querySelector("#announce");
const sidebar = document.querySelector("#sidebar");
const queueToggle = document.querySelector("#queue-toggle");
const samplesToggle = document.querySelector("#samples-toggle");
const sampleList = document.querySelector("#sample-list");
let desk, invoice, activeId, activeLine = 0, toastTimer;

const esc = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[character]));
function money(value, currency = desk.currency) {
  if (value == null) return "—";
  if (!currency || !/^[A-Z]{3}$/.test(currency)) return amount(value);
  return new Intl.NumberFormat(navigator.language, {style: "currency", currency,
    minimumFractionDigits: 2, maximumFractionDigits: 2}).format(Number(value));
}
const amount = value => value == null ? "—" : new Intl.NumberFormat(navigator.language,
  {minimumFractionDigits: 2, maximumFractionDigits: 2}).format(Number(value));
const signed = (value, currency) => value == null ? "—" : Number(value) > 0 ? "+" + money(value, currency) : money(value, currency);
const signedAmount = value => value == null ? "—" : Number(value) > 0 ? "+" + amount(value) : amount(value);
const statusClass = status => status.toLowerCase().replaceAll(" ", "-");
// Red for anything that disagrees with the PO; amber for anything the clerk still has to confirm or fill in.
const severity = issue => /variance|absent|more than once/i.test(issue) ? "bad" : "check";

async function request(url, payload) {
  const settings = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  };
  const response = await fetch(url, settings);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function notify(message, error = false) {
  announce.textContent = message;
  announce.className = error ? "error visible" : "visible";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => announce.className = "", 4300);
}

async function refresh(id) {
  desk = await request("/api/desk");
  activeId = id ?? desk.invoices[0]?.id;
  invoice = activeId == null ? null : await request("/api/invoices/" + activeId);
  render();
}

function setMenu(open, focusFirst = false) {
  sampleList.hidden = !open;
  samplesToggle.setAttribute("aria-expanded", String(open));
  if (open && focusFirst) sampleList.querySelector("button")?.focus();
}

function setQueue(open) {
  sidebar.classList.toggle("reveal", open);
  queueToggle.setAttribute("aria-expanded", String(open));
}

function renderChrome() {
  document.querySelector("#demo-strip").hidden = !desk.demo;
  document.querySelector("#queue-count").textContent = desk.invoices.length;
  document.querySelector("#queue").innerHTML = desk.invoices.length ? desk.invoices.map(entry => `
    <button class="queue-row ${entry.id === activeId ? "selected" : ""}" type="button" data-invoice="${entry.id}" ${entry.id === activeId ? 'aria-current="true"' : ""}>
      <span class="queue-line"><strong>${esc(entry.number)}</strong><span class="state ${statusClass(entry.status)}">${esc(entry.status)}</span></span>
      <span class="queue-meta">${esc(entry.supplier || "Supplier invoice")}</span>
      <span class="queue-meta">${entry.po ? esc(entry.po) : '<span class="missing">PO required</span>'}</span>
    </button>`).join("") : '<p class="queue-empty">No invoices yet.</p>';
  document.querySelector("#samples-menu").hidden = !desk.demo;
  sampleList.innerHTML = Object.entries(desk.samples).map(([key, name]) => `
    <div class="menu-row"><button type="button" data-sample="${key}">${esc(key.slice(0, 2))} ${esc(name)}</button>
    <a href="/samples/${key}.pdf" aria-label="Download ${esc(name)} PDF">PDF</a></div>`).join("");
  document.querySelector("#upload").disabled = Boolean(desk.setup_error);
}

function render() {
  renderChrome();
  if (!invoice) {
    main.innerHTML = `<section class="empty">
      <h1>${desk.setup_error ? "Set up your workspace" : "Invoice queue"}</h1>${desk.setup_error ?
        `<p>Create a workspace JSON file with a parts catalogue, purchase orders and a PDF layout. The Parts Ledger README describes the file formats. Restart the app afterwards.</p><p class="setup-error">${esc(desk.setup_error)}</p>` :
        `<p>No invoices yet. Upload a text PDF from ${esc(desk.supplier)} to check it against the purchase orders.</p>
         <button class="button primary" type="button" data-upload>Upload PDF</button>`}</section>`;
    main.setAttribute("aria-busy", "false");
    return;
  }
  const lines = invoice.lines;
  activeLine = Math.min(activeLine, Math.max(lines.length - 1, 0));
  const hasIssues = !invoice.ready;
  const supplier = invoice.supplier || desk.supplier || "Supplier invoice";
  const locked = invoice.status === "Approved";
  const onHold = invoice.status === "On hold";
  const currency = invoice.currency;
  const actions = locked ? `<a class="button primary" href="/api/invoices/${activeId}/export">Export CSV</a>` : `
    <button class="button secondary" type="button" data-action="${onHold ? "resume" : "hold"}">${onHold ? "Resume review" : "Hold invoice"}</button>
    <button class="button primary" type="button" data-action="approve" ${hasIssues || onHold || desk.setup_error ? 'disabled title="Reconcile every line and resume review before approval"' : ""}>Approve</button>`;
  const variance = Number(invoice.net);
  main.innerHTML = `
    ${desk.setup_error ? `<div class="notice error-notice"><strong>Workspace configuration needs attention.</strong> ${esc(desk.setup_error)}</div>` : ""}
    <section class="bill-head" aria-label="Invoice">
      <div class="bill-id">
        <div class="title-line"><h1>Invoice ${esc(invoice.number)}</h1><span class="badge state ${statusClass(invoice.status)}">${esc(invoice.status)}</span></div>
        <dl class="bill-meta">
          <div><dt>Supplier</dt><dd>${esc(supplier)}</dd></div>
          <div><dt>Purchase order</dt><dd>${invoice.po ? esc(invoice.po) : '<span class="missing">Required</span>'}</dd></div>
          <div><dt>Currency</dt><dd>${currency ? esc(currency) : '<span class="missing">Required</span>'}</dd></div>
          ${locked ? "" : '<div class="meta-edit"><button class="link-button" type="button" data-action="header">Edit details</button></div>'}
        </dl>
      </div>
      <div class="bill-actions">${actions}</div>
    </section>
    <dl class="metrics" aria-label="Invoice summary">
      <div><dt>Invoice total</dt><dd>${money(invoice.total, currency)}${invoice.incomplete ? '<small>Readable lines only</small>' : ""}</dd></div>
      <div><dt>PO total</dt><dd>${money(invoice.po_total)}</dd></div>
      <div><dt>Variance</dt><dd class="${variance > 0 ? "over" : variance < 0 ? "under" : ""}">${signed(invoice.net)}</dd></div>
      <div><dt>Lines reconciled</dt><dd>${invoice.reconciled} of ${lines.length}</dd></div>
    </dl>
    ${statusNotice(hasIssues, locked, onHold)}
    <section class="lines" aria-labelledby="lines-title">
      <div class="section-head"><h2 id="lines-title">Invoice lines</h2>
        <p>Amounts in ${esc(currency || desk.currency || "invoice currency")}${invoice.po ? `, checked against ${esc(invoice.po)}` : ""}</p></div>
      <div class="table-wrap"><table class="line-table" aria-labelledby="lines-title">
        <thead><tr>
          <th scope="col" class="n">#</th><th scope="col">Supplier code</th><th scope="col">Description</th><th scope="col">Catalogue part</th>
          <th scope="col" class="n">Qty billed</th><th scope="col" class="n">Unit price billed</th><th scope="col" class="n">PO qty</th><th scope="col" class="n">PO price</th>
          <th scope="col" class="n">Line total</th><th scope="col" class="n">Variance</th><th scope="col">Status</th><th scope="col"><span class="visually-hidden">Actions</span></th>
        </tr></thead>
        <tbody>${lines.map((line, index) => lineRow(line, index, locked)).join("")}</tbody>
      </table></div>
    </section>
    <div class="lower">
      <section class="panel source-panel" aria-labelledby="source-title">
        <div class="panel-head"><div><h2 id="source-title">Source PDF</h2><p class="source-file">${esc(invoice.filename)}</p></div>
          <a class="button secondary small" href="/api/source/${invoice.digest}#page=${lines[activeLine]?.page ?? 1}" target="_blank" rel="noopener">View PDF</a></div>
        <div class="evidence">
          <div class="evidence-head" aria-hidden="true"><span>Line</span><span>Page</span><span>Extracted text</span></div>
          ${lines.map((line, index) => `
            <button class="evidence-row ${activeLine === index ? "active" : ""}" type="button" data-line="${index}" aria-pressed="${activeLine === index}" aria-label="Line ${index + 1}, page ${line.page}: ${esc(line.source)}">
              <span class="n">${index + 1}</span><span class="n">${line.page}</span><code>${esc(line.source)}</code>
            </button>`).join("")}
        </div>
      </section>
      <section class="panel history-panel" aria-labelledby="history-title">
        <div class="panel-head"><h2 id="history-title">History</h2></div>
        <ol class="history">${invoice.history.slice().reverse().map(entry => `
          <li><span class="event">${esc(entry.event)}${entry.source ? ` <a href="/api/source/${entry.source}" target="_blank" rel="noopener">View copy</a>` : ""}</span>
          <time datetime="${esc(entry.at)}">${esc(new Date(entry.at).toLocaleString(navigator.language, {dateStyle: "medium", timeStyle: "short"}))}</time></li>`).join("")}</ol>
      </section>
    </div>`;
  main.setAttribute("aria-busy", "false");
}

function statusNotice(hasIssues, locked, onHold) {
  if (locked) return '<div class="notice good"><strong>Approved for accounting.</strong> The posting is recorded and every CSV export returns this snapshot.</div>';
  const held = onHold ? invoice.history.slice().reverse().find(entry => entry.event.startsWith("Held: ")) : null;
  const holdLine = onHold ? `<p><strong>On hold.</strong> ${held ? esc(held.event.slice(6)) : ""} Resume review, or upload the supplier's corrected copy under the same invoice number.</p>` : "";
  if (!hasIssues) {
    return `<div class="notice ${onHold ? "hold" : "good"}">${holdLine}<p><strong>Invoice and purchase order reconcile.</strong>${onHold ? "" : " Approve to record the posting."}</p></div>`;
  }
  const items = [
    ...invoice.lines.flatMap((line, index) => line.issues.map(issue =>
      `<li><button class="link-button" type="button" data-line="${index}">Line ${index + 1}: ${esc(issue)}</button></li>`)),
    ...invoice.header_issues.map(issue => `<li>${esc(issue)}</li>`),
  ];
  return `<div class="notice ${onHold ? "hold" : "warning"}">${holdLine}
    <div class="issue-summary"><strong>To resolve before approval</strong><ul>${items.join("")}</ul></div></div>`;
}

function lineRow(line, index, locked) {
  const has = issue => line.issues.includes(issue);
  const flag = (...issues) => {
    const found = issues.find(has);
    return found ? `flag-${severity(found)}` : "";
  };
  const modelButton = desk.model && !line.part && !locked
    ? `<button class="link-button" type="button" data-model="${index}">Ask local model</button>` : "";
  let part;
  if (line.part) {
    part = esc(line.part);
  } else if (line.suggestion) {
    part = `<span class="part-value">${esc(line.suggestion)} <span class="hint">suggested</span></span>
      ${locked ? "" : `<span class="cell-actions"><button class="button small confirm" type="button" data-map="${index}" aria-label="Confirm ${esc(line.suggestion)} for line ${index + 1}">Confirm match</button>${modelButton}</span>`}`;
  } else {
    part = `<span class="part-value">Not matched</span>${modelButton ? `<span class="cell-actions">${modelButton}</span>` : ""}`;
  }
  const status = line.issues.length
    ? line.issues.map(issue => `<span class="flag ${severity(issue)}">${esc(issue)}</span>`).join("")
    : '<span class="flag ok">Reconciled</span>';
  const varianceValue = Number(line.variance);
  return `
    <tr id="line-${index}" data-index="${index}" class="${index === activeLine ? "selected" : ""}" tabindex="-1">
      <td class="n line-no" data-label="Line">${index + 1}</td>
      <td class="code ${flag("Supplier code missing")}" data-label="Supplier code">${line.code ? esc(line.code) : "Missing"}</td>
      <td class="${flag("Description missing")}" data-label="Description">${line.description ? esc(line.description) : "Missing"}</td>
      <td class="part ${flag("Confirm catalogue match", "Part absent from PO", "Part mapped more than once")}" data-label="Catalogue part">${part}</td>
      <td class="n ${flag("Quantity variance", "Quantity unreadable")}" data-label="Qty billed">${line.qty ?? "Unreadable"}</td>
      <td class="n ${flag("Unit price variance", "Unit price unreadable")}" data-label="Unit price billed">${line.unit == null ? "Unreadable" : amount(line.unit)}</td>
      <td class="n" data-label="PO qty">${line.expected ? line.expected[0] : "—"}</td>
      <td class="n" data-label="PO price">${line.expected ? amount(line.expected[1]) : "—"}</td>
      <td class="n" data-label="Line total">${amount(line.billed)}</td>
      <td class="n ${varianceValue > 0 ? "over" : varianceValue < 0 ? "under" : "zero"}" data-label="Variance">${signedAmount(line.variance)}</td>
      <td class="status" data-label="Status">${status}</td>
      <td class="row-actions">${locked ? "" : `<button class="link-button" type="button" data-edit="${index}" aria-label="Edit line ${index + 1}">Edit</button>`}</td>
    </tr>`;
}

function promptEdit(action, index, modelPart) {
  form.dataset.action = action;
  form.dataset.index = index ?? "";
  const close = '<button class="button secondary" type="button" data-close>Cancel</button>';
  if (action === "edit") {
    const line = invoice.lines[index];
    form.innerHTML = `<h2>Edit line ${index + 1}</h2><p class="dialog-note">Extracted from page ${line.page} of the supplier PDF.</p>
      ${modelPart ? `<p class="dialog-note">The local model suggests <strong>${esc(modelPart)}</strong>. Check it before saving.</p>` : ""}
      <code class="modal-source">${esc(line.source)}</code>
      <label>Supplier code<input name="code" value="${esc(line.code)}" maxlength="100"></label>
      <label>Description<input name="description" value="${esc(line.description)}" maxlength="200"></label>
      <label>Catalogue part<select name="part"><option value="">Unassigned</option>
      ${Object.values(desk.catalogue).map(row => `<option ${(modelPart || line.part) === row.part ? "selected" : ""} value="${esc(row.part)}">${esc(row.part)} (${esc(row.description)})</option>`).join("")}</select></label>
      <div class="input-row"><label>Quantity<input inputmode="numeric" name="qty" value="${esc(line.qty)}"></label>
      <label>Unit price${invoice.currency ? " (" + esc(invoice.currency) + ")" : ""}<input inputmode="decimal" name="unit" value="${esc(line.unit)}"></label></div>
      <footer>${close}<button class="button primary">Save line</button></footer>`;
  } else if (action === "header") {
    form.innerHTML = `<h2>Edit invoice details</h2><label>Purchase order<select name="po"><option value="">Select a PO</option>
      ${desk.orders.map(po => `<option ${invoice.po === po ? "selected" : ""}>${esc(po)}</option>`).join("")}</select></label>
      <label>Currency<input name="currency" maxlength="3" value="${esc(invoice.currency)}"></label>
      <footer>${close}<button class="button primary">Save details</button></footer>`;
  } else if (action === "approve") {
    form.innerHTML = `<h2>Approve ${esc(invoice.number)}</h2><p class="dialog-note">Count the item rows on the
      <a href="/api/source/${invoice.digest}" target="_blank" rel="noopener">original PDF</a>
      across every page.</p>
      <label>Number of item rows on the PDF<input name="verified_count" inputmode="numeric" pattern="[0-9]+" required></label>
      <footer>${close}<button class="button primary">Approve and record posting</button></footer>`;
  } else {
    form.innerHTML = `<h2>Hold ${esc(invoice.number)}</h2><label>Hold reason<textarea name="note" required maxlength="500" placeholder="Requested supplier credit for price variance"></textarea></label>
      <footer>${close}<button class="button primary">Place on hold</button></footer>`;
  }
  dialog.showModal();
}

async function change(payload, message) {
  await request("/api/invoices/" + activeId, {...payload, digest: invoice.digest});
  await refresh(activeId);
  if (dialog.open) dialog.close();
  notify(message);
}

function selectLine(index, button) {
  activeLine = index;
  render();
  if (button.classList.contains("evidence-row")) {
    document.querySelector(`.evidence-row[data-line="${index}"]`).focus({preventScroll: true});
  } else {
    const row = document.querySelector(`#line-${index}`);
    row.scrollIntoView({block: "nearest"});
    row.focus({preventScroll: true});
  }
}

document.addEventListener("click", async event => {
  if (!sampleList.hidden && !event.target.closest("#samples-menu")) setMenu(false);
  const button = event.target.closest("button");
  const row = event.target.closest(".line-table tbody tr");
  if (!button && !event.target.closest("a") && row && Number(row.dataset.index) !== activeLine) {
    // Selecting a line highlights its extracted row in the source panel.
    activeLine = Number(row.dataset.index);
    render();
  }
  if (!button) return;
  const {dataset, id} = button;
  try {
    if (id === "upload" || "upload" in dataset) document.querySelector("#file").click();
    if (id === "samples-toggle") setMenu(sampleList.hidden, event.detail === 0);
    if (id === "queue-toggle") {
      setQueue(!sidebar.classList.contains("reveal"));
      if (sidebar.classList.contains("reveal")) document.querySelector("#queue button")?.focus();
    }
    if (dataset.invoice) {
      activeLine = 0;
      setQueue(false);
      await refresh(Number(dataset.invoice));
    }
    if (dataset.sample) {
      setMenu(false);
      const result = await request("/api/samples", {name: dataset.sample});
      activeLine = 0;
      await refresh(result.id);
      notify(result.duplicate ? "Opened the existing invoice." : "Sample loaded for review.");
    }
    if (dataset.line !== undefined) selectLine(Number(dataset.line), button);
    if (dataset.edit !== undefined) promptEdit("edit", Number(dataset.edit));
    if (dataset.model !== undefined) {
      const id = activeId, digest = invoice.digest, index = Number(dataset.model);
      button.disabled = true;
      button.textContent = "Checking catalogue…";
      try {
        const result = await request(`/api/invoices/${id}/suggest`, {index, digest});
        if (id === activeId && digest === invoice.digest) {
          if (result.part) promptEdit("edit", index, result.part);
          else notify("The model found no catalogue match.");
        }
      } finally {
        button.disabled = false;
        button.textContent = "Ask local model";
      }
    }
    if (dataset.map !== undefined) {
      const index = Number(dataset.map), line = invoice.lines[index];
      await change({action: "edit", index, code: line.code, part: line.suggestion, qty: line.qty, unit: line.unit}, "Catalogue match confirmed.");
    }
    if (["header", "hold"].includes(dataset.action)) promptEdit(dataset.action);
    if (dataset.action === "resume") await change({action: "resume"}, "Review resumed.");
    if (dataset.action === "approve") {
      if (desk.demo) await change({action: "approve"}, "Approved. Accounting CSV is ready.");
      else promptEdit("approve");
    }
    if ("close" in dataset) dialog.close();
  } catch (error) { notify(error.message, true); }
});

document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || sampleList.hidden) return;
  setMenu(false);
  samplesToggle.focus();
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  try {
    await change({...data, action: form.dataset.action, index: Number(form.dataset.index)},
      {hold: "Invoice placed on hold.", approve: "Approved. Accounting CSV is ready."}[form.dataset.action]
      || "Review changes saved.");
  } catch (error) { notify(error.message, true); }
});

document.querySelector("#file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 5 * 1024 * 1024) throw new Error("Choose a PDF file up to 5 MB.");
    const reader = new FileReader();
    const content = await new Promise((resolve, reject) => {
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(new Error("File could not be opened."));
      reader.readAsDataURL(file);
    });
    const result = await request("/api/upload", {filename: file.name, content});
    activeLine = 0;
    await refresh(result.id);
    notify(result.duplicate ? "Opened the existing invoice." : "Invoice loaded for review.");
  } catch (error) { notify(error.message, true); }
  finally { event.target.value = ""; }
});

refresh().catch(error => {
  main.textContent = error.message;
  main.setAttribute("aria-busy", "false");
});
