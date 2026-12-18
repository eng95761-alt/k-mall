"use strict";
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const view = $("#view");
  const S = { routers: [], log: [], now: 0, rid: localStorage.getItem("km.rid") || "", detail: {}, timer: null };

  // ---------- helpers ----------
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const bytes = (n) => { n = +n || 0; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return (i ? n.toFixed(1) : n) + " " + u[i]; };
  const dur = (s) => { s = +s || 0; const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return d ? `${d}ي ${h}س` : h ? `${h}س ${m}د` : `${m}د`; };
  const ago = (t) => { if (!t) return "—"; const s = Math.max(0, Math.round(Date.now() / 1000 - t)); return s < 60 ? `قبل ${s} ث` : s < 3600 ? `قبل ${Math.round(s / 60)} د` : s < 86400 ? `قبل ${Math.round(s / 3600)} س` : `قبل ${Math.round(s / 86400)} يوم`; };
  const STATUS = { pending: ["بالانتظار", "warn"], sent: ["أُرسل", "info"], ok: ["تم", "ok"], err: ["فشل", "bad"], timeout: ["لا رد", "bad"], unknown: ["غير معروف", ""] };
  const badge = (st) => { const [t, c] = STATUS[st] || [st, ""]; return `<span class="badge ${c}">${esc(t)}</span>`; };
  const rname = (r) => r ? (r.identity ? `${r.identity} (${r.rid})` : r.rid) : "";

  function toast(msg, bad) {
    const t = $("#toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), 3500);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts, body: opts.body ? JSON.stringify(opts.body) : undefined });
    if (res.status === 401 && path !== "/api/login") { showLogin(); throw new Error("يجب تسجيل الدخول"); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `خطأ ${res.status}`);
    return data;
  }
  const post = (path, body) => api(path, { method: "POST", body: body || {} });
  async function run(fn, okMsg) { try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); } }

  // ---------- auth ----------
  function showLogin() { $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); clearInterval(S.timer); }
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    $("#login-error").textContent = "";
    try { await post("/api/login", { username: f.get("username"), password: f.get("password") }); start(); }
    catch (err) { $("#login-error").textContent = err.message; }
  });
  $("#logout").addEventListener("click", async () => { await post("/api/logout").catch(() => {}); showLogin(); });

  async function start() {
    try { await api("/api/me"); } catch { return showLogin(); }
    $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
    await refresh(); route();
    clearInterval(S.timer); S.timer = setInterval(tick, 8000);
  }

  async function refresh() {
    const st = await api("/api/state");
    S.routers = st.routers; S.log = st.log; S.now = st.now;
    if (!S.rid || !S.routers.find((r) => r.rid === S.rid)) S.rid = S.routers[0]?.rid || "";
  }
  async function loadDetail(rid) { if (!rid) return null; S.detail[rid] = await api(`/api/router/${rid}`); return S.detail[rid]; }

  async function tick() {
    if (document.hidden || isTyping()) return;
    try { await refresh(); await render(true); } catch { /* shown by api() */ }
  }
  const isTyping = () => { const a = document.activeElement; return a && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName) && a.closest("#view"); };

  // ---------- router ----------
  const views = {};
  let current = "dash";
  window.addEventListener("hashchange", route);
  function route() {
    current = (location.hash.replace("#/", "") || "dash").split("?")[0];
    if (!views[current]) current = "dash";
    document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.v === current));
    render(false);
  }
  async function render(isTick) { try { await views[current](isTick); } catch (e) { view.innerHTML = `<div class="card error">${esc(e.message)}</div>`; } }

  function routerPicker(onChange) {
    const opts = S.routers.map((r) => `<option value="${esc(r.rid)}" ${r.rid === S.rid ? "selected" : ""}>${esc(rname(r))}${r.online ? "" : " — غير متصل"}</option>`).join("");
    setTimeout(() => { const el = $("#rpick"); if (el) el.onchange = () => { S.rid = el.value; localStorage.setItem("km.rid", S.rid); onChange(); }; });
    return `<label style="max-width:340px">الراوتر<select id="rpick">${opts}</select></label>`;
  }
  const noRouters = () => `<div class="card"><h2>لا يوجد راوتر متصل بعد</h2><p>اذهب إلى <a href="#/routers">الراوترات</a> وانسخ أمر التثبيت إلى كل راوتر.</p></div>`;
  function syncNote(d) {
    if (!d.online) return `<div class="notice">هذا الراوتر غير متصل منذ ${ago(d.last_seen)} — البيانات المعروضة آخر نسخة وصلت، والأوامر تنفذ عند عودته.</div>`;
    if (!d.synced_at) return `<div class="notice">جاري أول مزامنة للمشتركين من الراوتر… انتظر دقيقة.</div>`;
    return "";
  }

  // ---------- dashboard ----------
  views.dash = async () => {
    if (!S.routers.length) { view.innerHTML = noRouters(); return; }
    const total = S.routers.reduce((a, r) => ({ act: a.act + r.active_count, users: a.users + r.users_count, on: a.on + (r.online ? 1 : 0) }), { act: 0, users: 0, on: 0 });
    view.innerHTML = `
      <div class="card"><div class="stats">
        <div class="stat"><b>${total.on}/${S.routers.length}</b><small>راوترات متصلة</small></div>
        <div class="stat"><b>${total.act}</b><small>متصلين الآن</small></div>
        <div class="stat"><b>${total.users}</b><small>مشتركين (User Manager)</small></div>
      </div></div>
      <div class="grid">${S.routers.map((r) => `
        <div class="card rcard">
          <div class="spread"><div class="name"><span class="dot ${r.online ? "on" : ""}"></span>${esc(r.identity || r.rid)}</div><span class="badge">UM v${esc(r.um)}</span></div>
          <div class="kv">
            <span>المعرّف</span><span class="ltr">${esc(r.rid)}</span>
            <span>الجهاز</span><span class="ltr">${esc(r.board)} · ${esc(r.version)}</span>
            <span>آخر اتصال</span><span>${ago(r.last_seen)}</span>
            <span>تشغيل منذ</span><span class="ltr">${esc(r.uptime)}</span>
            <span>المعالج / الذاكرة</span><span>${r.cpu}% · ${bytes(r.free_mem)} متاحة</span>
            <span>آخر مزامنة</span><span>${r.syncing ? "جارية…" : ago(r.synced_at)}</span>
          </div>
          <div class="stats">
            <a class="stat" href="#/online"><b>${r.active_count}</b><small>متصل</small></a>
            <a class="stat" href="#/users" data-rid="${esc(r.rid)}"><b>${r.users_count}</b><small>مشترك</small></a>
            <a class="stat" href="#/bindings" data-rid="${esc(r.rid)}"><b>${r.bindings_count}</b><small>جهاز</small></a>
          </div>
          ${r.pending ? `<p class="muted">أوامر قيد التنفيذ: ${r.pending}</p>` : ""}
        </div>`).join("")}</div>`;
    view.querySelectorAll("[data-rid]").forEach((a) => a.addEventListener("click", () => { S.rid = a.dataset.rid; localStorage.setItem("km.rid", S.rid); }));
  };

  // ---------- users ----------
  const UF = { q: "", f: "all", page: 0 };
  views.users = async (isTick) => {
    if (!S.routers.length) { view.innerHTML = noRouters(); return; }
    const d = await loadDetail(S.rid);
    const online = new Set(d.active.map((a) => a.user));
    const pending = new Map();
    d.queue.filter((c) => c.status === "pending" || c.status === "sent").forEach((c) => pending.set(c.args[0], c));
    if (!isTick || !$("#users-body")) {
      view.innerHTML = `
        ${syncNote(d)}
        <div class="card">
          <div class="row">${routerPicker(() => { UF.page = 0; render(false); })}
            <label>بحث<input id="uq" placeholder="اسم، كلمة مرور، باقة، ملاحظة" value="${esc(UF.q)}"></label>
            <label style="max-width:180px">عرض<select id="uf">
              <option value="all">الكل</option><option value="online">المتصلين الآن</option>
              <option value="disabled">الموقوفين</option><option value="noprofile">بدون باقة</option><option value="never">لم يستخدم</option><option value="cards">كروت K-Mall</option>
            </select></label>
            <button class="btn" id="usync">مزامنة الآن</button>
          </div>
        </div>
        <div class="card">
          <h3>إضافة مشترك</h3>
          <form id="uadd" class="row">
            <label>اسم المستخدم<input name="username" required class="ltr"></label>
            <label>كلمة المرور<input name="password" required class="ltr"></label>
            <label>الباقة<select name="profile"><option value="">— بدون —</option>${d.profiles.map((p) => `<option>${esc(p.name)}</option>`).join("")}</select></label>
            <label>ملاحظة<input name="comment"></label>
            <button class="btn primary">إضافة</button>
          </form>
        </div>
        <div class="card"><div class="spread"><h3 id="ucount"></h3></div><div class="table-wrap"><table>
          <thead><tr><th>المستخدم</th><th>كلمة المرور</th><th>الباقة</th><th>الحالة</th><th>الاستهلاك</th><th>آخر ظهور</th><th>ملاحظة</th><th></th></tr></thead>
          <tbody id="users-body"></tbody></table></div><div class="pager" id="upager"></div></div>`;
      $("#uf").value = UF.f;
      $("#uq").oninput = (e) => { UF.q = e.target.value; UF.page = 0; fill(); };
      $("#uf").onchange = (e) => { UF.f = e.target.value; UF.page = 0; fill(); };
      $("#usync").onclick = () => run(() => post(`/api/router/${S.rid}/sync`), "طُلبت المزامنة");
      $("#uadd").onsubmit = async (e) => {
        e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
        if (await run(() => post(`/api/router/${S.rid}/user`, f), "أُرسل الأمر للراوتر")) { e.target.reset(); render(false); }
      };
    }
    function fill() {
      const q = UF.q.trim().toLowerCase();
      let list = d.users.filter((u) => {
        if (UF.f === "online" && !online.has(u.name)) return false;
        if (UF.f === "disabled" && !u.disabled) return false;
        if (UF.f === "noprofile" && u.profile) return false;
        if (UF.f === "never" && u.last_seen !== "never" && u.uptime) return false;
        if (UF.f === "cards" && !String(u.comment).startsWith("KM:")) return false;
        return !q || [u.name, u.password, u.profile, u.comment].some((x) => String(x || "").toLowerCase().includes(q));
      });
      list.sort((a, b) => (online.has(b.name) - online.has(a.name)) || a.name.localeCompare(b.name));
      const per = 100, pages = Math.max(1, Math.ceil(list.length / per));
      UF.page = Math.min(UF.page, pages - 1);
      $("#ucount").textContent = `المشتركين: ${list.length} من ${d.users.length}`;
      $("#users-body").innerHTML = list.slice(UF.page * per, UF.page * per + per).map((u) => {
        const p = pending.get(u.name);
        const st = p ? badge(p.status) + ` <small class="muted">${esc(p.label.split(":")[0])}</small>`
          : online.has(u.name) ? `<span class="badge ok">متصل</span>` : u.disabled ? `<span class="badge bad">موقوف</span>` : `<span class="badge">غير متصل</span>`;
        return `<tr>
          <td class="ltr mono">${esc(u.name)}</td>
          <td class="ltr mono">${esc(u.password)}</td>
          <td>${esc(u.profile) || '<span class="muted">—</span>'}${u.state ? ` <small class="muted">${esc(u.state)}</small>` : ""}</td>
          <td>${st}</td>
          <td>${u.down || u.up ? `${bytes(u.down)} ↓ · ${bytes(u.up)} ↑<br><small class="muted">${dur(u.uptime)}</small>` : '<span class="muted">—</span>'}</td>
          <td class="ltr"><small>${esc(u.last_seen || "")}</small></td>
          <td><small>${esc(u.comment)}</small></td>
          <td style="white-space:nowrap">
            ${online.has(u.name) ? `<button class="btn small" data-a="kick" data-u="${esc(u.name)}">فصل</button>` : ""}
            ${u.disabled ? `<button class="btn small" data-a="uen" data-u="${esc(u.name)}">تفعيل</button>` : `<button class="btn small" data-a="udis" data-u="${esc(u.name)}">إيقاف</button>`}
            <button class="btn small" data-a="uprof" data-u="${esc(u.name)}">تجديد</button>
            <button class="btn small danger" data-a="udel" data-u="${esc(u.name)}">حذف</button>
          </td></tr>`;
      }).join("") || `<tr><td colspan="8" class="muted">لا يوجد</td></tr>`;
      $("#upager").innerHTML = pages > 1 ? `<button class="btn small" ${UF.page ? "" : "disabled"} data-p="-1">السابق</button> صفحة ${UF.page + 1} / ${pages} <button class="btn small" ${UF.page < pages - 1 ? "" : "disabled"} data-p="1">التالي</button>` : "";
      $("#upager").querySelectorAll("[data-p]").forEach((b) => b.onclick = () => { UF.page += +b.dataset.p; fill(); });
      $("#users-body").querySelectorAll("[data-a]").forEach((b) => b.onclick = () => userAction(b.dataset.a, b.dataset.u, d));
    }
    fill();
  };

  async function userAction(a, user, d) {
    let value = "";
    if (a === "udel" && !confirm(`حذف المشترك ${user} نهائياً من الراوتر؟`)) return;
    if (a === "uprof") {
      const names = d.profiles.map((p) => p.name);
      value = prompt(`الباقة التي تُضاف للمشترك ${user}:\n${names.join(" ، ")}`, d.users.find((u) => u.name === user)?.profile || names[0] || "");
      if (!value) return;
    }
    if (await run(() => post(`/api/router/${S.rid}/cmd`, { action: a, target: user, value }), "أُرسل الأمر — يُنفذ خلال ثوانٍ")) render(false);
  }

  // ---------- online ----------
  views.online = async () => {
    if (!S.routers.length) { view.innerHTML = noRouters(); return; }
    const details = await Promise.all(S.routers.map((r) => loadDetail(r.rid).catch(() => null)));
    const rows = [];
    details.forEach((d) => d && d.active.forEach((a) => rows.push({ ...a, rid: d.rid, rn: d.identity || d.rid })));
    rows.sort((a, b) => a.rn.localeCompare(b.rn) || a.user.localeCompare(b.user));
    view.innerHTML = `<div class="card"><h3>المتصلين الآن: ${rows.length}</h3><div class="table-wrap"><table>
      <thead><tr><th>الراوتر</th><th>المستخدم</th><th>IP</th><th>MAC</th><th>مدة الجلسة</th><th>تنزيل / رفع</th><th>طريقة الدخول</th><th></th></tr></thead>
      <tbody>${rows.map((a) => `<tr><td>${esc(a.rn)}</td><td class="ltr mono">${esc(a.user)}</td><td class="ltr">${esc(a.address)}</td><td class="ltr mono"><small>${esc(a.mac)}</small></td>
        <td class="ltr">${esc(a.uptime)}</td><td>${bytes(a.bytes_out)} ↓ · ${bytes(a.bytes_in)} ↑</td><td><small>${esc(a.login_by)}</small></td>
        <td><button class="btn small" data-rid="${esc(a.rid)}" data-u="${esc(a.user)}">فصل</button></td></tr>`).join("") || `<tr><td colspan="8" class="muted">لا يوجد أحد متصل</td></tr>`}</tbody></table></div></div>`;
    view.querySelectorAll("[data-u]").forEach((b) => b.onclick = () => run(() => post(`/api/router/${b.dataset.rid}/cmd`, { action: "kick", target: b.dataset.u }), "سيُفصل خلال ثوانٍ"));
  };

  // ---------- ip bindings ----------
  views.bindings = async (isTick) => {
    if (!S.routers.length) { view.innerHTML = noRouters(); return; }
    const d = await loadDetail(S.rid);
    if (!isTick || !$("#bind-body")) {
      view.innerHTML = `
        <div id="bnote"></div>
        <div class="card"><div class="row">${routerPicker(() => render(false))}
          <label>بحث<input id="bq" value="${esc(S.bq || "")}" placeholder="اسم أو MAC"></label></div></div>
        <div class="card"><h3>إضافة جهاز يتجاوز صفحة الدخول (Bypass)</h3>
          <form id="badd" class="row">
            <label>عنوان MAC<input name="mac" required class="ltr" placeholder="AA:BB:CC:DD:EE:FF"></label>
            <label>الاسم / الملاحظة<input name="comment" required placeholder="مثال: D31-ipad-abdalla"></label>
            <label style="max-width:160px">النوع<select name="type"><option value="bypassed">Bypassed (بدون دخول)</option><option value="blocked">Blocked (حظر)</option></select></label>
            <button class="btn primary">إضافة</button>
          </form>
          <p class="muted">يُربط بالـ MAC فقط بدون Address أو To Address — لتجنب تضارب العناوين.</p></div>
        <div class="card"><h3 id="bcount"></h3><div class="table-wrap"><table>
          <thead><tr><th>الاسم</th><th>MAC</th><th>النوع</th><th>الحالة</th><th>Address → To</th><th>Server</th><th></th></tr></thead>
          <tbody id="bind-body"></tbody></table></div></div>`;
      $("#bq").oninput = (e) => { S.bq = e.target.value; fill(); };
      $("#badd").onsubmit = async (e) => {
        e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
        if (await run(() => post(`/api/router/${S.rid}/binding`, f), "أُرسل الأمر للراوتر")) { e.target.reset(); await loadDetail(S.rid).then((x) => { Object.assign(d, x); fill(); }); }
      };
    }
    function fill() {
      $("#bnote").innerHTML = syncNote(d);
      const pending = new Map();
      d.queue.filter((c) => c.status === "pending" || c.status === "sent").forEach((c) => pending.set(c.args[0], c));
      const macCount = {}; d.bindings.forEach((b) => { macCount[b.mac] = (macCount[b.mac] || 0) + 1; });
      const q = (S.bq || "").toLowerCase();
      const list = d.bindings.filter((b) => !q || [b.mac, b.comment, b.address].some((x) => String(x).toLowerCase().includes(q)));
      $("#bcount").textContent = `الأجهزة: ${list.length} من ${d.bindings.length}`;
      $("#bind-body").innerHTML = list.map((b) => {
        const p = pending.get(b.id);
        const warn = (b.to_address ? ` <span class="badge bad" title="ترجمة عنوان قد تسبب تضارب">To Address</span>` : "")
          + (macCount[b.mac] > 1 ? ` <span class="badge warn" title="نفس الـ MAC مضاف أكثر من مرة — أي إجراء هنا يخص هذا السطر فقط">مكرر ×${macCount[b.mac]}</span>` : "");
        return `<tr><td>${esc(b.comment) || '<span class="muted">—</span>'}</td><td class="ltr mono">${esc(b.mac)}${warn}</td>
        <td><span class="badge ${b.type === "blocked" ? "bad" : b.type === "bypassed" ? "info" : ""}">${esc(b.type)}</span></td>
        <td>${p ? badge(p.status) : b.disabled ? '<span class="badge bad">معطل</span>' : '<span class="badge ok">فعال</span>'}</td>
        <td class="ltr"><small>${esc(b.address || "")}${b.to_address ? " → " + esc(b.to_address) : ""}</small></td><td><small>${esc(b.server)}</small></td>
        <td style="white-space:nowrap">${!b.mac ? '<small class="muted">بدون MAC</small>' : !b.id ? '<small class="muted">حدّث سكربت الراوتر</small>' : `
          ${b.disabled ? `<button class="btn small" data-a="ben" data-i="${esc(b.id)}" data-m="${esc(b.mac)}" data-c="${esc(b.comment)}">تفعيل</button>` : `<button class="btn small" data-a="bdis" data-i="${esc(b.id)}" data-m="${esc(b.mac)}" data-c="${esc(b.comment)}">تعطيل</button>`}
          <button class="btn small" data-a="bcom" data-i="${esc(b.id)}" data-m="${esc(b.mac)}" data-c="${esc(b.comment)}">تسمية</button>
          <button class="btn small danger" data-a="bdel" data-i="${esc(b.id)}" data-m="${esc(b.mac)}" data-c="${esc(b.comment)}">حذف</button>`}</td></tr>`;
      }).join("") || `<tr><td colspan="7" class="muted">لا يوجد</td></tr>`;
      $("#bind-body").querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
        const a = b.dataset.a, m = b.dataset.m, c = b.dataset.c || ""; let value = "";
        if (a === "bdel" && !confirm(`حذف هذا السطر فقط من الـ IP Binding؟\n${c}  ${m}`)) return;
        if (a === "bdis" && !confirm(`تعطيل الـ Bypass لهذا الجهاز؟\n${c}  ${m}\nإذا لم يبق له سطر فعال سيُطلب منه تسجيل الدخول.`)) return;
        if (a === "bcom") { value = prompt("الاسم الجديد:", c); if (value === null) return; }
        if (await run(() => post(`/api/router/${S.rid}/cmd`, { action: a, target: b.dataset.i, value }), "أُرسل الأمر")) { Object.assign(d, await loadDetail(S.rid)); fill(); }
      });
    }
    fill();
  };

  // ---------- cards ----------
  const PS_KEY = "km.print";
  const printSettings = () => ({ title: "K-Mall", note: "", cols: 4, color: "#0f766e", showPass: true, ...JSON.parse(localStorage.getItem(PS_KEY) || "{}") });

  views.cards = async (isTick) => {
    if (!S.routers.length) { view.innerHTML = noRouters(); return; }
    if (isTick && $("#pv")) return;
    const d = await loadDetail(S.rid);
    const mem = await api("/api/batches");
    const groups = {};
    d.users.forEach((u) => { const m = /^KM:(\S+)/.exec(u.comment || ""); if (m) (groups[m[1]] = groups[m[1]] || []).push(u); });
    const memIds = new Set(mem.batches.map((b) => b.id));
    const routerBatches = Object.entries(groups).filter(([id]) => !memIds.has(id)).sort((a, b) => b[0].localeCompare(a[0]));
    if (!isTick || !$("#bform")) {
      view.innerHTML = `
        <div id="cnote"></div>
        <div class="card"><h3>إنشاء كروت</h3>
          <form id="bform" class="row">
            ${routerPicker(() => render(false))}
            <label>الباقة<select name="profile" required>${d.profiles.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}${p.validity ? " · " + esc(p.validity) : ""}${+p.price ? " · " + esc(p.price) : ""}</option>`).join("")}</select></label>
            <label style="max-width:110px">العدد<input name="count" type="number" min="1" max="500" value="40" required></label>
            <label style="max-width:110px">طول الرمز<input name="length" type="number" min="3" max="12" value="6" required></label>
            <label style="max-width:150px">الأحرف<select name="charset"><option value="mixed">أحرف + أرقام</option><option value="digits">أرقام فقط</option><option value="lower">أحرف صغيرة</option><option value="upper">أحرف كبيرة + أرقام</option></select></label>
            <label style="max-width:110px">بادئة<input name="prefix" value="km" class="ltr" maxlength="8"></label>
            <label style="max-width:170px">الدخول<select name="mode"><option value="same">رمز واحد (اسم = كلمة مرور)</option><option value="sep">اسم + كلمة مرور</option></select></label>
            <label>وصف (للتذكير)<input name="label" maxlength="40" placeholder="مثال: كروت شهر 5000"></label>
            <button class="btn primary">إنشاء وإرسال للراوتر</button>
          </form>
          <p class="muted">تُضاف الكروت إلى User Manager على الراوتر خلال ثوانٍ إلى دقيقة حسب العدد، ويمكن طباعتها فوراً.</p>
        </div>
        <div class="card"><h3>دفعات هذه الجلسة</h3><div class="table-wrap"><table>
          <thead><tr><th>الدفعة</th><th>الراوتر</th><th>الباقة</th><th>العدد</th><th>الحالة</th><th></th></tr></thead>
          <tbody id="mem-body"></tbody></table></div></div>
        <div class="card"><h3 id="rb-title"></h3><div class="table-wrap"><table>
          <thead><tr><th>الدفعة</th><th>الباقة</th><th>العدد</th><th>استُخدم</th><th></th></tr></thead>
          <tbody id="rb-body"></tbody></table></div>
          <p class="muted">أي مشترك ملاحظته تبدأ بـ KM: يُعتبر من كروت الموقع — وتبقى قابلة للطباعة حتى بعد إعادة تشغيل الخادم.</p></div>`;
      $("#bform").onsubmit = async (e) => {
        e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
        const body = { rid: S.rid, profile: f.profile, count: +f.count, length: +f.length, charset: f.charset, prefix: f.prefix, mode: f.mode, label: f.label };
        const r = await run(() => post("/api/batches", body), "أُنشئت الدفعة — جاري الإرسال للراوتر");
        if (r) { const b = await api(`/api/batches/${r.id}`); openPrint(b.cards, b.profile, b.mode, d); }
      };
    }
    $("#cnote").innerHTML = syncNote(d);
    $("#mem-body").innerHTML = mem.batches.map((b) => `<tr><td class="ltr">${esc(b.id)}<br><small>${esc(b.label)}</small></td><td>${esc(rname(S.routers.find((r) => r.rid === b.rid)) || b.rid)}</td><td>${esc(b.profile)}</td><td>${b.count}</td>
        <td>${Object.entries(b.counts).map(([k, v]) => `${badge(k)} ${v}`).join(" ")}</td>
        <td><button class="btn small" data-print="${esc(b.id)}">طباعة</button></td></tr>`).join("") || `<tr><td colspan="6" class="muted">لا يوجد</td></tr>`;
    $("#rb-title").textContent = `كروت موجودة على الراوتر (${rname(d)})`;
    $("#rb-body").innerHTML = routerBatches.map(([id, us]) => `<tr><td class="ltr">${esc(id)}</td><td>${esc(us[0].profile)}</td><td>${us.length}</td>
        <td>${us.filter((u) => u.last_seen && u.last_seen !== "never").length}</td>
        <td><button class="btn small" data-rprint="${esc(id)}">طباعة</button></td></tr>`).join("") || `<tr><td colspan="5" class="muted">لا يوجد</td></tr>`;
    view.querySelectorAll("[data-print]").forEach((b) => b.onclick = async () => { const x = await api(`/api/batches/${b.dataset.print}`); openPrint(x.cards, x.profile, x.mode, S.detail[x.rid] || d); });
    view.querySelectorAll("[data-rprint]").forEach((b) => b.onclick = () => {
      const us = groups[b.dataset.rprint];
      openPrint(us.map((u) => ({ u: u.name, p: u.password })), us[0].profile, us.every((u) => u.name === u.password) ? "same" : "sep", d);
    });
  };

  function openPrint(list, profile, mode, d) {
    const ps = printSettings();
    const prof = d.profiles.find((p) => p.name === profile) || {};
    ps.price = ps.price ?? ""; ps.validity = ps.validity ?? "";
    const vText = ps.validityFor === profile ? ps.validity : (prof.validity || "").replace("4w2d00:00:00", "30 يوم").replace(/^4w2d$/, "30 يوم");
    const pText = ps.priceFor === profile ? ps.price : (+prof.price ? prof.price : "");
    view.innerHTML = `
      <div class="card"><div class="spread"><h3>طباعة ${list.length} كرت — ${esc(profile)}</h3><a class="btn" href="#/cards">رجوع</a></div>
        <form id="pv" class="row">
          <label>العنوان<input name="title" value="${esc(ps.title)}"></label>
          <label style="max-width:140px">السعر<input name="price" value="${esc(pText)}"></label>
          <label style="max-width:140px">المدة<input name="validity" value="${esc(vText)}"></label>
          <label>ملاحظة أسفل الكرت<input name="note" value="${esc(ps.note)}" placeholder="مثال: للدخول افتح 10.0.0.1"></label>
          <label style="max-width:110px">بالصف<select name="cols">${[3, 4, 5, 6].map((n) => `<option ${+ps.cols === n ? "selected" : ""}>${n}</option>`).join("")}</select></label>
          <label style="max-width:90px">اللون<input name="color" type="color" value="${esc(ps.color)}"></label>
          <button class="btn primary" type="button" id="doprint">طباعة</button>
        </form>
        <p class="muted">${mode === "same" ? "رمز واحد: يكتبه المشترك في خانة الاسم وكلمة المرور." : "اسم مستخدم + كلمة مرور."} — اختر في نافذة الطباعة: A4 وبدون هوامش إضافية.</p>
      </div>
      <div class="preview"><div id="sheet"></div></div>`;
    const draw = () => {
      const f = Object.fromEntries(new FormData($("#pv")));
      const st = { ...ps, ...f, cols: +f.cols, priceFor: profile, validityFor: profile };
      localStorage.setItem(PS_KEY, JSON.stringify(st));
      const html = `<div class="sheet" style="--cols:${st.cols};--vc:${esc(st.color)}">${list.map((c) => `
        <div class="vcard"><div class="vh">${esc(st.title)}</div>
          ${mode === "same" ? `<div class="lbl">رمز الدخول</div><div class="code">${esc(c.u)}</div>`
            : `<div class="lbl">المستخدم</div><div class="code">${esc(c.u)}</div><div class="lbl">كلمة المرور</div><div class="code">${esc(c.p)}</div>`}
          <div class="vf"><span>${esc(st.validity)}</span><span>${esc(st.price)}</span></div>
          ${st.note ? `<div class="note">${esc(st.note)}</div>` : ""}</div>`).join("")}</div>`;
      $("#sheet").innerHTML = html; $("#print-area").innerHTML = html;
    };
    $("#pv").oninput = draw; draw();
    $("#doprint").onclick = () => { draw(); window.print(); };
  }

  // ---------- routers ----------
  views.routers = async (isTick) => {
    if (isTick && $("#setup")) return;
    view.innerHTML = `
      <div class="card"><h3>ربط راوتر بالموقع</h3>
        <p>كل راوتر يتصل هو بالموقع كل 15 ثانية عبر HTTPS — لا يحتاج IP عام ولا فتح منافذ ولا VPN.</p>
        <form id="setup" class="row">
          <label>معرّف قصير (إنجليزي)<input name="rid" required class="ltr" placeholder="mall222" pattern="[a-z0-9][a-z0-9-]{0,30}"></label>
          <label>نوع User Manager<select name="um"><option value="6">RouterOS 6 — User Manager (ويب)</option><option value="7">RouterOS 7 — User Manager (داخلي، مثل L009)</option></select></label>
          <button class="btn primary">إنشاء أمر التثبيت</button>
        </form>
        <div id="setup-out"></div>
      </div>
      <div class="card"><h3>الراوترات المتصلة</h3><div class="table-wrap"><table>
        <thead><tr><th>المعرّف</th><th>الاسم</th><th>الجهاز</th><th>UM</th><th>آخر اتصال</th><th>من IP</th><th></th></tr></thead>
        <tbody>${S.routers.map((r) => `<tr><td class="ltr">${esc(r.rid)}</td><td><span class="dot ${r.online ? "on" : ""}"></span>${esc(r.identity)}</td>
          <td class="ltr"><small>${esc(r.board)} ${esc(r.version)}</small></td><td>v${esc(r.um)}</td><td>${ago(r.last_seen)}</td><td class="ltr"><small>${esc(r.last_ip)}</small></td>
          <td><button class="btn small" data-sync="${esc(r.rid)}">مزامنة</button> <button class="btn small danger" data-forget="${esc(r.rid)}">إخفاء</button></td></tr>`).join("") || `<tr><td colspan="7" class="muted">لا يوجد بعد</td></tr>`}</tbody></table></div></div>`;
    $("#setup").onsubmit = async (e) => {
      e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
      const r = await run(() => post("/api/setup", { rid: f.rid.trim().toLowerCase(), um: f.um }));
      if (!r) return;
      $("#setup-out").innerHTML = `
        ${r.https ? "" : `<div class="notice">الموقع يعمل الآن بدون HTTPS — هذا مقبول للتجربة المحلية فقط.</div>`}
        <p><b>1.</b> افتح WinBox على الراوتر المطلوب ← New Terminal ← الصق هذا الأمر واضغط Enter:</p>
        <div class="pre" id="cmd">${esc(r.install)}</div>
        <p><button class="btn" id="copy">نسخ الأمر</button></p>
        <p><b>2.</b> خلال 15–30 ثانية يظهر الراوتر في القائمة باسم <b class="ltr">${esc(r.rid)}</b>، وبعد دقيقة تظهر الباقات والمشتركين.</p>
        <p class="muted">لإزالة الربط لاحقاً من الراوتر:</p><div class="pre">${esc(r.uninstall)}</div>
        <p class="muted">المعرّف يجب أن يكون مختلفاً لكل راوتر. لا تشارك أمر التثبيت مع أحد: فيه مفتاح الراوتر.</p>`;
      $("#copy").onclick = () => navigator.clipboard.writeText(r.install).then(() => toast("نُسخ"), () => toast("انسخه يدوياً", true));
    };
    view.querySelectorAll("[data-sync]").forEach((b) => b.onclick = () => run(() => post(`/api/router/${b.dataset.sync}/sync`), "طُلبت المزامنة"));
    view.querySelectorAll("[data-forget]").forEach((b) => b.onclick = async () => {
      if (!confirm("إخفاء هذا الراوتر من القائمة؟ سيظهر من جديد إذا بقي السكربت مثبتاً عليه.")) return;
      if (await run(() => post(`/api/router/${b.dataset.forget}/forget`))) { await refresh(); render(false); }
    });
  };

  // ---------- log ----------
  views.log = async () => {
    view.innerHTML = `<div class="card"><h3>آخر العمليات</h3><div class="table-wrap"><table>
      <thead><tr><th>الوقت</th><th>الراوتر</th><th>العملية</th><th>النتيجة</th></tr></thead>
      <tbody>${S.log.map((l) => `<tr><td>${ago(l.t)}</td><td class="ltr">${esc(l.rid)}</td><td>${esc(l.label)}</td><td>${badge(l.status)}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">لا يوجد</td></tr>`}</tbody></table></div>
      <p class="muted">السجل يُحفظ في ذاكرة الخادم ويُمسح عند إعادة تشغيله.</p></div>`;
  };

  start();
})();
