// Клиент REST API бэкенда (/api/v1).
// Хранит пару токенов в localStorage и сам обновляет access-токен по refresh-токену.

const BASE = "/api/v1";
const KEY = "ft-supply-tokens";

function loadTokens() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || null;
  } catch {
    return null;
  }
}

let tokens = loadTokens();

function saveTokens(value) {
  tokens = value;
  try {
    if (value) localStorage.setItem(KEY, JSON.stringify(value));
    else localStorage.removeItem(KEY);
  } catch {
    /* приватный режим — токены живут только в памяти */
  }
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : formatValidation(detail));
    this.status = status;
  }
}

// Ошибки валидации FastAPI (422) -> понятный текст
function formatValidation(detail) {
  if (!Array.isArray(detail)) return "Ошибка запроса";
  return detail
    .map((e) => {
      const field = (e.loc || []).filter((p) => p !== "body" && p !== "query").join(".");
      return field ? `${field}: ${e.msg}` : e.msg;
    })
    .join("; ");
}

let refreshing = null;

async function refreshTokens() {
  if (!tokens?.refresh_token) return false;
  // Один refresh на все параллельные запросы
  refreshing ??= fetch(`${BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: tokens.refresh_token }),
  })
    .then(async (r) => {
      if (!r.ok) throw new Error("refresh failed");
      saveTokens(await r.json());
      return true;
    })
    .catch(() => {
      saveTokens(null);
      return false;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export async function request(method, path, { body, query, auth = true } = {}) {
  const url = new URL(BASE + path, location.origin);
  for (const [k, v] of Object.entries(query || {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v);
  }

  const send = () => {
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (auth && tokens?.access_token) headers.Authorization = `Bearer ${tokens.access_token}`;
    return fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  };

  let response = await send();
  if (response.status === 401 && auth && tokens && (await refreshTokens())) {
    response = await send();
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? response.statusText);
  return data;
}

export const api = {
  get: (path, query, opts) => request("GET", path, { query, ...opts }),
  post: (path, body, opts) => request("POST", path, { body, ...opts }),
  patch: (path, body) => request("PATCH", path, { body }),
  del: (path) => request("DELETE", path),

  isLoggedIn: () => Boolean(tokens?.access_token),

  async login(login, password) {
    saveTokens(await request("POST", "/auth/login", { body: { login, password }, auth: false }));
  },

  async logout() {
    if (tokens?.refresh_token) {
      await request("POST", "/auth/logout", {
        body: { refresh_token: tokens.refresh_token },
        auth: false,
      }).catch(() => {});
    }
    saveTokens(null);
  },

  forget: () => saveTokens(null),
};
