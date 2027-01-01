import { WifiOff } from "lucide-react";
import { useEffect, useState } from "react";

import { useLive, type MessageLog as Log, type Order } from "./api";
import { MessageLog } from "./MessageLog";
import { CrashGuard } from "./ui";
import { Worklist } from "./Worklist";

/** The address holds the open tab and row, e.g. #/messages/12, so a link or the Back button works. */
function useRoute() {
  const read = () => {
    const [, page, id] = location.hash.split("/");
    return { page: page === "messages" ? "messages" : "worklist", id: id ? Number(id) : null };
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => setRoute(read());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function App() {
  const { page, id } = useRoute();
  const orders = useLive<Order[]>("/api/orders");
  const summary = useLive<Log>("/api/messages?limit=0");
  const toFix = summary.data?.toFix ?? 0;

  return (
    <>
      <header className="top">
        <strong className="brand">SuperPACS</strong>
        <nav aria-label="Screens">
          <a href="#/worklist" aria-current={page === "worklist" ? "page" : undefined}>Worklist</a>
          <a href="#/messages" aria-current={page === "messages" ? "page" : undefined}>
            Message log
            {toFix > 0 && <span className="count" title={`${toFix} to fix`}>{toFix}</span>}
          </a>
        </nav>
      </header>
      {orders.offline && (
        <p className="offline" role="alert">
          <WifiOff size={16} aria-hidden /> Can't reach the server. Trying again.
        </p>
      )}
      <main>
        <CrashGuard key={page}>
          {page === "worklist" ? <Worklist orders={orders.data} openId={id} refresh={orders.refresh} /> : <MessageLog openId={id} refreshCount={summary.refresh} />}
        </CrashGuard>
      </main>
    </>
  );
}
