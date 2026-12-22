import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator


MODE_COLORS = {
    "NORMAL": "#e8f5e9",
    "LOW_PF": "#fff8e1",
    "HARMONIC": "#f3e5f5",
    "SAG+OC": "#ffebee",
}


def parse_json_lines(lines):
    records = []
    for raw in lines:
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
            if {"mode", "vrms", "irms", "pf", "thd", "trip", "warn"}.issubset(data.keys()):
                records.append(data)
        except json.JSONDecodeError:
            continue
    return records


def save_csv(records, csv_path: Path):
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "timestamp",
        "uptime_ms",
        "mode",
        "vrms",
        "irms",
        "p",
        "q",
        "s",
        "pf",
        "thd",
        "h1",
        "h3",
        "h5",
        "h7",
        "trip",
        "warn",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        ts = datetime.now().isoformat(timespec="seconds")
        for r in records:
            row = {k: r.get(k, "") for k in fieldnames}
            row["timestamp"] = ts
            writer.writerow(row)


def _find_mode_segments(records):
    """Return contiguous (start_idx, end_idx, mode) segments using 1-based sample numbers."""
    if not records:
        return []
    segments = []
    start = 1
    current_mode = records[0]["mode"]
    for i in range(2, len(records) + 1):
        mode = records[i - 1]["mode"]
        if mode != current_mode:
            segments.append((start, i - 1, current_mode))
            start = i
            current_mode = mode
    segments.append((start, len(records), current_mode))
    return segments


def _shade_mode_bands(ax, segments, label_top=False):
    for start, end, mode in segments:
        color = MODE_COLORS.get(mode, "#eeeeee")
        ax.axvspan(start - 0.5, end + 0.5, color=color, alpha=0.65, zorder=0)
        if label_top:
            mid = (start + end) / 2.0
            ax.text(
                mid,
                1.03,
                mode,
                transform=ax.get_xaxis_transform(),
                ha="center",
                va="bottom",
                fontsize=7.5,
                fontweight="bold",
                color="#333333",
            )


def _find_latched_hold_span(records):
    """Find first contiguous span where trip==1 after returning to non-SAG+OC mode."""
    seen_fault_trip = False
    start = None
    end = None
    for i, r in enumerate(records, start=1):
        if r["mode"] == "SAG+OC" and r["trip"]:
            seen_fault_trip = True
        elif seen_fault_trip and r["trip"] and r["mode"] != "SAG+OC":
            if start is None:
                start = i
            end = i
        elif start is not None and not r["trip"]:
            break
    if start is not None and end is not None:
        return (start, end)
    return None


def plot_summary(records, out_png: Path, show: bool = True):
    import matplotlib.pyplot as plt

    idx = list(range(1, len(records) + 1))
    vrms = [r["vrms"] for r in records]
    irms = [r["irms"] for r in records]
    pf = [r["pf"] for r in records]
    thd = [r["thd"] for r in records]
    trips = [i for i, r in enumerate(records, start=1) if r["trip"]]

    segments = _find_mode_segments(records)
    latch_span = _find_latched_hold_span(records)

    fig, axes = plt.subplots(4, 1, figsize=(11, 10.5))
    fig.subplots_adjust(hspace=0.48, top=0.90, bottom=0.06, left=0.09, right=0.91)
    fig.suptitle(
        "RTOS Smart Energy Meter — Power Quality Telemetry",
        fontsize=13,
        fontweight="bold",
        y=0.97,
    )

    # Panel 1: Vrms
    ax0 = axes[0]
    _shade_mode_bands(ax0, segments, label_top=True)
    ax0.plot(idx, vrms, marker="o", markersize=3.5, linewidth=1.8, color="#1565c0", label="Vrms (V)")
    ax0.axhline(200, linestyle="--", linewidth=1.2, color="#d32f2f", label="Sag Limit (200 V)")
    ax0.set_ylabel("Voltage (V)")
    ax0.set_xlim(0.5, len(records) + 0.5)
    ax0.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax0.legend(loc="lower left", fontsize=8, framealpha=0.9)
    ax0.grid(True, alpha=0.3)

    # Panel 2: Irms + TRIP markers + latched hold annotation
    ax1 = axes[1]
    _shade_mode_bands(ax1, segments)
    ax1.plot(idx, irms, marker="o", markersize=3.5, linewidth=1.8, color="#2e7d32", label="Irms (A)")
    ax1.axhline(12, linestyle="--", linewidth=1.2, color="#d32f2f", label="OC Trip (12 A)")
    if trips:
        trip_i = [records[i - 1]["irms"] for i in trips]
        ax1.scatter(trips, trip_i, color="#c62828", s=45, zorder=5, label="TRIP Active / Latched")
    if latch_span is not None:
        l_start, l_end = latch_span
        mid = (l_start + l_end) / 2.0
        ax1.annotate(
            "Trip latched\nuntil RESET",
            xy=(mid, records[int(round(mid)) - 1]["irms"]),
            xytext=(mid, max(irms) * 0.72),
            ha="center",
            fontsize=8,
            color="#b71c1c",
            fontweight="bold",
            arrowprops=dict(arrowstyle="->", color="#b71c1c", lw=1.0),
            bbox=dict(boxstyle="round,pad=0.25", fc="#ffebee", ec="#c62828", lw=0.8),
        )
    ax1.set_ylabel("Current (A)")
    ax1.set_xlim(0.5, len(records) + 0.5)
    ax1.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax1.legend(loc="upper left", fontsize=8, framealpha=0.9)
    ax1.grid(True, alpha=0.3)

    # Panel 3: Power Factor & THD (%)
    ax2 = axes[2]
    _shade_mode_bands(ax2, segments)
    ln1 = ax2.plot(idx, pf, marker="o", markersize=3.5, linewidth=1.8, color="#00695c", label="Power Factor")
    ax2.axhline(0.85, linestyle=":", linewidth=1.1, color="#00695c", alpha=0.75, label="PF Warn (0.85)")
    ax2.set_ylabel("Power Factor", color="#00695c")
    ax2.tick_params(axis="y", labelcolor="#00695c")
    ax2.set_ylim(0.5, 1.05)
    ax2.set_xlim(0.5, len(records) + 0.5)
    ax2.set_xlabel("Sample #")
    ax2.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax2.grid(True, alpha=0.3)

    ax2b = ax2.twinx()
    ln2 = ax2b.plot(idx, thd, marker="s", markersize=3.5, linewidth=1.8, color="#6a1b9a", label="THD_I (%)")
    ax2b.axhline(15.0, linestyle="--", linewidth=1.1, color="#6a1b9a", alpha=0.7, label="THD Warn (15%)")
    ax2b.set_ylabel("THD_I (%)", color="#6a1b9a")
    ax2b.tick_params(axis="y", labelcolor="#6a1b9a")
    ax2b.set_ylim(-2, max(45, max(thd) * 1.18))

    lines_2, labels_2 = ax2.get_legend_handles_labels()
    lines_2b, labels_2b = ax2b.get_legend_handles_labels()
    ax2.legend(lines_2 + lines_2b, labels_2 + labels_2b, loc="upper left", fontsize=7.5, ncol=2, framealpha=0.9)

    # Panel 4: Harmonic Spectrum from peak-THD frame
    ax3 = axes[3]
    peak_idx = max(range(len(records)), key=lambda i: records[i]["thd"])
    peak_rec = records[peak_idx]
    has_harmonics = all(k in peak_rec for k in ("h1", "h3", "h5", "h7"))
    if has_harmonics:
        orders = ["1st (50 Hz)", "3rd (150 Hz)", "5th (250 Hz)", "7th (350 Hz)"]
        mags = [peak_rec["h1"], peak_rec["h3"], peak_rec["h5"], peak_rec["h7"]]
        bar_colors = ["#1565c0", "#8e24aa", "#ab47bc", "#ce93d8"]
        bars = ax3.bar(orders, mags, color=bar_colors, width=0.52, edgecolor="#333333", linewidth=0.7)
        h1_ref = peak_rec["h1"] if peak_rec["h1"] > 0 else 1.0
        for bar, mag in zip(bars, mags):
            pct = 100.0 * mag / h1_ref
            ax3.text(
                bar.get_x() + bar.get_width() / 2.0,
                mag + max(mags) * 0.03,
                f"{mag:.2f} A\n({pct:.1f}%)",
                ha="center",
                va="bottom",
                fontsize=8,
            )
        ax3.set_ylim(0, max(mags) * 1.28)
        ax3.set_ylabel("RMS Current (A)")
        ax3.set_title(
            f"Current Harmonic Spectrum — Peak THD Frame #{peak_idx + 1} "
            f"(Mode: {peak_rec['mode']}, THD_I = {peak_rec['thd']:.2f}%)",
            fontsize=10,
            fontweight="bold",
        )
        ax3.grid(True, axis="y", alpha=0.3)
    else:
        ax3.text(
            0.5,
            0.5,
            "Harmonic fields (h1, h3, h5, h7) not present in this log.",
            ha="center",
            va="center",
            transform=ax3.transAxes,
            fontsize=10,
            color="#666666",
        )
        ax3.set_title("Current Harmonic Spectrum (Unavailable)", fontsize=10)
        ax3.set_xticks([])
        ax3.set_yticks([])

    # Compact legend for shaded mode bands
    seen_modes = list(dict.fromkeys(r["mode"] for r in records))
    mode_patches = [
        Patch(facecolor=MODE_COLORS.get(m, "#eeeeee"), edgecolor="#999999", label=m)
        for m in seen_modes
    ]
    fig.legend(
        handles=mode_patches,
        loc="upper right",
        bbox_to_anchor=(0.98, 0.985),
        ncol=len(mode_patches),
        fontsize=8,
        frameon=True,
        title="Mode",
        title_fontsize=7.5,
    )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_png, dpi=150)
    print(f"Saved plot: {out_png}")
    if show:
        plt.show()
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Power Quality Telemetry Logger & Plotter")
    parser.add_argument("--input", type=Path, help="Path to saved Serial Monitor log file")
    parser.add_argument("--csv", type=Path, default=Path("logs/pq_telemetry.csv"))
    parser.add_argument("--png", type=Path, default=Path("logs/pq_summary.png"))
    parser.add_argument("--no-show", action="store_true", help="Save PNG without opening a GUI window")
    args = parser.parse_args()

    if args.no_show:
        matplotlib.use("Agg")

    if args.input:
        lines = args.input.read_text(encoding="utf-8", errors="ignore").splitlines()
    elif not sys.stdin.isatty():
        lines = sys.stdin.read().splitlines()
    else:
        print("Provide --input <log.txt> or pipe JSON lines via stdin.")
        sys.exit(1)

    records = parse_json_lines(lines)
    if not records:
        print("No valid JSON telemetry lines found.")
        sys.exit(1)

    save_csv(records, args.csv)
    trip_count = sum(1 for r in records if r["trip"])
    warn_count = sum(1 for r in records if r["warn"])
    print(f"Parsed {len(records)} frames | CSV: {args.csv} | Warns: {warn_count} | Trips: {trip_count}")
    plot_summary(records, args.png, show=not args.no_show)


if __name__ == "__main__":
    main()
