export const credentialKeys = {
  scope: (userId: string) => [userId, "credentials"] as const,
  page: (userId: string, offset: number) =>
    [...credentialKeys.scope(userId), offset] as const,
  presets: (userId: string, locale: string) =>
    [userId, "presets", locale] as const,
};
