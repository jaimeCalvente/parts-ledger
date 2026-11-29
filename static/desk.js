const main = document.querySelector("#main");
const dialog = document.querySelector("#dialog");
const form = document.querySelector("#edit-form");
const announce = document.querySelector("#announce");
let desk, invoice, activeId, activeLine = 0, toastTimer;

const esc = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[character]));
function money(value, currency = desk.currency) {
  if (value == null) return "—";
  if (!currency || !/^[A-Z]{3}$/.test(currency)) return Number(value).toFixed(2);
  return new Intl.NumberFormat(navigator.language, {style: "currency", currency,
    minimumFractionDigits: 2, maximumFractionDigits: 2}).format(Number(value));
}
const signed = (value, currency) => value == null ? "—" : Number(value) > 0 ? "+" + money(value, currency) : money(value, currency);
const statusClass = status => status.toLowerCase().replaceAll(" ", "-");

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

function render() {
  document.querySelector("#queue-count").textContent = desk.invoices.length;
  document.querySelector("#queue").innerHTML = desk.invoices.map(entry => `
    <button class="queue-row ${entry.id === activeId ? "selected" : ""}" data-invoice="${entry.id}" ${entry.id === activeId ? 'aria-current="true"' : ''}>
      <span class="doc-mark" aria-hidden="true">▤</span>
      <span><strong>${esc(entry.number)}</strong><small>${esc(entry.po || "PO required")} · ${esc(entry.supplier || "Supplier invoice")}</small>
      <span class="queue-status ${statusClass(entry.status)}"><i></i>${esc(entry.status)}</span></span>
    </button>`).join("");
  document.querySelector("#sample-list").innerHTML = Object.entries(desk.samples).map(([key, name]) => `
    <div class="sample-row"><button data-sample="${key}"><span>${key.slice(0, 2)}</span>${esc(name)}</button>
    <a href="/samples/${key}.pdf" title="Download ${esc(name)}" aria-label="Download ${esc(name)}">↓</a></div>`).join("");
  document.querySelector(".sidebar-samples").hidden = !desk.demo;
  const toggle = document.querySelector("#samples-toggle");
  toggle.innerHTML = desk.demo ? "Sample invoices <span aria-hidden='true'>⌄</span>" : "Invoice queue";
  document.querySelector("#upload").disabled = Boolean(desk.setup_error);
  if (!invoice) {
    main.innerHTML = `<div class="breadcrumb">Accounts payable <span>/</span> Invoice review</div>
      <section class="heading empty-heading"><div><div class="eyebrow"><span class="rule"></span> INVOICE REVIEW</div>
        <h1>${desk.setup_error ? "Set up your workspace" : "Invoice queue"}</h1></div></section>
      <section class="panel empty-panel">${desk.setup_error ?
        `<h2>Connect your supplier data</h2><p>Create a workspace JSON file and provide a parts catalogue, purchase orders and a PDF layout. See the Parts Ledger README for the file formats, then restart the app.</p><pre>${esc(desk.setup_error)}</pre>` :
        `<h2>No invoices yet</h2><p>Upload a text PDF from ${esc(desk.supplier)} to compare it with the configured purchase orders.</p>
           <button class="button primary" data-upload>＋ Upload first PDF</button>`}</section>`;
    main.setAttribute("aria-busy", "false");
    return;
  }
  const hasIssues = !invoice.ready;
  const supplier = invoice.supplier || desk.supplier || "Supplier invoice";
  const locked = invoice.status === "Approved";
  const onHold = invoice.status === "On hold";
  const action = locked ? `<a class="button primary" href="/api/invoices/${activeId}/export">↓ Export CSV</a>` : `
    <button class="button secondary" data-action="${onHold ? "resume" : "hold"}">${onHold ? "Resume review" : "Hold invoice"}</button>
    <button class="button primary" data-action="approve" ${hasIssues || onHold || desk.setup_error ? 'disabled title="Reconcile every line and resume review before approval"' : ""}>Approve invoice</button>`;
  const issues = invoice.lines.flatMap((line, index) => line.issues.map(issue => `<button class="issue-link" data-line="${index}">${esc(issue)} · line ${index + 1}</button>`));
  const headerIssues = invoice.header_issues.map(issue => `<span>${esc(issue)}</span>`);
  const history = invoice.history.slice().reverse().map(entry => `
    <li><span>${esc(entry.event)} ${entry.source ? `<a href="/api/source/${entry.source}" target="_blank" rel="noopener">View copy ↗</a>` : ""}</span>
    <time datetime="${esc(entry.at)}">${esc(new Date(entry.at).toLocaleString())}</time></li>`).join("");
  main.innerHTML = `
    ${desk.setup_error ? `<div class="notice warning"><span class="notice-icon" aria-hidden="true">!</span><div><strong>Workspace configuration needs attention</strong><div class="notice-detail">${esc(desk.setup_error)}</div></div></div>` : ""}
    <div class="breadcrumb">Accounts payable <span>/</span> Invoice review</div>
    <section class="heading"><div><div class="eyebrow"><span class="rule"></span> SUPPLIER INVOICE</div>
    <div class="title-row"><h1>${esc(invoice.number)}</h1><span class="badge ${statusClass(invoice.status)}"><i></i>${esc(invoice.status)}</span></div>
    <p>${esc(supplier)} <span>·</span> ${esc(invoice.po || "Purchase order required")} <span>·</span> ${esc(invoice.currency || "Currency required")}
    ${locked ? "" : '<button class="text-button" data-action="header">Edit details</button>'}</p></div>
    <div class="heading-actions">${action}</div></section>
    <section class="metrics" aria-label="Invoice summary">
      <div><small>INVOICE TOTAL</small><strong>${money(invoice.total, invoice.currency)}</strong><span>${invoice.incomplete ? "Known lines only" : invoice.lines.length + " billed lines"}</span></div>
      <div><small>PURCHASE ORDER</small><strong>${money(invoice.po_total)}</strong><span>${esc(invoice.po || "PO required")}</span></div>
      <div><small>NET VARIANCE</small><strong class="${Number(invoice.net) ? "attention" : ""}">${signed(invoice.net)}</strong><span>Mapped, readable lines</span></div>
      <div><small>LINES RECONCILED</small><strong>${invoice.reconciled}<em> / ${invoice.lines.length}</em></strong><span class="progress"><i style="width:${invoice.reconciled / invoice.lines.length * 100}%"></i></span></div>
    </section>
    <div class="notice ${hasIssues ? "warning" : "good"}"><span class="notice-icon" aria-hidden="true">${hasIssues ? "!" : "✓"}</span><div>
      <strong>${locked ? "Approved for accounting" : hasIssues ? "Exceptions require review" : "Invoice and purchase order reconcile"}</strong>
      <div class="notice-detail">${hasIssues ? [...issues, ...headerIssues].join('<b> · </b>') : locked ? "The posting is recorded. The approved CSV is ready to export." : "Approve the invoice to create the accounting export."}</div></div>
    </div>
    <div class="workbench">
      <section class="panel reconcile-panel"><header class="panel-header"><div><div class="eyebrow">PURCHASE ORDER CHECK</div><h2>Line reconciliation</h2></div><span class="po-tag">${esc(invoice.po || "PO required")}</span></header>
       <div class="line-list">${invoice.lines.map((line, index) => lineCard(line, index, locked)).join("")}</div>
      </section>
      <section class="panel source-panel"><header class="panel-header"><div><div class="eyebrow">SOURCE DOCUMENT</div><h2>Invoice evidence</h2></div><a class="button secondary small" href="/api/source/${invoice.digest}#page=${invoice.lines[activeLine].page}" target="_blank" rel="noopener">View PDF ↗</a></header>
       <div class="paper"><div class="paper-title"><div><span class="paper-brand">${esc(supplier)}</span><span class="paper-subtitle">SUPPLIER INVOICE</span></div><span class="paper-number">${esc(invoice.number)}</span></div>
        <div class="paper-legend"><span>EXTRACTED LINE</span><span>PAGE</span></div>
        ${invoice.lines.map((line, index) => `
          <button class="evidence-row ${activeLine === index ? "active" : ""}" data-line="${index}" aria-pressed="${activeLine === index}">
            <span class="line-no">${String(index + 1).padStart(2, "0")}</span>
            <span><strong>${esc(invoice.extracted[index].code)}</strong><code>${esc(line.source)}</code></span>
            <span class="page-no">${line.page}</span>
          </button>`).join("")}
       </div><p class="source-footer"><span class="doc-mark">▤</span> ${esc(invoice.filename)} <span>Extracted text</span></p>
      </section>
    </div>
    <details class="activity"><summary>Activity <span>${invoice.history.length} events</span></summary><ol>${history}</ol></details>`;
  main.setAttribute("aria-busy", "false");
}

function lineCard(line, index, locked) {
  const proposed = line.part || line.suggestion;
  const label = line.issues[0] || "Reconciled";
  return `
    <article class="reconcile-line ${index === activeLine ? "current" : ""}" id="line-${index}" tabindex="-1" aria-label="Invoice line ${index + 1}">
      <div class="reconcile-heading"><span class="line-no">${String(index + 1).padStart(2, "0")}</span><div class="part-label"><strong>${esc(line.description || "Description missing")}</strong><span>${proposed ? esc(proposed) : "No catalogue match"}${line.suggestion ? " · suggested" : ""}</span></div>
      <span class="line-status ${line.issues.length ? "attention" : "matched"}">${line.issues.length ? "●" : "✓"} ${esc(label)}${index !== activeLine && Number(line.variance) ? ` <b>${signed(line.variance)}</b>` : ""}</span></div>
      ${index === activeLine ? `
        <div class="comparison">
         <div><small>BILLED</small><strong>${line.qty ?? "—"} × ${money(line.unit, invoice.currency)}</strong></div>
         <div><small>ON PO</small><strong>${line.expected ? line.expected[0] + " × " + money(line.expected[1]) : "—"}</strong></div>
         <div><small>VARIANCE</small><strong class="${Number(line.variance) ? "attention" : ""}">${signed(line.variance)}</strong></div>
        </div>
        ${!locked ? `<div class="line-actions"><button class="button secondary small" data-edit="${index}">Edit line</button>${desk.model && !line.part ? `<button class="button secondary small" data-model="${index}">Ask local model</button>` : ""}${line.suggestion ? `<button class="button match small" data-map="${index}">Confirm ${esc(line.suggestion)}</button>` : ""}</div>` : ""}
      ` : `<button class="expand-line" aria-label="Review line ${index + 1}" data-line="${index}">›</button>`}
    </article>`;
}

function promptEdit(action, index, modelPart) {
  form.dataset.action = action;
  form.dataset.index = index ?? "";
  const close = '<button class="button secondary" type="button" data-close>Cancel</button>';
  if (action === "edit") {
    const line = invoice.lines[index];
    form.innerHTML = `<div class="eyebrow">LINE ${index + 1} · PAGE ${line.page}</div><h2>Review invoice line</h2>${modelPart ? `<p>Local model suggestion · ${esc(modelPart)}</p>` : ""}
      <code class="modal-source">${esc(line.source)}</code>
      <label>Supplier code<input name="code" value="${esc(line.code)}" maxlength="100"></label>
      <label>Description<input name="description" value="${esc(line.description)}" maxlength="200"></label>
      <label>Catalogue part<select name="part"><option value="">Unassigned</option>
      ${Object.values(desk.catalogue).map(row => `<option ${(modelPart || line.part) === row.part ? "selected" : ""} value="${esc(row.part)}">${esc(row.part)} · ${esc(row.description)}</option>`).join("")}</select></label>
      <div class="input-row"><label>Quantity<input inputmode="numeric" name="qty" value="${esc(line.qty)}"></label>
      <label>Unit price${invoice.currency ? " (" + esc(invoice.currency) + ")" : ""}<input inputmode="decimal" name="unit" value="${esc(line.unit)}"></label></div>
      <footer>${close}<button class="button primary">Save line</button></footer>`;
  } else if (action === "header") {
    form.innerHTML = `<h2>Edit invoice details</h2><label>Purchase order<select name="po"><option value="">Select a PO</option>
      ${desk.orders.map(po => `<option ${invoice.po === po ? "selected" : ""}>${esc(po)}</option>`).join("")}</select></label>
      <label>Currency<input name="currency" maxlength="3" value="${esc(invoice.currency)}"></label>
      <footer>${close}<button class="button primary">Save details</button></footer>`;
  } else if (action === "approve") {
    form.innerHTML = `<h2>Approve ${esc(invoice.number)}</h2><p>Count the item rows on the
      <a class="text-button" href="/api/source/${invoice.digest}" target="_blank" rel="noopener">original PDF ↗</a>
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

document.addEventListener("click", async event => {
  const button = event.target.closest("button");
  if (!button) return;
  const {dataset, id} = button;
  try {
    if (id === "upload" || "upload" in dataset) document.querySelector("#file").click();
    if (id === "samples-toggle") {
      document.querySelector(".sidebar").classList.toggle("reveal");
      if (desk?.demo) document.querySelector("#sample-list button")?.focus();
      else document.querySelector("#queue button")?.focus();
    }
    if (dataset.invoice) {
      activeLine = 0;
      await refresh(Number(dataset.invoice));
    }
    if (dataset.sample) {
      const result = await request("/api/samples", {name: dataset.sample});
      activeLine = 0;
      await refresh(result.id);
      notify(result.duplicate ? "Opened the existing invoice." : "Sample loaded for review.");
    }
    if (dataset.line !== undefined) {
      activeLine = Number(dataset.line);
      render();
      if (button.classList.contains("evidence-row")) {
        document.querySelector(`.evidence-row[data-line="${activeLine}"]`).focus({preventScroll: true});
      } else {
        document.querySelector(`#line-${activeLine}`).focus();
      }
    }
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
