#!/usr/bin/env python3
"""Receive-only SSTV station controller. No transmit/PTT code exists here."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

from skyfield.api import EarthSatellite, load, wgs84

ROOT = Path(os.environ.get("SATMACHINE_ROOT") or Path(__file__).resolve().parents[1])


def choose_home() -> Path:
    """Station data folder: $SATMACHINE_HOME, an existing single-folder checkout, else per-user."""
    if os.environ.get("SATMACHINE_HOME"):
        return Path(os.environ["SATMACHINE_HOME"]).expanduser().resolve()
    if (ROOT / "config" / "station.toml").exists() and (ROOT / "src" / "station.py").exists():
        return ROOT
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "SATMACHINE"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "satmachine"


HOME = choose_home()
CONFIG_PATH = HOME / "config" / "station.toml"
DB_PATH = HOME / "data" / "station.sqlite3"
TLE_DIR = HOME / "data" / "tle"
SOURCE_DIR = HOME / "data" / "event-sources"
UTC = dt.timezone.utc


def utcnow() -> dt.datetime:
    return dt.datetime.now(UTC)


def iso(value: dt.datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_time(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone (prefer Z/UTC)")
    return parsed.astimezone(UTC)


def ensure_home() -> Path:
    """First run: create the station folders and disabled starter configuration."""
    for name in ("config", "data", "data/tle", "data/logs", "archive", "latest", "tools"):
        (HOME / name).mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        text = (ROOT / "config" / "station.example.toml").read_text(encoding="utf-8")
        text = text.replace("# REVIEW EXAMPLE ONLY — not the live station location.", "# SATMACHINE station settings. Set your location, then location_configured=true.")
        text = text.replace('timezone="America/Chicago"', 'timezone=""').replace('device_serial="REVIEW_NO_DEVICE"', 'device_serial="0"')
        text = text.replace('root="REVIEW_ARCHIVE_NOT_CONFIGURED"', "root=" + json.dumps(str(HOME / "archive")))
        text = text.replace('latest="REVIEW_LATEST_NOT_CONFIGURED"', "latest=" + json.dumps(str(HOME / "latest")))
        CONFIG_PATH.write_text(text, encoding="utf-8")
    mail = HOME / "config" / "mail.toml"
    if not mail.exists():
        text = (ROOT / "config" / "mail.example.toml").read_text(encoding="utf-8")
        text = text.replace("# Disabled review template. No production SMTP settings or credential supplied.", "# Email notices (off until set up from the Settings tab or `satmachine station`).")
        mail.write_text(text.replace('password_file="REVIEW_NO_CREDENTIAL"', "password_file=" + json.dumps(str(HOME / "config" / "smtp-password"))), encoding="utf-8")
    return HOME


def local_zone(cfg=None):
    """[station] timezone, or the computer's local zone when blank."""
    try:
        name = str((cfg if cfg is not None else config()).get("station", {}).get("timezone", "")).strip()
    except (OSError, ValueError, KeyError):
        name = ""
    if name:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    return dt.datetime.now().astimezone().tzinfo


def config() -> dict:
    with CONFIG_PATH.open("rb") as handle:
        cfg=tomllib.load(handle)
    catalog=ROOT/"config/presets.json"
    if catalog.exists():
        entries=json.loads(catalog.read_text(encoding="utf-8"))["satellites"];known={s["norad_id"] for s in cfg["satellites"]}
        cfg["satellites"].extend(s for s in entries if s.get("norad_id") and s["norad_id"] not in known and s.get("tracking_allowed"))
    return cfg


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          satellite TEXT NOT NULL,
          norad_id INTEGER NOT NULL,
          start_utc TEXT NOT NULL,
          end_utc TEXT NOT NULL,
          frequency_hz INTEGER NOT NULL,
          modulation TEXT NOT NULL DEFAULT 'NFM',
          bandwidth_hz INTEGER NOT NULL DEFAULT 20000,
          sstv_mode TEXT,
          cadence_seconds INTEGER,
          status TEXT NOT NULL DEFAULT 'active',
          source_url TEXT NOT NULL,
          source_title TEXT,
          source_checked_utc TEXT NOT NULL,
          notes TEXT,
          UNIQUE(norad_id, start_utc, end_utc, source_url)
        );
        CREATE TABLE IF NOT EXISTS tle (
          norad_id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          line1 TEXT NOT NULL,
          line2 TEXT NOT NULL,
          fetched_utc TEXT NOT NULL,
          source_url TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS passes (
          id INTEGER PRIMARY KEY,
          event_id INTEGER NOT NULL REFERENCES events(id),
          aos_utc TEXT NOT NULL,
          tca_utc TEXT NOT NULL,
          los_utc TEXT NOT NULL,
          max_elevation_deg REAL NOT NULL,
          record_start_utc TEXT NOT NULL,
          record_end_utc TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'scheduled',
          archive_path TEXT,
          UNIQUE(event_id, aos_utc)
        );
        CREATE TABLE IF NOT EXISTS source_checks (
          id INTEGER PRIMARY KEY,
          checked_utc TEXT NOT NULL,
          url TEXT NOT NULL,
          outcome TEXT NOT NULL,
          detail TEXT
        );
        """
    )
    return conn


def fetch_tle(norad_id: int) -> tuple[str, str, str, str]:
    from orbit_data import fetch
    return fetch(norad_id)


def refresh_tle(args: argparse.Namespace) -> None:
    cfg = config()
    requested = [int(args.norad)] if args.norad else [s["norad_id"] for s in cfg["satellites"]]
    conn = db()
    TLE_DIR.mkdir(parents=True, exist_ok=True)
    for norad_id in requested:
        name, line1, line2, url = fetch_tle(norad_id)
        fetched = iso(utcnow())
        conn.execute(
            "INSERT INTO tle VALUES(?,?,?,?,?,?) ON CONFLICT(norad_id) DO UPDATE SET "
            "name=excluded.name,line1=excluded.line1,line2=excluded.line2,fetched_utc=excluded.fetched_utc,source_url=excluded.source_url",
            (norad_id, name, line1, line2, fetched, url),
        )
        (TLE_DIR / f"{norad_id}.tle").write_text(f"{name}\n{line1}\n{line2}\n", encoding="utf-8")
        print(f"updated {name} ({norad_id}) at {fetched}")
    conn.commit()


def add_event(args: argparse.Namespace) -> None:
    start, end = parse_time(args.start), parse_time(args.end)
    if end <= start:
        raise ValueError("event end must be after start")
    conn = db()
    conn.execute(
        """INSERT OR IGNORE INTO events
        (satellite,norad_id,start_utc,end_utc,frequency_hz,modulation,bandwidth_hz,sstv_mode,cadence_seconds,status,source_url,source_title,source_checked_utc,notes)
        VALUES(?,?,?,?,?,?,?,?,?,'active',?,?,?,?)""",
        (args.satellite, args.norad, iso(start), iso(end), args.frequency, args.modulation,
         args.bandwidth, args.mode, args.cadence, args.source, args.source_title, iso(utcnow()), args.notes),
    )
    conn.commit()
    print("event stored (or exact duplicate already present)")


def cancel_event(args: argparse.Namespace) -> None:
    conn = db()
    conn.execute("UPDATE events SET status='cancelled', notes=trim(coalesce(notes,'') || ?) WHERE id=?",
                 (f"\nCancelled {iso(utcnow())}: {args.reason}", args.id))
    conn.execute("UPDATE passes SET status='cancelled' WHERE event_id=? AND status='scheduled'", (args.id,))
    conn.commit()
    print(f"event {args.id} cancelled")


def refresh_sources(_: argparse.Namespace) -> None:
    """Cache announcement pages and provenance; never guess an event from prose."""
    sources = {
        "umka-operator": "https://telegraminformer.com/channels/onthe_air",
        "r4uab-sstv": "https://r4uab.ru/category/sstv/",
        "ariss-news": "https://www.ariss.org/press-releases.html",
        "oscarwatch-sstv": "https://oscarwatch.org/sstv/events",
    }
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    conn = db()
    for name, url in sources.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SATMACHINE/0.3 (receive-only)"})
            with urllib.request.urlopen(req, timeout=25) as response:
                content = response.read()
            digest = hashlib.sha256(content).hexdigest()
            (SOURCE_DIR / f"{name}.html").write_bytes(content)
            outcome, detail = "cached", f"sha256={digest} bytes={len(content)}"
        except Exception as exc:
            outcome, detail = "offline-cache-retained", str(exc)
        conn.execute("INSERT INTO source_checks(checked_utc,url,outcome,detail) VALUES(?,?,?,?)",
                     (iso(utcnow()), url, outcome, detail))
        print(f"{name}: {outcome}")
    conn.commit()


def list_events(_: argparse.Namespace) -> None:
    conn = db()
    for row in conn.execute("SELECT id,satellite,start_utc,end_utc,status,sstv_mode,source_url FROM events ORDER BY start_utc"):
        print(f"{row['id']:3} {row['status']:10} {row['satellite']:16} {row['start_utc']} .. {row['end_utc']} {row['sstv_mode'] or ''} {row['source_url']}")


def list_passes(_: argparse.Namespace) -> None:
    conn = db()
    for row in conn.execute("SELECT p.id,e.satellite,p.aos_utc,p.los_utc,p.max_elevation_deg,p.status FROM passes p JOIN events e ON e.id=p.event_id ORDER BY p.aos_utc"):
        print(f"{row['id']:3} {row['status']:10} {row['satellite']:16} {row['aos_utc']} .. {row['los_utc']} max={row['max_elevation_deg']:.1f}")


def satellite_from_row(row: sqlite3.Row, ts):
    return EarthSatellite(row["line1"], row["line2"], row["name"], ts)


def rebuild_passes(_: argparse.Namespace) -> None:
    cfg = config()
    site = cfg["station"]
    if not site["location_configured"]:
        print("station location is not configured; pass rebuild deferred")
        return
    ts = load.timescale()
    observer = wgs84.latlon(site["latitude"], site["longitude"], elevation_m=site["elevation_m"])
    conn = db()
    events = conn.execute("SELECT * FROM events WHERE status='active' AND end_utc>?", (iso(utcnow()),)).fetchall()
    for event in events:
        tle = conn.execute("SELECT * FROM tle WHERE norad_id=?", (event["norad_id"],)).fetchone()
        if not tle:
            print(f"skip event {event['id']}: no TLE", file=sys.stderr)
            continue
        age = utcnow() - parse_time(tle["fetched_utc"])
        if age > dt.timedelta(days=7):
            print(f"skip event {event['id']}: TLE is {age.days} days old", file=sys.stderr)
            continue
        start, end = parse_time(event["start_utc"]), parse_time(event["end_utc"])
        sat = satellite_from_row(tle, ts)
        times, codes = sat.find_events(observer, ts.from_datetime(start), ts.from_datetime(end),
                                       altitude_degrees=site["radio_horizon_degrees"])
        rise = peak = None
        for t, code in zip(times, codes):
            when = t.utc_datetime().replace(tzinfo=UTC)
            if code == 0:
                rise, peak = when, None
            elif code == 1 and rise:
                peak = when
            elif code == 2 and rise and peak:
                altitude, _, _ = (sat - observer).at(ts.from_datetime(peak)).altaz()
                conn.execute(
                    """INSERT OR IGNORE INTO passes
                    (event_id,aos_utc,tca_utc,los_utc,max_elevation_deg,record_start_utc,record_end_utc)
                    VALUES(?,?,?,?,?,?,?)""",
                    (event["id"], iso(rise), iso(peak), iso(when), altitude.degrees,
                     iso(rise - dt.timedelta(seconds=30)), iso(when + dt.timedelta(seconds=30))),
                )
                rise = peak = None
    conn.commit()
    print("pass schedule rebuilt")


def tick(args: argparse.Namespace) -> None:
    from reliability import tick as reliability_tick
    reliability_tick(args)


def station_identity(cfg=None):
    """Display-only station call sign and place from [station] callsign/place (both optional)."""
    site=(cfg if cfg is not None else config()).get("station",{})
    return str(site.get("callsign","")).strip(),str(site.get("place","")).strip()


def daemon(args: argparse.Namespace) -> None:
    from reliability import daemon as reliability_daemon
    reliability_daemon(args)


def status(_: argparse.Namespace) -> None:
    cfg = config()
    conn = db()
    free = shutil.disk_usage(HOME).free / (1024 ** 3)
    print(f"location_configured: {cfg['station']['location_configured']}")
    print(f"free_storage_gib: {free:.2f}")
    print(f"rtl_sdr_present: {shutil.which('rtl_test') is not None}")
    running = conn.execute("SELECT * FROM passes WHERE status='running' ORDER BY record_start_utc LIMIT 1").fetchone()
    upcoming = conn.execute("SELECT p.*,e.satellite FROM passes p JOIN events e ON e.id=p.event_id WHERE p.status='scheduled' ORDER BY p.aos_utc LIMIT 1").fetchone()
    print("recording: " + (f"pass {running['id']}" if running else "no"))
    print("next_pass: " + (f"{upcoming['satellite']} {upcoming['aos_utc']} max {upcoming['max_elevation_deg']:.1f} deg" if upcoming else "none scheduled"))


def imgdrop_command(args: argparse.Namespace) -> None:
    from imgdrop import command
    command(args)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    q = sub.add_parser("refresh-tle"); q.add_argument("--norad", type=int); q.set_defaults(func=refresh_tle)
    q = sub.add_parser("add-event")
    q.add_argument("--satellite", required=True); q.add_argument("--norad", required=True, type=int)
    q.add_argument("--start", required=True); q.add_argument("--end", required=True)
    q.add_argument("--frequency", required=True, type=int); q.add_argument("--modulation", default="NFM")
    q.add_argument("--bandwidth", type=int, default=20000); q.add_argument("--mode")
    q.add_argument("--cadence", type=int); q.add_argument("--source", required=True)
    q.add_argument("--source-title"); q.add_argument("--notes"); q.set_defaults(func=add_event)
    q = sub.add_parser("cancel-event"); q.add_argument("--id", required=True, type=int); q.add_argument("--reason", required=True); q.set_defaults(func=cancel_event)
    sub.add_parser("refresh-sources").set_defaults(func=refresh_sources)
    sub.add_parser("list-events").set_defaults(func=list_events)
    sub.add_parser("list-passes").set_defaults(func=list_passes)
    sub.add_parser("rebuild-passes").set_defaults(func=rebuild_passes)
    sub.add_parser("tick").set_defaults(func=tick)
    sub.add_parser("daemon").set_defaults(func=daemon)
    sub.add_parser("status").set_defaults(func=status)
    q=sub.add_parser("images");q.add_argument("--today",action="store_true");q.add_argument("--limit",type=int,default=20)
    from reliability import images, history, redecode
    q.set_defaults(func=images)
    sub.add_parser("history").set_defaults(func=history)
    q=sub.add_parser("imgdrop",help="fetch the MARINA image decoder; with files (SatNOGS data, audio, TNC logs), decode them")
    q.add_argument("files",nargs="*");q.add_argument("--alert",action="store_true",help="also send the usual email");q.set_defaults(func=imgdrop_command)
    q=sub.add_parser("redecode");q.add_argument("--archive",required=True);q.set_defaults(func=redecode)
    return p


def main(argv=None) -> int:
    """`satmachine station ...`: the scheduling commands of the old satstation tool."""
    import reliability
    globals().update(rebuild_passes=reliability.rebuild_passes, tick=reliability.tick, daemon=reliability.daemon,
                     status=reliability.status, list_passes=reliability.list_passes, refresh_tle=reliability.refresh_tle)
    ensure_home()
    arguments = parser().parse_args(argv)
    try:
        arguments.func(arguments)
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
