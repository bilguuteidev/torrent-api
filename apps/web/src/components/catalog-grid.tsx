import Link from "next/link";

import type { CatalogItem } from "@/lib/contracts";
import { Poster } from "@/components/poster";

/**
 * `CatalogItem.media_type` is a `CatalogKind` -- `"movie"` or `"series"` -- and
 * not a `MediaType`. Search never returns a bare episode, so routing on this
 * field directly is complete: there is no third case to fall through to.
 */
function hrefFor(item: CatalogItem): string {
  return item.media_type === "series"
    ? `/series/${item.tmdb_id}`
    : `/movie/${item.tmdb_id}`;
}

const KIND_LABEL: Record<CatalogItem["media_type"], string> = {
  movie: "Film",
  series: "Series",
};

export function CatalogGrid({ items }: { items: CatalogItem[] }) {
  return (
    <ul className="grid grid-cols-2 gap-x-5 gap-y-8 sm:grid-cols-3 lg:grid-cols-5">
      {items.map((item, index) => (
        <li key={`${item.media_type}-${item.tmdb_id}`}>
          <Link
            href={hrefFor(item)}
            className="group block rounded-lg focus-visible:outline-offset-4"
          >
            <Poster
              url={item.poster_url}
              alt={`${item.title}${item.release_year ? ` (${item.release_year})` : ""}`}
              sizes="(max-width: 640px) 45vw, (max-width: 1024px) 30vw, 18vw"
              priority={index < 5}
              className="aspect-2/3 w-full transition-[border-color,transform] duration-300 ease-(--ease-out-soft) group-hover:-translate-y-1 group-hover:border-lamp/60"
            />
            <div className="mt-3 space-y-1">
              <h3 className="text-base leading-snug text-bright group-hover:text-lamp">
                {item.title}
              </h3>
              <p className="text-xs text-mute">
                <span className="text-lamp-dim">{KIND_LABEL[item.media_type]}</span>
                {item.release_year ? ` · ${item.release_year}` : ""}
              </p>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}
