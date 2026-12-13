function storageKey(userId: string) {
  return `inkstage:last-project:${userId}`;
}

export function lastOpenedProject(userId: string) {
  try {
    return localStorage.getItem(storageKey(userId));
  } catch {
    return null;
  }
}

export function rememberProject(userId: string, projectId: string) {
  try {
    localStorage.setItem(storageKey(userId), projectId);
  } catch {
    // Navigation still works when storage is unavailable.
  }
}

export function forgetProject(userId: string, projectId: string) {
  try {
    if (lastOpenedProject(userId) === projectId)
      localStorage.removeItem(storageKey(userId));
  } catch {
    // Storage can be unavailable even after a project was opened.
  }
}

export function projectPath(projectId: string) {
  return `/p/${encodeURIComponent(projectId)}`;
}
