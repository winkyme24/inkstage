export type FeatureAccess = "allowed" | "trial" | "locked";

const registeredFeatures: Readonly<Partial<Record<string, FeatureAccess>>> =
  Object.freeze({});

export function useFeatures() {
  return registeredFeatures;
}
