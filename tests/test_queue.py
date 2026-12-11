"""Counter queue tickets, rental quotes and late wait-time reviews."""
import time

from domain import queue, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class QueueTests(DeskTest):
    def ticket(self, ticket, depot="DEPOT-RED", measured="08:00:00", registered=None,
               wait_seconds=None, wait_minutes=None, signers=("CLERK-1",)):
        body = {"ticket": ticket, "depot": depot,
                "measured_at": seed.instant(measured),
                "registered_at": seed.instant(registered or measured), "signers": list(signers)}
        if wait_minutes is not None:
            body["wait_minutes"] = wait_minutes
        else:
            body["wait_seconds"] = 0 if wait_seconds is None else wait_seconds
        return queue.register_ticket(self.conn, body)

    def quote(self, quote, depot="DEPOT-RED", offered="08:02:00"):
        return queue.open_quote(self.conn,
                                {"quote": quote, "depot": depot,
                                 "offered_at": seed.instant(offered)})

    def lookup(self, quote):
        return queue.lookup_quote(self.conn, {"quote": quote})

    def test_decimal_minutes_become_whole_seconds_and_old_quotes_keep_their_ticket(self):
        self.ticket("TICKET-MORNING", measured="08:00:00", wait_minutes=2)
        first = self.quote("QUOTE-Q-1", offered="08:01:00")
        self.assertEqual((first["ticket"], first["wait_seconds"]), ("TICKET-MORNING", 120))

        # After the handover the duty officer registers the same kind of wait in minutes.
        self.ticket("TICKET-HANDOVER", measured="09:00:00", wait_minutes=1.25)
        # The earlier quote still answers for the ticket it originally exposed.
        self.assertEqual((self.lookup("QUOTE-Q-1")["ticket"],
                          self.lookup("QUOTE-Q-1")["wait_seconds"]), ("TICKET-MORNING", 120))

        revised = self.quote("QUOTE-Q-2", offered="09:01:00")
        self.assertEqual((revised["ticket"], revised["wait_seconds"]), ("TICKET-HANDOVER", 75))
        direct = self.ticket("TICKET-SECONDS", measured="09:10:00", wait_seconds=75)
        self.assertFalse(direct["deduplicated"])
        self.assertEqual(self.quote("QUOTE-Q-3", offered="09:11:00")["wait_seconds"], 75)

    def test_empty_queue_zero_minutes_is_a_valid_reading(self):
        self.ticket("TICKET-EMPTY", measured="08:00:00", wait_minutes=0)
        shown = self.quote("QUOTE-Q-EMPTY", offered="08:02:00")
        self.assertEqual((shown["ticket"], shown["wait_seconds"]), ("TICKET-EMPTY", 0))

    def test_fractional_minutes_must_land_on_a_whole_second(self):
        with self.assertRaisesRegex(BusinessError, "whole second"):
            self.ticket("TICKET-BAD", measured="08:00:00", wait_minutes=0.001)
        # 0.2 minutes is exactly twelve seconds and is accepted.
        self.ticket("TICKET-TWELVE", measured="08:00:00", wait_minutes=0.2)
        self.assertEqual(self.quote("QUOTE-Q-TWELVE")["wait_seconds"], 12)

    def test_wait_input_needs_exactly_one_unit_and_finite_numbers(self):
        envelope = {"ticket": "TICKET-X", "depot": "DEPOT-RED",
                    "measured_at": seed.instant("08:00:00"),
                    "registered_at": seed.instant("08:00:00"), "signers": ["CLERK-1"]}
        with self.assertRaisesRegex(BusinessError, "exactly one"):
            queue.register_ticket(self.conn, {**envelope, "wait_seconds": 30, "wait_minutes": 0.5})
        with self.assertRaisesRegex(BusinessError, "exactly one"):
            queue.register_ticket(self.conn, dict(envelope))
        with self.assertRaisesRegex(BusinessError, "finite number"):
            queue.register_ticket(self.conn, {**envelope, "wait_minutes": float("nan")})
        with self.assertRaisesRegex(BusinessError, "finite number"):
            queue.register_ticket(self.conn, {**envelope, "wait_minutes": True})

    def test_busy_shift_prefers_the_freshest_ticket_but_either_valid_ticket_can_back_a_quote(self):
        # The older two-signature ticket is delivered out of order, one minute after the fresh one.
        self.ticket("TICKET-WITNESSED", measured="09:58:00", registered="10:02:00",
                    wait_seconds=200, signers=("CLERK-1", "WITNESS-2"))
        self.ticket("TICKET-FRESH", measured="10:00:00", registered="10:01:00", wait_seconds=90)

        picked = self.quote("QUOTE-Q-FRESH", offered="10:01:30")
        self.assertEqual((picked["ticket"], picked["wait_seconds"]), ("TICKET-FRESH", 90))

        # Four minutes later the single-signature fresh ticket is outside the 120-second window,
        # while the two-signature ticket remains admissible evidence.
        later = self.quote("QUOTE-Q-LATER", offered="10:05:00")
        self.assertEqual((later["ticket"], later["wait_seconds"]), ("TICKET-WITNESSED", 200))

    def test_ticket_must_be_visible_before_the_quote_and_aged_solo_tickets_are_invalid(self):
        self.ticket("TICKET-LATE", measured="09:58:00", registered="10:02:00",
                    wait_seconds=200, signers=("CLERK-1", "WITNESS-2"))
        with self.assertRaisesRegex(BusinessError, "No valid queue ticket"):
            self.quote("QUOTE-Q-EARLY", offered="10:01:00")
        # Isolated depot: an old single-signature ticket has no witnessed ticket to fall back on.
        self.ticket("TICKET-OLD-SOLO", depot="DEPOT-BLUE", measured="09:50:00",
                    registered="09:51:00", wait_seconds=40)
        with self.assertRaisesRegex(BusinessError, "No valid queue ticket"):
            self.quote("QUOTE-Q-STALE", depot="DEPOT-BLUE", offered="10:05:00")

    def test_depots_are_isolated_and_ticket_identity_is_stable(self):
        self.ticket("TICKET-RED", depot="DEPOT-RED", wait_seconds=60)
        with self.assertRaisesRegex(BusinessError, "No valid queue ticket"):
            self.quote("QUOTE-Q-BLUE", depot="DEPOT-BLUE", offered="08:02:00")
        again = self.ticket("TICKET-RED", depot="DEPOT-RED", wait_seconds=60)
        self.assertTrue(again["deduplicated"])
        with self.assertRaisesRegex(BusinessError, "different contents"):
            self.ticket("TICKET-RED", depot="DEPOT-RED", wait_seconds=61)

    def test_late_review_reports_bias_while_quote_snapshot_and_neighbor_stay_untouched(self):
        self.ticket("TICKET-REVIEW", measured="08:00:00", wait_seconds=120)
        self.quote("QUOTE-Q-REVIEW", offered="08:01:00")
        self.ticket("TICKET-NEXT", measured="08:10:00", wait_seconds=80)
        self.quote("QUOTE-Q-NEXT", offered="08:11:00")
        self.ticket("TICKET-EXACT", measured="08:20:00", wait_seconds=60)
        self.quote("QUOTE-Q-EXACT", offered="08:21:00")
        self.assertEqual(self.lookup("QUOTE-Q-REVIEW")["review"], {"status": "pending"})

        queue.record_review(self.conn, {"quote": "QUOTE-Q-REVIEW",
                                        "actual_minutes": 1.5,
                                        "recorded_at": seed.instant("12:00:00")})
        shown = self.lookup("QUOTE-Q-REVIEW")
        self.assertEqual(shown["wait_seconds"], 120)
        self.assertEqual(shown["ticket"], "TICKET-REVIEW")
        self.assertEqual(shown["review"]["status"], "over")
        self.assertEqual(shown["review"]["actual_seconds"], 90)
        self.assertEqual(shown["review"]["wait_bias_seconds"], 30)
        self.assertEqual(self.lookup("QUOTE-Q-NEXT")["review"], {"status": "pending"})

        queue.record_review(self.conn, {"quote": "QUOTE-Q-NEXT", "actual_minutes": 1.5,
                                        "recorded_at": seed.instant("12:01:00")})
        under = self.lookup("QUOTE-Q-NEXT")["review"]
        self.assertEqual((under["status"], under["actual_seconds"], under["wait_bias_seconds"]),
                         ("under", 90, -10))

        exact = queue.record_review(self.conn, {"quote": "QUOTE-Q-EXACT", "actual_seconds": 60,
                                                "recorded_at": seed.instant("12:02:00")})
        self.assertEqual(exact["review"]["status"], "exact")
        self.assertEqual(exact["review"]["wait_bias_seconds"], 0)
        with self.assertRaisesRegex(BusinessError, "already reviewed"):
            queue.record_review(self.conn, {"quote": "QUOTE-Q-REVIEW", "actual_seconds": 121,
                                            "recorded_at": seed.instant("12:03:00")})

    def test_review_requires_a_known_quote(self):
        with self.assertRaisesRegex(BusinessError, "Unknown queue quote"):
            queue.record_review(self.conn, {"quote": "QUOTE-Q-GHOST", "actual_seconds": 10,
                                            "recorded_at": seed.instant("12:00:00")})

    def test_sixty_four_quote_lookups_for_one_depot_stay_under_budget(self):
        self.ticket("TICKET-BULK", measured="08:00:00", wait_seconds=75,
                    signers=("CLERK-1", "WITNESS-2"))
        for index in range(64):
            clock = f"08:{index:02d}:00" if index < 60 else f"09:{index - 60:02d}:00"
            self.quote(f"QUOTE-Q-BULK-{index:02d}", offered=clock)
        start = time.perf_counter()
        for index in range(64):
            report = self.lookup(f"QUOTE-Q-BULK-{index:02d}")
            self.assertEqual(report["wait_seconds"], 75)
        elapsed_ms = (time.perf_counter() - start) * 1000
        self.assertLessEqual(elapsed_ms, 250.0)
