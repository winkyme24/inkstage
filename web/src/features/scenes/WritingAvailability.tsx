import { useTranslation } from "react-i18next";
import styles from "./Scenes.module.css";

export function WritingAvailability() {
  const { t } = useTranslation();
  return (
    <p className={styles.writingAvailability}>
      {t("scenes:modelWritingLater")}
    </p>
  );
}
