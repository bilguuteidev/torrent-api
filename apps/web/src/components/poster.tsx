import Image from "next/image";

/**
 * TMDB poster or still, with a typographic fallback when the metadata has no
 * image. The fallback carries the same accessible name as the image would, so
 * a screen reader hears the title either way.
 */
export function Poster({
  url,
  alt,
  sizes,
  priority = false,
  className = "",
}: {
  url: string | null;
  alt: string;
  sizes: string;
  priority?: boolean;
  className?: string;
}) {
  const frame = `relative overflow-hidden rounded-lg border border-line bg-raised ${className}`;

  if (!url) {
    return (
      <div className={frame} role="img" aria-label={`${alt} — no artwork available`}>
        <div className="flex h-full w-full items-center justify-center bg-[linear-gradient(140deg,var(--color-raised),var(--color-ink))] p-4">
          <span className="eyebrow text-center leading-relaxed">No artwork</span>
        </div>
      </div>
    );
  }

  return (
    <div className={frame}>
      <Image
        src={url}
        alt={alt}
        fill
        sizes={sizes}
        priority={priority}
        className="object-cover"
      />
    </div>
  );
}
