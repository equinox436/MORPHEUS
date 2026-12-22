import { useEffect, useRef, useState } from "react";
import Header from "./components/Header.jsx";
import LeftPanel from "./components/LeftPanel.jsx";
import Hologram from "./components/Hologram.jsx";
import RightPanel from "./components/RightPanel.jsx";
import BottomBar from "./components/BottomBar.jsx";
import { conversation, replies } from "./data/mock.js";

export default function App() {
  const [messages, setMessages] = useState(conversation);

  const send = (text) => {
    setMessages((m) => [...m, { from: "You", text }]);
    setTimeout(() => {
      const reply = replies[Math.floor(Math.random() * replies.length)];
      setMessages((m) => [...m, { from: "MORPHEUS", text: reply }]);
    }, 700);
  };

  return (
    <div className="relative h-screen">
      <div className="pointer-events-none absolute inset-0 bg-grid opacity-60" />
      <div className="relative z-10 flex h-full flex-col gap-3 p-4">
        <Header />
        <main className="grid min-h-0 flex-1 grid-cols-[300px_1fr_360px] gap-3">
          <LeftPanel />
          <div className="relative min-h-0">
            <Hologram />
          </div>
          <RightPanel messages={messages} />
        </main>
        <BottomBar onSend={send} />
      </div>
    </div>
  );
}
