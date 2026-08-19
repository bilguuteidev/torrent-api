import Image from "next/image";

/**
 * The TMDB backdrop, bled behind the top of a detail page and faded into the
 * page background. Purely decorative, so it carries an empty alt and is hidden
 * from assistive technology: every fact it conveys is also in the text.
 */
export function Backdrop({ url }: { url: string | null }) {
  if (!url) return null;
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-72 overflow-hidden sm:h-96"
    >
      <Image src={url} alt="" fill priority sizes="100vw" className="object-cover opacity-25" />
      <div className="absolute inset-0 bg-[linear-gradient(to_bottom,color-mix(in_oklab,var(--color-void)_35%,transparent),var(--color-void))]" />
    </div>
  );
}
