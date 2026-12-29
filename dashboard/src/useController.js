import { useCallback, useEffect, useRef, useState } from "react";
import { requestId } from "./protocol.js";

// One same-origin connection to PiVAC. The browser never contacts a node.
export function useController() {
  const [status, setStatus] = useState(null);
  const [frame, setFrame] = useState(null);
  const [connection, setConnection] = useState("connecting");
  const [lastMessage, setLastMessage] = useState(0);
  const [notice, setNotice] = useState(null);
  const [pending, setPending] = useState({});
  const socket = useRef(null);
  const requests = useRef(new Map());
  const clearRequest = useCallback((id) => {
    const request = requests.current.get(id);
    if (!request) return;
    clearTimeout(request.timer);
    requests.current.delete(id);
    setPending((old) => {
      const next = { ...old };
      delete next[request.nodeId];
      return next;
    });
  }, []);

  useEffect(() => {
    let active = true,
      retry,
      attempt = 0;
    function connect() {
      if (!active) return;
      setConnection(attempt ? "reconnecting" : "connecting");
      const ws = new WebSocket(
        `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws`,
      );
      socket.current = ws;
      ws.onopen = () => {
        if (active) {
          attempt = 0;
          setConnection("connected");
        }
      };
      ws.onmessage = (event) => {
        if (!active) return;
        try {
          const message = JSON.parse(event.data);
          if (message.status)
            setStatus((previous) =>
              !previous || message.status.server_time >= previous.server_time
                ? message.status
                : previous,
            );
          if (message.type === "tft_frame") setFrame(message.frame);
          setLastMessage(Date.now());
          if (message.type === "ack" || message.type === "error") {
            clearRequest(message.request_id);
            setNotice({
              kind: message.type === "ack" ? "success" : "error",
              text:
                message.type === "ack"
                  ? "Controller acknowledged. Output state updated."
                  : message.message,
            });
          }
        } catch {
          setNotice({
            kind: "error",
            text: "Invalid controller message. Waiting for the next update.",
          });
        }
      };
      ws.onerror = () => ws.close();
      ws.onclose = () => {
        if (!active) return;
        setConnection("reconnecting");
        if (requests.current.size)
          setNotice({
            kind: "error",
            text: "Connection lost before acknowledgment. Check the restored state before retrying.",
          });
        for (const id of [...requests.current.keys()]) clearRequest(id);
        retry = setTimeout(connect, Math.min(1000 * 2 ** attempt++, 10000));
      };
    }
    connect();
    return () => {
      active = false;
      clearTimeout(retry);
      socket.current?.close();
      for (const request of requests.current.values())
        clearTimeout(request.timer);
      requests.current.clear();
    };
  }, [clearRequest]);

  const send = useCallback(
    (command) => {
      if (socket.current?.readyState !== WebSocket.OPEN) {
        setNotice({
          kind: "error",
          text: "Controller disconnected. Controls are unavailable until the connection returns.",
        });
        return;
      }
      if (
        [...requests.current.values()].some(
          (request) => request.nodeId === command.node_id,
        )
      )
        return;
      const id = requestId();
      const timer = setTimeout(() => {
        clearRequest(id);
        setNotice({
          kind: "error",
          text: "No acknowledgment received. The command may have applied; verify current output before retrying.",
        });
      }, 5000);
      requests.current.set(id, { nodeId: command.node_id, timer });
      setPending((old) => ({ ...old, [command.node_id]: true }));
      setNotice(null);
      socket.current.send(JSON.stringify({ ...command, request_id: id }));
    },
    [clearRequest],
  );

  return {
    status,
    frame,
    connection,
    lastMessage,
    notice,
    setNotice,
    pending,
    send,
  };
}
