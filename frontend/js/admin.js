// Раздел «Склад» — панель администратора: позиции, разделы, заявки, акции, пользователи.

import { api } from "./api.js";
import { state, esc, code, rub, act, formData, orderHtml, STATUS, toast } from "./app.js";

// Допустимые переходы статуса (как TRANSITIONS на бэкенде)
const NEXT = {
  new: ["paid", "cancelled"],
  paid: ["shipped", "cancelled"],
  shipped: ["delivered"],
  delivered: [],
  cancelled: [],
};

const TABS = [
  ["items", "Позиции"],
  ["categories", "Разделы"],
  ["orders", "Заявки"],
  ["promos", "Акции"],
  ["users", "Пропуска"],
];

// datetime-local <-> ISO (UTC)
const toLocal = (iso) => {
  const d = new Date(iso + (iso.endsWith("Z") ? "" : "Z"));
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocal = (v) => new Date(v).toISOString();

export async function renderAdmin(app, tab) {
  if (state.me?.role !== "admin") {
    app.innerHTML = `<div class="crumbs"><span>FT-ACCESS · склад</span><span class="accent">access denied</span></div>
      <div class="empty" style="margin-top:40px"><div class="title">Допуск 01 обязателен</div>
      <p>Раздел доступен только администратору.</p><a class="btn" href="#/login">Войти</a></div>`;
    return;
  }
  const head = `
    <div class="crumbs"><span>FT-ID/2026 · склад · допуск 01</span><span class="accent">администратор</span></div>
    <section class="hero" style="padding-bottom:24px"><h1 style="font-size:clamp(48px,6vw,88px)">Склад</h1>
      <p>Управление позициями, разделами, акциями и выдачей заявок.</p></section>
    <nav class="tabs">${TABS.map(([k, t]) => `<a href="#/admin/${k}" class="${k === tab ? "on" : ""}">${t}</a>`).join("")}</nav>`;
  const views = { items, categories, orders, promos, users };
  await (views[tab] || items)(app, head);
}

// ---------- Позиции ----------

async function items(app, head) {
  const [cats, page] = await Promise.all([api.get("/categories"), api.get("/products", { size: 100, sort: "newest" })]);
  const options = (sel) => cats.map((c) => `<option value="${c.id}" ${c.id === sel ? "selected" : ""}>${esc(c.name)}</option>`).join("");

  app.innerHTML = `${head}
    <div class="layout-2">
      <div style="overflow-x:auto"><table class="list">
        <thead><tr><th>Код</th><th>Название</th><th>Раздел</th><th>Цена</th><th>Склад</th><th>Оценка</th><th></th></tr></thead>
        <tbody>${page.items
          .map(
            (p) => `<tr><td class="mono">${code(p.id)}</td><td><a href="#/item/${p.id}">${esc(p.name)}</a></td>
              <td>${esc(p.category.name)}</td><td class="mono">${rub(p.price)}${p.discount_percent ? ` <span class="accent">−${p.discount_percent}%</span>` : ""}</td>
              <td class="mono">${p.stock}</td><td class="mono">${p.rating ?? "—"}</td>
              <td style="white-space:nowrap"><button class="btn small ghost" data-edit="${p.id}">Изм.</button>
              <button class="btn small ghost" data-del="${p.id}">Снять</button></td></tr>`,
          )
          .join("")}</tbody></table></div>
      <form class="panel stack" id="item-form">
        <h3 id="item-title">Новая позиция</h3>
        <input type="hidden" name="id">
        <div class="field"><label>Название</label><input class="input" name="name" required maxlength="200"></div>
        <div class="field"><label>Описание</label><textarea class="input" name="description" maxlength="5000"></textarea></div>
        <div class="field"><label>Цена, ₽</label><input class="input" name="price" type="number" step="0.01" min="0.01" required></div>
        <div class="field"><label>На складе, шт.</label><input class="input" name="stock" type="number" min="0" value="0" required></div>
        <div class="field"><label>Раздел</label><select class="input" name="category_id" required>${options()}</select></div>
        <button class="btn primary">Сохранить</button>
        <button class="btn ghost" type="button" id="item-reset">Очистить форму</button>
      </form>
    </div>`;

  const form = document.getElementById("item-form");
  const reset = () => {
    form.reset();
    form.id.value = "";
    document.getElementById("item-title").textContent = "Новая позиция";
  };
  document.getElementById("item-reset").onclick = reset;
  app.querySelectorAll("[data-edit]").forEach((b) =>
    b.addEventListener("click", () => {
      const p = page.items.find((x) => x.id === Number(b.dataset.edit));
      form.id.value = p.id;
      form.name.value = p.name;
      form.description.value = p.description;
      form.price.value = p.price;
      form.stock.value = p.stock;
      form.category_id.value = p.category.id;
      document.getElementById("item-title").textContent = `Правка ${code(p.id)}`;
      form.scrollIntoView({ behavior: "smooth" });
    }),
  );
  app.querySelectorAll("[data-del]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm(`Снять ${code(b.dataset.del)} с выдачи? Позиция пропадёт из витрины, заявок и избранного.`)) return;
      await act(() => api.del(`/products/${b.dataset.del}`), "Позиция снята с выдачи");
      items(app, head);
    }),
  );
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = formData(form);
    const body = { name: d.name, description: d.description, price: d.price, stock: Number(d.stock), category_id: Number(d.category_id) };
    if (d.id) await act(() => api.patch(`/products/${d.id}`, body), "Позиция обновлена");
    else await act(() => api.post("/products", body), "Позиция добавлена");
    items(app, head);
  });
}

// ---------- Разделы ----------

async function categories(app, head) {
  const cats = await api.get("/categories");
  app.innerHTML = `${head}
    <div class="layout-2">
      <table class="list"><thead><tr><th>ID</th><th>Название</th><th></th></tr></thead>
        <tbody>${cats
          .map(
            (c) => `<tr><td class="mono">${c.id}</td><td><input class="input" value="${esc(c.name)}" data-name="${c.id}" style="height:34px"></td>
              <td style="white-space:nowrap"><button class="btn small ghost" data-save="${c.id}">Сохр.</button>
              <button class="btn small ghost" data-del="${c.id}">Удал.</button></td></tr>`,
          )
          .join("")}</tbody></table>
      <form class="panel stack" id="cat-form"><h3>Новый раздел</h3>
        <div class="field"><label>Название</label><input class="input" name="name" required maxlength="100"></div>
        <button class="btn primary">Добавить</button>
        <p class="mono dim" style="margin:0">Раздел с позициями удалить нельзя — сначала перенесите их.</p></form>
    </div>`;
  app.querySelectorAll("[data-save]").forEach((b) =>
    b.addEventListener("click", async () => {
      const name = app.querySelector(`[data-name="${b.dataset.save}"]`).value;
      await act(() => api.patch(`/categories/${b.dataset.save}`, { name }), "Раздел переименован");
    }),
  );
  app.querySelectorAll("[data-del]").forEach((b) =>
    b.addEventListener("click", async () => {
      await act(() => api.del(`/categories/${b.dataset.del}`), "Раздел удалён");
      categories(app, head);
    }),
  );
  document.getElementById("cat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await act(() => api.post("/categories", formData(e.target)), "Раздел добавлен");
    categories(app, head);
  });
}

// ---------- Заявки ----------

async function orders(app, head, status = "") {
  const page = await api.get("/orders", { size: 100, status });
  app.innerHTML = `${head}
    <div class="chips">
      <button class="chip ${status === "" ? "on" : ""}" data-f="">Все</button>
      ${Object.entries(STATUS).map(([k, [t]]) => `<button class="chip ${status === k ? "on" : ""}" data-f="${k}">${t}</button>`).join("")}
    </div>
    ${page.items.length ? page.items.map((o) => orderHtml(o, { admin: true })).join("") : `<div class="empty">Заявок нет</div>`}`;

  for (const o of page.items) {
    const slot = app.querySelector(`[data-status-slot="${o.id}"]`);
    if (!NEXT[o.status].length) continue;
    slot.innerHTML = NEXT[o.status].map((s) => `<button class="btn small ${s === "cancelled" ? "ghost" : ""}" data-to="${s}">${STATUS[s][0]}</button>`).join(" ");
    slot.querySelectorAll("[data-to]").forEach((b) =>
      b.addEventListener("click", async () => {
        await act(() => api.patch(`/orders/${o.id}/status`, { status: b.dataset.to }), `Статус: ${STATUS[b.dataset.to][0]}`);
        orders(app, head, status);
      }),
    );
  }
  app.querySelectorAll("[data-f]").forEach((b) => b.addEventListener("click", () => orders(app, head, b.dataset.f)));
}

// ---------- Акции ----------

async function promos(app, head) {
  const [page, products] = await Promise.all([api.get("/promotions/all", { size: 100 }), api.get("/products", { size: 100 })]);
  const now = new Date();
  const week = new Date(now.getTime() + 7 * 864e5);
  app.innerHTML = `${head}
    <div class="layout-2">
      <div>${
        page.items
          .map(
            (p) => `<div class="order"><header><span class="mono">#${p.id} · ${esc(p.title)} · −${p.discount_percent}%</span>
              <span class="badge ${p.is_active ? "ok" : "off"}">${p.is_active ? "Действует" : "Не активна"}</span></header>
              <div class="lines"><div><span>${toLocal(p.starts_at).replace("T", " ")} → ${toLocal(p.ends_at).replace("T", " ")}</span>
              <span>${p.product_ids.length ? p.product_ids.map(code).join(", ") : "весь склад"}</span></div></div>
              <footer><span class="mono muted">${esc(p.description)}</span><button class="btn small ghost" data-del="${p.id}">Удалить</button></footer></div>`,
          )
          .join("") || `<div class="empty">Акций нет</div>`
      }</div>
      <form class="panel stack" id="promo-form"><h3>Новая акция</h3>
        <div class="field"><label>Название</label><input class="input" name="title" required maxlength="200"></div>
        <div class="field"><label>Описание</label><textarea class="input" name="description" maxlength="2000"></textarea></div>
        <div class="field"><label>Скидка, % (1–90)</label><input class="input" name="discount_percent" type="number" min="1" max="90" required></div>
        <div class="field"><label>Начало</label><input class="input" name="starts_at" type="datetime-local" required value="${toLocal(now.toISOString())}"></div>
        <div class="field"><label>Окончание</label><input class="input" name="ends_at" type="datetime-local" required value="${toLocal(week.toISOString())}"></div>
        <div class="field"><label>Позиции (пусто — весь склад)</label>
          <select class="input" name="product_ids" multiple style="height:140px">${products.items.map((p) => `<option value="${p.id}">${code(p.id)} · ${esc(p.name)}</option>`).join("")}</select></div>
        <button class="btn primary">Запустить</button></form>
    </div>`;
  app.querySelectorAll("[data-del]").forEach((b) =>
    b.addEventListener("click", async () => {
      await act(() => api.del(`/promotions/${b.dataset.del}`), "Акция удалена");
      promos(app, head);
    }),
  );
  document.getElementById("promo-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const body = {
      title: f.title.value,
      description: f.description.value,
      discount_percent: Number(f.discount_percent.value),
      starts_at: fromLocal(f.starts_at.value),
      ends_at: fromLocal(f.ends_at.value),
      product_ids: [...f.product_ids.selectedOptions].map((o) => Number(o.value)),
    };
    await act(() => api.post("/promotions", body), "Акция запущена");
    promos(app, head);
  });
}

// ---------- Пользователи ----------

async function users(app, head) {
  const page = await api.get("/users", { size: 100 });
  app.innerHTML = `${head}
    <table class="list"><thead><tr><th>ID</th><th>Логин</th><th>Имя</th><th>Email</th><th>Допуск</th></tr></thead>
      <tbody>${page.items
        .map(
          (u) => `<tr><td class="mono">${u.id}</td><td class="mono">${esc(u.login)}</td><td>${esc(u.first_name)} ${esc(u.last_name)}</td>
            <td>${esc(u.email)}</td><td><select class="input" data-role="${u.id}" style="height:34px;width:auto" ${u.id === state.me.id ? "disabled" : ""}>
              <option value="user" ${u.role === "user" ? "selected" : ""}>03 · пользователь</option>
              <option value="admin" ${u.role === "admin" ? "selected" : ""}>01 · администратор</option></select></td></tr>`,
        )
        .join("")}</tbody></table>`;
  app.querySelectorAll("[data-role]").forEach((s) =>
    s.addEventListener("change", async () => {
      await act(() => api.patch(`/users/${s.dataset.role}/role`, { role: s.value }), "Допуск изменён").catch(() => users(app, head));
    }),
  );
  if (!page.items.length) toast("Пользователей нет");
}
