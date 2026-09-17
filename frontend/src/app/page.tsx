import { Workspace } from "@/components/workspace";
import { AuthGate } from "@/components/auth-gate";

export default function Home() {
  return <AuthGate><Workspace /></AuthGate>;
}
