import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Login, whoAmI, type Me } from "./Account";
import { App } from "./App";
import "./styles.css";

/** On a multi-user server nothing is shown before the user has logged in; elsewhere the app starts at once. */
function Root() {
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => { void whoAmI().then(setMe); }, []);
  if (!me) return null;
  if (me.enabled && !me.user) return <Login minPassword={me.min_password ?? 8} />;
  return <App me={me} />;
}

createRoot(document.getElementById("root")!).render(<Root />);
