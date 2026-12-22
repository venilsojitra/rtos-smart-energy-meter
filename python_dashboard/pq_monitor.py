import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib
from matplotlib.gridspec import GridSpec
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator


V_SAG_LIMIT = 200.0
I_OC_LIMIT = 12.0
PF_WARN_LIMIT = 0.85
THD_WARN_LIMIT = 15.0

MODE_COLORS = {
    "NORMAL": "#e8f5e9",
    "LOW_PF": "#fff8e1",
    "HARMONIC": "#f3e5f5",
    "SAG+OC": "#ffebee",
}

MODE_ORDER = ["NORMAL", "LOW_PF", "HARMONIC", "SAG+OC"]


def parse_json_lines(lines):
    """Extract valid JSON telemetry frames while ignoring commands and noise."""
    records = []
    required_keys = {"mode", "vrms", "irms", "pf", "thd", "trip", "warn"}
    for raw in lines:
        line = raw.lstrip("\ufeff").strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if required_keys.issubset(data.keys()):
            records.append(data)
    return records


def save_csv(records, csv_path: Path):
    """Export parsed telemetry frames to CSV."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "logged_at",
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
    logged_at = datetime.now().isoformat(timespec="seconds")
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            row = {k: r.get(k, "") for k in fieldnames}
            row["logged_at"] = logged_at
            writer.writerow(row)


def _find_mode_segments(records):
    """Return contiguous (start_idx, end_idx, mode) tuples (1-based)."""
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


def _is_fault_active(rec) -> bool:
    return (rec["vrms"] <= V_SAG_LIMIT) or (rec["irms"] >= I_OC_LIMIT)


def _find_first_latched_hold(records):
    """Return (start_idx, end_idx) of the first contiguous span where trip stays
    latched after Vrms and Irms have returned within safe operating limits."""
    start = None
    end = None
    for i, r in enumerate(records, start=1):
        latched_hold = bool(r["trip"]) and not _is_fault_active(r)
        if latched_hold:
            if start is None:
                start = i
            end = i
        elif start is not None:
            break
    if start is not None and end is not None:
        return (start, end)
    return None


def _find_reset_index(records):
    """Return 1-based sample index where a latched trip clears back to 0."""
    for i in range(2, len(records) + 1):
        if records[i - 2]["trip"] and not records[i - 1]["trip"]:
            return i
    return None


def _shade_mode_bands(ax, segments, total_frames: int, label_top: bool = False):
    min_width_for_label = max(2, int(total_frames * 0.055))
    for idx_seg, (start, end, mode) in enumerate(segments):
        color = MODE_COLORS.get(mode, "#eeeeee")
        ax.axvspan(start - 0.5, end + 0.5, color=color, alpha=0.65, zorder=0)
        if idx_seg > 0:
            ax.axvline(start - 0.5, color="#bdbdbd", linestyle=":", linewidth=0.8, zorder=1)
        if label_top and (end - start + 1) >= min_width_for_label:
            mid = (start + end) / 2.0
            ax.text(
                mid,
                1.04,
                mode,
                transform=ax.get_xaxis_transform(),
                ha="center",
                va="bottom",
                fontsize=7.5,
                fontweight="bold",
                color="#424242",
            )


def _style_axis(ax, hide_top: bool = True, hide_right: bool = True):
    ax.set_facecolor("#ffffff")
    ax.grid(True, linestyle="--", linewidth=0.6, alpha=0.45, color="#b0bec5", zorder=0)
    if hide_top:
        ax.spines["top"].set_visible(False)
    if hide_right:
        ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#607d8b")
    ax.spines["bottom"].set_color("#607d8b")
    ax.tick_params(colors="#37474f", labelsize=8.5)


def plot_summary(records, out_png: Path, show: bool = True):
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Segoe UI", "Arial"],
        "axes.edgecolor": "#607d8b",
        "axes.linewidth": 0.9,
    })

    n = len(records)
    idx = list(range(1, n + 1))
    vrms = [r["vrms"] for r in records]
    irms = [r["irms"] for r in records]
    pf = [r["pf"] for r in records]
    thd = [r["thd"] for r in records]

    active_trip_x = [i for i, r in enumerate(records, start=1) if r["trip"] and _is_fault_active(r)]
    latched_trip_x = [i for i, r in enumerate(records, start=1) if r["trip"] and not _is_fault_active(r)]

    segments = _find_mode_segments(records)
    latch_span = _find_first_latched_hold(records)
    reset_idx = _find_reset_index(records)

    # Adaptive marker size so both short and dense captures stay crisp
    ms = 4.0 if n <= 40 else (2.8 if n <= 90 else 2.2)

    fig = plt.figure(figsize=(12.5, 12.2), facecolor="#ffffff")
    gs = GridSpec(
        4,
        2,
        figure=fig,
        height_ratios=[1.0, 1.15, 1.05, 1.25],
        width_ratios=[1.15, 1.0],
        hspace=0.48,
        wspace=0.28,
        top=0.865,
        bottom=0.055,
        left=0.075,
        right=0.925,
    )

    ax0 = fig.add_subplot(gs[0, :])
    ax1 = fig.add_subplot(gs[1, :], sharex=ax0)
    ax2 = fig.add_subplot(gs[2, :], sharex=ax0)
    ax3 = fig.add_subplot(gs[3, 0])
    ax4 = fig.add_subplot(gs[3, 1])

    # Header: title + KPI summary strip + centered mode legend (zero overlap)
    fig.suptitle(
        "RTOS Smart Energy Meter — Power Quality Telemetry",
        fontsize=14,
        fontweight="bold",
        color="#1a237e",
        y=0.975,
    )

    uptimes = [r["uptime_ms"] for r in records if "uptime_ms" in r]
    dur_str = f"Duration: {(uptimes[-1] - uptimes[0]) / 1000.0:.1f} s  |  " if len(uptimes) >= 2 else ""
    trip_count = sum(1 for r in records if r["trip"])
    warn_count = sum(1 for r in records if r["warn"])
    kpi_text = (
        f"Frames: {n}  |  {dur_str}"
        f"Min Vrms: {min(vrms):.1f} V  |  Max Irms: {max(irms):.2f} A  |  "
        f"Peak THD_I: {max(thd):.2f}%  |  Warns: {warn_count}  |  Trips: {trip_count}"
    )
    fig.text(0.5, 0.943, kpi_text, ha="center", va="center", fontsize=8.8, color="#455a64")

    seen_modes = list(dict.fromkeys(r["mode"] for r in records))
    mode_patches = [
        Patch(facecolor=MODE_COLORS.get(m, "#eeeeee"), edgecolor="#9e9e9e", linewidth=0.8, label=m)
        for m in seen_modes
    ]
    fig.legend(
        handles=mode_patches,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.924),
        ncol=len(mode_patches),
        fontsize=8.2,
        frameon=True,
        facecolor="#fafafa",
        edgecolor="#cfd8dc",
        handlelength=1.4,
        columnspacing=1.5,
    )

    # --- Panel 1: Voltage RMS ---
    _style_axis(ax0)
    _shade_mode_bands(ax0, segments, n, label_top=True)
    ax0.plot(idx, vrms, marker="o", markersize=ms, linewidth=1.8, color="#1565c0", label="Vrms (V)", zorder=3)
    ax0.axhline(V_SAG_LIMIT, linestyle="--", linewidth=1.2, color="#c62828", label="Sag Limit (200 V)", zorder=2)
    ax0.set_ylabel("Voltage (V)", fontsize=9.5, fontweight="bold", color="#263238")
    v_min, v_max = min(min(vrms), V_SAG_LIMIT), max(max(vrms), V_SAG_LIMIT)
    v_pad = max(8.0, (v_max - v_min) * 0.16)
    ax0.set_ylim(v_min - v_pad, v_max + v_pad)
    ax0.set_xlim(0.5, n + 0.5)
    ax0.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax0.tick_params(axis="x", labelbottom=False)
    ax0.legend(loc="lower left", fontsize=8, frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#cfd8dc")

    # --- Panel 2: Current RMS + Active vs Latched Trip Markers ---
    _style_axis(ax1)
    _shade_mode_bands(ax1, segments, n)
    ax1.plot(idx, irms, marker="o", markersize=ms, linewidth=1.8, color="#2e7d32", label="Irms (A)", zorder=3)
    ax1.axhline(I_OC_LIMIT, linestyle="--", linewidth=1.2, color="#c62828", label="OC Trip (12 A)", zorder=2)

    if active_trip_x:
        ax1.scatter(
            active_trip_x,
            [records[i - 1]["irms"] for i in active_trip_x],
            color="#c62828",
            s=36 if n > 40 else 48,
            zorder=5,
            label="Active Fault Trip",
        )
    if latched_trip_x:
        ax1.scatter(
            latched_trip_x,
            [records[i - 1]["irms"] for i in latched_trip_x],
            facecolors="#ffffff",
            edgecolors="#c62828",
            linewidths=1.5,
            s=34 if n > 40 else 46,
            zorder=5,
            label="Latched Trip Hold",
        )

    i_min, i_max = min(irms), max(max(irms), I_OC_LIMIT)
    i_pad = max(1.5, (i_max - i_min) * 0.16)
    ax1.set_ylim(max(0.0, i_min - i_pad), i_max + i_pad * 1.15)

    # Anchor callout on the lowest-current contiguous sub-span of the first latched hold
    if latch_span is not None:
        l_start, l_end = latch_span
        best_i = min(range(l_start, l_end + 1), key=lambda k: records[k - 1]["irms"])
        target_mode = records[best_i - 1]["mode"]
        sub_start = best_i
        while sub_start > l_start and records[sub_start - 2]["mode"] == target_mode:
            sub_start -= 1
        sub_end = best_i
        while sub_end < l_end and records[sub_end]["mode"] == target_mode:
            sub_end += 1
        anchor_x = (sub_start + sub_end) / 2.0
        anchor_y = records[int(round(anchor_x)) - 1]["irms"]
        text_y = min(I_OC_LIMIT - 1.4, anchor_y + (I_OC_LIMIT - anchor_y) * 0.56)
        ax1.annotate(
            "Trip latched\n(fault cleared)",
            xy=(anchor_x, anchor_y + 0.35),
            xytext=(anchor_x, text_y),
            ha="center",
            va="center",
            fontsize=7.8,
            color="#b71c1c",
            fontweight="bold",
            arrowprops=dict(arrowstyle="->", color="#b71c1c", lw=1.1, shrinkA=2, shrinkB=2),
            bbox=dict(boxstyle="round,pad=0.28", fc="#fff5f5", ec="#c62828", lw=0.9),
            zorder=6,
        )

    if reset_idx is not None:
        ax1.axvline(reset_idx - 0.5, color="#1565c0", linestyle="-.", linewidth=1.2, zorder=4)
        near_right = reset_idx > n * 0.88
        ax1.text(
            reset_idx - (0.7 if near_right else 0.3),
            i_max + i_pad * 0.85,
            "RESET",
            fontsize=7.8,
            fontweight="bold",
            color="#1565c0",
            ha="right" if near_right else "left",
            va="top",
        )

    ax1.set_ylabel("Current (A)", fontsize=9.5, fontweight="bold", color="#263238")
    ax1.tick_params(axis="x", labelbottom=False)
    h1, l1 = ax1.get_legend_handles_labels()
    ax1.legend(
        h1,
        l1,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=len(l1),
        fontsize=7.8,
        frameon=True,
        facecolor="#ffffff",
        edgecolor="#cfd8dc",
    )

    # --- Panel 3: Power Factor (Left) & THD_I % (Right) ---
    _style_axis(ax2, hide_right=False)
    _shade_mode_bands(ax2, segments, n)
    ax2.plot(idx, pf, marker="o", markersize=ms, linewidth=1.8, color="#00695c", label="Power Factor", zorder=3)
    ax2.axhline(PF_WARN_LIMIT, linestyle=":", linewidth=1.2, color="#00695c", alpha=0.8, label="PF Warn (0.85)", zorder=2)
    ax2.set_ylabel("Power Factor", fontsize=9.5, fontweight="bold", color="#00695c")
    ax2.tick_params(axis="y", labelcolor="#00695c")
    ax2.set_ylim(0.55, 1.06)
    ax2.set_xlabel("Sample Index", fontsize=9.5, fontweight="bold", color="#263238")
    ax2.xaxis.set_major_locator(MaxNLocator(integer=True))

    ax2b = ax2.twinx()
    ax2b.spines["top"].set_visible(False)
    ax2b.spines["right"].set_color("#6a1b9a")
    ax2b.plot(idx, thd, marker="s", markersize=ms, linewidth=1.8, color="#6a1b9a", label="THD_I (%)", zorder=3)
    ax2b.axhline(THD_WARN_LIMIT, linestyle="--", linewidth=1.1, color="#6a1b9a", alpha=0.75, label="THD Warn (15%)", zorder=2)
    ax2b.set_ylabel("THD_I (%)", fontsize=9.5, fontweight="bold", color="#6a1b9a")
    ax2b.tick_params(axis="y", labelcolor="#6a1b9a", labelsize=8.5)
    ax2b.set_ylim(-2.5, max(45.0, max(thd) * 1.24))

    h2, l2 = ax2.get_legend_handles_labels()
    h2b, l2b = ax2b.get_legend_handles_labels()
    ax2.legend(
        h2 + h2b,
        l2 + l2b,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=4,
        fontsize=7.8,
        frameon=True,
        facecolor="#ffffff",
        edgecolor="#cfd8dc",
    )

    # --- Panel 4A (Bottom-Left): Current Harmonic Spectrum (Peak-THD Frame) ---
    _style_axis(ax3)
    peak_idx = max(range(n), key=lambda i: records[i]["thd"])
    peak_rec = records[peak_idx]
    has_harmonics = all(k in peak_rec for k in ("h1", "h3", "h5", "h7"))
    if has_harmonics:
        orders = ["1st\n50 Hz", "3rd\n150 Hz", "5th\n250 Hz", "7th\n350 Hz"]
        mags = [peak_rec["h1"], peak_rec["h3"], peak_rec["h5"], peak_rec["h7"]]
        bar_colors = ["#1565c0", "#7b1fa2", "#9c27b0", "#ba68c8"]
        bars = ax3.bar(orders, mags, color=bar_colors, width=0.52, edgecolor="#37474f", linewidth=0.7, zorder=3)
        h1_ref = peak_rec["h1"] if peak_rec["h1"] > 0 else 1.0
        peak_mag = max(mags) if max(mags) > 0 else 1.0
        for bar, mag in zip(bars, mags):
            pct = 100.0 * mag / h1_ref
            ax3.text(
                bar.get_x() + bar.get_width() / 2.0,
                mag + peak_mag * 0.03,
                f"{mag:.2f} A\n({pct:.1f}%)",
                ha="center",
                va="bottom",
                fontsize=7.8,
                color="#263238",
                fontweight="bold" if mag > 0 else "normal",
            )
        ax3.set_ylim(0, peak_mag * 1.32)
        ax3.set_ylabel("RMS Current (A)", fontsize=9.2, fontweight="bold", color="#263238")
        ax3.set_title(
            f"Harmonic Spectrum — Peak THD Frame {peak_idx + 1} ({peak_rec['mode']}, THD_I = {peak_rec['thd']:.2f}%)",
            fontsize=9.2,
            fontweight="bold",
            color="#263238",
            pad=10,
        )
    else:
        ax3.text(
            0.5,
            0.5,
            "Harmonic fields (h1, h3, h5, h7)\nnot present in this capture.",
            ha="center",
            va="center",
            transform=ax3.transAxes,
            fontsize=9.5,
            color="#607d8b",
        )
        ax3.set_title("Harmonic Spectrum (Unavailable)", fontsize=9.5, fontweight="bold", color="#263238")
        ax3.set_xticks([])
        ax3.set_yticks([])

    # --- Panel 4B (Bottom-Right): Power Breakdown by Mode (IEEE 1459) ---
    _style_axis(ax4)
    has_power = all(all(k in r for k in ("p", "q", "s")) for r in records)
    if has_power:
        grouped = defaultdict(list)
        for r in records:
            grouped[r["mode"]].append(r)

        ordered_modes = [m for m in MODE_ORDER if m in grouped] + [m for m in grouped if m not in MODE_ORDER]
        avg_p = [sum(r["p"] for r in grouped[m]) / len(grouped[m]) / 1000.0 for m in ordered_modes]
        avg_n = [sum(r["q"] for r in grouped[m]) / len(grouped[m]) / 1000.0 for m in ordered_modes]
        avg_s = [sum(r["s"] for r in grouped[m]) / len(grouped[m]) / 1000.0 for m in ordered_modes]

        x = list(range(len(ordered_modes)))
        w = 0.25
        ax4.bar([xi - w for xi in x], avg_p, width=w, color="#2e7d32", edgecolor="#37474f", linewidth=0.6, label="Active P (kW)", zorder=3)
        ax4.bar(x, avg_n, width=w, color="#ef6c00", edgecolor="#37474f", linewidth=0.6, label="Non-Active N (kvar)", zorder=3)
        b3 = ax4.bar([xi + w for xi in x], avg_s, width=w, color="#1565c0", edgecolor="#37474f", linewidth=0.6, label="Apparent S (kVA)", zorder=3)

        max_pwr = max(max(avg_s), 0.1)
        for bar, val in zip(b3, avg_s):
            ax4.text(
                bar.get_x() + bar.get_width() / 2.0,
                val + max_pwr * 0.025,
                f"{val:.2f}",
                ha="center",
                va="bottom",
                fontsize=7.3,
                color="#1565c0",
                fontweight="bold",
            )

        ax4.set_xticks(x)
        ax4.set_xticklabels(ordered_modes, fontsize=8.3)
        ax4.set_ylim(0, max_pwr * 1.32)
        ax4.set_ylabel("Power (kW / kvar / kVA)", fontsize=9.2, fontweight="bold", color="#263238")
        ax4.set_title(
            "Mean Power by Mode (IEEE 1459: N = √(S² − P²))",
            fontsize=9.2,
            fontweight="bold",
            color="#263238",
            pad=10,
        )
        ax4.legend(loc="upper left", fontsize=7.5, frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#cfd8dc")
    else:
        ax4.text(
            0.5,
            0.5,
            "Power fields (p, q, s)\nnot present in this capture.",
            ha="center",
            va="center",
            transform=ax4.transAxes,
            fontsize=9.5,
            color="#607d8b",
        )
        ax4.set_title("Mean Power by Mode (Unavailable)", fontsize=9.5, fontweight="bold", color="#263238")
        ax4.set_xticks([])
        ax4.set_yticks([])

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=180)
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
        lines = args.input.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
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