"use client";

import type { AssetProgress } from "@/lib/contracts";
import { formatBytes, formatRate, metaLine } from "@/lib/format";

/**
 * Download progress for the underlying asset -- not video playback position,
 * which the native controls already show. Peer count is included because zero
 * peers is the most common reason a buffering playback never starts, and a
 * viewer can only interpret the wait if they can see it.
 */
export function ProgressReadout({ progress }: { progress: AssetProgress }) {
  const percent = Math.max(0, Math.min(100, progress.percent));
  const rounded = Math.round(percent);
  const transferred = metaLine(
    formatBytes(progress.downloaded_bytes),
    formatBytes(progress.total_bytes),
  );

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-4">
        <p id="asset-progress-label" className="text-xs text-soft">
          {rounded}% of the source downloaded
        </p>
        <p className="font-mono text-xs text-mute">
          {metaLine(
            formatRate(progress.download_rate),
            `${progress.peers} peer${progress.peers === 1 ? "" : "s"}`,
          )}
        </p>
      </div>

      <div
        role="progressbar"
        aria-labelledby="asset-progress-label"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={rounded}
        aria-valuetext={`${rounded} percent downloaded`}
        className="h-1.5 w-full overflow-hidden rounded-full bg-line"
      >
        <div
          className="h-full rounded-full bg-lamp transition-[width] duration-500 ease-(--ease-out-soft)"
          style={{ width: `${percent}%` }}
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs text-mute">
        <span>{transferred || "Size not yet known"}</span>
        {progress.peers === 0 ? (
          <span className="text-alert">No peers connected yet</span>
        ) : (
          <span>{progress.playable ? "Enough data to play" : "Filling the start buffer"}</span>
        )}
      </div>
    </div>
  );
}
