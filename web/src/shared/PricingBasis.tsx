import { useContext } from "react";
import { useTranslation } from "react-i18next";
import { PricingDateContext } from "./pricing-date";

export function PricingBasis() {
  const date = useContext(PricingDateContext);
  const { t } = useTranslation();
  return date ? <p>{t("common:officialPricingBasis", { date })}</p> : null;
}
