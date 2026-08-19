/**
 * The single presentation for every "this did not work" and "nothing here"
 * message in the app. Failures the design has to name explicitly: no candidate
 * releases, no peers, an expired playback, and an unsupported codec.
 */

export type NoticeTone = "info" | "warn" | "error";

const TONE_CLASS: Record<NoticeTone, string> = {
  info: "border-line bg-raised/60 text-soft",
  warn: "border-lamp/40 bg-lamp-wash/70 text-bright",
  error: "border-alert/40 bg-alert-wash/70 text-bright",
};

const TONE_LABEL: Record<NoticeTone, string> = {
  info: "Note",
  warn: "Heads up",
  error: "Problem",
};

export function Notice({
  tone = "info",
  title,
  children,
}: {
  tone?: NoticeTone;
  title?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className={`rounded-lg border px-4 py-3.5 ${TONE_CLASS[tone]}`}>
      <p className="eyebrow mb-1 text-current opacity-70">{title ?? TONE_LABEL[tone]}</p>
      <div className="text-sm leading-relaxed">{children}</div>
    </div>
  );
}
