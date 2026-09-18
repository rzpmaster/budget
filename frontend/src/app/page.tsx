import { Workspace } from "@/components/workspace";
import { AuthGate } from "@/components/auth-gate";
import { I18nProvider } from "@/i18n";

export default function Home() {
  return <I18nProvider><AuthGate><Workspace /></AuthGate></I18nProvider>;
}
