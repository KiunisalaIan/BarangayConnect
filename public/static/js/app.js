// Small progressive enhancements; every form works without JavaScript.
document.addEventListener("DOMContentLoaded", () => {
  // Show/hide fields that depend on a radio choice: <div data-show-when="name=value">
  const sync = () => {
    document.querySelectorAll("[data-show-when]").forEach((el) => {
      const [name, value] = el.dataset.showWhen.split("=");
      const checked = document.querySelector(`input[name="${name}"]:checked, select[name="${name}"]`);
      const on = checked && checked.value === value;
      el.hidden = !on;
      el.querySelectorAll("input, select, textarea").forEach((i) => (i.disabled = !on));
    });
  };
  document.addEventListener("change", sync);
  sync();
  // Purok picker: "All puroks" clears the single puroks, and picking a purok clears "All puroks".
  document.querySelectorAll("[data-purok-picker]").forEach((picker) => {
    const all = picker.querySelector("[data-purok-all]");
    const boxes = picker.querySelectorAll(".purok-grid input");
    all.addEventListener("change", () => { if (all.checked) boxes.forEach((b) => (b.checked = false)); });
    boxes.forEach((b) => b.addEventListener("change", () => {
      all.checked = ![...boxes].some((x) => x.checked);
    }));
  });
  // Password show/hide
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.togglePassword);
      input.type = input.type === "password" ? "text" : "password";
      btn.textContent = input.type === "password" ? "Show" : "Hide";
    });
  });
  // Fill sign-in ID from demo chips
  document.querySelectorAll("[data-fill-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("account").value = btn.dataset.fillAccount;
      document.getElementById("password").focus();
    });
  });
});

// Notification settings: category switches mean nothing while the master switch is off.
document.addEventListener("DOMContentLoaded", () => {
  const master = document.querySelector("[data-master-switch]");
  const list = document.querySelector("[data-category-list]");
  if (!master || !list) return;
  const sync = () => list.classList.toggle("is-off", !master.checked);
  master.addEventListener("change", sync);
  sync();
});
