import { useCallback, useContext } from "react";
import { LanguageContext, translate } from "./language";

// t("text", { name }) in the current language.
export const useT = () => {
  const { lang } = useContext(LanguageContext);
  return useCallback((text, vars) => translate(lang, text, vars), [lang]);
};

export const useLanguage = () => useContext(LanguageContext);
