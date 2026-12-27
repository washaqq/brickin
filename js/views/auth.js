import { api, applyAuthState, clearApiCache, loadAll } from "../api.js";
import { state, t } from "../state.js";
import { esc, showToast } from "../utils.js";

let activeAuthTab = "login";

export function isAuthGateActive() {
  return Boolean(
    state.auth &&
      (state.auth.needs_setup ||
        (state.auth.auth_mode === "auth" && !state.auth.authenticated))
  );
}

function renderRegistrationFieldsHtml(prefix) {
  return `
    <div class="form-field">
      <label for="${esc(prefix)}-username">${esc(t("auth.usernameLabel"))} *</label>
      <input id="${esc(prefix)}-username" name="username" required minlength="3" maxlength="40" autocomplete="username" placeholder="${esc(t("auth.usernamePlaceholder"))}" />
    </div>
    <div class="form-field">
      <label for="${esc(prefix)}-display-name">${esc(t("auth.displayNameLabel"))}</label>
      <input id="${esc(prefix)}-display-name" name="display_name" maxlength="80" autocomplete="name" placeholder="${esc(t("auth.displayNamePlaceholder"))}" />
    </div>
    <div class="form-field">
      <label for="${esc(prefix)}-email">${esc(t("auth.emailLabel"))}</label>
      <input id="${esc(prefix)}-email" name="email" type="email" maxlength="160" autocomplete="email" placeholder="${esc(t("auth.emailPlaceholder"))}" />
    </div>
    <div class="form-field">
      <label for="${esc(prefix)}-warehouse">${esc(t("auth.warehouseNameOptionalLabel"))}</label>
      <input id="${esc(prefix)}-warehouse" name="warehouse_name" maxlength="80" placeholder="${esc(t("auth.warehouseNameOptionalPlaceholder"))}" />
    </div>
    <div class="form-field">
      <label for="${esc(prefix)}-password">${esc(t("auth.passwordLabel"))} *</label>
      <input id="${esc(prefix)}-password" name="password" type="password" required minlength="6" autocomplete="new-password" placeholder="${esc(t("auth.passwordPlaceholder"))}" />
    </div>`;
}

function bindRegisterForm(formId) {
  const form = document.getElementById(formId);
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = form.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    const payload = Object.fromEntries(new FormData(form).entries());
    const setupDbNameEl = document.getElementById("setup-db-name");
    if (setupDbNameEl) {
      payload.db_name = setupDbNameEl.value.trim() || "";
    }
    try {
      const res = await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify(payload),
        skipAuthRedirect: true,
      });
      await clearApiCache();
      applyAuthState(res);
      const name = res.user?.display_name || res.user?.username || "";
      showToast(t("auth.registerSuccessToast", { name }));
      renderAuthGate();
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

function renderSetupGateHtml() {
  return `
    <div class="auth-gate-shell">
      <div class="auth-gate-head">
        <h2>${esc(t("auth.setupTitle"))}</h2>
        <p class="muted">${esc(t("auth.setupSubtitle"))}</p>
      </div>
      <div class="form-field">
        <label for="setup-db-name">${esc(t("auth.dbNameLabel"))}</label>
        <input id="setup-db-name" name="db_name" type="text" maxlength="48" autocomplete="off" placeholder="${esc(t("auth.dbNamePlaceholder"))}" />
        <small class="muted">${esc(t("auth.dbNameHint"))}</small>
      </div>
      <div class="auth-choice-grid">
        <div class="auth-card auth-choice-card">
          <h3>${esc(t("auth.setupLocalTitle"))}</h3>
          <p class="muted">${esc(t("auth.setupLocalDesc"))}</p>
          <div class="auth-card-actions">
            <button type="button" id="btn-setup-local" class="btn btn-secondary">${esc(t("auth.setupLocalBtn"))}</button>
          </div>
        </div>
        <div class="auth-card auth-choice-card">
          <h3>${esc(t("auth.setupMultiUserTitle"))}</h3>
          <p class="muted">${esc(t("auth.setupMultiUserDesc"))}</p>
          <form id="setup-register-form" class="auth-form">
            ${renderRegistrationFieldsHtml("setup")}
            <div class="auth-card-actions">
              <button type="submit" class="btn btn-primary">${esc(t("auth.createOwnerBtn"))}</button>
            </div>
          </form>
        </div>
      </div>
    </div>`;
}

function renderLoginGateHtml() {
  const allowReg = Boolean(state.auth?.allow_public_registration);
  if (!allowReg) activeAuthTab = "login";
  const isReg = allowReg && activeAuthTab === "register";

  const tabsHtml = allowReg
    ? `<div class="auth-tabs" role="tablist">
         <button type="button" class="modal-tab ${!isReg ? "active" : ""}" data-auth-tab="login" role="tab" aria-selected="${!isReg ? "true" : "false"}">${esc(t("auth.loginTab"))}</button>
         <button type="button" class="modal-tab ${isReg ? "active" : ""}" data-auth-tab="register" role="tab" aria-selected="${isReg ? "true" : "false"}">${esc(t("auth.registerTab"))}</button>
       </div>`
    : "";

  const registerPanelHtml = allowReg
    ? `<form id="auth-register-form" class="auth-form ${isReg ? "" : "hidden"}">
         ${renderRegistrationFieldsHtml("reg")}
         <div class="auth-card-actions">
           <button type="submit" class="btn btn-primary">${esc(t("auth.registerBtn"))}</button>
         </div>
       </form>`
    : "";

  return `
    <div class="auth-gate-shell auth-gate-shell-narrow">
      <div class="auth-card auth-login-card">
        <div class="auth-card-header">
          <h2>${esc(t("auth.loginTitle"))}</h2>
          <p class="muted" id="auth-card-subtitle">${esc(t(isReg ? "auth.registerSubtitle" : "auth.loginSubtitle"))}</p>
        </div>
        ${tabsHtml}
        <form id="auth-login-form" class="auth-form ${isReg ? "hidden" : ""}">
          <div class="form-field">
            <label for="login-username">${esc(t("auth.usernameLabel"))} *</label>
            <input id="login-username" name="username" required autocomplete="username" placeholder="${esc(t("auth.usernamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="login-password">${esc(t("auth.passwordLabel"))} *</label>
            <input id="login-password" name="password" type="password" required autocomplete="current-password" placeholder="${esc(t("auth.passwordPlaceholder"))}" />
          </div>
          <div class="auth-card-actions">
            <button type="submit" class="btn btn-primary">${esc(t("auth.loginBtn"))}</button>
          </div>
        </form>
        ${registerPanelHtml}
      </div>
    </div>`;
}

export function renderAuthGate() {
  const gateRoot = document.getElementById("auth-gate-root");
  const mainTabs = document.getElementById("main-tabs");
  const mainContainer = document.querySelector("main.container");
  const whSwitcher = document.getElementById("warehouse-switcher");
  const settingsBtn = document.getElementById("btn-open-settings");
  const accountBtn = document.getElementById("btn-user-account");
  const logoutBtn = document.getElementById("btn-logout");

  const active = isAuthGateActive();
  if (typeof document !== "undefined" && document.body) {
    document.body.classList.toggle("auth-gate-active", active);
  }
  if (mainTabs) mainTabs.classList.toggle("hidden", active);
  if (mainContainer) mainContainer.classList.toggle("hidden", active);

  if (active) {
    if (whSwitcher) whSwitcher.classList.add("hidden");
    if (settingsBtn) settingsBtn.classList.add("hidden");
    if (accountBtn) accountBtn.classList.add("hidden");
    if (logoutBtn) logoutBtn.classList.add("hidden");
  }

  if (!gateRoot) return;
  gateRoot.classList.toggle("hidden", !active);

  if (!active) {
    gateRoot.innerHTML = "";
    return;
  }

  if (state.auth?.needs_setup) {
    gateRoot.innerHTML = renderSetupGateHtml();

    const localBtn = document.getElementById("btn-setup-local");
    if (localBtn) {
      localBtn.addEventListener("click", async () => {
        localBtn.disabled = true;
        try {
          const dbName = document.getElementById("setup-db-name")?.value.trim() || "";
          const res = await api("/api/auth/setup-local", {
            method: "POST",
            body: JSON.stringify({ db_name: dbName }),
            skipAuthRedirect: true,
          });
          await clearApiCache();
          applyAuthState(res);
          showToast(t("auth.setupLocalToast"));
          renderAuthGate();
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        } finally {
          localBtn.disabled = false;
        }
      });
    }

    bindRegisterForm("setup-register-form");
    return;
  }

  gateRoot.innerHTML = renderLoginGateHtml();

  gateRoot.querySelectorAll("[data-auth-tab]").forEach((tabBtn) => {
    tabBtn.addEventListener("click", () => {
      activeAuthTab = tabBtn.dataset.authTab === "register" ? "register" : "login";
      const isReg = activeAuthTab === "register";
      gateRoot.querySelectorAll("[data-auth-tab]").forEach((b) => {
        const selected = b.dataset.authTab === activeAuthTab;
        b.classList.toggle("active", selected);
        b.setAttribute("aria-selected", selected ? "true" : "false");
      });
      document.getElementById("auth-login-form")?.classList.toggle("hidden", isReg);
      document.getElementById("auth-register-form")?.classList.toggle("hidden", !isReg);
      const subEl = document.getElementById("auth-card-subtitle");
      if (subEl) subEl.textContent = t(isReg ? "auth.registerSubtitle" : "auth.loginSubtitle");
    });
  });

  const loginForm = document.getElementById("auth-login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = loginForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const payload = Object.fromEntries(new FormData(loginForm).entries());
      try {
        const res = await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify(payload),
          skipAuthRedirect: true,
        });
        await clearApiCache();
        applyAuthState(res);
        const name = res.user?.display_name || res.user?.username || "";
        showToast(t("auth.loginSuccessToast", { name }));
        renderAuthGate();
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  bindRegisterForm("auth-register-form");
}
