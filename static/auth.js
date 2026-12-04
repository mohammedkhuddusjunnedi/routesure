/**
 * RouteSure Supabase Auth Controller
 * Uses only public Supabase URL & publishable/anon key (never service_role).
 */

let supabaseClient = null;
let authMode = "signin"; // "signin" | "signup"

document.addEventListener("DOMContentLoaded", async () => {
  initAuthTabs();
  initConfigForm();
  await initSupabase();
});

function initAuthTabs() {
  const tabIn = document.getElementById("tab-signin");
  const tabUp = document.getElementById("tab-signup");
  const submitBtn = document.getElementById("auth-submit-btn");

  tabIn.addEventListener("click", () => {
    authMode = "signin";
    tabIn.classList.add("active");
    tabUp.classList.remove("active");
    submitBtn.innerHTML = "Sign In &rarr;";
    clearMessages();
  });

  tabUp.addEventListener("click", () => {
    authMode = "signup";
    tabUp.classList.add("active");
    tabIn.classList.remove("active");
    submitBtn.innerHTML = "Create Account &rarr;";
    clearMessages();
  });

  document.getElementById("auth-form").addEventListener("submit", handleAuthSubmit);
  document.getElementById("signout-btn").addEventListener("click", handleSignOut);
}

function initConfigForm() {
  document.getElementById("save-cfg-btn").addEventListener("click", async () => {
    const url = document.getElementById("cfg-url").value.trim();
    const key = document.getElementById("cfg-key").value.trim();
    if (!url || !key) {
      showError("Please enter both your Supabase Project URL and Publishable/Anon Key.");
      return;
    }
    localStorage.setItem("routesure_sb_url", url);
    localStorage.setItem("routesure_sb_key", key);
    await initSupabase();
    showSuccess("Supabase public connection saved locally.");
  });
}

async function initSupabase() {
  let url = "";
  let key = "";

  try {
    const res = await fetch("/api/supabase-config");
    const cfg = await res.json();
    if (cfg.configured) {
      url = cfg.supabase_url;
      key = cfg.supabase_key;
    }
  } catch {}

  if (!url || !key) {
    url = localStorage.getItem("routesure_sb_url") || "";
    key = localStorage.getItem("routesure_sb_key") || "";
  }

  const box = document.getElementById("supabase-config-box");
  if (!url || !key) {
    if (box) box.open = true;
    return;
  }

  document.getElementById("cfg-url").value = url;
  document.getElementById("cfg-key").value = key;
  document.getElementById("supabase-setup-banner").classList.add("hidden");

  supabaseClient = window.supabase.createClient(url, key);
  const { data } = await supabaseClient.auth.getSession();
  renderSession(data?.session || null);
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  clearMessages();
  if (!supabaseClient) {
    showError("Connect your Supabase URL and Publishable Key above first.");
    return;
  }

  const email = document.getElementById("auth-email").value.trim();
  const password = document.getElementById("auth-password").value;
  const btn = document.getElementById("auth-submit-btn");
  btn.disabled = true;

  try {
    if (authMode === "signin") {
      const { data, error } = await supabaseClient.auth.signInWithPassword({ email, password });
      if (error) throw error;
      renderSession(data.session);
    } else {
      const { data, error } = await supabaseClient.auth.signUp({ email, password });
      if (error) throw error;
      if (data.session) {
        renderSession(data.session);
      } else {
        showSuccess("Account created! Check your email inbox to confirm your address, then sign in.");
      }
    }
  } catch (err) {
    showError(err.message || "Authentication failed.");
  } finally {
    btn.disabled = false;
  }
}

async function handleSignOut() {
  if (!supabaseClient) return;
  await supabaseClient.auth.signOut();
  renderSession(null);
}

async function renderSession(session) {
  const signedOut = document.getElementById("auth-signed-out");
  const signedIn = document.getElementById("auth-signed-in");

  if (!session) {
    signedOut.classList.remove("hidden");
    signedIn.classList.add("hidden");
    return;
  }

  signedOut.classList.add("hidden");
  signedIn.classList.remove("hidden");
  document.getElementById("user-email-display").textContent = session.user.email;

  const listEl = document.getElementById("saved-journeys-list");
  listEl.innerHTML = `<div style="font-size:0.84rem; color:var(--text-muted);">Loading saved journeys...</div>`;
  try {
    const { data, error } = await supabaseClient
      .from("saved_journeys")
      .select("*")
      .order("created_at", { ascending: false })
      .limit(10);

    if (error) throw error;
    if (!data || data.length === 0) {
      listEl.innerHTML = `<div style="font-size:0.84rem; color:var(--text-muted);">No saved journeys yet. Plan a route and click Save Journey.</div>`;
    } else {
      listEl.innerHTML = data
        .map(
          (row) => `
          <div style="padding:0.65rem 0.8rem; border:1px solid var(--border-warm); border-radius:10px; background:var(--surface-warm);">
            <div style="font-weight:700; font-size:0.88rem;">${row.source_label} &rarr; ${row.destination_label}</div>
            <div style="font-size:0.78rem; color:var(--text-muted);">Target ${row.required_arrival_time} &bull; ${row.reliability_label}</div>
          </div>
        `
        )
        .join("");
    }
  } catch {
    listEl.innerHTML = `<div style="font-size:0.82rem; color:var(--text-muted);">Run <code>supabase/schema.sql</code> in your Supabase SQL Editor to enable saved journeys.</div>`;
  }
}

function clearMessages() {
  document.getElementById("auth-feedback").classList.add("hidden");
  document.getElementById("auth-success").classList.add("hidden");
}

function showError(msg) {
  const el = document.getElementById("auth-feedback");
  el.textContent = msg;
  el.classList.remove("hidden");
}

function showSuccess(msg) {
  const el = document.getElementById("auth-success");
  el.textContent = msg;
  el.classList.remove("hidden");
}
