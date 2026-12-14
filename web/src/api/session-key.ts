const STORAGE_KEY = "inkstage:session-key";
export const SESSION_KEY_HEADER = "X-Inkstage-Session-Key";

export type SessionKeyStorage = {
  read: () => string | null;
  write: (key: string | null) => boolean;
};

let storage: SessionKeyStorage = { read: readLocalKey, write: writeLocalKey };

export function setSessionKeyStorage(store: SessionKeyStorage) {
  storage = store;
}

export function sessionKey() {
  return storage.read();
}

export function saveSessionKey(key: string | null) {
  return storage.write(key);
}

function readLocalKey() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeLocalKey(key: string | null) {
  try {
    if (key === null) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, key);
    return readLocalKey() === key;
  } catch {
    return false;
  }
}
