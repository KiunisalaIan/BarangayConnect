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
