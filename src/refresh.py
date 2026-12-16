"""Scheduled refresh: event sources, orbital elements, then the pass schedule.

Each step runs even if an earlier one failed (review item M5); the exit code reports
any failure so the engine log shows it.
"""
import argparse,sys,traceback
import station,reliability

def main():
    failed=[]
    for name,step in (("refresh-sources",station.refresh_sources),("refresh-tle",reliability.refresh_tle),("rebuild-passes",reliability.rebuild_passes)):
        try:
            print("==",name,flush=True);step(argparse.Namespace(norad=None))
        except Exception as exc:
            failed.append(name);print(name,"failed:",type(exc).__name__,exc,flush=True);traceback.print_exc()
    if failed:print("refresh finished with failures:",", ".join(failed),flush=True)
    return 1 if failed else 0

if __name__=="__main__":sys.exit(main())
