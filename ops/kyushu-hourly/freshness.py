"""Read-only freshness gate for the existing Kyushu hourly publisher."""
import concurrent.futures
import datetime as dt
import json
import sys
import time
from refresh import IDS, PUBLIC, TOKYO, get, stamp

def due(load, now):
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            stamps = list(pool.map(lambda spot: stamp(load(spot), spot), sorted(IDS)))
        if len(stamps) != len(IDS) or len(set(stamps)) != 1:
            return True
        value = stamps[0]
        return (value.astimezone(TOKYO).date() != now.astimezone(TOKYO).date()
                or not dt.timedelta(0) <= now - value < dt.timedelta(minutes=45))
    except Exception:
        # Read failures must not be interpreted as a fresh generation.
        return True

def self_test():
    now = dt.datetime(2026, 12, 1, 0, 20, tzinfo=TOKYO)
    def load_at(when):
        return lambda spot: json.dumps({"id":spot,"retrieved":when.isoformat()}).encode()
    assert not due(load_at(now-dt.timedelta(minutes=10)), now)
    assert due(load_at(now-dt.timedelta(minutes=21)), now)  # previous JST date
    noon = now.replace(hour=12)
    assert due(load_at(noon-dt.timedelta(minutes=45)), noon)
    assert due(load_at(noon+dt.timedelta(minutes=1)), noon)
    assert due(lambda spot: load_at(noon if spot == sorted(IDS)[0] else noon-dt.timedelta(minutes=1))(spot), noon)
    assert due(lambda _: b"invalid", now)
    assert due(lambda _: b'{"id":"wrong","retrieved":"2026-12-01T00:10:00+09:00"}', now)
    print("PASS freshness gate: same generation, current JST date, stale/future/mixed/invalid")

if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        self_test()
    elif sys.argv[1:] == ["check"]:
        nonce = str(time.time_ns())
        now = dt.datetime.now(TOKYO)
        result = due(lambda spot: get(PUBLIC+spot+".json?freshness="+nonce), now)
        print("true" if result else "false")
    else:
        raise SystemExit("expected test or check")
