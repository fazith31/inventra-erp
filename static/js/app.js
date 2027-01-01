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

  // Mobile / tablet navigation drawer toggle
  const menuBtn = document.getElementById("mobileMenuBtn");
  const sidebar = document.querySelector(".sidebar");
  if (menuBtn && sidebar) {
    const backdrop = document.createElement("div");
    backdrop.className = "sidebar-backdrop";
    document.body.appendChild(backdrop);
    const closeMenu = () => document.body.classList.remove("sidebar-open");
    menuBtn.addEventListener("click", () => {
      document.body.classList.toggle("sidebar-open");
    });
    backdrop.addEventListener("click", closeMenu);
    sidebar.querySelectorAll("a.nav-link").forEach((link) => {
      link.addEventListener("click", closeMenu);
    });
  }
});
