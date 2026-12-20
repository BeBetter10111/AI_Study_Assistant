import { useCallback, useEffect, useMemo, useState } from "react";
import { LanguageContext, getLanguage, saveLanguage } from "./language";

export default function LanguageProvider({ children }) {
  const [lang, setLangState] = useState(getLanguage);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((next) => {
    saveLanguage(next);
    setLangState(next);
  }, []);

  const value = useMemo(() => ({ lang, setLang }), [lang, setLang]);
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}
