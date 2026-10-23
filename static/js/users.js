"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("user-dialog");
  const form = document.getElementById("user-form");
  const title = document.getElementById("user-dialog-title");
  const tenantField = form.querySelector("[data-tenant-field]");
  let editingId = null;

  function syncTenantField() {
    if (tenantField) tenantField.classList.toggle("hidden", form.role.value === "super_admin" || editingId !== null);
  }

  function openDialog(row) {
    form.reset();
    NG.showFormError(form, "");
    editingId = row ? row.dataset.userId : null;
    title.textContent = row ? "Edit user" : "Add user";
    form.email.readOnly = Boolean(row);
    if (row) {
      form.full_name.value = row.dataset.fullName;
      form.email.value = row.dataset.email;
      form.role.value = row.dataset.role;
    }
    syncTenantField();
    dialog.showModal();
    form.full_name.focus();
  }

  form.role.addEventListener("change", syncTenantField);
  document.querySelector("[data-new-user]").addEventListener("click", () => openDialog(null));
  document.querySelectorAll("[data-edit-user]").forEach((b) => b.addEventListener("click", () => openDialog(b.closest("tr"))));

  document.querySelectorAll("[data-deactivate-user]").forEach((button) => {
    button.addEventListener("click", async () => {
      const row = button.closest("tr");
      if (!window.confirm(`Deactivate ${row.dataset.email}? They will be signed out immediately.`)) return;
      const resp = await NG.api(`/api/users/${row.dataset.userId}`, { method: "DELETE" });
      if (resp.ok) window.location.reload();
      else NG.toast(await NG.errorMessage(resp), "error");
    });
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = form.querySelector('button[type="submit"]');
    const payload = { full_name: form.full_name.value.trim(), role: form.role.value };
    if (form.password.value) payload.password = form.password.value;

    let url = "/api/users", method = "POST";
    if (editingId) {
      url = `/api/users/${editingId}`;
      method = "PUT";
    } else {
      payload.email = form.email.value.trim();
      if (!payload.password) return NG.showFormError(form, "Set an initial password for the new user.");
      if (tenantField && payload.role !== "super_admin") payload.tenant_id = Number(form.tenant_id.value);
    }

    submit.disabled = true;
    try {
      const resp = await NG.api(url, { method, body: payload });
      if (resp.ok) window.location.reload();
      else NG.showFormError(form, await NG.errorMessage(resp));
    } finally {
      submit.disabled = false;
    }
  });
});
