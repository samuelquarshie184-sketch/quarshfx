/* QUARSHFX Intelligence — auth controller (Phase 6).
   Handles login/register modal, token storage, and user-scoped API calls. */

let AUTH_MODE = "login";      // "login" | "register"
let CURRENT_USER = null;      // {id, username, is_demo} or null

function getToken(){ return localStorage.getItem("quarshfx_token"); }
function setToken(t){ if(t) localStorage.setItem("quarshfx_token", t); else localStorage.removeItem("quarshfx_token"); }

// Auto-attach the bearer token to every /api/ fetch so app.js needs no changes.
(function(){
  const _origFetch = window.fetch;
  window.fetch = function(url, opts){
    opts = opts || {};
    const u = typeof url === "string" ? url : (url && url.url) || "";
    if(u.startsWith("/api/")){
      const t = getToken();
      if(t){
        opts.headers = Object.assign({}, opts.headers||{}, {"Authorization": "Bearer " + t});
      }
    }
    return _origFetch.call(this, url, opts);
  };
})();

function authHeaders(){
  const t = getToken();
  return t ? {"Authorization": "Bearer " + t} : {};
}

async function authFetch(url, opts){
  opts = opts || {};
  opts.headers = Object.assign({}, opts.headers||{}, authHeaders());
  const r = await fetch(url, opts);
  if(r.status === 401){ setToken(null); updateUserUI(null); }
  return r;
}

/* ---------- modal ---------- */
function openAuthModal(mode){
  AUTH_MODE = mode || "login";
  toggleAuthMode(true);
  $("authErr").textContent = "";
  $("authUser").value = ""; $("authPass").value = ""; $("authEmail").value = "";
  $("authModal").classList.add("show");
  setTimeout(()=>$("authUser").focus(), 50);
}
function closeAuthModal(){ $("authModal").classList.remove("show"); }
function toggleAuthMode(force){
  if(force !== undefined) AUTH_MODE = force === true ? ($("modalTitle").textContent === "Log In" ? "register" : "login") : (force === "login" ? "login" : "register");
  AUTH_MODE = (force === "login" || force === "register") ? force : (AUTH_MODE === "login" ? "register" : "login");
  const isReg = AUTH_MODE === "register";
  $("modalTitle").textContent = isReg ? "Create Account" : "Log In";
  $("modalSub").textContent = isReg ? "Get your own private trade ledger" : "Access your private trade ledger";
  $("authEmail").style.display = isReg ? "block" : "none";
  $("authSubmit").textContent = isReg ? "Register" : "Log In";
  $("modalSwitchText").textContent = isReg ? "Already have an account?" : "No account?";
  $("modalSwitch").textContent = isReg ? "Log In" : "Register";
}

async function submitAuth(){
  const username = $("authUser").value.trim();
  const password = $("authPass").value;
  const email = $("authEmail").value.trim();
  const err = $("authErr");
  err.textContent = "";
  if(!username || !password){ err.textContent = "Username and password required"; return; }
  const endpoint = AUTH_MODE === "register" ? "/api/auth/register" : "/api/auth/login";
  const body = AUTH_MODE === "register" ? {username, password, email} : {username, password};
  try{
    const r = await fetch(endpoint, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
    const data = await r.json();
    if(!r.ok){ err.textContent = data.detail || data.error || "failed"; return; }
    setToken(data.token);
    closeAuthModal();
    await refreshUser();
    toast(AUTH_MODE === "register" ? "✅ Account created!" : "✅ Logged in!");
  }catch(e){ err.textContent = "network error"; }
}

async function logout(){
  try{ await fetch("/api/auth/logout",{method:"POST", headers:authHeaders()}); }catch(e){}
  setToken(null);
  await refreshUser();
  toast("Logged out");
}

async function refreshUser(){
  const t = getToken();
  if(!t){ updateUserUI(null); return; }
  try{
    const r = await fetch("/api/auth/me", {headers:authHeaders()});
    if(r.ok){ const d = await r.json(); updateUserUI(d.user); return; }
  }catch(e){}
  setToken(null);
  updateUserUI(null);
}

function updateUserUI(user){
  CURRENT_USER = user;
  const pill = $("userPill"), av = $("userAv"), name = $("userName"), banner = $("userBanner");
  if(user && !user.is_demo){
    av.textContent = user.username.slice(0,2).toUpperCase();
    name.textContent = user.username;
    pill.title = user.username + " — click to log out";
    pill.onclick = () => { if(confirm("Log out " + user.username + "?")) logout(); };
    pill.style.borderColor = "var(--green)";
    banner.style.display = "none";
    // force a stats refresh to load user-scoped data
    if(typeof poll === "function") poll();
    if(typeof pollHistory === "function") pollHistory();
  } else {
    av.textContent = "D";
    name.textContent = "Demo";
    pill.title = "Click to log in";
    pill.onclick = () => openAuthModal("login");
    pill.style.borderColor = "var(--line)";
    banner.style.display = "block";
  }
}

document.addEventListener("DOMContentLoaded", ()=>{
  $("userPill").addEventListener("click", ()=>{
    if(CURRENT_USER && !CURRENT_USER.is_demo){ if(confirm("Log out "+CURRENT_USER.username+"?")) logout(); }
    else openAuthModal("login");
  });
  $("authSubmit").addEventListener("click", submitAuth);
  $("authPass").addEventListener("keydown", e=>{ if(e.key==="Enter") submitAuth(); });
  document.addEventListener("keydown", e=>{ if(e.key==="Escape") closeAuthModal(); });
  refreshUser();
});
