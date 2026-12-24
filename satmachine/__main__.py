"""`satmachine` command line. With no command it opens the desktop window."""
import argparse,os,sys

def _child_output():
    """The windowed Windows exe has no console: send child output to its log file."""
    log=os.environ.get("SATMACHINE_LOG")
    if log and (sys.stdout is None or sys.stderr is None):
        stream=open(log,"a",buffering=1,encoding="utf-8",errors="replace")
        sys.stdout=sys.stdout or stream;sys.stderr=sys.stderr or stream
    # A redirected Windows console uses cp1252: replace characters it lacks (→, ·) instead of crashing.
    for s in (sys.stdout,sys.stderr):
        if s is not None and hasattr(s,"reconfigure"):s.reconfigure(errors="replace")

def run_module(module,args):
    """Internal: how the engine starts its children (`satmachine run <module> ...`)."""
    import runpy,process_registry
    allowed={"continuous","receive","manual_receive","workers","station_speaker","refresh","discovery","engine","dashboard","soapy_bridge"}
    if module not in allowed:raise SystemExit("unknown station module: "+module)
    process_registry.watch_stop_file()
    sys.argv=[module,*args]
    try:runpy.run_module(module,run_name="__main__",alter_sys=True)
    except KeyboardInterrupt:pass
    except Exception as exc:
        # A child must never end in an unhandled exception: the windowed Windows build would show
        # it as a modal dialog. Log it, leave a note for the engine and window, exit non-zero.
        import traceback;traceback.print_exc()
        process_registry.report_error(exc)
        raise SystemExit(1) from None

def print_status():
    import control
    s=control.status();e=s["engine"]
    print("engine:","running" if s["engine_running"] else "stopped")
    for name,c in sorted(e.get("children",{}).items()):
        print(f"  {name:10} {'running' if c['running'] else 'stopped'}"+(f" pid {c['pid']}" if c.get("pid") else "")+(f" (retry in {c['retry_in']} s)" if c.get("retry_in") else ""))
    print("receiver:",s["state"],"·",s.get("satellite",""))
    if s.get("next_pass_local"):print("next pass:",s["next_pass_local"])
    print(f"free storage: {s['free_gib']:.1f} GiB · email: {s['email_status']}")

def main(argv=None):
    _child_output()
    import satmachine  # noqa: F401  (sets up import paths)
    p=argparse.ArgumentParser(prog="satmachine",description="SATMACHINE receive-only satellite SSTV station")
    p.add_argument("--version",action="version",version="SATMACHINE "+satmachine.__version__)
    sub=p.add_subparsers(dest="cmd")
    sub.add_parser("gui",help="open the desktop window (default)")
    sub.add_parser("engine",help="run the station engine in this terminal")
    sub.add_parser("start",help="start the station engine in the background")
    sub.add_parser("stop",help="stop the station engine and release the SDR")
    sub.add_parser("status",help="show engine and receiver status")
    sub.add_parser("doctor",help="check the installation (never opens the radio)")
    sub.add_parser("sdr",help="list the SDR receivers found and the one that will be used")
    a=sub.add_parser("autostart",help="start the engine at login");a.add_argument("state",choices=["on","off","status"])
    s=sub.add_parser("station",help="old satstation commands (list-passes, add-event, ...)");s.add_argument("args",nargs=argparse.REMAINDER)
    sub.add_parser("web",help="legacy browser dashboard on http://127.0.0.1:8765")
    sub.add_parser("home",help="print the station data folder")
    u=sub.add_parser("update",help="check GitHub for a newer release and install it")
    u.add_argument("--check",action="store_true",help="only report whether an update exists");u.add_argument("--yes",action="store_true",help="install without asking")
    g=sub.add_parser("location",help="show the station location, or set it from a Maidenhead grid square")
    g.add_argument("grid",nargs="?",help="4, 6 or 8 character locator, e.g. EM10dg");g.add_argument("--if-unset",action="store_true",help="leave an already set location alone")
    r=sub.add_parser("run",help=argparse.SUPPRESS);r.add_argument("module");r.add_argument("args",nargs=argparse.REMAINDER)
    args=p.parse_args(argv)
    cmd=args.cmd or "gui"
    if cmd=="run":return run_module(args.module,args.args)
    from station import ensure_home
    ensure_home()
    if cmd=="gui":
        from satmachine.gui.app import main as gui
        return gui()
    if cmd=="engine":
        import engine
        try:return engine.main()
        except Exception:
            import traceback;traceback.print_exc();return 1   # logged, never a dialog
    if cmd=="start":
        import control;print("engine started" if control.start_engine() else "engine already running");return 0
    if cmd=="stop":
        import control
        try:print(control.stop_engine()["message"]);return 0
        except RuntimeError as exc:print(exc,file=sys.stderr);return 1
    if cmd=="status":return print_status()
    if cmd=="home":
        from station import HOME;print(HOME);return 0
    if cmd=="location":
        import control
        configured,lat,lon,grid=control.location()
        if args.grid and not (args.if_unset and configured):
            try:print(control.set_grid(args.grid)["message"]);return 0
            except ValueError as exc:print(exc,file=sys.stderr);return 2
        print(f"{lat} {lon}"+(f" ({grid})" if grid else "") if configured else "not set");return 0 if configured else 1
    if cmd=="doctor":
        import control;results=control.doctor()
        for name,ok,detail in results:print(f"{'ok ' if ok else 'NO '} {name:30} {detail}")
        return 0 if all(ok for name,ok,_ in results if "optional" not in name) else 1
    if cmd=="sdr":
        import sdr_devices;return sdr_devices.main()
    if cmd=="autostart":
        from satmachine import autostart
        if args.state=="status":print("on" if autostart.enabled() else "off");return 0
        print(autostart.enable() if args.state=="on" else autostart.disable());return 0
    if cmd=="update":
        from satmachine import updater;return updater.cli(check_only=args.check,yes=args.yes)
    if cmd=="station":
        import station;return station.main(args.args)
    if cmd=="web":
        import runpy;runpy.run_module("dashboard",run_name="__main__");return 0

if __name__=="__main__":sys.exit(main())
