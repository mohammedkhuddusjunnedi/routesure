/**
 * RouteSure Supabase Auth Controller
 * Supports Continue with Google (OAuth) and Gmail/Email Sign In & Sign Up.
 */

let supabaseClient = null;
let authMode = "signin"; // "signin" | "signup"

document.addEventListener("DOMContentLoaded", async () => {
  initAuthUI();
  await initSupabase();
});

function initAuthUI() {
  const tabIn = document.getElementById("tab-signin");
  const tabUp = document.getElementById("tab-signup");
  const submitBtn = document.getElementById("auth-submit-btn");

  tabIn.addEventListener("click", () => {
    authMode = "signin";
    tabIn.classList.add("active");
    tabUp.classList.remove("active");
    submitBtn.innerHTML = "Sign In with Gmail &rarr;";
    clearMessages();
  });

  tabUp.addEventListener("click", () => {
    authMode = "signup";
    tabUp.classList.add("active");
    tabIn.classList.remove("active");
    submitBtn.innerHTML = "Create Account &rarr;";
    clearMessages();
  });

  document.getElementById("google-oauth-btn").addEventListener("click", handleGoogleSignIn);
  document.getElementById("auth-form").addEventListener("submit", handleAuthSubmit);
  document.getElementById("signout-btn").addEventListener("click", handleSignOut);
}

async function initSupabase() {
  try {
    const res = await fetch("/api/supabase-config");
    const cfg = await res.json();
    if (!cfg.configured) {
      showError("Supabase configuration is unavailable.");
      return;
    }

    supabaseClient = window.supabase.createClient(cfg.supabase_url, cfg.supabase_key);
    supabaseClient.auth.onAuthStateChange((_event, session) => {
      renderSession(session);
    });

    const { data } = await supabaseClient.auth.getSession();
    renderSession(data?.session || null);
  } catch (err) {
    showError("Unable to initialize authentication.");
  }
}

async function handleGoogleSignIn() {
  clearMessages();
  if (!supabaseClient) return;

  const btn = document.getElementById("google-oauth-btn");
  btn.disabled = true;

  try {
    const { error } = await supabaseClient.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: `${window.location.origin}/auth`,
      },
    });
    if (error) throw error;
  } catch (err) {
    showError(
      err.message || "Google sign-in failed. Make sure Google provider is enabled in Supabase Auth."
    );
    btn.disabled = false;
  }
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  clearMessages();
  if (!supabaseClient) return;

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
        showSuccess("Account created! Check your Gmail inbox to confirm your address, then sign in.");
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
      listEl.innerHTML = `<div style="font-size:0.84rem; color:var(--text-muted);">No saved journeys yet.</div>`;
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
    listEl.innerHTML = `<div style="font-size:0.82rem; color:var(--text-muted);">Signed in and ready.</div>`;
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
