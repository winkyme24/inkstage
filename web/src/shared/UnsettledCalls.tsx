import { useTranslation } from "react-i18next";

export function UnsettledCalls({ count = 0 }: { count?: number | undefined }) {
  const { t, i18n } = useTranslation();
  if (count <= 0) return null;
  return t("common:unsettledCalls", {
    count,
    calls: new Intl.NumberFormat(i18n.language).format(count),
  });
}
