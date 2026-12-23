import React, { useLayoutEffect, useRef, useState } from "react";
import { Check, Copy, FolderOpen } from "lucide-react";
import type { Payment, Proposal } from "./api";

export const short = (id: string) => id.slice(0, 8).toUpperCase();
export function queueQuery() {
  const search = location.hash.split("?")[1];
  return search ? "?" + search : "";
}
export const words = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
export const date = (s: string) =>
  new Date(s).toLocaleString("en-CA", {
    dateStyle: "medium",
    timeStyle: "medium",
    hourCycle: "h23",
  });
export const money = (p: Pick<Payment, "currency" | "amount_cents">) =>
  p.currency + " " + (p.amount_cents / 100).toFixed(2);
export const proposalMoney = (p: Proposal) =>
  p.status !== "approved"
    ? money(p)
    : p.refund
      ? money(p.refund)
      : "Receipt unavailable";

export function Badge({ state }: { state: string }) {
  return <span className={"badge " + state}>{words(state)}</span>;
}
export function Empty({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="empty">
      <div className="art">
        <FolderOpen size={36} />
      </div>
      <h2>{title}</h2>
      <p>{hint}</p>
    </div>
  );
}
export function Reference({ value }: { value: string }) {
  const [full, toggle] = useState(false),
    [copied, mark] = useState(false);
  return (
    <span className="ref">
      <button title={full ? "Collapse reference" : "Expand reference"} aria-expanded={full} onClick={() => toggle(!full)}>
        {full ? value : short(value)}
      </button>
      <button
        title={copied ? "Copied" : "Copy reference"}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            mark(true);
            setTimeout(() => mark(false), 1500);
          } catch {
            toggle(true);
          }
        }}
      >
        {copied ? <Check /> : <Copy />}
      </button>
    </span>
  );
}
export function Modal({
  close,
  children,
}: {
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const d = ref.current!;
    const opener = document.activeElement;
    d.showModal();
    d.querySelector("textarea")?.focus();
    return () => {
      d.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby="question"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      {children}
    </dialog>
  );
}
