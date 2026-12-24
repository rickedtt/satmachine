"""Scheduled refresh: event sources, orbital elements, then the pass schedule.

Each step runs even if an earlier one failed (review item M5); the exit code reports
any failure so the engine log shows it.
"""
import argparse,sys,traceback
import station,reliability

def image_decoder(_):
    """Have the packet-image decoder ready before the pass, only when such an event is scheduled."""
    c=station.db();due=c.execute("SELECT 1 FROM events WHERE status='active' AND modulation='GFSK9600' AND end_utc>?",(station.iso(station.utcnow()),)).fetchone();c.close()
    if due:
        from imgdrop import ensure_tool
        print("packet-image decoder:",ensure_tool())

def main():
    failed=[]
    for name,step in (("refresh-sources",station.refresh_sources),("refresh-tle",reliability.refresh_tle),("rebuild-passes",reliability.rebuild_passes),("image-decoder",image_decoder)):
        try:
            print("==",name,flush=True);step(argparse.Namespace(norad=None))
        except Exception as exc:
            failed.append(name);print(name,"failed:",type(exc).__name__,exc,flush=True);traceback.print_exc()
    if failed:print("refresh finished with failures:",", ".join(failed),flush=True)
    return 1 if failed else 0

if __name__=="__main__":sys.exit(main())
