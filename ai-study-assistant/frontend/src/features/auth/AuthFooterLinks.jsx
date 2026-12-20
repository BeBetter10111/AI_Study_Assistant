import { authStyles as styles } from "./authStyles";

import { useT } from "../../i18n/useT";
export default function AuthFooterLinks({ onGoLogin, onGoSignup }) {
  const t = useT();
  return (
    <p style={styles.switchText}>
      <button type="button" style={styles.switchLink} onClick={onGoLogin}>
        {t("Login")}
      </button>{" "}
      {t("or")}{" "}
      <button type="button" style={styles.switchLink} onClick={onGoSignup}>
        {t("Sign up")}
      </button>
    </p>
  );
}
