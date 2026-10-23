"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("tenant-dialog");
  const form = document.getElementById("tenant-form");

  document.querySelector("[data-new-tenant]").addEventListener("click", () => {
    NG.showFormError(form, "");
    dialog.showModal();
    form.name.focus();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = {
      name: form.name.value.trim(),
      subdomain: form.subdomain.value.trim().toLowerCase(),
      pbx_host: form.pbx_host.value.trim(),
      pbx_port: Number(form.pbx_port.value),
      ami_username: form.ami_username.value.trim(),
      ami_password: form.ami_password.value,
      ai_persona_prompt: form.ai_persona_prompt.value,
      ai_fallback_extension: form.ai_fallback_extension.value.trim(),
      department_extensions: {},
    };
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      const resp = await NG.api("/api/tenants", { method: "POST", body: payload });
      if (resp.ok) {
        const tenant = await resp.json();
        window.location.assign(`/settings?tenant_id=${tenant.id}`);
      } else {
        NG.showFormError(form, await NG.errorMessage(resp));
      }
    } finally {
      submit.disabled = false;
    }
  });
});
