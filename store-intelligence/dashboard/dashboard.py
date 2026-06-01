"""
Live Dashboard — Part E (bonus)

Displays real-time store metrics updating in a terminal dashboard using `rich`.
Connects to the Store Intelligence API and polls for metrics.
"""
import os
import time
from datetime import datetime, timezone
from typing import Optional

import requests
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

API_BASE = os.environ.get("API_BASE_URL", "http://localhost:8000")
STORE_ID = os.environ.get("STORE_ID", "ST1008")
REFRESH_SECONDS = int(os.environ.get("REFRESH_SECONDS", "5"))

console = Console()


def fetch_json(endpoint: str) -> Optional[dict]:
    """Fetch JSON from API endpoint with error handling."""
    try:
        resp = requests.get(f"{API_BASE}{endpoint}", timeout=5)
        if resp.status_code == 200:
            return resp.json()
    except requests.RequestException:
        pass
    return None


def build_layout(metrics: Optional[dict], funnel: Optional[dict],
                 heatmap: Optional[dict], anomalies: Optional[dict],
                 health: Optional[dict]) -> Layout:
    """Build the terminal dashboard layout."""
    layout = Layout()
    layout.split(
        Layout(name="header", size=3),
        Layout(name="body"),
    )
    layout["body"].split_row(
        Layout(name="left"),
        Layout(name="right"),
    )
    layout["body"]["left"].split(
        Layout(name="metrics"),
        Layout(name="funnel"),
    )
    layout["body"]["right"].split(
        Layout(name="heatmap"),
        Layout(name="anomalies"),
    )

    # Header
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    header_text = Text(
        f" Store Intelligence Dashboard — {STORE_ID} — {now}  ",
        style="bold white on blue",
    )
    header_text.stylize("bold")
    layout["header"].update(Panel(header_text, style="blue"))

    # Metrics panel
    if metrics:
        m = metrics
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="yellow")
        table.add_row("Unique Visitors", str(m.get("unique_visitors", 0)))
        table.add_row("Conversion Rate", f"{m.get('conversion_rate', 0):.1%}")
        table.add_row("Queue Depth", str(m.get("current_queue_depth", 0)))
        table.add_row("Abandonment Rate", f"{m.get('abandonment_rate', 0):.1%}")
        table.add_row("Last Updated", m.get("timestamp", "-")[-8:])
        layout["metrics"].update(Panel(table, title="📊 Store Metrics"))
    else:
        layout["metrics"].update(Panel("⏳ Waiting for data...", title="📊 Store Metrics"))

    # Funnel panel
    if funnel and funnel.get("stages"):
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Stage", style="cyan")
        table.add_column("Count", style="yellow")
        table.add_column("Drop-off", style="red")
        for stage in funnel["stages"]:
            table.add_row(
                stage["stage"],
                str(stage["count"]),
                f"{stage['drop_off_pct']:.1f}%" if stage["drop_off_pct"] > 0 else "-",
            )
        layout["funnel"].update(Panel(table, title="🔁 Conversion Funnel"))
    else:
        layout["funnel"].update(Panel("⏳ Waiting for data...", title="🔁 Conversion Funnel"))

    # Heatmap panel
    if heatmap and heatmap.get("zones"):
        table = Table(show_header=True, box=None, padding=(0, 1))
        table.add_column("Zone", style="cyan")
        table.add_column("Score", style="yellow")
        table.add_column("Visits", style="white")
        table.add_column("Dwell(s)", style="white")
        for zone in heatmap["zones"][:6]:  # show top 6
            score = zone["normalised_score"]
            bar = "█" * int(score / 10) + "░" * (10 - int(score / 10))
            table.add_row(
                zone["display_name"],
                f"{bar} {score:.0f}",
                str(zone["visit_frequency"]),
                str(zone["avg_dwell_seconds"]),
            )
        confidence = heatmap["zones"][0]["data_confidence"] if heatmap["zones"] else "LOW"
        title = f"🗺️ Zone Heatmap [{confidence}]"
        layout["heatmap"].update(Panel(table, title=title))
    else:
        layout["heatmap"].update(Panel("⏳ Waiting for data...", title="🗺️ Zone Heatmap"))

    # Anomalies panel
    if anomalies and anomalies.get("anomalies"):
        lines = []
        for a in anomalies["anomalies"]:
            severity_style = {
                "CRITICAL": "bold red",
                "WARN": "yellow",
                "INFO": "cyan",
            }.get(a["severity"], "white")
            lines.append(
                Text.assemble(
                    (f"[{a['severity']}] ", severity_style),
                    (f"{a['anomaly_type']}: ", "bold"),
                    a["description"],
                )
            )
        layout["anomalies"].update(Panel(
            "\n".join(str(l) for l in lines),
            title="⚠️ Anomalies",
        ))
    else:
        layout["anomalies"].update(Panel("✅ No anomalies detected", title="⚠️ Anomalies"))

    return layout


def main():
    """Main dashboard loop."""
    console.clear()
    console.print("[bold green]Store Intelligence Dashboard[/bold green]")
    console.print(f"API: {API_BASE} | Store: {STORE_ID} | Refresh: {REFRESH_SECONDS}s\n")

    with Live(auto_refresh=False, console=console) as live:
        while True:
            metrics = fetch_json(f"/stores/{STORE_ID}/metrics")
            funnel = fetch_json(f"/stores/{STORE_ID}/funnel")
            heatmap = fetch_json(f"/stores/{STORE_ID}/heatmap")
            anomalies = fetch_json(f"/stores/{STORE_ID}/anomalies")
            health = fetch_json("/health")

            layout = build_layout(metrics, funnel, heatmap, anomalies, health)
            live.update(layout, refresh=True)
            time.sleep(REFRESH_SECONDS)


if __name__ == "__main__":
    main()
