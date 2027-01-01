// InventoryPro ERP — Phase 1 progressive UI helpers
document.addEventListener("DOMContentLoaded", () => {
  // Prevent double form submission during tenant DB provisioning
  document.querySelectorAll("form[data-disable-on-submit]").forEach((form) => {
    form.addEventListener("submit", () => {
      const btn = form.querySelector("button[type='submit']");
      if (btn) {
        btn.disabled = true;
        btn.dataset.originalText = btn.textContent;
        btn.textContent = btn.dataset.loadingText || "Processing...";
      }
    });
  });
});
