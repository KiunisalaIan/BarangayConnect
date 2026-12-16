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

// ------------------------------------------------------------------ resident mobile app (PWA)
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}

const csrfToken = () => (document.querySelector("input[name=csrf_token]") || {}).value || "";
const isStandalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

// Install banner on resident pages: Android/desktop use the browser's install prompt; iPhone gets instructions.
(() => {
  const banner = document.querySelector("[data-install-banner]");
  if (!banner || isStandalone() || localStorage.getItem("bc-install-dismissed")) return;
  const button = banner.querySelector("[data-install-button]");
  let deferred = null;
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferred = e;
    button.hidden = false;
    banner.hidden = false;
  });
  button.addEventListener("click", async () => {
    if (!deferred) return;
    deferred.prompt();
    await deferred.userChoice;
    deferred = null;
    banner.hidden = true;
  });
  window.addEventListener("appinstalled", () => (banner.hidden = true));
  if (isIOS() && /Safari/.test(navigator.userAgent) && !/CriOS|FxiOS|EdgiOS/.test(navigator.userAgent)) {
    banner.querySelector("[data-install-text]").hidden = true;
    banner.querySelector("[data-install-ios]").hidden = false;
    banner.hidden = false;
  }
  banner.querySelector("[data-install-dismiss]").addEventListener("click", () => {
    localStorage.setItem("bc-install-dismissed", "1");
    banner.hidden = true;
  });
})();

// Notification settings: turn web push on/off for this device.
(() => {
  const panel = document.querySelector("[data-push-panel]");
  if (!panel) return;
  const onBtn = panel.querySelector("[data-push-on]");
  const offBtn = panel.querySelector("[data-push-off]");
  const badge = panel.querySelector("[data-push-badge]");
  const BADGES = { on: ["On", "green"], off: ["Off", "neutral"], denied: ["Blocked", "red"], ios: ["Install first", "amber"],
                   unsupported: ["Not available", "neutral"], error: ["Error", "red"], checking: ["Checking…", "neutral"] };
  const show = (state) => {
    panel.querySelectorAll("[data-push-msg]").forEach((p) => (p.hidden = p.dataset.pushMsg !== state));
    onBtn.hidden = !(state === "off" || state === "error");
    offBtn.hidden = state !== "on";
    const [text, tone] = BADGES[state];
    badge.innerHTML = `<span class="bc-badge ${tone}"><i></i>${text}</span>`;
  };
  const keyBytes = (b64) => {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  };
  const post = (url, body) => fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
    body: JSON.stringify(body),
  }).then((r) => { if (!r.ok) throw new Error(r.status); return r; });

  const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!supported) { show(isIOS() && !isStandalone() ? "ios" : "unsupported"); return; }
  if (Notification.permission === "denied") { show("denied"); return; }

  const refresh = async () => {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub && Notification.permission === "granted") {
      await post(panel.dataset.subscribeUrl, sub.toJSON()).catch(() => {});  // keep the server copy current
      show("on");
    } else {
      show("off");
    }
  };

  onBtn.addEventListener("click", async () => {
    onBtn.disabled = true;
    try {
      const perm = await Notification.requestPermission();
      if (perm !== "granted") { show(perm === "denied" ? "denied" : "off"); return; }
      const reg = await navigator.serviceWorker.ready;
      const sub = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: keyBytes(panel.dataset.vapidKey),
      });
      await post(panel.dataset.subscribeUrl, sub.toJSON());
      location.reload();  // shows the device in the list and the test button
    } catch (e) {
      show("error");
    } finally {
      onBtn.disabled = false;
    }
  });

  offBtn.addEventListener("click", async () => {
    offBtn.disabled = true;
    try {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        await post(panel.dataset.unsubscribeUrl, { endpoint: sub.endpoint }).catch(() => {});
        await sub.unsubscribe();
      }
      location.reload();
    } finally {
      offBtn.disabled = false;
    }
  });

  // Category switches mean nothing while the master switch is off.
  const master = document.querySelector("[data-master-switch]");
  const list = document.querySelector("[data-category-list]");
  if (master && list) {
    const sync = () => list.classList.toggle("is-off", !master.checked);
    master.addEventListener("change", sync);
    sync();
  }

  if (Notification.permission === "default" && !isStandalone() && isIOS()) { show("ios"); return; }
  refresh().catch(() => show("error"));
})();
