const STORAGE_KEY = "inkstage:session-key";
export const SESSION_KEY_HEADER = "X-Inkstage-Session-Key";

export function sessionKey() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function saveSessionKey(key: string | null) {
  try {
    if (key === null) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, key);
    return sessionKey() === key;
  } catch {
    return false;
  }
}
