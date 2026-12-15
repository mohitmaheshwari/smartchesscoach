/**
 * CoachChat - the student asks, and his coach answers.
 *
 * Sits at the foot of the Play With Coach column: a bar until he opens it.
 * The answer comes from POST /coach/play/chat (backend/services/coach_chat.py),
 * the same coach who reviews his games.
 */

import { useEffect, useRef, useState } from "react";
import { MessageCircle, Send, X } from "lucide-react";
import { API } from "@/App";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { InlineFlag } from "@/components/shared/FlagMoveDialog";

const STARTERS = {
  playing: ["What should I look for here?", "How was my last move?", "What am I working on?"],
  over: ["Where did this game go wrong?", "What should I work on next?"],
};

const CoachChat = ({ sessionId, open, onOpenChange, gameOver = false, fen }) => {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const endRef = useRef(null);
  const inputRef = useRef(null);
  const sessionRef = useRef(sessionId);

  // A new game is a new conversation, and an answer about the old board must
  // not land in it.
  useEffect(() => {
    sessionRef.current = sessionId;
    setMessages([]);
    setSending(false);
  }, [sessionId]);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  }, [messages, sending]);

  useEffect(() => {
    // Desktop only: on a phone this would throw the keyboard over the board.
    if (open && window.matchMedia?.("(min-width: 1024px)").matches) {
      inputRef.current?.focus();
    }
  }, [open]);

  const ask = async (text) => {
    const question = (text ?? input).trim();
    if (!question || sending) return;
    const asked = sessionId;
    const history = messages
      .filter((m) => !m.failed)
      .slice(-6)
      .map(({ role, content }) => ({ role, content }));
    setInput("");
    setSending(true);
    setMessages((prev) => [...prev, { role: "user", content: question }]);

    let reply;
    try {
      const res = await fetch(`${API}/coach/play/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, message: question, history }),
      });
      if (!res.ok) throw new Error(`chat ${res.status}`);
      const data = await res.json();
      if (!data.response) throw new Error("empty answer");
      reply = { role: "coach", content: data.response, fen, link: data.link || null };
    } catch (error) {
      console.error("Coach chat failed:", error);
      reply = {
        role: "coach",
        failed: true,
        question,
        content: "I couldn't answer just then.",
      };
    }
    if (sessionRef.current !== asked) return;
    setMessages((prev) => [...prev, reply]);
    setSending(false);
  };

  const onKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent?.isComposing) {
      event.preventDefault();
      ask();
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => onOpenChange(true)}
        className="flex min-h-[48px] w-full flex-none items-center gap-2.5 border-t border-border px-4 text-left text-sm text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
        data-testid="coach-chat-toggle"
      >
        <MessageCircle className="h-4 w-4 text-primary" aria-hidden="true" />
        Ask your coach
      </button>
    );
  }

  return (
    <section
      className="flex min-h-0 flex-1 flex-col border-t border-border lg:h-[56%] lg:flex-none"
      aria-label="Ask your coach"
      data-testid="coach-chat"
    >
      <div className="flex flex-none items-center justify-between pl-4 pr-1.5 pt-1">
        <p className="text-sm font-semibold text-foreground">Ask your coach</p>
        <button
          type="button"
          onClick={() => onOpenChange(false)}
          className="flex h-11 w-11 items-center justify-center rounded-md text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label="Close"
          data-testid="coach-chat-close"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div
        className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-3"
        role="log"
        aria-live="polite"
      >
        {messages.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm leading-relaxed text-muted-foreground">
              Ask about this game, or about your chess.
            </p>
            <div className="flex flex-col items-start gap-2">
              {STARTERS[gameOver ? "over" : "playing"].map((starter) => (
                <button
                  key={starter}
                  type="button"
                  onClick={() => ask(starter)}
                  className="min-h-[44px] rounded-control border border-border px-3.5 text-left text-sm text-foreground transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  data-testid="coach-chat-starter"
                >
                  {starter}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg, index) =>
          msg.role === "user" ? (
            <p
              key={index}
              className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-muted px-3.5 py-2 text-sm leading-relaxed text-foreground"
            >
              {msg.content}
            </p>
          ) : (
            <div key={index} className="max-w-[92%]" data-testid="coach-chat-answer">
              <p className="group break-words text-body leading-relaxed text-foreground">
                {msg.content}
                {!msg.failed && (
                  <InlineFlag
                    section="coach_chat_response"
                    flaggedText={msg.content}
                    context={{
                      source: "play_with_coach",
                      sessionId,
                      fen: msg.fen || "",
                      component: "CoachChat",
                    }}
                  />
                )}
              </p>
              {/* The game the answer talks about (coach_chat.game_link). A new tab:
                  the game being played stays where it is. */}
              {msg.link && !msg.failed && (
                <a
                  href={msg.link}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-flex min-h-[44px] items-center text-sm font-medium text-primary underline-offset-4 hover:underline"
                  data-testid="coach-chat-game-link"
                >
                  Open that game
                </a>
              )}
              {msg.failed && index === messages.length - 1 && (
                <button
                  type="button"
                  onClick={() => ask(msg.question)}
                  className="mt-1 min-h-[44px] text-sm font-medium text-primary hover:underline"
                >
                  Ask again
                </button>
              )}
            </div>
          )
        )}

        {sending && (
          <p className="text-sm text-muted-foreground motion-safe:animate-pulse" data-testid="coach-chat-thinking">
            Thinking…
          </p>
        )}
        <div ref={endRef} />
      </div>

      <div className="flex flex-none items-end gap-2 border-t border-border p-3">
        <Textarea
          ref={inputRef}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={onKeyDown}
          maxLength={500}
          rows={1}
          placeholder="Ask a question"
          aria-label="Your question"
          className="max-h-[96px] min-h-[44px] resize-none text-base lg:text-sm"
          data-testid="coach-chat-input"
        />
        <Button
          size="icon"
          className="h-11 w-11 flex-none"
          onClick={() => ask()}
          disabled={!input.trim() || sending}
          aria-label="Send"
          data-testid="coach-chat-send"
        >
          <Send className="h-4 w-4" aria-hidden="true" />
        </Button>
      </div>
    </section>
  );
};

export default CoachChat;
