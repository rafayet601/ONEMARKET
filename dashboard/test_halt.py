"""Real SIM portfolio kill, cancellation, replay and fail-closed verification."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import halt, practice
    from .test_practice import market, ticket
else:
    import halt
    import practice
    from test_practice import market, ticket


def stop(state):
    return dict(action="HALT", head=state["head"])


class Halt(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def exercise(self, streaming):
        with practice.Practice(market(), streaming=streaming) as client:
            start = client.reset()
            # Three trader remainders, including a partial, two distinct
            # instrument-local order 17s and a price shared with the maker.
            buy = client.order(ticket(start, "partial", price_ticks=1005, qty_units=360))
            sale = client.order(ticket(buy, "sell", action="SELL", instrument_id=123457,
                                       price_ticks=1005, qty_units=40))
            same = client.order(ticket(sale, "more", action="SELL", instrument_id=123457,
                                       price_ticks=1005, qty_units=10))
            before = client.order(ticket(same, "denied", qty_units=100000))
            self.assertEqual(before["account"]["held_minor"], 10050)
            self.assertEqual(before["account"]["reserved"], [0, 50, 0, 0, 0])
            after = client.order(stop(before))
            self.assertIs(after["halted"], True)
            self.assertEqual(after["decision"], dict(status="HALTED", count=3, retry=False))
            self.assertEqual(after["account"], dict(before["account"], held_minor=0, reserved=[0]*5))
            self.assertEqual(after["trades"], buy["trades"])
            self.assertEqual(after["rejections"], before["rejections"])
            self.assertEqual(after["orders"], [dict(o, remaining=0, status="CANCELED") for o in before["orders"]])
            self.assertEqual(after["depth"][1:], start["depth"][1:])
            self.assertEqual(after["depth"][0]["asks"], start["depth"][0]["asks"][1:])
            self.assertEqual(after["depth"][0]["bids"], start["depth"][0]["bids"])
            self.assertEqual(client.current(), after)
            self.assertEqual(client.order(stop(before)), after)
            self.assertEqual(len(client._records), 6)
            last = client._records[-1]
            self.assertTrue(last["killed"] and last["wave"]["kill"])
            self.assertFalse(last["wave"]["close"] or last["trades"])
            self.assertEqual(last["accounts"][0], client._records[-2]["accounts"][0])
            self.assertEqual([(q["instrument_id"], q["target_order"]) for q in last["wave"]["requests"]],
                             [(123456, 17), (123457, 17), (123457, 18)])
            with patch.object(client, "_run") as submit:
                for action in ("BUY", "SELL"):
                    with self.assertRaises(practice.PracticeError) as err:
                        client.order(ticket(after, "blocked", action=action))
                    self.assertEqual(err.exception.status, 409)
                submit.assert_not_called()
            self.assertEqual(client.reset_at({"head": after["head"]}), start)
            self.assertEqual(client.order(ticket(start))["decision"]["status"], "ROUTED")
            return after

    def test_multisymbol_partial_and_redelivery_match_on_file_and_stream(self):
        self.assertEqual(self.exercise(False), self.exercise(True))

    def test_empty_halt_latches_in_controller_after_restart(self):
        with practice.Practice(market(), streaming=True) as client, tempfile.TemporaryDirectory() as tmp:
            start = client.reset()
            result = client.order(stop(start))
            self.assertEqual(result["decision"], dict(status="HALTED", count=0, retry=False))
            self.assertEqual(result["depth"], start["depth"])
            self.assertEqual(result["account"], start["account"])
            self.assertEqual(client._records[-1]["wave"], dict(requests=[], kill=True, close=False))
            # On a disposable copy, verify the controller itself enforces the
            # kill after replay even without Practice.order's terminal guard.
            client._stop_worker()
            folder = shutil.copytree(client._folder, Path(tmp) / "isolated")
            request = practice._instruction(ticket(result, "probe"), client.instruments)
            ack = client._file_submit(folder, result["head"], dict(requests=[request], kill=False, close=False))
            self.assertTrue(ack["record"]["killed"])
            self.assertEqual(ack["record"]["decisions"][0]["status"], "KILLED")
            self.assertFalse(ack["record"]["trades"])
            self.assertEqual(client.current(), result)

    def test_stale_or_expanded_halt_never_submits(self):
        with practice.Practice(market()) as client:
            current = client.reset()
            with patch.object(client, "_run") as submit:
                for changes in ({"account": "MAKER"}, {"target_order": 1}, {"key": "unsafe"},
                                {"head": "0"*64}, {"head": 0}, {"kill": False}):
                    with self.subTest(changes=changes), self.assertRaises(practice.PracticeError):
                        client.order(dict(stop(current), **changes))
                submit.assert_not_called()

    def test_reply_lost_after_halt_cannot_release_a_second_time(self):
        with practice.Practice(market(), streaming=True) as client:
            active = client.order(ticket(client.reset()))
            request = stop(active)
            submit = client._run

            def lose(*args):
                submit(*args)
                raise TimeoutError("reply lost")

            with patch.object(client, "_run", side_effect=lose), self.assertRaises(practice.PracticeError):
                client.order(request)
            self.assertEqual(client.current()["pending"], request)
            with self.assertRaises(practice.PracticeError):
                client.order(ticket(active, "other"))
            result = client.order(request)
            self.assertTrue(result["halted"])
            self.assertEqual(result["account"]["held_minor"], 0)
            self.assertEqual(result["decision"]["count"], 1)
            self.assertEqual(len(client._records), 3)

    def test_real_wave_limit_is_atomic(self):
        # Seed working orders with two real multi-ticket waves to avoid
        # starting hundreds of private workers just to test the boundary.
        for count in (512, 513):
            with self.subTest(count=count), practice.Practice(market()) as client:
                state = client.reset()
                history = client._records.copy()
                head = state["head"]
                orders = [practice._instruction(ticket(state, str(i), price_ticks=100), client.instruments)
                          for i in range(count)]
                for batch in (orders[:-2], orders[-2:-1], orders[-1:]):
                    ack = client._file_submit(client._folder, head, dict(requests=batch, kill=False, close=False))
                    self.assertEqual(sha256(practice._encode(ack["record"])).hexdigest(), ack["head"])
                    head = ack["head"]
                    history.append(ack["record"])
                if count == 512:
                    prefix = history[:-1]
                    prior = {"head": sha256(practice._encode(prefix[-1])).hexdigest()}
                    self.assertFalse(client._wave(ticket(prior), prefix)["kill"])
                current = {"head": head}
                with self.assertRaisesRegex(practice.PracticeError, "Cancel working orders") as full:
                    client._wave(ticket(current), history)
                self.assertEqual(full.exception.status, 409)
                cancel = ticket(current, action="CANCEL", price_ticks=0, qty_units=0, target_order=17)
                self.assertEqual(client._wave(cancel, history)["requests"][0]["target_order"], 17)
                if count > 512:
                    with self.assertRaises(practice.PracticeError) as error:
                        halt.build(client, history, head)
                    self.assertEqual(error.exception.status, 409)
                    continue
                before = halt.before(client, history, head)
                wave = halt.build(client, history, head)
                self.assertEqual(len(wave["requests"]), count)
                self.assertEqual(len({q["key"] for q in wave["requests"]}), count)
                ack = client._file_submit(client._folder, head, wave)
                after = practice._snapshot(client.instruments, history + [ack["record"]], ack["head"])
                halt.verify(before, ack["record"], after)
                self.assertEqual(after["depth"], state["depth"])
                self.assertEqual(after["account"], state["account"])

    def test_reserve_last_nonclosing_wave_for_halt(self):
        with practice.Practice(market()) as client:
            state = client.reset()
            # Reusing one client key consumes real wave slots without creating
            # a thousand orders or launching a thousand risk workers.
            request = practice._instruction(ticket(state, "one"), client.instruments)
            folder = client._folder
            path = folder / "one.json"
            path.write_bytes(practice._encode(dict(requests=[request], kill=False, close=False)))
            raw = subprocess.check_output([practice.CONTROLLER, folder / "opening.json", folder / "archive",
                                           state["head"], *([path] * 1021)], cwd=practice.ROOT,
                                          env={"ONEMARKET_ENV": "SIM"}, timeout=30)
            acks = [practice._decode(line) for line in raw.splitlines()]
            history = client._records + [ack["record"] for ack in acks]
            self.assertEqual(len(history), 1022)
            self.assertFalse(client._wave(ticket(acks[-2], "allowed"), history[:-1])["kill"])
            with self.assertRaisesRegex(practice.PracticeError, "capacity") as full:
                client._wave(ticket(acks[-1], "denied"), history)
            self.assertEqual(full.exception.status, 409)
            head = acks[-1]["head"]
            wave = client._wave(stop(acks[-1]), history)
            ack = client._file_submit(folder, head, wave)
            self.assertEqual(ack["record"]["sequence"], 1023)
            after = practice._snapshot(client.instruments, history + [ack["record"]], ack["head"])
            halt.verify(halt.before(client, history, head), ack["record"], after)
            self.assertEqual(after["decision"]["count"], 1)

    def test_forged_receipt_or_projection_is_refused(self):
        with practice.Practice(market()) as client:
            state = client.order(ticket(client.reset(), "open"))
            before = halt.before(client, client._records, state["head"])
            after = client.order(stop(state))
            record = client._records[-1]
            for path, value in [
                    (("killed",), False), (("trades",), [{}]), (("wave", "kill"), False),
                    (("decisions", 0, "retry"), True), (("accounts", 0, "held_minor"), 0),
                    (("wave", "requests", 0, "account"), "MAKER"), (("open_sha256",), "0"*64)]:
                altered = deepcopy(record)
                target = altered
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                head = sha256(practice._encode(altered)).hexdigest()
                with self.subTest(path=path), self.assertRaises(ValueError):
                    halt.verify(before, altered, dict(after, head=head))
            for change in [dict(halted=False), dict(depth=[]), dict(orders=[]),
                           dict(account=dict(after["account"], cash_minor=0)),
                           dict(account=dict(after["account"], shares=[0]*5))]:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    halt.verify(before, record, dict(after, **change))
