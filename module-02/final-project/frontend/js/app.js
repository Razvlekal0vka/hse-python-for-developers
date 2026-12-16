// Витрина «Отдел снабжения» FolloTeam — одностраничное приложение без сборки.
// Маршруты в hash: #/, #/item/12, #/request, #/cabinet/orders, #/login, #/admin/items …

import { api, ApiError } from "./api.js";
import { renderAdmin } from "./admin.js";

const app = document.getElementById("app");

// ---------- Общее состояние ----------

export const state = {
  me: null, // профиль текущего пользователя
  wish: new Set(), // id позиций в избранном
  cartCount: 0,
  categories: [],
  catalog: { page: 1, category_id: "", search: "", min_price: "", max_price: "", min_rating: "", in_stock: "", sort: "newest" },
};

// ---------- Утилиты ----------

// Экранирование всего, что пришло от пользователя или API (защита от XSS)
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export const code = (id) => `SUP-${String(id).padStart(3, "0")}`;
export const rub = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽`;
const date = (v) => new Date(v + (v.endsWith("Z") ? "" : "Z")).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" });
const stars = (r) => (r == null ? "НЕТ ОЦЕНОК" : "★".repeat(Math.round(r)) + "☆".repeat(5 - Math.round(r)) + ` ${r.toFixed(1)}`);

export function toast(text, isError = false) {
  const el = document.createElement("div");
  el.className = `toast${isError ? " err" : ""}`;
  el.textContent = text;
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), 3800);
}

// Обёртка для действий: показывает ошибку API тостом
export async function act(fn, okText) {
  try {
    const result = await fn();
    if (okText) toast(okText);
    return result;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      toast("Нужно войти в систему", true);
      location.hash = "#/login";
    } else {
      toast(e.message || "Ошибка", true);
    }
    throw e;
  }
}

export function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

// «Рисунок» позиции: код, крупный знак с глитчем и наклонная лента статуса
export function art(p, { big = false, tape = true } = {}) {
  const variant = ["", "dark", "orange"][p.id % 3];
  const glyph = esc(
    p.name
      .split(/\s+/)
      .map((w) => w.replace(/[^\p{L}\p{N}]/gu, ""))
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0])
      .join("")
      .toUpperCase() || ">>",
  );
  let tapeHtml = "";
  if (tape) {
    const [cls, text] = !p.is_active
      ? ["off", "СНЯТО С ВЫДАЧИ"]
      : p.stock === 0
        ? ["off", "НЕТ НА СКЛАДЕ"]
        : p.discount_percent
          ? ["hot", `АКЦИЯ −${p.discount_percent}%`]
          : ["", "ДОСТУПНО К ВЫДАЧЕ"];
    const chunk = `<b>■</b>${text}`.repeat(8);
    tapeHtml = `<div class="tape ${cls}"><span>${chunk}${chunk}</span></div>`;
  }
  return `
    <div class="art ${variant}" ${big ? 'style="aspect-ratio:1/.9"' : ""}>
      <span class="code">${code(p.id)}</span>
      <div class="tags">
        ${p.discount_percent ? `<span class="badge solid">−${p.discount_percent}%</span>` : ""}
        <span class="badge ${p.stock > 0 ? "ok" : "off"}">${p.stock > 0 ? `${p.stock} ШТ` : "НЕТ"}</span>
      </div>
      <div class="glyph"><span data-t="${glyph}">${glyph}</span></div>
      <span class="sub">${esc(p.category.name)}</span>
      ${tapeHtml}
    </div>`;
}

function priceHtml(p) {
  return p.discount_percent
    ? `<span class="price"><s>${rub(p.price)}</s><span class="new">${rub(p.final_price)}</span></span>`
    : `<span class="price">${rub(p.price)}</span>`;
}

function card(p) {
  const on = state.wish.has(p.id);
  return `
    <article class="card">
      <a href="#/item/${p.id}">${art(p)}</a>
      <div class="card-body">
        <a href="#/item/${p.id}"><h3>${esc(p.name)}</h3></a>
        <p>${esc(p.description || "Описание появится после согласования с отделом.")}</p>
        <div class="meta"><span class="stars">${stars(p.rating)}</span><span>${p.reviews_count} отз.</span></div>
        <div class="card-foot">
          ${priceHtml(p)}
          <div style="display:flex;gap:8px">
            <button class="icon-btn ${on ? "on" : ""}" data-wish="${p.id}" title="В избранное">${on ? "♥" : "♡"}</button>
            <button class="btn small" data-add="${p.id}" ${p.stock === 0 ? "disabled" : ""}>В заявку</button>
          </div>
        </div>
      </div>
    </article>`;
}

// ---------- Гостевая заявка (localStorage) ----------
// Без входа заявка копится в браузере: { [id позиции]: количество }.
// Корзина переживает перезагрузку страницы, а после входа или регистрации
// переносится в корзину пользователя на сервере (см. mergeGuestCart).

const GUEST_KEY = "ft-supply-guest-cart";

export const guestCart = {
  read() {
    try {
      const data = JSON.parse(localStorage.getItem(GUEST_KEY)) || {};
      return typeof data === "object" && !Array.isArray(data) ? data : {};
    } catch {
      return {};
    }
  },
  write(items) {
    try {
      if (Object.keys(items).length) localStorage.setItem(GUEST_KEY, JSON.stringify(items));
      else localStorage.removeItem(GUEST_KEY);
    } catch {
      /* приватный режим — без сохранения */
    }
  },
  add(id, qty, stock) {
    const items = this.read();
    const next = (items[id] || 0) + qty;
    if (next > stock) throw new Error(`На складе только ${stock} шт.`);
    items[id] = next;
    this.write(items);
  },
  set(id, qty) {
    const items = this.read();
    if (qty > 0) items[id] = qty;
    else delete items[id];
    this.write(items);
  },
  count() {
    return Object.values(this.read()).reduce((sum, q) => sum + Number(q || 0), 0);
  },
  clear() {
    this.write({});
  },
};

// Перенос гостевой заявки на сервер после входа. Позиции, которых уже нет
// или не хватает на складе, пропускаются — об этом сообщаем пользователю.
async function mergeGuestCart() {
  const items = Object.entries(guestCart.read());
  if (!items.length) return;
  let moved = 0;
  for (const [id, quantity] of items) {
    try {
      await api.post("/cart/items", { product_id: Number(id), quantity: Number(quantity) });
      moved += 1;
    } catch {
      /* позиция снята с выдачи или закончилась */
    }
  }
  guestCart.clear();
  if (moved) toast(`Заявка из браузера перенесена: ${moved} поз.`);
  if (moved < items.length) toast(`Не перенесено позиций: ${items.length - moved} (нет на складе)`, true);
}

// Делегирование кликов «в заявку» и «в избранное» на любой странице
document.addEventListener("click", async (e) => {
  const add = e.target.closest("[data-add]");
  const wish = e.target.closest("[data-wish]");
  if (add) {
    e.preventDefault();
    const qty = Number(add.dataset.qty || 1);
    const id = Number(add.dataset.add);
    if (api.isLoggedIn()) {
      await act(() => api.post("/cart/items", { product_id: id, quantity: qty }), "Добавлено в заявку");
    } else {
      // Гость: проверяем остаток и кладём позицию в localStorage
      const product = await act(() => api.get(`/products/${id}`, null, { auth: false }));
      try {
        guestCart.add(id, qty, product.stock);
        toast("Добавлено в заявку");
      } catch (err) {
        return toast(err.message, true);
      }
    }
    refreshCounter();
  }
  if (wish) {
    e.preventDefault();
    if (!requireAuth()) return;
    const id = Number(wish.dataset.wish);
    if (state.wish.has(id)) {
      await act(() => api.del(`/wishlist/${id}`));
      state.wish.delete(id);
    } else {
      await act(() => api.post("/wishlist", { product_id: id }), "Сохранено в избранное");
      state.wish.add(id);
    }
    wish.classList.toggle("on", state.wish.has(id));
    wish.textContent = state.wish.has(id) ? "♥" : "♡";
  }
});

function requireAuth() {
  if (api.isLoggedIn()) return true;
  toast("Войдите, чтобы сохранять позиции в избранное", true);
  location.hash = `#/login?next=${encodeURIComponent(location.hash)}`;
  return false;
}

// ---------- Сессия и шапка ----------

async function loadSession() {
  state.me = null;
  state.wish = new Set();
  if (api.isLoggedIn()) {
    try {
      state.me = await api.get("/users/me");
      const wl = await api.get("/wishlist", { size: 100 });
      state.wish = new Set(wl.items.map((i) => i.product.id));
      await mergeGuestCart();
    } catch {
      api.forget();
      state.me = null;
    }
  }
  renderHeader();
  await refreshCounter();
}

function renderHeader() {
  const btn = document.getElementById("auth-btn");
  if (state.me) {
    btn.textContent = state.me.login;
    btn.href = "#/cabinet";
  } else {
    btn.textContent = "Войти";
    btn.href = "#/login";
  }
  document.getElementById("nav-admin").classList.toggle("hidden", state.me?.role !== "admin");
}

export async function refreshCounter() {
  state.cartCount = guestCart.count();
  if (state.me) {
    try {
      state.cartCount = (await api.get("/cart", { size: 1 })).total_quantity;
    } catch {
      /* не критично */
    }
  }
  document.getElementById("counter").innerHTML = `SUP · <b>${state.cartCount}</b> в заявке`;
}

// ---------- Витрина ----------

const STEPS = `
  <section class="section">
    <div class="section-head"><h2>Порядок выдачи</h2><a class="btn primary" href="#/request">Собрать заявку</a></div>
    <div class="steps">
      <div><span class="n">01</span><h4>Выберите позицию</h4><p>Код указан на карточке: SUP-001 и далее. Отложите понравившееся в избранное.</p></div>
      <div><span class="n">02</span><h4>Отправьте заявку</h4><p>Укажите контакты и где удобно получить: выставка, фестиваль, мероприятие или доставка.</p></div>
      <div><span class="n">03</span><h4>Получите выдачу</h4><p>Статус заявки виден в кабинете: принята → подтверждена → готова к выдаче → выдана.</p></div>
    </div>
  </section>`;

async function viewHome() {
  const f = state.catalog;
  const [home, cats, page] = await Promise.all([
    api.get("/home", null, { auth: false }),
    api.get("/categories", null, { auth: false }),
    api.get("/products", { ...f, size: 9 }, { auth: false }),
  ]);
  state.categories = cats;
  const recs = state.me ? await api.get("/users/me/recommendations", { limit: 3 }).catch(() => []) : [];

  app.innerHTML = `
    <div class="crumbs"><span>FT-ID/2026 · раздел 05 · снабжение</span><span class="accent">выдача по запросу</span></div>
    <section class="hero">
      <h1>Отдел<br>снабжения</h1>
      <div>
        <p class="lead">Что изготавливает FolloTeam — и что можно у нас получить.</p>
        <p>Мерч, наклейки, платы и сувениры отдела. Партия ограничена: всё, что вы видите, выдаётся по заявке —
        на выставках, фестивалях и мероприятиях команды.</p>
      </div>
    </section>

    ${
      home.promotions.length
        ? `<section class="section" style="padding-top:0">
            <div class="section-head"><h2>Сейчас действует</h2><span class="mono dim">${home.promotions.length} акц.</span></div>
            <div class="promos">${home.promotions
              .map(
                (p) => `<div class="promo">
                  <span class="mono">До ${date(p.ends_at)} · ${p.product_ids.length ? `${p.product_ids.length} поз.` : "весь склад"}</span>
                  <div class="pct">−${p.discount_percent}%</div>
                  <h3>${esc(p.title)}</h3><p>${esc(p.description)}</p></div>`,
              )
              .join("")}</div>
          </section>`
        : ""
    }

    ${
      recs.length
        ? `<section class="section" style="padding-top:0">
            <div class="section-head"><h2>Подобрано для вас</h2><span class="mono dim">по истории просмотров</span></div>
            <div class="grid">${recs.map(card).join("")}</div></section>`
        : ""
    }

    <section class="section" id="catalog" style="padding-top:0">
      <div class="section-head"><h2>Склад</h2><span class="mono dim">${page.total} позиций</span></div>
      <div class="chips">
        <button class="chip ${f.category_id === "" ? "on" : ""}" data-cat="">Все разделы</button>
        ${cats.map((c) => `<button class="chip ${String(f.category_id) === String(c.id) ? "on" : ""}" data-cat="${c.id}">${esc(c.name)}</button>`).join("")}
      </div>
      <form class="filters" id="filters">
        <div class="field"><label>Поиск</label><input class="input" name="search" value="${esc(f.search)}" placeholder="Название позиции"></div>
        <div class="field"><label>Цена от</label><input class="input" name="min_price" type="number" min="0" value="${esc(f.min_price)}"></div>
        <div class="field"><label>Цена до</label><input class="input" name="max_price" type="number" min="0" value="${esc(f.max_price)}"></div>
        <div class="field"><label>Рейтинг от</label>
          <select class="input" name="min_rating">${["", 1, 2, 3, 4, 5].map((r) => `<option value="${r}" ${String(f.min_rating) === String(r) ? "selected" : ""}>${r ? `${r}★` : "любой"}</option>`).join("")}</select></div>
        <div class="field"><label>Сортировка</label>
          <select class="input" name="sort">${[
            ["newest", "Новые"],
            ["price_asc", "Дешевле"],
            ["price_desc", "Дороже"],
            ["rating", "По рейтингу"],
            ["name", "По названию"],
          ].map(([v, t]) => `<option value="${v}" ${f.sort === v ? "selected" : ""}>${t}</option>`).join("")}</select></div>
        <div class="field"><label class="check"><input type="checkbox" name="in_stock" value="true" ${f.in_stock ? "checked" : ""}> В наличии</label>
          <button class="btn primary">Найти</button></div>
      </form>

      ${
        page.items.length
          ? `<div class="grid">${page.items.map(card).join("")}
              ${page.page === page.pages ? `<article class="card ghost"><div class="art"><span class="code">SUP-???</span><div class="plus">+</div></div>
                <div class="card-body"><h3>Следующая позиция</h3><p>Готовится к выдаче. Сведения будут раскрыты после согласования с отделом.</p></div></article>` : ""}
            </div>
            <div class="pager">
              <button class="btn ghost small" data-page="${page.page - 1}" ${page.page <= 1 ? "disabled" : ""}>Назад</button>
              <span class="mono muted">${page.page} / ${page.pages || 1}</span>
              <button class="btn ghost small" data-page="${page.page + 1}" ${page.page >= page.pages ? "disabled" : ""}>Дальше</button>
            </div>`
          : `<div class="empty"><div class="title">Ничего не найдено</div><p>Измените фильтры или загляните позже.</p></div>`
      }
    </section>
    ${STEPS}`;

  const reload = () => viewHome().then(() => document.getElementById("catalog").scrollIntoView());
  app.querySelectorAll("[data-cat]").forEach((b) =>
    b.addEventListener("click", () => {
      Object.assign(f, { category_id: b.dataset.cat, page: 1 });
      reload();
    }),
  );
  app.querySelectorAll("[data-page]").forEach((b) =>
    b.addEventListener("click", () => {
      f.page = Number(b.dataset.page);
      reload();
    }),
  );
  document.getElementById("filters").addEventListener("submit", (e) => {
    e.preventDefault();
    const d = formData(e.target);
    Object.assign(f, { search: d.search, min_price: d.min_price, max_price: d.max_price, min_rating: d.min_rating, sort: d.sort, in_stock: d.in_stock || "", page: 1 });
    act(reload);
  });
}

// ---------- Страница позиции ----------

async function viewItem(id) {
  const p = await api.get(`/products/${id}`, null, { auth: api.isLoggedIn() });
  const reviews = await api.get(`/products/${id}/reviews`, { size: 20 }, { auth: false });
  const mine = state.me && reviews.items.find((r) => r.user_id === state.me.id);
  let qty = 1;

  app.innerHTML = `
    <div class="crumbs"><a href="#/">← Витрина</a><span>${code(p.id)} · ${esc(p.category.name)}</span></div>
    <section class="item">
      ${art(p, { big: true })}
      <div>
        <span class="mono dim">${code(p.id)}</span>
        <h1 class="title" style="font-size:clamp(40px,5vw,64px);margin:8px 0 14px">${esc(p.name)}</h1>
        <p class="muted">${esc(p.description || "Описание появится после согласования с отделом.")}</p>
        <div class="spec">
          <div><span>Раздел</span><span>${esc(p.category.name)}</span></div>
          <div><span>На складе</span><span>${p.stock > 0 ? `${p.stock} шт.` : "нет"}</span></div>
          <div><span>Оценка</span><span class="accent">${stars(p.rating)}</span></div>
          <div><span>Ценность</span>${priceHtml(p)}</div>
        </div>
        <div style="display:flex;gap:12px;margin-top:22px;flex-wrap:wrap">
          <div class="qty"><button id="minus">−</button><span id="q">1</span><button id="plus">+</button></div>
          <button class="btn primary" id="add" data-add="${p.id}" data-qty="1" ${p.stock === 0 ? "disabled" : ""}>Добавить в заявку</button>
          <button class="icon-btn ${state.wish.has(p.id) ? "on" : ""}" data-wish="${p.id}">${state.wish.has(p.id) ? "♥" : "♡"}</button>
        </div>
      </div>
    </section>

    <section class="section">
      <div class="section-head"><h2>Отзывы · ${reviews.total}</h2></div>
      ${
        state.me && !mine
          ? `<form class="review stack" id="review-form">
              <div class="field"><label>Оценка</label><div class="rate">${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-r="${n}">${n}</button>`).join("")}</div></div>
              <div class="field"><label>Отзыв</label><textarea class="input" name="text" maxlength="2000" placeholder="Как вам позиция?"></textarea></div>
              <div><button class="btn primary">Оставить отзыв</button></div>
            </form>`
          : !state.me
            ? `<p class="mono muted"><a class="accent" href="#/login">Войдите</a>, чтобы оставить отзыв.</p>`
            : ""
      }
      <div class="reviews" style="margin-top:14px">
        ${
          reviews.items
            .map(
              (r) => `<div class="review"><header><span class="mono">${esc(r.author)} · <span class="accent">${"★".repeat(r.rating)}</span></span>
                <span class="mono dim">${date(r.created_at)} ${
                  state.me && (r.user_id === state.me.id || state.me.role === "admin")
                    ? `· <a href="#" class="accent" data-del-review="${r.id}">удалить</a>`
                    : ""
                }</span></header><p>${esc(r.text) || "<span class='dim'>Без текста</span>"}</p></div>`,
            )
            .join("") || `<div class="empty">Отзывов пока нет</div>`
        }
      </div>
    </section>`;

  const q = document.getElementById("q");
  const add = document.getElementById("add");
  const setQty = (v) => {
    qty = Math.max(1, Math.min(v, Math.max(p.stock, 1)));
    q.textContent = qty;
    add.dataset.qty = qty;
  };
  document.getElementById("minus").onclick = () => setQty(qty - 1);
  document.getElementById("plus").onclick = () => setQty(qty + 1);

  const form = document.getElementById("review-form");
  if (form) {
    let rating = 0;
    form.querySelectorAll("[data-r]").forEach((b) =>
      b.addEventListener("click", () => {
        rating = Number(b.dataset.r);
        form.querySelectorAll("[data-r]").forEach((x) => x.classList.toggle("on", Number(x.dataset.r) <= rating));
      }),
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!rating) return toast("Поставьте оценку от 1 до 5", true);
      await act(() => api.post(`/products/${p.id}/reviews`, { rating, text: formData(form).text }), "Спасибо за отзыв!");
      viewItem(id);
    });
  }
  app.querySelectorAll("[data-del-review]").forEach((a) =>
    a.addEventListener("click", async (e) => {
      e.preventDefault();
      await act(() => api.del(`/reviews/${a.dataset.delReview}`), "Отзыв удалён");
      viewItem(id);
    }),
  );
}

// ---------- Заявка (корзина + оформление) ----------

async function viewRequest() {
  if (!state.me) return viewGuestRequest();
  const cart = await api.get("/cart", { size: 100 });
  const items = cart.items.items;

  app.innerHTML = `
    <div class="crumbs"><span>FT-REQ · заявка на выдачу</span><span class="accent">${cart.total_quantity} шт.</span></div>
    <section class="hero" style="padding-bottom:28px"><h1 style="font-size:clamp(48px,6vw,88px)">Заявка</h1>
      <p>Соберите позиции и укажите, где удобно получить: на выставке, фестивале или мероприятии команды.</p></section>
    ${
      items.length
        ? `<div class="layout-2">
          <div class="rows">${items
            .map(
              (i) => `<div class="row">
                <div class="thumb">${art(i.product, { tape: false })}</div>
                <div><a href="#/item/${i.product.id}"><h4>${esc(i.product.name)}</h4></a>
                  <span class="mono dim">${code(i.product.id)} · ${rub(i.product.final_price)} / шт.</span></div>
                <div class="qty"><button data-q="${i.product.id}" data-v="${i.quantity - 1}">−</button><span>${i.quantity}</span>
                  <button data-q="${i.product.id}" data-v="${i.quantity + 1}">+</button></div>
                <span class="price row-total">${rub(i.line_total)}</span>
                <button class="icon-btn row-del" data-rm="${i.product.id}" title="Убрать">✕</button>
              </div>`,
            )
            .join("")}
            <div style="padding-top:14px"><button class="btn ghost small" id="clear">Очистить заявку</button></div>
          </div>
          <form class="panel stack" id="order-form">
            <h3>Оформление</h3>
            <div class="sum"><span>Позиций</span><span>${cart.total_quantity}</span></div>
            <div class="sum"><span>Без скидок</span><span>${rub(cart.total_price)}</span></div>
            <div class="sum"><span>Скидка</span><span class="accent">−${rub(cart.total_price - cart.total_discounted)}</span></div>
            <div class="sum total"><span>Итого</span><span>${rub(cart.total_discounted)}</span></div>
            <div class="field"><label>Получатель</label><input class="input" name="recipient_name" required minlength="2" value="${esc(`${state.me.first_name} ${state.me.last_name}`)}"></div>
            <div class="field"><label>Телефон</label><input class="input" name="phone" required placeholder="+7 999 000-00-00"></div>
            <div class="field"><label>Где получить</label><input class="input" name="address" required minlength="5" placeholder="Выставка, мероприятие или адрес доставки"></div>
            <div class="field"><label>Комментарий</label><textarea class="input" name="comment" maxlength="1000" placeholder="Размер, цвет, пожелания"></textarea></div>
            <button class="btn primary">Отправить заявку</button>
          </form>
        </div>`
        : `<div class="empty"><div class="title">Заявка пуста</div><p>Выберите позиции на витрине.</p><a class="btn" href="#/">На витрину</a></div>`
    }
    ${STEPS}`;

  app.querySelectorAll("[data-q]").forEach((b) =>
    b.addEventListener("click", async () => {
      const v = Number(b.dataset.v);
      if (v < 1) await act(() => api.del(`/cart/items/${b.dataset.q}`));
      else await act(() => api.patch(`/cart/items/${b.dataset.q}`, { quantity: v }));
      refreshCounter();
      viewRequest();
    }),
  );
  app.querySelectorAll("[data-rm]").forEach((b) =>
    b.addEventListener("click", async () => {
      await act(() => api.del(`/cart/items/${b.dataset.rm}`));
      refreshCounter();
      viewRequest();
    }),
  );
  document.getElementById("clear")?.addEventListener("click", async () => {
    await act(() => api.del("/cart"), "Заявка очищена");
    refreshCounter();
    viewRequest();
  });
  document.getElementById("order-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const order = await act(() => api.post("/orders", formData(e.target)));
    toast(`Заявка FT-${String(order.id).padStart(4, "0")} отправлена`);
    refreshCounter();
    location.hash = "#/cabinet/orders";
  });
}

// Заявка гостя: позиции из localStorage, цены и остатки берём из API
async function viewGuestRequest() {
  const saved = Object.entries(guestCart.read());
  const loaded = await Promise.all(
    saved.map(([id, quantity]) =>
      api
        .get(`/products/${id}`, null, { auth: false })
        .then((product) => ({ product, quantity: Math.min(Number(quantity), product.stock) }))
        .catch(() => null),
    ),
  );
  // Снятые с выдачи или закончившиеся позиции убираем из сохранённой заявки
  const rows = loaded.filter((r) => r && r.quantity > 0);
  guestCart.write(Object.fromEntries(rows.map((r) => [r.product.id, r.quantity])));
  refreshCounter();

  const qty = rows.reduce((s, r) => s + r.quantity, 0);
  const full = rows.reduce((s, r) => s + r.product.price * r.quantity, 0);
  const total = rows.reduce((s, r) => s + r.product.final_price * r.quantity, 0);

  app.innerHTML = `
    <div class="crumbs"><span>FT-REQ · заявка на выдачу · гость</span><span class="accent">${qty} шт.</span></div>
    <section class="hero" style="padding-bottom:28px"><h1 style="font-size:clamp(48px,6vw,88px)">Заявка</h1>
      <p>Заявка сохраняется в этом браузере. Войдите, чтобы отправить её, — позиции перенесутся в ваш кабинет.</p></section>
    ${
      rows.length
        ? `<div class="layout-2">
          <div class="rows">${rows
            .map(
              ({ product: p, quantity }) => `<div class="row">
                <div class="thumb">${art(p, { tape: false })}</div>
                <div><a href="#/item/${p.id}"><h4>${esc(p.name)}</h4></a>
                  <span class="mono dim">${code(p.id)} · ${rub(p.final_price)} / шт.</span></div>
                <div class="qty"><button data-gq="${p.id}" data-v="${quantity - 1}">−</button><span>${quantity}</span>
                  <button data-gq="${p.id}" data-v="${quantity + 1}" ${quantity >= p.stock ? "disabled" : ""}>+</button></div>
                <span class="price row-total">${rub(p.final_price * quantity)}</span>
                <button class="icon-btn row-del" data-gq="${p.id}" data-v="0" title="Убрать">✕</button>
              </div>`,
            )
            .join("")}
            <div style="padding-top:14px"><button class="btn ghost small" id="guest-clear">Очистить заявку</button></div>
          </div>
          <div class="panel stack">
            <h3>Итого</h3>
            <div class="sum"><span>Позиций</span><span>${qty}</span></div>
            <div class="sum"><span>Без скидок</span><span>${rub(full)}</span></div>
            <div class="sum"><span>Скидка</span><span class="accent">−${rub(full - total)}</span></div>
            <div class="sum total"><span>Итого</span><span>${rub(total)}</span></div>
            <p class="mono muted" style="margin:0">Сохранено в браузере (localStorage)</p>
            <a class="btn primary" href="#/login?next=%23%2Frequest">Войти и оформить</a>
            <a class="btn" href="#/register">Регистрация</a>
          </div>
        </div>`
        : `<div class="empty"><div class="title">Заявка пуста</div><p>Выберите позиции на витрине — вход для этого не нужен.</p><a class="btn" href="#/">На витрину</a></div>`
    }
    ${STEPS}`;

  app.querySelectorAll("[data-gq]").forEach((b) =>
    b.addEventListener("click", () => {
      guestCart.set(b.dataset.gq, Number(b.dataset.v));
      viewGuestRequest();
    }),
  );
  document.getElementById("guest-clear")?.addEventListener("click", () => {
    guestCart.clear();
    toast("Заявка очищена");
    viewGuestRequest();
  });
}

// ---------- Кабинет ----------

export const STATUS = {
  new: ["Принята", ""],
  paid: ["Подтверждена", "ok"],
  shipped: ["Готова к выдаче", "solid"],
  delivered: ["Выдана", "ok"],
  cancelled: ["Отменена", "off"],
};

export function orderHtml(o, { admin = false } = {}) {
  const [label, cls] = STATUS[o.status];
  return `<div class="order">
    <header><span class="mono">FT-${String(o.id).padStart(4, "0")} · ${date(o.created_at)}${admin ? ` · пользователь #${o.user_id}` : ""}</span>
      <span class="badge ${cls}">${label}</span></header>
    <div class="lines">${o.items.map((i) => `<div><span>${code(i.product_id)} · ${esc(i.product_name)} × ${i.quantity}</span><span>${rub(i.line_total)}</span></div>`).join("")}</div>
    <footer><span class="mono muted">${esc(o.recipient_name)} · ${esc(o.phone)} · ${esc(o.address)}</span>
      <span style="display:flex;gap:10px;align-items:center"><span class="price">${rub(o.total)}</span>
      ${!admin && o.status === "new" ? `<button class="btn small ghost" data-cancel="${o.id}">Отменить</button>` : ""}
      ${admin ? `<span data-status-slot="${o.id}"></span>` : ""}</span></footer>
  </div>`;
}

async function viewCabinet(tab = "pass") {
  if (!state.me) return needLogin("Кабинет");
  const tabs = [
    ["pass", "Пропуск"],
    ["orders", "Мои заявки"],
    ["wishlist", "Избранное"],
    ["history", "История"],
    ["recs", "Рекомендации"],
  ];
  const head = `
    <div class="crumbs"><span>FT-ID/2026 · личный кабинет</span><span class="accent">${esc(state.me.login)}</span></div>
    <section class="hero" style="padding-bottom:24px"><h1 style="font-size:clamp(48px,6vw,88px)">Кабинет</h1><p>Заявки, избранное, история просмотров и персональные рекомендации.</p></section>
    <nav class="tabs">${tabs.map(([k, t]) => `<a href="#/cabinet/${k}" class="${k === tab ? "on" : ""}">${t}</a>`).join("")}</nav>`;

  let body = "";
  if (tab === "pass") {
    const m = state.me;
    body = `
      <div class="pass">
        <div class="ph">${esc(m.first_name[0] || "")}${esc(m.last_name[0] || "")}</div>
        <div><span class="mono">Пропуск · допуск ${m.role === "admin" ? "01 · склад" : "03 · выдача"}</span>
          <h3>${esc(m.first_name)} ${esc(m.last_name)}</h3>
          <div class="mono">Логин: ${esc(m.login)}</div><div class="mono">Email: ${esc(m.email)}</div>
          <div class="mono">С нами с ${date(m.created_at)}</div></div>
      </div>
      <div class="layout-2" style="margin-top:28px;grid-template-columns:1fr 1fr">
        <form class="panel stack" id="profile" style="position:static"><h3>Данные</h3>
          <div class="field"><label>Имя</label><input class="input" name="first_name" value="${esc(m.first_name)}" required></div>
          <div class="field"><label>Фамилия</label><input class="input" name="last_name" value="${esc(m.last_name)}" required></div>
          <div class="field"><label>Email</label><input class="input" type="email" name="email" value="${esc(m.email)}" required></div>
          <button class="btn">Сохранить</button></form>
        <form class="panel stack" id="password" style="position:static"><h3>Смена пароля</h3>
          <div class="field"><label>Текущий пароль</label><input class="input" type="password" name="old_password" required></div>
          <div class="field"><label>Новый пароль (от 8 символов)</label><input class="input" type="password" name="new_password" minlength="8" required></div>
          <button class="btn">Сменить</button>
          <button class="btn ghost" type="button" id="logout">Выйти из системы</button></form>
      </div>`;
  } else if (tab === "orders") {
    const orders = await api.get("/orders", { size: 50 });
    body = orders.items.length ? orders.items.map((o) => orderHtml(o)).join("") : `<div class="empty"><div class="title">Заявок пока нет</div><a class="btn" href="#/">На витрину</a></div>`;
  } else if (tab === "wishlist") {
    const wl = await api.get("/wishlist", { size: 100 });
    body = wl.items.length
      ? `<div class="grid">${wl.items.map((i) => card(i.product)).join("")}</div>`
      : `<div class="empty"><div class="title">Избранное пусто</div><p>Нажмите ♡ на карточке позиции.</p></div>`;
  } else if (tab === "history") {
    const h = await api.get("/users/me/history", { size: 30 });
    body = h.items.length
      ? `<div style="margin-bottom:16px"><button class="btn ghost small" id="clear-history">Очистить историю</button></div>
         <div class="rows">${h.items.map((v) => `<div class="row" style="grid-template-columns:84px 1fr auto">
            <div class="thumb">${art(v.product, { tape: false })}</div>
            <div><a href="#/item/${v.product.id}"><h4>${esc(v.product.name)}</h4></a><span class="mono dim">${code(v.product.id)}</span></div>
            <span class="mono dim">${date(v.viewed_at)}</span></div>`).join("")}</div>`
      : `<div class="empty"><div class="title">История пуста</div><p>Здесь появятся позиции, которые вы открывали.</p></div>`;
  } else if (tab === "recs") {
    const recs = await api.get("/users/me/recommendations", { limit: 9 });
    body = `<p class="mono muted" style="margin-top:0">Подбор по разделам, которые вы смотрели чаще всего, — недавние просмотры весят больше.</p>
      <div class="grid">${recs.map(card).join("")}</div>`;
  }
  app.innerHTML = head + body;

  document.getElementById("profile")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    state.me = await act(() => api.patch("/users/me", formData(e.target)), "Данные сохранены");
    viewCabinet("pass");
  });
  document.getElementById("password")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    await act(() => api.post("/auth/change-password", formData(e.target)), "Пароль изменён — войдите снова");
    api.forget();
    await loadSession();
    location.hash = "#/login";
  });
  document.getElementById("logout")?.addEventListener("click", async () => {
    await api.logout();
    await loadSession();
    toast("Вы вышли из системы");
    location.hash = "#/";
  });
  document.getElementById("clear-history")?.addEventListener("click", async () => {
    await act(() => api.del("/users/me/history"), "История очищена");
    viewCabinet("history");
  });
  app.querySelectorAll("[data-cancel]").forEach((b) =>
    b.addEventListener("click", async () => {
      await act(() => api.post(`/orders/${b.dataset.cancel}/cancel`), "Заявка отменена");
      viewCabinet("orders");
    }),
  );
}

function needLogin(what) {
  app.innerHTML = `<div class="crumbs"><span>FT-ACCESS · ${esc(what)}</span><span class="accent">access denied</span></div>
    <div class="empty" style="margin-top:40px"><div class="title">Нужен пропуск</div><p>Войдите или зарегистрируйтесь, чтобы продолжить.</p>
    <a class="btn primary" href="#/login?next=${encodeURIComponent(location.hash)}">Войти</a> <a class="btn" href="#/register">Регистрация</a></div>`;
}

// ---------- Вход и регистрация ----------

function viewLogin(params) {
  app.innerHTML = `
    <div class="auth">
      <span class="mono dim">FT-ACCESS · проверка допуска</span>
      <h1 class="title">Вход</h1>
      <form class="stack" id="login" style="margin-top:18px">
        <div class="field"><label>Логин</label><input class="input" name="login" required autocomplete="username"></div>
        <div class="field"><label>Пароль</label><input class="input" type="password" name="password" required autocomplete="current-password"></div>
        <button class="btn primary">Войти</button>
        <p class="mono muted" style="margin:0">Нет пропуска? <a class="accent" href="#/register">Регистрация</a></p>
      </form>
    </div>`;
  document.getElementById("login").addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    await act(() => api.login(d.login, d.password));
    await loadSession();
    toast(`Допуск выдан: ${state.me.login}`);
    location.hash = params.get("next") || "#/";
  });
}

function viewRegister() {
  app.innerHTML = `
    <div class="auth">
      <span class="mono dim">FT-ACCESS · оформление пропуска</span>
      <h1 class="title">Регистрация</h1>
      <form class="stack" id="register" style="margin-top:18px">
        <div class="field"><label>Имя</label><input class="input" name="first_name" required></div>
        <div class="field"><label>Фамилия</label><input class="input" name="last_name" required></div>
        <div class="field"><label>Логин (латиница, цифры, _ . -)</label><input class="input" name="login" required minlength="3" pattern="[A-Za-z0-9_.\\-]+"></div>
        <div class="field"><label>Email</label><input class="input" type="email" name="email" required></div>
        <div class="field"><label>Пароль (от 8 символов)</label><input class="input" type="password" name="password" required minlength="8"></div>
        <button class="btn primary">Получить пропуск</button>
        <p class="mono muted" style="margin:0">Уже есть? <a class="accent" href="#/login">Войти</a></p>
      </form>
    </div>`;
  document.getElementById("register").addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    await act(() => api.post("/auth/register", d, { auth: false }));
    await act(() => api.login(d.login, d.password));
    await loadSession();
    toast("Пропуск оформлен. Добро пожаловать!");
    location.hash = state.cartCount ? "#/request" : "#/";
  });
}

// ---------- Маршрутизатор ----------

async function route() {
  const [path, query = ""] = location.hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  const params = new URLSearchParams(query);
  const name = parts[0] || "home";

  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.route === name));
  app.innerHTML = `<div class="loader">ЗАГРУЗКА</div>`;
  try {
    if (name === "home") await viewHome();
    else if (name === "item") await viewItem(Number(parts[1]));
    else if (name === "request") await viewRequest();
    else if (name === "cabinet") await viewCabinet(parts[1]);
    else if (name === "login") viewLogin(params);
    else if (name === "register") viewRegister();
    else if (name === "admin") await renderAdmin(app, parts[1] || "items");
    else throw new ApiError(404, "Раздел не найден");
  } catch (e) {
    app.innerHTML = `<div class="crumbs"><span>FT-ERROR · ${e.status || ""}</span><span class="accent">сбой</span></div>
      <div class="empty" style="margin-top:40px"><div class="title">${e.status === 404 ? "Не найдено" : "Что-то пошло не так"}</div>
      <p>${esc(e.message)}</p><a class="btn" href="#/">На витрину</a></div>`;
  }
  if (!params.has("keep")) window.scrollTo(0, 0);
}

window.addEventListener("hashchange", route);
loadSession().then(route);
