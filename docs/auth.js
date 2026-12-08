/* Sign-up wall for the map and the status page (Supabase Auth).
   Everyone creates an account (email verified) before the page is shown; each visit is
   recorded so docs/admin.html can list who uses the site. Settings: docs/auth-config.js.
   With no settings filled in, the wall is off and the pages open as before. */
(function () {
  const cfg = window.AUTH_CONFIG || {};
  if (!cfg.url || !cfg.anonKey) return;
  const PAGE = location.pathname.split("/").pop() || "index.html";
  const css = `
  #gate{position:fixed;inset:0;z-index:5000;display:grid;place-items:center;padding:16px;background:rgba(10,14,19,.94);backdrop-filter:blur(6px);font:14px/1.45 Inter,system-ui,sans-serif;color:#e7edf3}
  #gate .card{width:min(380px,100%);background:#141b23;border:1px solid #2a3542;border-radius:12px;padding:22px 22px 18px;box-shadow:0 20px 60px rgba(0,0,0,.5)}
  #gate h1{margin:0 0 4px;font:700 20px/1.2 "Space Grotesk",Inter,sans-serif}
  #gate p{margin:0 0 14px;color:#a3b1bf;font-size:13px}
  #gate label{display:block;font-size:12px;color:#a3b1bf;margin:10px 0 4px}
  #gate input{width:100%;box-sizing:border-box;background:#0d1218;border:1px solid #2a3542;border-radius:6px;padding:9px 10px;color:#e7edf3;font-size:14px}
  #gate button.go{width:100%;margin-top:16px;padding:10px;border:0;border-radius:6px;background:#4cc2ff;color:#04121c;font-weight:700;font-size:14px;cursor:pointer}
  #gate button.go:disabled{opacity:.6;cursor:wait}
  #gate .alt{display:flex;justify-content:space-between;margin-top:12px;font-size:12.5px}
  #gate .alt a{color:#4cc2ff;cursor:pointer;text-decoration:none}
  #gate .msg{margin-top:12px;font-size:13px;min-height:1em}
  #gate .msg.err{color:#ff8a8a}#gate .msg.ok{color:#5fd38d}
  #acct{position:fixed;right:max(10px,env(safe-area-inset-right,0px));bottom:max(10px,env(safe-area-inset-bottom,0px));z-index:4000;font:12px Inter,system-ui,sans-serif;background:#141b23;border:1px solid #2a3542;color:#a3b1bf;border-radius:999px;padding:4px 10px}
  #acct a{color:#4cc2ff;cursor:pointer;margin-left:6px}`;
  document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
  const gate = document.createElement("div");
  gate.id = "gate";
  gate.innerHTML = `<div class="card" role="dialog" aria-modal="true" aria-labelledby="gate-h"><h1 id="gate-h">NJ Round 4 Sites</h1><p id="gate-sub"></p><form id="gate-f" novalidate></form><div class="msg" id="gate-msg" role="status"></div><div class="alt" id="gate-alt"></div></div>`;
  const mount = () => document.body.appendChild(gate);
  document.body ? mount() : document.addEventListener("DOMContentLoaded", mount);

  const s = document.createElement("script");
  s.src = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/dist/umd/supabase.js";
  s.onload = start;
  s.onerror = () => msg("The sign-in service could not be loaded. Check your connection and reload.", "err");
  document.head.appendChild(s);

  let sb, mode = "signup";
  const $ = (id) => document.getElementById(id);
  function msg(t, cls) { const m = $("gate-msg"); if (m) { m.textContent = t || ""; m.className = "msg " + (cls || ""); } }
  const field = (id, label, type, ac) => `<label for="${id}">${label}</label><input id="${id}" type="${type}" autocomplete="${ac}" required>`;

  function view(m) {
    mode = m; msg("");
    const f = $("gate-f"), alt = $("gate-alt");
    if (m === "signup") {
      $("gate-sub").textContent = "Create a free account to open the map.";
      f.innerHTML = field("g-name", "Name", "text", "name") + field("g-co", "Company (optional)", "text", "organization").replace(" required", "") +
        field("g-email", "Email", "email", "email") + field("g-pw", "Password (8+ characters)", "password", "new-password") + `<button class="go" type="submit">Create account</button>`;
      alt.innerHTML = `<span>Have an account?</span><a data-v="signin">Sign in</a>`;
    } else if (m === "signin") {
      $("gate-sub").textContent = "Sign in to open the map.";
      f.innerHTML = field("g-email", "Email", "email", "email") + field("g-pw", "Password", "password", "current-password") + `<button class="go" type="submit">Sign in</button>`;
      alt.innerHTML = `<a data-v="reset">Forgot password?</a><a data-v="signup">Create an account</a>`;
    } else if (m === "reset") {
      $("gate-sub").textContent = "We'll email you a link to set a new password.";
      f.innerHTML = field("g-email", "Email", "email", "email") + `<button class="go" type="submit">Send reset link</button>`;
      alt.innerHTML = `<a data-v="signin">Back to sign in</a><span></span>`;
    } else if (m === "newpw") {
      $("gate-sub").textContent = "Choose a new password.";
      f.innerHTML = field("g-pw", "New password (8+ characters)", "password", "new-password") + `<button class="go" type="submit">Save password</button>`;
      alt.innerHTML = "";
    }
    alt.querySelectorAll("a[data-v]").forEach((a) => (a.onclick = () => view(a.dataset.v)));
    f.onsubmit = submit;
    const first = f.querySelector("input"); if (first) first.focus();
  }

  async function submit(e) {
    e.preventDefault();
    const btn = e.target.querySelector("button"); btn.disabled = true;
    const v = (id) => ($(id) ? $(id).value.trim() : "");
    try {
      if (mode === "signup") {
        if (!v("g-name")) throw new Error("Enter your name.");
        if (v("g-pw").length < 8) throw new Error("Use at least 8 characters for the password.");
        const { data, error } = await sb.auth.signUp({ email: v("g-email"), password: $("g-pw").value,
          options: { data: { name: v("g-name"), company: v("g-co") }, emailRedirectTo: location.href.split("#")[0] } });
        if (error) throw error;
        if (data.session) return enter(data.session);
        msg("Check your email for a link to confirm your account, then come back here.", "ok");
      } else if (mode === "signin") {
        const { data, error } = await sb.auth.signInWithPassword({ email: v("g-email"), password: $("g-pw").value });
        if (error) throw new Error(/confirm/i.test(error.message) ? "Confirm your email first: open the link we sent you." : "That email and password don't match an account.");
        return enter(data.session);
      } else if (mode === "reset") {
        const { error } = await sb.auth.resetPasswordForEmail(v("g-email"), { redirectTo: location.href.split("#")[0] });
        if (error) throw error;
        msg("If that email has an account, a reset link is on its way.", "ok");
      } else if (mode === "newpw") {
        if (v("g-pw").length < 8) throw new Error("Use at least 8 characters for the password.");
        const { error } = await sb.auth.updateUser({ password: $("g-pw").value });
        if (error) throw error;
        const { data } = await sb.auth.getSession();
        return enter(data.session);
      }
    } catch (err) { msg(err.message || String(err), "err"); }
    btn.disabled = false;
  }

  let entered = false;
  async function enter(session) {
    if (!session || entered) return;
    entered = true;
    gate.remove();
    const u = session.user, md = u.user_metadata || {};
    try {
      await sb.from("profiles").upsert({ id: u.id, email: u.email, name: md.name || null, company: md.company || null, last_seen: new Date().toISOString() });
      await sb.from("visits").insert({ user_id: u.id, email: u.email, page: PAGE });
    } catch {}
    const tag = document.createElement("div");
    tag.id = "acct";
    tag.innerHTML = `${(md.name || u.email).replace(/[<>&"]/g, "")}<a>Sign out</a>`;
    tag.querySelector("a").onclick = async () => { await sb.auth.signOut(); location.reload(); };
    document.body.appendChild(tag);
    document.dispatchEvent(new CustomEvent("auth:ready", { detail: { sb, user: u } }));
  }

  async function start() {
    sb = window.supabase.createClient(cfg.url, cfg.anonKey);
    window.AUTH = { sb };
    sb.auth.onAuthStateChange((ev, session) => {
      if (ev === "PASSWORD_RECOVERY") { view("newpw"); return; }
      if (session && ev === "SIGNED_IN" && mode !== "newpw") enter(session);
    });
    const { data } = await sb.auth.getSession();
    if (data.session && !/type=recovery/.test(location.hash)) enter(data.session);
    else if (!entered) view(/type=recovery/.test(location.hash) ? "newpw" : "signup");
  }
})();
