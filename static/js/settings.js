"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("settings-form");
  const tenantId = form.dataset.tenantId;
  const isSuper = document.body.dataset.role === "super_admin";
  const departments = document.getElementById("departments");
  const pbxResult = form.querySelector("[data-pbx-result]");
  const { el } = NG;

  function departmentRow(name = "", ext = "") {
    const input = (attrs) => el("input", { class: "rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm", ...attrs });
    return el("li", { class: "flex gap-2", "data-department-row": "" },
      input({ "aria-label": "Department name", value: name, "data-dept-name": "", maxlength: "50", class: "w-1/2 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm", placeholder: "e.g. billing" }),
      input({ "aria-label": "Extension", value: ext, "data-dept-ext": "", inputmode: "numeric", maxlength: "15", class: "w-1/3 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums", placeholder: "1001" }),
      el("button", { type: "button", "data-remove-department": "", class: "rounded-md px-2 text-xs text-slate-400 hover:bg-slate-800 hover:text-rose-300", "aria-label": "Remove department", text: "Remove" }));
  }

  form.querySelector("[data-add-department]").addEventListener("click", () => {
    const row = departmentRow();
    departments.append(row);
    row.querySelector("input").focus();
  });
  departments.addEventListener("click", (e) => {
    if (e.target.closest("[data-remove-department]")) e.target.closest("[data-department-row]").remove();
  });

  function collectDepartments() {
    const result = {};
    for (const row of departments.querySelectorAll("[data-department-row]")) {
      const name = row.querySelector("[data-dept-name]").value.trim().toLowerCase().replace(/\s+/g, "_");
      const ext = row.querySelector("[data-dept-ext]").value.trim();
      if (!name && !ext) continue;
      if (!/^[a-z][a-z0-9_]{0,49}$/.test(name)) throw new Error(`Department "${name || "(blank)"}" must start with a letter and use only a–z, 0–9 and _.`);
      if (!/^[0-9]{1,15}$/.test(ext)) throw new Error(`Extension for "${name}" must be digits only.`);
      result[name] = ext;
    }
    return result;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    NG.showFormError(form, "");
    let payload;
    try {
      payload = {
        pbx_host: form.pbx_host.value.trim(),
        pbx_port: Number(form.pbx_port.value),
        ami_username: form.ami_username.value.trim(),
        ai_persona_prompt: form.ai_persona_prompt.value,
        ai_fallback_extension: form.ai_fallback_extension.value.trim(),
        department_extensions: collectDepartments(),
      };
    } catch (err) {
      return NG.showFormError(form, err.message);
    }
    if (form.ami_password.value) payload.ami_password = form.ami_password.value;
    if (isSuper) {
      payload.name = form.name.value.trim();
      payload.subdomain = form.subdomain.value.trim();
      payload.is_active = form.is_active.checked;
    }

    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      const resp = await NG.api(`/api/tenants/${tenantId}`, { method: "PUT", body: payload });
      if (resp.ok) {
        form.ami_password.value = "";
        NG.toast("Settings saved. New calls use them immediately.");
      } else {
        NG.showFormError(form, await NG.errorMessage(resp));
      }
    } finally {
      submit.disabled = false;
    }
  });

  form.querySelector("[data-test-pbx]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    pbxResult.className = "mt-3 rounded-md px-3 py-2 text-sm ring-1 bg-slate-800/60 text-slate-300 ring-slate-700";
    pbxResult.textContent = "Connecting to the PBX…";
    try {
      const resp = await NG.api(`/api/tenants/${tenantId}/test-pbx`, { method: "POST" });
      const body = resp.ok ? await resp.json() : { ok: false, detail: await NG.errorMessage(resp) };
      pbxResult.className = `mt-3 rounded-md px-3 py-2 text-sm ring-1 ${body.ok ? "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30" : "bg-rose-500/10 text-rose-300 ring-rose-500/30"}`;
      pbxResult.textContent = body.ok ? "Connected: AMI login and ping succeeded." : `Connection failed: ${body.detail}`;
    } finally {
      button.disabled = false;
    }
  });
});
