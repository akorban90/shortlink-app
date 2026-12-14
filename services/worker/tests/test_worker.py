import json

from worker.main import QUEUE, Worker, aggregate


def test_aggregate_counts_per_code():
    events = [json.dumps({"code": c}) for c in ["a", "b", "a", "a"]]
    assert aggregate(events) == {"a": 3, "b": 1}


def test_aggregate_skips_malformed_events():
    events = ["not json", json.dumps({"nocode": 1}), json.dumps(["list"]), json.dumps({"code": "x"})]
    assert aggregate(events) == {"x": 1}


class FakeRedis:
    def __init__(self, items):
        self.items = list(items)  # index 0 = left end

    def brpop(self, keys, timeout):
        return (keys[0], self.items.pop()) if self.items else None

    def rpop(self, key, count):
        out = []
        while self.items and len(out) < count:
            out.append(self.items.pop())
        return out or None


def test_take_batch_drains_up_to_batch_size():
    r = FakeRedis([str(i) for i in range(250)])
    w = Worker(r, "unused")
    assert len(w.take_batch()) == 100
    assert len(w.take_batch()) == 100
    assert len(w.take_batch()) == 50
    assert w.take_batch() == []


def test_stop_sets_flag():
    w = Worker(FakeRedis([]), "unused")
    w.stop()
    assert w.running is False
    assert QUEUE == "clicks"
